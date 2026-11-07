import Foundation

enum MobileAgentPolicy {
    static let models=["deepseek-flash","deepseek-v4-pro"]
    static let actions=["speed":"确认互联网测速（预算2MB）","lan_setup":"填写内网地址与配对码","export_report":"导出当前场景报告","settings":"打开模型设置"]
    static func allows(_ name:String,args:[String:Any],probeAllowed:Bool,proposalCount:Int) -> Bool {
        switch name {
        case "read_status","read_evidence":return args.isEmpty
        case "start_light_diagnosis":return args.isEmpty && probeAllowed
        case "prepare_action":
            guard args.count==1,let action=args["action"] as? String,actions[action] != nil,proposalCount<4 else {return false}
            return true
        default:return false
        }
    }
}
