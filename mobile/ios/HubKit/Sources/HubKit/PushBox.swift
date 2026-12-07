import Foundation

/// A push opened on the phone (§3.7, §6.1) — shared by the app and its notification extension: each paired hub's push
/// key is tried (the envelope does not name the hub; a wrong key opens nothing), PushRules judge it, the ids seen are
/// kept in the shared Keychain so a replay is dropped by whichever of the two sees it first.
public enum PushBox {
    static let seenService = "hub.pushes"
    static let keep = 500

    public struct Opened {
        public let route: String
        public let verdict: PushRules.Verdict
    }

    /// The number on the app's icon: the questions open in every paired hub, as each hub's latest push counted them
    /// (§6.1); open — this hub's count now (nil: unchanged).
    public static func badge(route: String, open: Int?) -> Int {
        if let open { Vault.put(route, "open", Data(String(open).utf8)) }
        return Vault.routes().reduce(0) { sum, r in
            sum + (Vault.get(r, "open").flatMap { Int(String(decoding: $0, as: UTF8.self)) } ?? 0)
        }
    }

    /// Where a tapped banner leads when the extension did not open it (no time, or a simulator, where a simulated push
    /// never runs it): the push opened again with the hub's key, only for its hub and question — not judged, not seen.
    public static func target(h: String?) -> (route: String, url: String)? {
        guard let h, !h.isEmpty else { return nil }
        for route in Vault.routes() {
            guard let key = Vault.get(route, "push"), let d = Vault.get(route, "device"),
                  let p = PushOpen.open(h, privateKey: key, route: route, device: String(decoding: d, as: UTF8.self))
            else { continue }
            let u = p["url"] as? String ?? ""
            return (route, LinkPolicy.matches(u, #"^#/s/[A-Za-z0-9._-]{1,80}(/q\d{1,9})?$"#) ? u : "")
        }
        return nil
    }

    static func seen() -> [String] {
        guard let d = Vault.get(seenService, "seen") else { return [] }
        return String(decoding: d, as: UTF8.self).split(separator: "\n").map(String.init)
    }

    /// kind — the envelope's "alert" or "clear"; h — the HPKE blob. Nil: no paired hub opens it.
    public static func open(kind: String?, h: String?) -> Opened? {
        guard let h, !h.isEmpty else { return nil }
        for route in Vault.routes() {
            guard let key = Vault.get(route, "push"), let d = Vault.get(route, "device"),
                  let p = PushOpen.open(h, privateKey: key, route: route, device: String(decoding: d, as: UTF8.self))
            else { continue }
            let rules = PushRules(seen: seen())
            let v = rules.judge(p, kind: kind)
            Vault.put(seenService, "seen", Data(rules.seen.suffix(keep).joined(separator: "\n").utf8))
            return Opened(route: route, verdict: v)
        }
        NSLog("HubPush: a push no paired hub opens (\(kind ?? "-"))")
        return nil
    }
}
