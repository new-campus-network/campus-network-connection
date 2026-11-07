import XCTest
@testable import CampusNetCompanion

final class MobileAgentPolicyTests: XCTestCase {
    func testWriteToolsAndSecretArgumentsAreDenied() {
        for name in ["run_shell","execute_action","read_credentials","delete_profile"] {
            XCTAssertFalse(MobileAgentPolicy.allows(name,args:[:],probeAllowed:true,proposalCount:0))
        }
        XCTAssertFalse(MobileAgentPolicy.allows("read_status",args:["password":"synthetic"],probeAllowed:true,proposalCount:0))
    }
    func testProbeNeedsExplicitPermissionAndActionsStayBounded() {
        XCTAssertFalse(MobileAgentPolicy.allows("start_light_diagnosis",args:[:],probeAllowed:false,proposalCount:0))
        XCTAssertTrue(MobileAgentPolicy.allows("start_light_diagnosis",args:[:],probeAllowed:true,proposalCount:0))
        XCTAssertTrue(MobileAgentPolicy.allows("prepare_action",args:["action":"speed"],probeAllowed:false,proposalCount:0))
        XCTAssertFalse(MobileAgentPolicy.allows("prepare_action",args:["action":"speed"],probeAllowed:true,proposalCount:4))
        XCTAssertFalse(MobileAgentPolicy.allows("prepare_action",args:["action":"tun_start"],probeAllowed:true,proposalCount:0))
    }
}
