import Foundation
import Darwin

enum NetworkPrivacy {
    static func redact(_ value: String, secrets: [String] = []) -> String {
        var text = value
        for secret in secrets where !secret.isEmpty { text = text.replacingOccurrences(of: secret, with: "[凭据]") }
        for pattern in [
            #"(?i)(password|passwd|token|secret|api.?key|pairing_code|配对码|密码|密钥)\s*[=:：]\s*\S+"#,
            #"https?://\S+|sk-[A-Za-z0-9_-]+|gh[pousr]_[A-Za-z0-9_]+"#,
            #"\b(?:\d{1,3}\.){3}\d{1,3}\b"#,
            #"(?i)\b(?:[a-f0-9]{2}[:-]){5}[a-f0-9]{2}\b"#
        ] { text = text.replacingOccurrences(of: pattern, with: "[已脱敏]", options: .regularExpression) }
        if let expression = try? NSRegularExpression(pattern: #"(?i)\b(?:[a-f0-9]{1,4}:){2,}[a-f0-9:]+\b"#) {
            for match in expression.matches(in: text, range: NSRange(text.startIndex..., in: text)).reversed() {
                guard let range = Range(match.range,in:text) else { continue }
                let candidate = String(text[range])
                var address = in6_addr()
                if candidate.withCString({ inet_pton(AF_INET6, $0, &address) }) == 1 { text.replaceSubrange(range, with: "[IP]") }
            }
        }
        return text
    }
}
