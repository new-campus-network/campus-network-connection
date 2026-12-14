import XCTest
@testable import CampusNetCompanion

final class LANEndpointTests: XCTestCase {
    func testOnlyExplicitPrivateIPv4PeerAccepted() throws {
        XCTAssertEqual(try LANEndpoint.validate("http://192.168.1.20:8080").port,8080)
        for address in ["http://127.0.0.1:8080","http://1.1.1.1:80","http://example.com:80",
                        "http://192.168.1.20","http://u:p@192.168.1.20:80","http://192.168.1.20:80?token=x"] {
            XCTAssertThrowsError(try LANEndpoint.validate(address))
        }
    }
}
