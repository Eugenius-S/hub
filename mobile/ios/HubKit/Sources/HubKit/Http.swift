import Foundation

/// Where the proxy reads a connection from: a socket in the app, bytes in a test. 0 — the other side closed.
public protocol ByteSource: AnyObject {
    func read(into buffer: UnsafeMutableRawBufferPointer) throws -> Int
}

/// Bytes in memory, for tests.
public final class DataSource: ByteSource {
    let data: [UInt8]
    var at = 0
    public init(_ data: Data) { self.data = Array(data) }
    public func read(into buffer: UnsafeMutableRawBufferPointer) throws -> Int {
        let n = min(buffer.count, data.count - at)
        if n <= 0 { return 0 }
        data.withUnsafeBytes { src in buffer.copyMemory(from: UnsafeRawBufferPointer(rebasing: src[at..<at + n])) }
        at += n
        return n
    }
}

public struct BadRequest: Error, CustomStringConvertible {
    public let description: String
    init(_ d: String) { description = d }
}

/// A buffered reader over a source: bytes one by one for the head, blocks for a body.
public final class Reader {
    let source: ByteSource
    var buf = [UInt8](repeating: 0, count: 16 * 1024)
    var start = 0
    var end = 0

    public init(_ source: ByteSource) { self.source = source }

    func fill() throws -> Bool {
        if start < end { return true }
        let n = try buf.withUnsafeMutableBytes { try source.read(into: $0) }
        start = 0
        end = max(0, n)
        return n > 0
    }

    func byte() throws -> UInt8? {
        guard try fill() else { return nil }
        defer { start += 1 }
        return buf[start]
    }

    func exactly(_ n: Int) throws -> Data {
        var out = Data(capacity: n)
        while out.count < n {
            guard try fill() else { throw BadRequest("eof in body") }
            let k = min(n - out.count, end - start)
            out.append(contentsOf: buf[start..<start + k])
            start += k
        }
        return out
    }

    /// Whatever is there now (at most max), nil at the end: a response body streamed as it comes.
    public func some(_ max: Int = 16 * 1024) throws -> Data? {
        guard try fill() else { return nil }
        let k = min(max, end - start)
        defer { start += k }
        return Data(buf[start..<start + k])
    }
}

/// One HTTP/1.1 request as the WebView sent it to the loopback proxy: a request line, headers, a body.
public struct HttpRequest {
    public let method: String
    public let target: String
    public let headers: [Header]
    public let body: Data?

    public func header(_ name: String) -> String? {
        headers.first { $0.name.lowercased() == name.lowercased() }?.value
    }

    public var keepAlive: Bool { !(header("Connection")?.lowercased().contains("close") ?? false) }
}

/// The plain HTTP/1.1 the WebView speaks to 127.0.0.1: read a request, write a response — no more than that needs.
public enum Http {
    public static let maxHead = 64 * 1024
    public static let maxBody = 512 * 1024 * 1024   // the hub's own upload limit is lower; this stops a runaway client
    static let token = #"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$"#

    /// The next request on a kept-alive connection, or nil when the client closed it before a new one.
    public static func read(_ r: Reader) throws -> HttpRequest? {
        guard let head = try readHead(r) else { return nil }
        let lines = head.components(separatedBy: "\r\n")
        let parts = lines[0].components(separatedBy: " ")
        guard parts.count == 3, LinkPolicy.matches(parts[0], token), parts[2].hasPrefix("HTTP/1.") else {
            throw BadRequest("request line")
        }
        guard parts[1].hasPrefix("/") else { throw BadRequest("target") }   // origin-form only: no absolute, no CONNECT
        var headers: [Header] = []
        for line in lines.dropFirst() where !line.isEmpty {
            guard let i = line.firstIndex(of: ":"), i != line.startIndex,
                  LinkPolicy.matches(String(line[..<i]), token) else { throw BadRequest("header") }
            headers.append((String(line[..<i]), line[line.index(after: i)...].trimmingCharacters(in: .whitespaces)))
        }
        let req = HttpRequest(method: parts[0], target: parts[1], headers: headers, body: nil)
        var body: Data? = nil
        if req.header("Transfer-Encoding")?.lowercased().contains("chunked") == true {
            body = try readChunked(r)
        } else if let length = req.header("Content-Length") {
            guard let n = Int(length), n >= 0, n <= maxBody else { throw BadRequest("length") }
            body = try r.exactly(n)
        }
        return HttpRequest(method: parts[0], target: parts[1], headers: headers, body: body)
    }

    static func readHead(_ r: Reader) throws -> String? {
        var buf: [UInt8] = []
        var state = 0
        while true {
            guard let b = try r.byte() else {
                if buf.isEmpty { return nil }
                throw BadRequest("eof in head")
            }
            buf.append(b)
            if buf.count > maxHead { throw BadRequest("head too long") }
            switch (state, b) {
            case (0, 13): state = 1
            case (1, 10): state = 2
            case (2, 13): state = 3
            case (3, 10):
                return String(bytes: buf.dropLast(4), encoding: .isoLatin1) ?? ""
            case (_, 13): state = 1
            default: state = 0
            }
        }
    }

    static func line(_ r: Reader) throws -> String {
        var b: [UInt8] = []
        while true {
            guard let c = try r.byte() else { throw BadRequest("eof in chunk") }
            if c == 10 { break }
            b.append(c)
            if b.count > 1024 { throw BadRequest("chunk line") }
        }
        if b.last == 13 { b.removeLast() }
        return String(bytes: b, encoding: .isoLatin1) ?? ""
    }

    static func readChunked(_ r: Reader) throws -> Data {
        var out = Data()
        while true {
            let l = try line(r)
            let sizeText = l.split(separator: ";", maxSplits: 1).first.map { $0.trimmingCharacters(in: .whitespaces) } ?? ""
            guard let size = Int(sizeText, radix: 16), size >= 0 else { throw BadRequest("chunk size") }
            if size == 0 {
                while try !line(r).isEmpty {}   // trailers
                return out
            }
            if out.count + size > maxBody { throw BadRequest("body too long") }
            out.append(try r.exactly(size))
            _ = try line(r)
        }
    }

    /// No CR or LF in a header line (by scalars: in Swift "\r\n" is one Character, unequal to "\r" and "\n").
    public static func safe(_ h: Header) -> Bool {
        !(h.name + h.value).unicodeScalars.contains { $0 == "\r" || $0 == "\n" }
    }

    public static func head(_ status: Int, _ reason: String, _ headers: [Header]) -> Data {
        var s = "HTTP/1.1 \(status) \(reason.isEmpty ? "-" : reason)\r\n"
        for h in headers where safe(h) {
            s += "\(h.name): \(h.value)\r\n"
        }
        s += "\r\n"
        return s.data(using: .isoLatin1) ?? Data(s.utf8)
    }

    /// A short answer of the proxy itself (403, 502…), no body unless given.
    public static func simple(_ status: Int, _ reason: String, body: Data = Data(), type: String? = nil,
                              keepAlive: Bool = false) -> Data {
        var h: [Header] = [("Content-Length", String(body.count)), ("Cache-Control", "no-store")]
        if let type { h.append(("Content-Type", type)) }
        h.append(("Connection", keepAlive ? "keep-alive" : "close"))
        return head(status, reason, h) + body
    }

    /// One piece of a streamed body: flushed on its own, so EventSource sees each event as the hub sends it.
    public static func chunk(_ d: Data) -> Data {
        Data((String(d.count, radix: 16) + "\r\n").utf8) + d + Data("\r\n".utf8)
    }

    public static let lastChunk = Data("0\r\n\r\n".utf8)

    public static func reason(_ status: Int) -> String {
        HTTPURLResponse.localizedString(forStatusCode: status).capitalized
    }
}
