import Foundation

/// The hub's direct port at home as its hello names it (hub spec d3212826 §3.1): its private IPv4 addresses and the
/// ports of its two names (`files` nil — Files goes through the service). Only a paired phone gets it, inside its
/// pinned TLS; nothing of it is announced on the network.
public struct Direct: Equatable {
    public let addrs: [String]
    public let web: Int
    public let files: Int?

    public init(addrs: [String], web: Int, files: Int?) {
        self.addrs = addrs
        self.web = web
        self.files = files
    }

    public func port(files: Bool) -> Int? { files ? self.files : web }

    /// a private IPv4 address of a home or office network (RFC 1918), dotted, nothing else
    public static func isPrivate(_ a: String) -> Bool {
        let parts = a.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 4 else { return false }
        var n: [Int] = []
        for p in parts {
            guard (1...3).contains(p.count), p.allSatisfy({ $0.isASCII && $0.isNumber }), let v = Int(p), v <= 255 else {
                return false
            }
            n.append(v)
        }
        return n[0] == 10 || (n[0] == 172 && (16...31).contains(n[1])) || (n[0] == 192 && n[1] == 168)
    }

    private static func port(_ v: Any?) -> Int? {
        guard let i = PushRules.int(v), (1...65535).contains(i) else { return nil }
        return Int(i)
    }

    /// hello's `direct` (its JSON object), or nil: no field, a wrong shape, no private address — nothing to try
    public static func parse(_ j: Any?) -> Direct? {
        guard let o = j as? [String: Any], let list = o["addrs"] as? [Any], let web = port(o["web"]) else { return nil }
        var addrs: [String] = []
        for a in list.prefix(4) { if let s = a as? String, isPrivate(s), !addrs.contains(s) { addrs.append(s) } }
        guard !addrs.isEmpty else { return nil }
        return Direct(addrs: addrs, web: web, files: port(o["files"]))
    }

    /// the `direct` of a hello's body
    public static func of(hello body: Data) -> Direct? {
        guard let j = try? JSONSerialization.jsonObject(with: body) as? [String: Any] else { return nil }
        return parse(j["direct"])
    }

    /// kept per hub (the next start at home without the internet still knows where the hub is) and read back
    public var json: Data {
        var o: [String: Any] = ["addrs": addrs, "web": web]
        if let files { o["files"] = files }
        return (try? JSONSerialization.data(withJSONObject: o)) ?? Data()
    }

    public static func read(_ data: Data?) -> Direct? {
        guard let data, let j = try? JSONSerialization.jsonObject(with: data) else { return nil }
        return parse(j)
    }
}

/// The way one destination of a hub (its page, its Files) takes now (spec §5.1). unknown: the next connection goes
/// through the service while a probe of the direct port runs beside it (trying); the probe reached the hub — direct,
/// else relay. direct: a direct connection that does not open sends that request through the service and the way is
/// relay. relay: back to unknown on a new network, out of the background, a new address in hello — or when the service
/// itself cannot be reached (at home without the internet the direct port still works). No timers: every change comes
/// from an event. `gen` keeps a probe of an earlier network from deciding the new one.
public final class PathState {
    public enum Way: String { case unknown, trying, direct, relay }
    public enum Plan { case relay, direct, relayAndProbe }

    private let lock = NSLock()
    private var _way = Way.unknown
    private var gen = 0

    public init() {}

    public var way: Way { lock.lock(); defer { lock.unlock() }; return _way }

    /// the way for the next connection; `canDirect` — a direct port known, Wi-Fi or cable
    public func plan(canDirect: Bool) -> (Plan, Int) {
        lock.lock(); defer { lock.unlock() }
        guard canDirect else { return (.relay, gen) }
        switch _way {
        case .direct: return (.direct, gen)
        case .unknown:
            _way = .trying
            return (.relayAndProbe, gen)
        case .trying, .relay: return (.relay, gen)
        }
    }

    /// a probe started at `g` ended; true when the way became direct now
    @discardableResult
    public func probed(_ g: Int, ok: Bool) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard g == gen, _way == .trying else { return false }
        _way = ok ? .direct : .relay
        return ok
    }

    public func directFailed() {
        lock.lock(); defer { lock.unlock() }
        if _way == .direct { _way = .relay }
    }

    /// the service could not be reached: a direct try may now be worth it; true when it is (the way was not direct)
    public func relayFailed() -> Bool {
        lock.lock(); defer { lock.unlock() }
        if _way == .direct { return false }
        gen += 1
        _way = .unknown
        return true
    }

    /// a new network, back from the background, a new address
    public func reset() {
        lock.lock(); defer { lock.unlock() }
        gen += 1
        _way = .unknown
    }
}
