import XCTest
@testable import CampusNetCompanion

final class NetworkPrivacyTests: XCTestCase {
    func testUploadAndExportRemoveSensitiveValues() {
        let value = "password=private 192.0.2.1 aa:bb:cc:dd:ee:ff 2001:db8::42 https://user:pass@example.com/?token=private sk-example123456 known-secret"
        let redacted = NetworkPrivacy.redact(value, secrets:["known-secret"])
        for secret in ["private","192.0.2.1","aa:bb:cc:dd:ee:ff","2001:db8::42","user:pass","sk-example123456","known-secret"] {
            XCTAssertFalse(redacted.contains(secret))
        }
    }
    func testStructuredToolResultStaysValidJSONWithoutSecrets() throws {
        let object:[String:Any]=["nested":["pairing_code":"synthetic-private-code"],"value":"https://example.com/?token=synthetic","normal":true]
        let data=try JSONSerialization.data(withJSONObject:NetworkPrivacy.redactObject(object))
        let roundtrip=try JSONSerialization.jsonObject(with:data) as? [String:Any]
        XCTAssertEqual(roundtrip?["normal"] as? Bool,true)
        XCTAssertFalse(String(data:data,encoding:.utf8)!.contains("synthetic"))
    }
    func testOrdinaryObservationPreserved() {
        XCTAssertEqual(NetworkPrivacy.redact("Apple HTTPS 可达 42 ms"), "Apple HTTPS 可达 42 ms")
    }
}
