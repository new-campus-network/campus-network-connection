import Foundation

enum LANEndpoint {
    static func validate(_ value: String) throws -> URL {
        guard let parts=URLComponents(string:value), let scheme=parts.scheme,
              ["http","https"].contains(scheme), let host=parts.host,
              parts.user==nil, parts.password==nil, parts.query==nil, parts.fragment==nil,
              ["","/"].contains(parts.path), let port=parts.port, (1...65535).contains(port) else {
            throw URLError(.badURL)
        }
        let octets=host.split(separator:".",omittingEmptySubsequences:false)
        let numbers=octets.compactMap{Int($0)}
        guard numbers.count==4, zip(octets,numbers).allSatisfy({String($0.1)==String($0.0) && (0...255).contains($0.1)}),
              numbers[0]==10 || (numbers[0]==172 && (16...31).contains(numbers[1])) || (numbers[0]==192 && numbers[1]==168),
              let url=parts.url else {throw URLError(.badURL)}
        return url
    }
}
