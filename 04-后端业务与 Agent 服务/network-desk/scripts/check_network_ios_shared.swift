import Foundation

@main struct NetworkSharedCheck {
    static func main() throws {
        precondition(!MobileAgentPolicy.allows("run_shell",args:[:],probeAllowed:true,proposalCount:0))
        precondition(!MobileAgentPolicy.allows("start_light_diagnosis",args:[:],probeAllowed:false,proposalCount:0))
        precondition(MobileAgentPolicy.allows("start_light_diagnosis",args:[:],probeAllowed:true,proposalCount:0))
        precondition(!MobileAgentPolicy.allows("prepare_action",args:["action":"speed"],probeAllowed:true,proposalCount:4))
        precondition(MobileAgentPolicy.allows("prepare_action",args:["action":"speed"],probeAllowed:false,proposalCount:0))
        let data=try JSONSerialization.data(withJSONObject:NetworkPrivacy.redactObject(["nested":["pairing_code":"synthetic-secret"],"ok":true]))
        precondition(!String(data:data,encoding:.utf8)!.contains("synthetic-secret"))
        _ = try LANEndpoint.validate("http://192.168.1.2:8080")
        print("SWIFT_SHARED_AGENT_POLICY_PRIVACY_AND_ENDPOINT_PASS")
    }
}
