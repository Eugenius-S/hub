import HubKit
import UserNotifications

/// The notification extension (§6.1): APNs brings "New in the hub" with the hub's sealed text in `h`; this opens it
/// with the push key of the hub that sealed it and shows the hub's own words — the session, the question — before the
/// banner appears. It takes away the hub's older banners the push names closed, and counts the badge. Not opened in
/// the time iOS gives — the neutral "New in the hub" stays.
final class NotificationService: UNNotificationServiceExtension {
    private var handler: ((UNNotificationContent) -> Void)?
    private var fallback: UNNotificationContent?

    override func didReceive(_ request: UNNotificationRequest,
                             withContentHandler handler: @escaping (UNNotificationContent) -> Void) {
        self.handler = handler
        fallback = request.content
        let info = request.content.userInfo
        guard let o = PushBox.open(kind: info["kind"] as? String ?? "alert", h: info["h"] as? String),
              let c = request.content.mutableCopy() as? UNMutableNotificationContent else {
            NSLog("HubPush extension: not opened (%d paired hubs)", Vault.routes().count)
            return finish(request.content)
        }
        // the kind only: the hub's words stay out of the system log
        let kind: String
        switch o.verdict {
        case .show: kind = "show"
        case .clear: kind = "clear"
        case .drop: kind = "drop"
        }
        NSLog("HubPush extension: %@ for %@", kind, String(o.route.prefix(6)))
        switch o.verdict {
        case let .show(_, ts, key, title, body, url, hub, clear):
            c.title = [hub, title].filter { !$0.isEmpty }.joined(separator: " · ")
            c.body = body
            c.threadIdentifier = o.route
            c.userInfo["hub_route"] = o.route
            c.userInfo["hub_key"] = key
            c.userInfo["hub_url"] = url
            c.userInfo["hub_ts"] = ts
            let shown = PushRules.Clear(keys: clear.keys, open: clear.open.map { $0 + [key] }, before: clear.before,
                                        waits: clear.waits)
            c.badge = NSNumber(value: PushBox.badge(route: o.route, open: shown.badge))
            takeAway(o.route, shown) { self.finish(c) }
        case .clear(let clear):
            // an alert that only clears (or a banner push already seen): nothing new to show
            c.badge = NSNumber(value: PushBox.badge(route: o.route, open: clear.badge))
            takeAway(o.route, clear) { self.finish(UNMutableNotificationContent()) }
        case .drop:
            finish(UNMutableNotificationContent())   // a replay or a stale push: no banner
        }
    }

    override func serviceExtensionTimeWillExpire() {
        if let f = fallback { finish(f) }
    }

    private func finish(_ c: UNNotificationContent) {
        handler?(c)
        handler = nil
    }

    /// The hub's banners the push says are closed, or no longer open, and older than it.
    private func takeAway(_ route: String, _ c: PushRules.Clear, then: @escaping () -> Void) {
        let center = UNUserNotificationCenter.current()
        center.getDeliveredNotifications { list in
            let gone = list.filter { n in
                let u = n.request.content.userInfo
                guard u["hub_route"] as? String == route, let key = u["hub_key"] as? String else { return false }
                let out = c.keys.contains(key) || (c.open.map { !$0.contains(key) } ?? false)
                return out && n.date.timeIntervalSince1970 <= Double(c.before) + 1
            }
            center.removeDeliveredNotifications(withIdentifiers: gone.map(\.request.identifier))
            then()
        }
    }
}
