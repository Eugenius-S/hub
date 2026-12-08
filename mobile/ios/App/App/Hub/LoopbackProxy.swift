import Darwin
import Foundation
import HubKit

/// A client socket of the WebView, read and written blocking on its own thread.
final class SocketStream: ByteSource {
    let fd: Int32
    init(_ fd: Int32) { self.fd = fd }

    func read(into buffer: UnsafeMutableRawBufferPointer) throws -> Int {
        while true {
            let n = Darwin.read(fd, buffer.baseAddress, buffer.count)
            if n >= 0 { return n }
            if errno == EINTR { continue }
            throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
        }
    }

    func write(_ d: Data) throws {
        try d.withUnsafeBytes { (p: UnsafeRawBufferPointer) in
            var at = 0
            while at < p.count {
                let n = Darwin.write(fd, p.baseAddress! + at, p.count - at)
                if n < 0 {
                    if errno == EINTR { continue }
                    throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
                }
                at += n
            }
        }
    }

    func close() { Darwin.close(fd) }
}

/// The hub's two origins on this phone's loopback (§5.1): the window loads http://127.0.0.1:<web> and :<files>, the
/// proxy carries each request to the hub over its pinned TLS channel. Only this window's WebView gets in: a request
/// without the launch secret's cookie, or with another Host, is refused with 403 and never reaches the hub.
final class LoopbackProxy {
    protocol Events: AnyObject {
        func failed(_ reason: String)
        func revoked()
        /// One answer of the hub carried to the WebView whole (the window's loading bar counts them).
        func answered()
    }

    let client: HubClient
    weak var events: Events?
    let secret: String
    private var listeners: [Int32] = []
    private(set) var webPort = 0
    private(set) var filesPort = 0
    private(set) var rules: ProxyRules!
    private let lock = NSLock()
    private var open = true
    private var clients = Set<Int32>()

    init(client: HubClient, events: Events, wantWeb: Int = 0, wantFiles: Int = 0) throws {
        self.client = client
        self.events = events
        var b = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, 32, &b) == errSecSuccess else { throw POSIXError(.EIO) }
        secret = b.map { String(format: "%02x", $0) }.joined()
        let (w, wp) = try Self.bind(wantWeb)
        let (f, fp) = try Self.bind(wantFiles)
        listeners = [w, f]
        webPort = wp
        filesPort = fp
        rules = ProxyRules(webPort: wp, filesPort: fp, hubWeb: client.channel.webBase, hubFiles: client.channel.filesBase,
                           secret: secret)
    }

    /// 127.0.0.1 only, the wanted port when free (the WebView's cache of the hub lives by origin), else a new one.
    static func bind(_ want: Int) throws -> (Int32, Int) {
        for port in want > 0 ? [want, 0] : [0] {
            let fd = socket(AF_INET, SOCK_STREAM, 0)
            if fd < 0 { throw POSIXError(.EIO) }
            var one: Int32 = 1
            setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
            // the last window's connections linger in TIME_WAIT on this port: without it the wanted port is refused
            // and the WebView's cache (kept by origin) is gone; another socket listening there still keeps it taken
            setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, socklen_t(MemoryLayout<Int32>.size))
            var a = sockaddr_in()
            a.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
            a.sin_family = sa_family_t(AF_INET)
            a.sin_port = in_port_t(UInt16(port).bigEndian)
            a.sin_addr.s_addr = inet_addr("127.0.0.1")
            let ok = withUnsafePointer(to: &a) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
            }
            if ok != 0 || listen(fd, 64) != 0 {
                Darwin.close(fd)
                continue
            }
            var got = sockaddr_in()
            var len = socklen_t(MemoryLayout<sockaddr_in>.size)
            _ = withUnsafeMutablePointer(to: &got) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(fd, $0, &len) }
            }
            return (fd, Int(UInt16(bigEndian: got.sin_port)))
        }
        throw POSIXError(.EADDRINUSE)
    }

    /// The app goes to the background: iOS may take a suspended app's listening sockets (Apple's TN2277), and a
    /// listener it took accepts nothing again — the window would stay on a dead proxy. They are closed here, with
    /// the hub's kept connections (dead too after a while in the background), and opened again by resume().
    func suspend() {
        lock.lock()
        let ls = listeners
        listeners = []
        lock.unlock()
        for l in ls {
            shutdown(l, SHUT_RDWR)
            Darwin.close(l)
        }
        client.drain()
    }

    /// Back in the foreground: the listeners again on the same two ports (the page's origins, its cookies and cache
    /// stay). -> false when a port could not be had again (the window has to be opened anew).
    @discardableResult
    func resume() -> Bool {
        lock.lock()
        let need = open && listeners.isEmpty
        lock.unlock()
        guard need else { return true }
        guard let (w, wp) = try? Self.bind(webPort), wp == webPort else { return false }
        guard let (f, fp) = try? Self.bind(filesPort), fp == filesPort else {
            Darwin.close(w)
            return false
        }
        lock.lock()
        listeners = [w, f]
        lock.unlock()
        start()
        return true
    }

    func start() {
        lock.lock()
        let ls = listeners
        lock.unlock()
        guard ls.count == 2 else { return }
        for (fd, port) in [(ls[0], webPort), (ls[1], filesPort)] {
            Thread.detachNewThread { [weak self] in
                while true {
                    let c = accept(fd, nil, nil)
                    if c < 0 && (errno == EINTR || errno == ECONNABORTED) { continue }   // one connection's trouble
                    guard let self, c >= 0 else { return }
                    var one: Int32 = 1
                    setsockopt(c, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
                    setsockopt(c, IPPROTO_TCP, TCP_NODELAY, &one, socklen_t(MemoryLayout<Int32>.size))
                    self.lock.lock()
                    let open = self.open
                    if open { self.clients.insert(c) }
                    self.lock.unlock()
                    if !open {
                        Darwin.close(c)
                        return
                    }
                    Thread.detachNewThread { self.serve(SocketStream(c), port: port) }
                }
            }
        }
    }

    func stop() {
        lock.lock()
        open = false
        let all = clients
        clients.removeAll()
        let ls = listeners
        listeners = []
        lock.unlock()
        for l in ls {
            shutdown(l, SHUT_RDWR)
            Darwin.close(l)
        }
        for c in all { shutdown(c, SHUT_RDWR) }   // the threads close them on their way out
        client.drain()
    }

    var isOpen: Bool {
        lock.lock()
        defer { lock.unlock() }
        return open
    }

    private func serve(_ s: SocketStream, port: Int) {
        let r = Reader(s)
        var up: Upstream?   // set only between requests, when its last answer was read to the end
        defer {
            if let u = up { client.give(u, files: port == filesPort) }   // the WebView left: the next one takes it
            lock.lock()
            clients.remove(s.fd)
            lock.unlock()
            s.close()
        }
        do {
            while isOpen {
                guard let req = try Http.read(r) else { return }
                guard rules.admitted(port: port, host: req.header("Host"), cookie: req.header("Cookie")) else {
                    try s.write(Http.simple(403, "Forbidden"))
                    return
                }
                guard try forward(req, port: port, to: s, up: &up) else { return }
            }
        } catch let e as BadRequest {
            NSLog("HubProxy bad request: \(e)")
            try? s.write(Http.simple(400, "Bad Request"))
        } catch {
            // the WebView left (a stream gone, a page closed) or the window closed: nothing to answer
        }
    }

    /// One request to the hub and its answer back, over the channel connection this WebView connection holds (taken
    /// from the client's idle ones or opened on its first request, again after the hub closed it). False when the WebView
    /// connection must close after it.
    private func forward(_ req: HttpRequest, port: Int, to s: SocketStream, up: inout Upstream?) throws -> Bool {
        let files = port == filesPort
        let target = req.target
        if !files, target.split(separator: "?", maxSplits: 1).first == Substring(ProxyRules.report) {
            NSLog("HubProxy csp report: %@", String(decoding: (req.body ?? Data()).prefix(300), as: UTF8.self))
            try s.write(Http.simple(204, "No Content", keepAlive: req.keepAlive))
            return req.keepAlive
        }
        let dest = req.header("Sec-Fetch-Dest")
        var headers = rules.upstreamHeaders(req.headers)
        if !headers.contains(where: { $0.name.lowercased() == "user-agent" }) {
            headers.append(("User-Agent", HubWindow.userAgentMark))
        }
        let withBody = req.body != nil || ["POST", "PUT", "PATCH"].contains(req.method)
        let head = client.head(method: req.method, target: target, files: files, headers: headers,
                               bodyLength: withBody ? (req.body?.count ?? 0) : nil)
        // the channel connection is this request's until its answer is read to the end; any other way out closes it
        var cur = up
        up = nil
        var keep = false
        defer {
            if keep { up = cur } else { cur?.close() }
        }
        var answer: HttpResponseHead
        var hubReader: Reader
        var tries = 0
        while true {
            tries += 1
            var reused = cur != nil
            do {
                if cur == nil {
                    let t = try client.take(files: files, fresh: tries > 1)
                    cur = t.upstream
                    reused = t.reused
                }
                try cur!.write(head + (req.body ?? Data()))
                hubReader = Reader(cur!)
                answer = try Http.readResponse(hubReader)
                break
            } catch {
                cur?.close()
                cur = nil
                // a kept connection the hub closed meanwhile: once more on a new one
                if tries < 2, reused { continue }
                let reason = (error as? ChannelFailure)?.reason ?? "channel"
                NSLog("HubProxy hub: \(reason) (\(error))")
                if dest == "document" && isOpen { events?.failed(reason) }
                try s.write(Http.simple(502, "Bad Gateway", body: Data(reason.utf8), type: "text/plain; charset=utf-8",
                                        keepAlive: req.keepAlive))
                return req.keepAlive
            }
        }
        client.keep(answer, files: files, target: target)
        let body = try BodyReader(hubReader, head: answer, method: req.method)
        if answer.status == 403, answer.header("Content-Type")?.hasPrefix("application/json") == true {
            let text = try body.all(limit: 64 * 1024)
            if String(decoding: text, as: UTF8.self).contains("\"device_revoked\""), isOpen { events?.revoked() }
            var h = rules.downstreamHeaders(answer.headers)
            h.append(("Content-Length", String(text.count)))
            h.append(("Connection", req.keepAlive ? "keep-alive" : "close"))
            try s.write(Http.head(answer.status, answer.reason, h) + text)
            keep = body.reusable
            return req.keepAlive
        }
        var h = rules.withPolicy(rules.downstreamHeaders(answer.headers), port: port, dest: dest)
        h.append(("Connection", req.keepAlive ? "keep-alive" : "close"))
        if !Http.hasBody(answer, method: req.method) {
            h.append(("Content-Length", "0"))
            try s.write(Http.head(answer.status, answer.reason, h))
        } else {
            h.append(("Transfer-Encoding", "chunked"))
            try s.write(Http.head(answer.status, answer.reason, h))
            while let piece = try body.next() { try s.write(Http.chunk(piece)) }
            try s.write(Http.lastChunk)
        }
        keep = body.reusable
        if isOpen { events?.answered() }
        return req.keepAlive
    }
}
