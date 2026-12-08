import Capacitor
import HubKit
import UIKit

/// The shell's handle on the hub's window: open(hub) and close(); back come only events — "closed", "failed" (the
/// channel could not bring the page: its reason) and "revoked" (the hub no longer knows this phone). The bridge lives
/// only in the shell's own WebView: the hub's window has none. The same contract as the Android plugin.
///
/// A paired hub comes as {id: route, name, channel: {s, k}, ports: {web, files}}. A debug build also takes
/// channel.dial ("127.0.0.1:<port>", a local stand) and a plain loopback hub {id, name, web, files} without a channel.
@objc(HubViewPlugin)
public class HubViewPlugin: CAPPlugin, CAPBridgedPlugin, LoopbackProxy.Events {
    public let identifier = "HubViewPlugin"
    public let jsName = "HubView"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "open", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "close", returnType: CAPPluginReturnPromise),
    ]

    private var window: HubWindow?
    private var proxy: LoopbackProxy?
    private var openRoute: String?

    override public func load() {
        let c = NotificationCenter.default
        c.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            #if DEBUG
            if ProcessInfo.processInfo.environment["HUB_E2E_TAKE_LISTENERS"] == "1" {
                self?.proxy?.takeListenersForTest()
                return
            }
            #endif
            self?.proxy?.suspend()
            #if DEBUG
            if ProcessInfo.processInfo.environment["HUB_E2E_STEAL_PORTS"] == "1" { self?.proxy?.stealWebPortForTest() }
            #endif
        }
        c.addObserver(forName: UIApplication.willEnterForegroundNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self, let p = self.proxy, self.window != nil else {
                NSLog("HubProxy foreground: no window open")
                return
            }
            if !p.resume() { self.lost(p) }   // its ports taken meanwhile: the window's origin is someone else's now
        }
    }

    static var debug: Bool {
        #if DEBUG
        return true
        #else
        return false
        #endif
    }

    @objc func open(_ call: CAPPluginCall) {
        guard let id = call.getString("id"), !id.isEmpty else { return call.reject("bad hub", "bad_hub") }
        let name = call.getString("name") ?? ""
        if let ch = call.getObject("channel") { return openChannel(call, route: id, name: name, ch: ch) }
        // without a channel: only a debug build, only this phone's loopback
        let web = call.getString("web")
        let files = call.getString("files")
        guard Self.debug, LinkPolicy.origin(web)?.hasPrefix("http://127.0.0.1:") == true,
              files == nil || LinkPolicy.origin(files)?.hasPrefix("http://127.0.0.1:") == true else {
            return call.reject("bad hub", "bad_hub")
        }
        show(call, HubWindow.Hub(id: id, name: name, web: web!, files: files, launchSecret: nil, to: call.getString("to")),
             proxy: nil)
    }

    static func dialPort(_ v: String?) -> Int?? {
        guard let v else { return .some(nil) }
        guard debug else { return .some(nil) }   // a release build never dials anything but the service
        guard v.hasPrefix("127.0.0.1:"), let p = Int(v.dropFirst(10)), (1...65535).contains(p) else { return nil }
        return .some(p)
    }

    private func openChannel(_ call: CAPPluginCall, route: String, name: String, ch: JSObject) {
        // this hub's page already open (a push's tap, a link): it goes to the place, its proxy and page stay
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            if let w = self.window, w.hub.id == route, let p = self.proxy, w.loading.stage == .ready {
                if let to = call.getString("to") { w.go(to) }
                Pushes.clearHub(route)
                return call.resolve(["id": route, "web": w.hub.web, "updateApp": false,
                                     "ports": ["web": p.webPort, "files": p.filesPort]])
            }
            self.openChannelAnew(call, route: route, name: name, ch: ch)
        }
    }

    private func openChannelAnew(_ call: CAPPluginCall, route: String, name: String, ch: JSObject) {
        guard let dial = Self.dialPort(ch["dial"] as? String) else { return call.reject("bad dial", "bad_hub") }
        guard let channel = try? Channel(route: route, s: ch["s"] as? String ?? "", pin: ch["k"] as? String ?? "",
                                         dialPort: dial) else {
            return call.reject("bad channel", "bad_hub")
        }
        let ports = call.getObject("ports")
        if window?.hub.id == route, let old = proxy {   // its own ports again: the old proxy lets them go first
            old.stop()
            proxy = nil
        }
        let client = Self.client(channel)
        // the proxy and the window at once — the person sees the hub's name and "Connecting…" — then the hub's hello:
        // a hub too old, a phone unpaired, a changed key go back to the list; no network or no hub — the window says
        // so with "Try again"; an app below mobile_min opens the hub and is told to update
        let p: LoopbackProxy
        do {
            p = try LoopbackProxy(client: client, events: self, wantWeb: ports?["web"] as? Int ?? 0,
                                  wantFiles: ports?["files"] as? Int ?? 0)
        } catch {
            return call.reject("proxy: \(error)", "channel")
        }
        p.start()
        let hub = HubWindow.Hub(id: route, name: name, web: p.rules.localWeb, files: p.rules.localFiles,
                                launchSecret: p.secret, to: call.getString("to"))
        show(call, hub, proxy: p) { [weak self] in self?.hello(call, client: client, hub: hub, proxy: p) }
    }

    /// Asks the hub's hello (again after "Try again"), then loads its page — or says why not. On the main thread.
    private func hello(_ call: CAPPluginCall, client: HubClient, hub: HubWindow.Hub, proxy p: LoopbackProxy) {
        retry = nil
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let answer: Hello.Answer
            do {
                let t0 = Date()
                let (status, body) = try client.request("GET", "/api/app/hello")
                answer = try Hello.read(status: status, body: body, appVersion: HubWindow.appVersion)
                #if DEBUG
                NSLog("HubTiming hello %d ms", Int(Date().timeIntervalSince(t0) * 1000))
                #endif
            } catch {
                let reason = (error as? ChannelFailure)?.reason ?? "channel"
                return DispatchQueue.main.async {
                    guard let self else { return }
                    if reason == "key_changed" {   // the list says it (the call answered first: its closing says "closed")
                        self.answer(call) { $0.reject(reason, reason) }
                        return self.failed(reason, route: hub.id)
                    }
                    guard let w = self.window, w.hub.id == hub.id else { return }
                    w.loading.failed(reason)
                    self.retry = { [weak self] in
                        w.loading.connecting()
                        self?.hello(call, client: client, hub: hub, proxy: p)
                    }
                }
            }
            if case .ok = answer { client.warm(files: false, count: 3) }   // the page's first requests find them ready
            DispatchQueue.main.async {
                guard let self else { return }
                switch answer {
                case .hubTooOld:
                    self.answer(call) { $0.reject("hub_old", "hub_old") }   // the list says it
                    if self.window?.hub.id == hub.id { self.quietly { self.window?.close("hub_old") } }
                case .revoked:
                    self.answer(call) { $0.reject("revoked", "revoked") }
                    self.revoked(route: hub.id)
                case .ok(_, _, let updateApp):
                    guard let w = self.window, w.hub.id == hub.id else { return }
                    self.startPage(w)
                    self.retry = { [weak self] in self?.startPage(w) }
                    if updateApp { Toast.show(NSLocalizedString("update_app", tableName: "HubStrings", comment: ""), in: w.view) }
                    self.answer(call) {
                        $0.resolve(["id": hub.id, "web": hub.web, "updateApp": updateApp,
                                    "ports": ["web": p.webPort, "files": p.filesPort]])
                    }
                }
            }
        }
    }

    private func startPage(_ w: HubWindow) {
        brought = 0
        w.start(expected: UserDefaults.standard.integer(forKey: "hub.pages.\(w.hub.id)"))
    }

    // ---- the open call: answered once — when the page starts, or with why not (the window closed first: "closed").
    // All on the main thread.

    private var pending: CAPPluginCall?
    private var retry: (() -> Void)?
    private var brought = 0
    private var quiet = false

    private func answer(_ call: CAPPluginCall, _ how: (CAPPluginCall) -> Void) {
        guard pending === call else { return }
        pending = nil
        how(call)
    }

    private func quietly(_ close: () -> Void) {
        quiet = true
        close()
        quiet = false
    }

    /// One hub's client: its pinned channel, its device identity from the Keychain, its cookie jar there too.
    static func client(_ channel: Channel) -> HubClient {
        let route = channel.route
        return HubClient(channel: channel, identity: { Vault.identity(route) },
                         cookies: CookieJar(saved: Vault.get(route, "cookies")),
                         saveCookies: { Vault.put(route, "cookies", $0) })
    }

    /// The window on the screen with its loading screen; then — a channel's hub: its hello (`then`), the call answered
    /// when the page starts; a plain loopback hub (a debug build): its page at once.
    private func show(_ call: CAPPluginCall, _ hub: HubWindow.Hub, proxy p: LoopbackProxy?, then: (() -> Void)? = nil) {
        DispatchQueue.main.async { [weak self] in
            guard let self, let host = self.bridge?.viewController else {
                p?.stop()
                return call.reject("no window", "no_window")
            }
            self.window?.close("replaced")
            self.proxy = p
            self.openRoute = hub.id
            Pushes.clearHub(hub.id)   // its banners are no news once it is open
            let w = HubWindow(hub: hub)
            w.onClosed = { [weak self] id, why in self?.closed(id, why) }
            w.onRetry = { [weak self] _ in self?.retry?() }
            w.onReady = { [weak self] id in
                guard let self else { return }
                UserDefaults.standard.set(self.brought, forKey: "hub.pages.\(id)")
            }
            self.window = w
            host.addChild(w)
            w.view.frame = host.view.bounds
            w.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            host.view.addSubview(w.view)
            w.didMove(toParent: host)
            guard let then else {
                self.startPage(w)
                self.retry = { [weak self] in self?.startPage(w) }
                return call.resolve(["id": hub.id, "web": hub.web, "updateApp": false])
            }
            self.pending = call
            then()
        }
    }

    @objc func close(_ call: CAPPluginCall) {
        DispatchQueue.main.async { [weak self] in
            self?.window?.close("shell")
            call.resolve()
        }
    }

    private func closed(_ id: String, _ why: String) {
        if window?.hub.id == id {
            window = nil
            retry = nil
            proxy?.stop()   // a new launch secret on the next open
            proxy = nil
            openRoute = nil
            if let c = pending { answer(c) { $0.reject("closed", "closed") } }   // closed before its page came
        }
        if !quiet { notifyListeners("closed", data: ["id": id, "why": why]) }
    }

    // LoopbackProxy.Events — of the open window's hub (from the proxy's threads). The page's own document could not
    // come: a changed key is the list's to say (the window closes); the rest — no network, no hub, a broken channel —
    // the window's loading screen says, with "Try again"
    func failed(_ reason: String) {
        DispatchQueue.main.async { [weak self] in
            guard let self, let r = self.openRoute else { return }
            if reason == "key_changed" { return self.failed(reason, route: r) }
            self.window?.loading.failed(reason)
        }
    }

    func revoked() { if let r = openRoute { revoked(route: r) } }

    /// A listener lost and its port not had again (iOS took it in the background, another app holds it now): the
    /// window's origin and its cookie are no longer this proxy's. The page and Files stop at once (no request of theirs
    /// goes to whoever listens there), the proxy closes, and the shell opens the hub anew — a new proxy listening on
    /// both its ports first, then a window with a new launch secret (the audit, 08.12).
    func lost(_ p: LoopbackProxy) {
        DispatchQueue.main.async { [weak self] in
            // once, and only for the open window's own proxy: both listeners may be lost at once, and a proxy closed
            // for another hub's window may still report from its thread
            guard let self, p === self.proxy, let r = self.openRoute else { return }
            NSLog("HubProxy lost: the window stops, the hub opens anew")
            self.window?.halt()
            self.retry = nil
            self.proxy?.stop()
            self.proxy = nil
            self.failed("lost", route: r)
        }
    }

    func answered() {
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.brought += 1
            self.window?.loading.progress(self.brought)
        }
    }

    func failed(_ reason: String, route: String) { notifyListeners("failed", data: ["id": route, "reason": reason]) }
    func revoked(route: String) { notifyListeners("revoked", data: ["id": route]) }
}

/// A short line at the bottom of the window ("update the app"), gone by itself.
enum Toast {
    static func show(_ text: String, in view: UIView) {
        let l = UILabel()
        l.text = text
        l.numberOfLines = 0
        l.textAlignment = .center
        l.textColor = .white
        l.backgroundColor = UIColor.black.withAlphaComponent(0.8)
        l.layer.cornerRadius = 10
        l.clipsToBounds = true
        l.font = .preferredFont(forTextStyle: .footnote)
        l.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(l)
        NSLayoutConstraint.activate([
            l.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            l.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -24),
            l.widthAnchor.constraint(lessThanOrEqualTo: view.widthAnchor, constant: -48),
        ])
        DispatchQueue.main.asyncAfter(deadline: .now() + 4) {
            UIView.animate(withDuration: 0.3, animations: { l.alpha = 0 }, completion: { _ in l.removeFromSuperview() })
        }
    }
}
