import Foundation

/// The hub's cookies (the page's password among them, §5.1): kept by the proxy, never given to the WebView. One jar per
/// hub; host-only (the hub's page and its Files are two hosts, each with its own), path-matched, expired ones gone.
/// `persistent` is what the app writes down (in the Keychain, this device only): session cookies live in memory.
public final class CookieJar {
    public struct Cookie: Codable, Equatable {
        public let name: String
        public let value: String
        public let host: String
        public let path: String
        public let expires: Int64?   // seconds; nil — a session cookie
        public let secure: Bool
    }

    var jar: [String: Cookie] = [:]   // name|host|path
    let now: () -> Int64
    let lock = NSLock()

    public init(saved: Data? = nil, now: @escaping () -> Int64 = { Int64(Date().timeIntervalSince1970) }) {
        self.now = now
        if let saved, let list = try? JSONDecoder().decode([Cookie].self, from: saved) {
            for c in list where (c.expires ?? 0) > now() { jar[key(c)] = c }
        }
    }

    func key(_ c: Cookie) -> String { "\(c.name)|\(c.host)|\(c.path)" }

    /// One Set-Cookie of a response from `host` for a request to `path`. True when something persistent changed.
    @discardableResult
    public func take(_ header: String, host: String, path: String) -> Bool {
        let parts = header.split(separator: ";", omittingEmptySubsequences: false).map {
            $0.trimmingCharacters(in: .whitespaces)
        }
        guard let first = parts.first, let eq = first.firstIndex(of: "="), eq != first.startIndex else { return false }
        let name = String(first[..<eq])
        let value = String(first[first.index(after: eq)...])
        var cpath: String? = nil
        var expires: Int64? = nil
        var maxAge: Int64? = nil
        var secure = false
        var domainOk = true
        for a in parts.dropFirst() {
            let k = a.split(separator: "=", maxSplits: 1).first.map { $0.lowercased() } ?? ""
            let v = a.split(separator: "=", maxSplits: 1).dropFirst().first.map(String.init) ?? ""
            switch k {
            case "path": if v.hasPrefix("/") { cpath = v }
            case "max-age": maxAge = Int64(v)
            case "expires": expires = Self.date(v)
            case "secure": secure = true
            case "domain":
                let d = v.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "."))
                domainOk = d.isEmpty || d == host.lowercased()   // host-only: a cookie for another name is not taken
            default: break
            }
        }
        guard domainOk else { return false }
        let p = cpath ?? Self.defaultPath(path)
        let exp: Int64? = maxAge.map { now() + $0 } ?? expires
        let c = Cookie(name: name, value: value, host: host.lowercased(), path: p, expires: exp, secure: secure)
        lock.lock()
        defer { lock.unlock() }
        let had = jar[key(c)]
        if let e = exp, e <= now() {
            jar.removeValue(forKey: key(c))
            return had?.expires != nil
        }
        jar[key(c)] = c
        return exp != nil || had?.expires != nil
    }

    /// The Cookie header for a request to `host` and `path`, or nil.
    public func header(host: String, path: String) -> String? {
        let t = now()
        let h = host.lowercased()
        let p = path.split(separator: "?", maxSplits: 1).first.map(String.init) ?? "/"
        lock.lock()
        defer { lock.unlock() }
        jar = jar.filter { ($0.value.expires ?? Int64.max) > t }
        let match = jar.values.filter { $0.host == h && Self.pathMatches(p, $0.path) }
            .sorted { $0.path.count > $1.path.count }
        return match.isEmpty ? nil : match.map { "\($0.name)=\($0.value)" }.joined(separator: "; ")
    }

    /// What is written down: the persistent cookies only.
    public func saved() -> Data {
        lock.lock()
        defer { lock.unlock() }
        let keep = jar.values.filter { $0.expires != nil }.sorted { key($0) < key($1) }
        return (try? JSONEncoder().encode(keep)) ?? Data("[]".utf8)
    }

    static func pathMatches(_ request: String, _ cookie: String) -> Bool {
        if request == cookie { return true }
        guard request.hasPrefix(cookie) else { return false }
        return cookie.hasSuffix("/") || request.dropFirst(cookie.count).hasPrefix("/")
    }

    static func defaultPath(_ path: String) -> String {
        let p = path.split(separator: "?", maxSplits: 1).first.map(String.init) ?? "/"
        guard p.hasPrefix("/"), let i = p.lastIndex(of: "/"), i != p.startIndex else { return "/" }
        return String(p[..<i])
    }

    static func date(_ s: String) -> Int64? {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "GMT")
        for fmt in ["EEE, dd MMM yyyy HH:mm:ss zzz", "EEEE, dd-MMM-yy HH:mm:ss zzz", "EEE, dd-MMM-yyyy HH:mm:ss zzz",
                    "EEE MMM d HH:mm:ss yyyy"] {
            f.dateFormat = fmt
            if let d = f.date(from: s) { return Int64(d.timeIntervalSince1970) }
        }
        return nil
    }
}

/// A response of the hub as the proxy reads it off the channel: the head, then the body in its framing.
public struct HttpResponseHead {
    public let status: Int
    public let reason: String
    public let headers: [Header]

    public func header(_ name: String) -> String? { headers.first { $0.name.lowercased() == name.lowercased() }?.value }
    public func all(_ name: String) -> [String] { headers.filter { $0.name.lowercased() == name.lowercased() }.map(\.value) }

    public var closes: Bool { header("Connection")?.lowercased().contains("close") ?? false }
}

public extension Http {
    static func readResponse(_ r: Reader) throws -> HttpResponseHead {
        guard let head = try readHead(r) else { throw BadRequest("closed") }
        let lines = head.components(separatedBy: "\r\n")
        let first = lines[0].split(separator: " ", maxSplits: 2, omittingEmptySubsequences: false).map(String.init)
        guard first.count >= 2, first[0].hasPrefix("HTTP/1."), let status = Int(first[1]), (100...999).contains(status)
        else { throw BadRequest("status line") }
        var headers: [Header] = []
        for line in lines.dropFirst() where !line.isEmpty {
            guard let i = line.firstIndex(of: ":"), i != line.startIndex else { throw BadRequest("header") }
            headers.append((String(line[..<i]), line[line.index(after: i)...].trimmingCharacters(in: .whitespaces)))
        }
        return HttpResponseHead(status: status, reason: first.count > 2 ? first[2] : "", headers: headers)
    }

    /// Whether a response to `method` with this head has a body at all.
    static func hasBody(_ h: HttpResponseHead, method: String) -> Bool {
        !(method == "HEAD" || h.status == 204 || h.status == 304 || (100...199).contains(h.status))
    }
}

/// The body of a hub's response, piece by piece as it arrives, whatever its framing: a length, chunks, or to the end.
public final class BodyReader {
    enum Mode { case length(Int), chunked, toClose, none }
    let r: Reader
    var mode: Mode
    var chunkLeft = 0
    var done = false
    /// Whether the connection may carry the next request after this body.
    public private(set) var reusable: Bool

    public init(_ r: Reader, head: HttpResponseHead, method: String) throws {
        self.r = r
        if !Http.hasBody(head, method: method) {
            mode = .none
        } else if head.header("Transfer-Encoding")?.lowercased().contains("chunked") == true {
            mode = .chunked
        } else if let l = head.header("Content-Length") {
            guard let n = Int(l), n >= 0 else { throw BadRequest("length") }
            mode = .length(n)
        } else {
            mode = .toClose
        }
        if case .toClose = mode { reusable = false } else { reusable = !head.closes }
    }

    /// The next piece, nil at the end.
    public func next() throws -> Data? {
        if done { return nil }
        switch mode {
        case .none:
            done = true
            return nil
        case .length(let left):
            if left == 0 { done = true; return nil }
            guard let d = try r.some(min(left, 16 * 1024)) else { throw BadRequest("eof in body") }
            mode = .length(left - d.count)
            return d
        case .toClose:
            guard let d = try r.some() else { done = true; return nil }
            return d
        case .chunked:
            if chunkLeft == 0 {
                let l = try Http.line(r)
                let t = l.split(separator: ";", maxSplits: 1).first.map { $0.trimmingCharacters(in: .whitespaces) } ?? ""
                guard let size = Int(t, radix: 16), size >= 0 else { throw BadRequest("chunk size") }
                if size == 0 {
                    while try !Http.line(r).isEmpty {}
                    done = true
                    return nil
                }
                chunkLeft = size
            }
            guard let d = try r.some(min(chunkLeft, 16 * 1024)) else { throw BadRequest("eof in chunk") }
            chunkLeft -= d.count
            if chunkLeft == 0 { _ = try Http.line(r) }
            return d
        }
    }

    /// The whole rest, for small answers (hello, pairing).
    public func all(limit: Int = 1 << 20) throws -> Data {
        var out = Data()
        while let d = try next() {
            out.append(d)
            if out.count > limit { throw BadRequest("too long") }
        }
        return out
    }
}
