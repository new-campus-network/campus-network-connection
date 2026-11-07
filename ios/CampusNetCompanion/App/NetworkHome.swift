import SwiftUI
import Foundation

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
