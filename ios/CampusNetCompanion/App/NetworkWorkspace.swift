import SwiftUI
import Network
import Security
import Foundation

struct MobileActionPlan: Identifiable {
    let id=UUID()
    let action: String
    let label: String
}

struct NetworkRecord: Codable, Identifiable {
    var id = UUID()
    var scene: String
    var kind: String
    var observed = Date()
    var summary: String
}

enum CredentialVault {
    static func read(_ key: String) -> String {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "com.campusnettools.networkdesk", kSecAttrAccount as String: key,
            kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
        var result: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data else { return "" }
        return String(data: data, encoding: .utf8) ?? ""
    }
    static func write(_ key: String, _ value: String) throws {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "com.campusnettools.networkdesk", kSecAttrAccount as String: key]
        if value.isEmpty { SecItemDelete(query as CFDictionary); return }
        let fields: [String: Any] = [kSecValueData as String: Data(value.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        let status = SecItemUpdate(query as CFDictionary, fields as CFDictionary)
        if status == errSecItemNotFound {
            guard SecItemAdd(query.merging(fields) { _, new in new } as CFDictionary, nil) == errSecSuccess else {
                throw URLError(.cannotWriteToFile)
            }
        } else if status != errSecSuccess { throw URLError(.cannotWriteToFile) }
    }
}

enum ServiceResponseError: Error {case authentication,rateLimited,quota}

final class BoundedTransfer: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    private let lock = NSLock()
    private var continuation: CheckedContinuation<(Int, TimeInterval, Data), Error>?
    private var task: URLSessionDataTask?
    private var session: URLSession?
    private var count = 0
    private var payload = Data()
    private var started = Date()
    private var limit = 0
    private var status = 0
    func request(_ request: URLRequest, limit: Int) async throws -> (Int, TimeInterval, Data) {
        try await withTaskCancellationHandler(operation: {
            try await withCheckedThrowingContinuation { continuation in
                lock.lock()
                self.continuation = continuation; self.limit = limit
                self.started = Date(); self.count = 0
                let config = URLSessionConfiguration.ephemeral
                config.timeoutIntervalForRequest = 12; config.timeoutIntervalForResource = 25
                config.httpShouldSetCookies = false
                let session = URLSession(configuration: config, delegate: self, delegateQueue: nil)
                self.session = session
                let task = session.dataTask(with: request); self.task = task
                lock.unlock()
                task.resume()
                if Task.isCancelled { self.cancel() }
            }
        }, onCancel: { self.cancel() })
    }
    func cancel() { lock.lock(); let value = task; lock.unlock(); value?.cancel() }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        lock.lock(); status = (response as? HTTPURLResponse)?.statusCode ?? 0; lock.unlock()
        completionHandler(.allow)
    }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        lock.lock()
        count += data.count
        if payload.count < 65536 { payload.append(data.prefix(65536-payload.count)) }
        let exceeded = count > limit
        lock.unlock()
        if exceeded { dataTask.cancel() }
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        let continuation = self.continuation; self.continuation = nil
        let result = (count, Date().timeIntervalSince(started), payload)
        let valid = count <= limit && (200..<300).contains(status)
        lock.unlock()
        if let error { continuation?.resume(throwing: error) }
        else if !valid {
            let reason:Error=status==401 || status==403 ? ServiceResponseError.authentication : status==429 ? ServiceResponseError.rateLimited : status==402 ? ServiceResponseError.quota : URLError(.badServerResponse)
            continuation?.resume(throwing:reason)
        }
        else { continuation?.resume(returning: result) }
        session.finishTasksAndInvalidate()
    }
}

@MainActor final class NetworkWorkspace: ObservableObject {
    @Published var connection = "尚未观测"
    @Published var records: [NetworkRecord] = []
    @Published var running = false
    @Published var message = ""
    @Published var plan = ""
    @Published var proposals: [MobileActionPlan] = []
    private let monitor = NWPathMonitor()
    private var operation: Task<Void, Never>?
    init() {
        monitor.pathUpdateHandler = { [weak self] path in
            let title = path.status == .satisfied ? "已有系统网络路径；仍需外网检查" : "系统路径不可用"
            let method = path.usesInterfaceType(.wifi) ? "Wi-Fi" : (path.usesInterfaceType(.cellular) ? "蜂窝网络" : "其他接入")
            Task { @MainActor in self?.connection = method + " · " + title }
        }
        monitor.start(queue: DispatchQueue(label: "networkdesk.path"))
        if let data = UserDefaults.standard.data(forKey: "network.records"),
           let rows = try? JSONDecoder().decode([NetworkRecord].self, from: data) { records = rows }
        records.removeAll { $0.observed < Date().addingTimeInterval(-7*24*3600) }
    }
    deinit { monitor.cancel() }
    func cancel() { proposals=[];operation?.cancel(); message = "正在取消网络任务…" }
    func clear() { records = []; UserDefaults.standard.removeObject(forKey: "network.records") }
    func save() {
        if UserDefaults.standard.bool(forKey: "network.history") {
            UserDefaults.standard.set(try? JSONEncoder().encode(records), forKey: "network.records")
        }
    }
    func start(scene: String, speed: Bool, label: String) {
        guard !running else { return }
        running = true
        plan = speed ? "下载1MB → 上传0.2MB → 记录条件与平均速率；预算2MB，截止60秒" : "检查两个独立 HTTPS 目标 → 汇总实测证据"
        operation = Task {
            defer { running = false }
            do {
                var summary = ""
                if speed {
                    let down = try await BoundedTransfer().request(URLRequest(url: URL(string: "https://speed.cloudflare.com/__down?bytes=1000000")!), limit: 1_000_000)
                    try Task.checkCancellation()
                    var upRequest = URLRequest(url: URL(string: "https://speed.cloudflare.com/__up")!)
                    upRequest.httpMethod = "POST"; upRequest.httpBody = Data(repeating: 0, count: 200_000)
                    upRequest.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
                    let up = try await BoundedTransfer().request(upRequest, limit: 4096)
                    summary = String(format: "下载 %.2f Mbps / 上传 %.2f Mbps；载荷 %d 字节；当前系统路径；%@；节点 speed.cloudflare.com。HTTP平均速率，不代表ICMP丢包。", Double(down.0)*8/1e6/max(down.1,0.001), 1.6/max(up.1,0.001), down.0+200_000, label)
                } else {
                    for (name, url, expected) in [("Apple HTTPS", "https://www.apple.com/library/test/success.html", "Success"), ("Baidu HTTPS", "https://www.baidu.com", "<")] {
                        try Task.checkCancellation()
                        do {
                            let sample = try await BoundedTransfer().request(URLRequest(url: URL(string:url)!), limit: 65536)
                            let text = String(data:sample.2, encoding:.utf8) ?? ""
                            summary += name + (text.contains(expected) ? " 可达" : " 返回内容待确认") + String(format:" %.0f ms；",sample.1*1000)
                        } catch {
                            try Task.checkCancellation()
                            summary += name + " 未确认（网络/证书/目标受限）；"
                        }
                    }
                }
                try Task.checkCancellation()
                records.insert(NetworkRecord(scene:scene, kind:speed ? "speed":"diagnose", summary:summary),at:0)
                records = Array(records.prefix(100)); save(); message = summary
            } catch is CancellationError { message = "任务已取消。" }
            catch { message = "任务未完成：网络、目标或系统能力受限，请重试。" }
        }
    }
    func startLAN(scene: String, address: String, code: String, label: String) {
        guard !running else {return}
        guard let base=try? LANEndpoint.validate(address), !code.isEmpty, code.count<=128 else {
            message="请填写另一台设备的局域网 IPv4 地址、端口和临时配对码。";return
        }
        running=true;plan="内网配对 → 6次HTTP往返延迟 → 下载1.3MB/上传0.6MB；预算2MB，可取消"
        operation=Task {
            defer {running=false}
            do {
                let started=Date()
                func request(_ path:String,limit:Int) async throws -> (Int,TimeInterval,Data) {
                    try Task.checkCancellation()
                    guard Date().timeIntervalSince(started)<55, let url=URL(string:path,relativeTo:base)?.absoluteURL else {throw URLError(.timedOut)}
                    var request=URLRequest(url:url)
                    request.setValue("Bearer "+code,forHTTPHeaderField:"Authorization")
                    return try await BoundedTransfer().request(request,limit:limit)
                }
                let health=try await request("/health",limit:1024)
                guard let object=try JSONSerialization.jsonObject(with:health.2) as? [String:String], object["protocol"]=="networkdesk-lan-v1" else {throw URLError(.badServerResponse)}
                var latencies:[Double]=[]
                for _ in 0..<6 {let sample=try await request("/__down?bytes=0",limit:0);latencies.append(sample.1*1000)}
                let down=try await request("/__down?bytes=1300000",limit:1_300_000)
                guard down.0==1_300_000 else {throw URLError(.badServerResponse)}
                try Task.checkCancellation()
                guard Date().timeIntervalSince(started)<55 else {throw URLError(.timedOut)}
                var upload=URLRequest(url:URL(string:"/__up",relativeTo:base)!.absoluteURL)
                upload.httpMethod="POST";upload.httpBody=Data(repeating:0xA7,count:600_000)
                upload.setValue("Bearer "+code,forHTTPHeaderField:"Authorization")
                upload.setValue("application/octet-stream",forHTTPHeaderField:"Content-Type")
                let up=try await BoundedTransfer().request(upload,limit:1024)
                guard let object=try JSONSerialization.jsonObject(with:up.2) as? [String:Int],object["received"]==600_000 else {throw URLError(.badServerResponse)}
                try Task.checkCancellation()
                let jitter=zip(latencies,latencies.dropFirst()).map{abs($0.0-$0.1)}.reduce(0,+)/5
                let summary=String(format:"内网下载 %.2f Mbps / 上传 %.2f Mbps；HTTP往返延迟 %.2f ms / 抖动 %.2f ms；载荷 %d 字节；%@；对端 %@。不代表互联网速度，不测ICMP丢包。",Double(down.0)*8/1e6/max(down.1,0.001),4.8/max(up.1,0.001),latencies.sorted()[3],jitter,down.0+600_000+health.0+up.0,label,address)
                records.insert(NetworkRecord(scene:scene,kind:"lan_speed",summary:summary),at:0)
                records=Array(records.prefix(100));save();message=summary
            } catch {message=Task.isCancelled ? "内网测速已取消。" : "内网测速未完成：检查配对码、局域网权限、防火墙或客户端隔离。"}
        }
    }
    func testModel(_ model:String,consent:Bool) {
        guard !running else {return}
        let key=CredentialVault.read("model")
        guard consent && !key.isEmpty else {message="请先保存密钥并允许云端连接。";return}
        running=true;plan="查询所选模型可用性，不上传检测记录。"
        operation=Task {
            defer {running=false}
            do {
                var request=URLRequest(url:URL(string:"https://api.deepseek.com/models")!)
                request.setValue("Bearer "+key,forHTTPHeaderField:"Authorization")
                let sample=try await BoundedTransfer().request(request,limit:65536)
                let body=try JSONSerialization.jsonObject(with:sample.2) as? [String:Any]
                let available=(body?["data"] as? [[String:Any]] ?? []).contains{$0["id"] as? String==model}
                message=available ? "连接成功，所选模型可用。" : "凭据有效，所选模型未列出。"
            } catch {message=Task.isCancelled ? "连接测试已取消。" : error is ServiceResponseError ? "模型服务拒绝连接，请核对密钥、额度或稍后重试。" : "模型连接未确认，请检查网络。"}
        }
    }
    private func agentProbe(scene: String) async throws -> String {
        var summary=""
        for (name,address,expected) in [("Apple HTTPS","https://www.apple.com/library/test/success.html","Success"),("Baidu HTTPS","https://www.baidu.com","<")] {
            try Task.checkCancellation()
            do {
                let sample=try await BoundedTransfer().request(URLRequest(url:URL(string:address)!),limit:65536)
                let body=String(data:sample.2,encoding:.utf8) ?? ""
                summary += name+(body.contains(expected) ? " 可达；" : " 返回内容待确认；")
            } catch {try Task.checkCancellation();summary += name+" 未确认；"}
        }
        try Task.checkCancellation()
        records.insert(NetworkRecord(scene:scene,kind:"diagnose",summary:summary),at:0)
        records=Array(records.prefix(100));save();return summary
    }
    func ask(_ question: String, scene: String, consent: Bool, model: String, allowProbe: Bool = false) {
        guard !running else {return}
        guard MobileAgentPolicy.models.contains(model) else {message="所选模型不可用，请重新选择。";return}
        proposals=[]
        let key=CredentialVault.read("model")
        let labels=MobileAgentPolicy.actions
        let empty:[String:Any]=["type":"object","properties":[String:Any](),"additionalProperties":false]
        let actionSchema:[String:Any]=["type":"object","properties":["action":["enum":Array(labels.keys)]],"required":["action"],"additionalProperties":false]
        let tools:[[String:Any]]=["read_status","read_evidence","start_light_diagnosis","prepare_action"].map {name in
            ["type":"function","function":["name":name,"description":name=="prepare_action" ? "只提出需用户点击确认的计划，不执行测速或修改。" : "读取证据；轻量检查仅在本轮明确允许时调用。","parameters":name=="prepare_action" ? actionSchema:empty]]
        }
        running=true;plan="读取当前场景证据；检测需本轮允许，测速/导出仅提出待确认计划。"
        operation=Task {
            defer {running=false}
            var permission=allowProbe
            do {
                if !consent || key.isEmpty {
                    if permission {plan="本地助手：运行已允许的固定HTTPS检查。";_ = try await agentProbe(scene:scene)}
                    message="本地助手："+(records.filter{$0.scene==scene}.first?.summary ?? "尚无检测证据，请先检查网络。")
                    return
                }
                var messages:[[String:Any]]=[
                    ["role":"system","content":"你是手机网络助手。先读证据，无证据明确说明。历史不代表当前状态。禁止索要凭据、修改系统配置或声称已修复。测速/导出只提出计划，用户手动点击。"],
                    ["role":"user","content":NetworkPrivacy.redact(question,secrets:[key])]]
                let started=Date()
                for _ in 0..<4 {
                    try Task.checkCancellation()
                    guard Date().timeIntervalSince(started)<55 else {throw URLError(.timedOut)}
                    var request=URLRequest(url:URL(string:"https://api.deepseek.com/chat/completions")!)
                    request.httpMethod="POST";request.setValue("Bearer "+key,forHTTPHeaderField:"Authorization")
                    request.setValue("application/json",forHTTPHeaderField:"Content-Type")
                    request.httpBody=try JSONSerialization.data(withJSONObject:["model":model,"thinking":["type":"disabled"],"max_tokens":600,"messages":messages,"tools":tools])
                    let sample=try await BoundedTransfer().request(request,limit:65536)
                    try Task.checkCancellation()
                    let payload=try JSONSerialization.jsonObject(with:sample.2) as? [String:Any]
                    guard let answer=((payload?["choices"] as? [[String:Any]])?.first?["message"] as? [String:Any]) else {throw URLError(.badServerResponse)}
                    let calls=answer["tool_calls"] as? [[String:Any]] ?? []
                    if calls.isEmpty {
                        if permission {plan="补充本轮已允许的检查。";_ = try await agentProbe(scene:scene);permission=false;messages.append(["role":"user","content":"已完成本轮授权检查，证据："+NetworkPrivacy.redact(records.first?.summary ?? "")]);continue}
                        message=NetworkPrivacy.redact(answer["content"] as? String ?? "无可用回答，请使用检测证据。",secrets:[key]);return
                    }
                    guard calls.count<=4 else {throw URLError(.badServerResponse)}
                    messages.append(["role":"assistant","content":answer["content"] ?? NSNull(),"tool_calls":calls])
                    for call in calls {
                        try Task.checkCancellation()
                        var result:[String:Any]=["error":"NOT_ALLOWED"]
                        if let function=call["function"] as? [String:Any],let name=function["name"] as? String,
                           let raw=function["arguments"] as? String,let data=raw.data(using:.utf8),let args=try JSONSerialization.jsonObject(with:data) as? [String:Any] {
                            if !MobileAgentPolicy.allows(name,args:args,probeAllowed:permission,proposalCount:proposals.count) {
                                result=["error":name=="start_light_diagnosis" && args.isEmpty ? "PERMISSION_REQUIRED":"NOT_ALLOWED"]
                            } else if name=="prepare_action",args.count==1,let action=args["action"] as? String,let label=labels[action],proposals.count<4 {
                                proposals.append(MobileActionPlan(action:action,label:label));plan="待确认计划："+label
                                result=["requiresUserConfirmation":true,"executed":false]
                            } else if args.isEmpty {
                                if name=="read_status" {plan="读取当前场景状态。";result=["scene":scene,"connection":connection,"systemChangesAllowed":false]}
                                else if name=="read_evidence" {plan="读取当前场景脱敏证据。";result=["records":records.filter{$0.scene==scene}.prefix(3).map{NetworkPrivacy.redact($0.summary,secrets:[key])}]}
                                else if name=="start_light_diagnosis" {
                                    if permission {permission=false;plan="检查两个固定HTTPS目标。";result=["summary":try await agentProbe(scene:scene)]}
                                    else {result=["error":"PERMISSION_REQUIRED"]}
                                }
                            } else {result=["error":"INVALID_INPUT"]}
                        }
                        let safe=String(data:try JSONSerialization.data(withJSONObject:NetworkPrivacy.redactObject(result,secrets:[key])),encoding:.utf8)!
                        messages.append(["role":"tool","tool_call_id":call["id"] ?? "invalid","content":safe])
                    }
                }
                message="已达本轮工具上限；请查看检测证据和待确认计划。"
            } catch {
                if Task.isCancelled {proposals=[];message="本轮助手任务已取消。"}
                else {
                    if permission {do {_ = try await agentProbe(scene:scene)} catch {}}
                    message=Task.isCancelled ? "本轮助手任务已取消。" : "模型暂不可用，未执行系统修改。请查看检测证据。"
                }
            }
        }
    }

}

struct NetworkHome: View {
    @StateObject private var model = NetworkWorkspace()
    @AppStorage("network.scene") private var scene = "unselected"
    @AppStorage("network.history") private var history = false
    @AppStorage("network.consent") private var consent = false
    @AppStorage("network.model") private var selectedModel = "deepseek-flash"
    @AppStorage("network.portal") private var portal = ""
    @State private var key = ""
    @State private var question = ""
    @State private var location = ""
    @State private var speedConfirmation = false
    @State private var lanConfirmation = false
    @State private var lanAddress = ""
    @State private var lanCode = ""
    enum InputField: Hashable {case key,lan}
    @FocusState private var focusedInput: InputField?
    var body: some View {
        NavigationStack { Form {
            Section("个人网络助手") {
                Picker("使用场景",selection:$scene) {
                    Text("请选择").tag("unselected");Text("校园网").tag("campus");Text("家庭 Wi-Fi").tag("home")
                }.onChange(of:scene) { _, _ in model.cancel();speedConfirmation=false;lanConfirmation=false }
                Text(model.connection)
                Text("iOS 普通应用不能持续后台认证、读取任意 Wi-Fi 密码或开启桌面 TUN/HTTP 共享。可使用前台检查、官方认证和系统 IKEv2。")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            if scene != "unselected" {
                Section("检查与测速") {
                    Button("检查网络") { model.start(scene:scene,speed:false,label:location) }.disabled(model.running)
                    TextField("对照标签：房间 / 有线无线 / 频段",text:$location)
                    Button("完整测速（预算2MB）") { speedConfirmation=true }.disabled(model.running)
                    if model.running { Button("取消当前任务",role:.destructive) { model.cancel() } }
                    Text(model.plan).font(.footnote)
                    Text(model.message).textSelection(.enabled)
                }
                Section("内网测速（设备之间）") {
                    TextField("电脑端测速地址 http://192.168.x.x:端口",text:$lanAddress).focused($focusedInput,equals:.lan).textInputAutocapitalization(.never).autocorrectionDisabled()
                    SecureField("临时配对码",text:$lanCode)
                    Text("另一台电脑先打开个人网络助手的内网测速服务。仅在可信局域网使用；设备需允许相互访问。这不测宽带速度。手机端作为测速客户端。")
                    Button("内网测速（预算2MB）") {lanConfirmation=true}.disabled(model.running)
                }
                if scene=="campus" {
                    Section("校园认证") {
                        TextField("学校官方认证 / 自服务 HTTPS 地址",text:$portal).textInputAutocapitalization(.never).autocorrectionDisabled()
                        if let url=URL(string:portal), url.scheme=="https", url.host != nil, url.user==nil {
                            Link("在系统浏览器打开官方认证",destination:url)
                        }
                        Text("使用学校官方页面完成认证。iOS 不在后台模拟校园登录，也不会将校园密码发送给模型。")
                    }
                }
                Section("系统 VPN") { NavigationLink("已支持的 IKEv2 设备配置") { CompanionHome() } }
                Section("网络助手") {
                    TextField("本轮问题（不要输入凭据）",text:$question)
                    Button("依据当前场景证据回答") { model.ask(question,scene:scene,consent:consent,model:selectedModel) }.disabled(model.running)
                    Button("询问并允许本轮轻量检查") {model.ask(question,scene:scene,consent:consent,model:selectedModel,allowProbe:true)}.disabled(model.running)
                    Text("助手解释不等于修复记录；系统网络设置未由手机助手修改。").font(.footnote)
                    ForEach(model.proposals) {proposal in
                        if proposal.action=="export_report" {
                            ShareLink(proposal.label,item:model.records.filter{$0.scene==scene}.map{NetworkPrivacy.redact($0.summary)}.joined(separator:"\n"))
                        } else {
                            Button(proposal.label) {
                                if proposal.action=="speed" {speedConfirmation=true}
                                else if proposal.action=="settings" {focusedInput = .key}
                                else if proposal.action=="lan_setup" {focusedInput = .lan}
                            }.disabled(model.running)
                        }
                    }
                }
                Section("记录与报告（保留7天）") {
                    Toggle("保存本机历史",isOn:$history).onChange(of:history) { _, value in if value {model.save()} else {model.clear()} }
                    ForEach(model.records.filter{$0.scene==scene}) { record in
                        VStack(alignment:.leading) { Text(record.observed,style:.date);Text(record.summary) }
                    }
                    ShareLink("导出当前场景报告",item:model.records.filter{$0.scene==scene}.map{NetworkPrivacy.redact($0.summary)}.joined(separator:"\n"))
                    Button("删除全部历史",role:.destructive) { model.clear() }
                }
            }
            Section("模型与凭据") {
                Picker("调用模型",selection:$selectedModel) {
                    Text("DeepSeek Flash").tag("deepseek-flash")
                    Text("DeepSeek V4 Pro").tag("deepseek-v4-pro")
                }
                Text("更换模型会影响响应时间和API费用。")
                Button("测试所选模型连接（不上传检测记录）") {model.testModel(selectedModel,consent:consent)}.disabled(model.running)
                Toggle("允许云端接收本轮脱敏问题和固定检测证据",isOn:$consent)
                SecureField("DeepSeek API Key",text:$key).focused($focusedInput,equals:.key)
                Button("保存密钥（留空删除）") {
                    do {try CredentialVault.write("model",key);key="";model.message="钥匙串已更新。"}
                    catch {model.message="钥匙串保存失败。"}
                }
            }
        }.navigationTitle("个人网络助手")
            .confirmationDialog("内网测速消耗约1.9MB载荷，只连接填写的局域网设备。",isPresented:$lanConfirmation) {
                Button("开始内网测速") {model.startLAN(scene:scene,address:lanAddress,code:lanCode,label:location);lanCode=""}
                Button("取消",role:.cancel) {}
            }
            .confirmationDialog("测速将消耗约1.2MB载荷，预算2MB，最多60秒。",isPresented:$speedConfirmation) {
                Button("开始测速") {model.start(scene:scene,speed:true,label:location)}
                Button("取消",role:.cancel) {}
            }
        }
    }
}
