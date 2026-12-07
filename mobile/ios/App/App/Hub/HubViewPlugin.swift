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
             proxy: nil, updateApp: false)
    }

    static func dialPort(_ v: String?) -> Int?? {
        guard let v else { return .some(nil) }
        guard debug else { return .some(nil) }   // a release build never dials anything but the service
        guard v.hasPrefix("127.0.0.1:"), let p = Int(v.dropFirst(10)), (1...65535).contains(p) else { return nil }
        return .some(p)
    }

    private func openChannel(_ call: CAPPluginCall, route: String, name: String, ch: JSObject) {
        guard let dial = Self.dialPort(ch["dial"] as? String) else { return call.reject("bad dial", "bad_hub") }
        guard let channel = try? Channel(route: route, s: ch["s"] as? String ?? "", pin: ch["k"] as? String ?? "",
                                         dialPort: dial) else {
            return call.reject("bad channel", "bad_hub")
        }
        let ports = call.getObject("ports")
        let client = Self.client(channel)
        // the hub's hello first, off the main thread: a hub too old, a phone unpaired, a channel down — said before
        // any window shows; an app below mobile_min opens the window and is told to update
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            let hello: Hello.Answer
            do {
                let (status, body) = try client.request("GET", "/api/app/hello")
                hello = try Hello.read(status: status, body: body, appVersion: HubWindow.appVersion)
            } catch {
                let reason = (error as? ChannelFailure)?.reason ?? "channel"
                self.failed(reason, route: route)
                return call.reject(reason, reason)
            }
            var updateApp = false
            switch hello {
            case .hubTooOld: return call.reject("hub_old", "hub_old")
            case .revoked:
                self.revoked(route: route)
                return call.reject("revoked", "revoked")
            case .ok(_, _, let u): updateApp = u
            }
            do {
                let p = try LoopbackProxy(client: client, events: self, wantWeb: ports?["web"] as? Int ?? 0,
                                          wantFiles: ports?["files"] as? Int ?? 0)
                p.start()
                self.show(call, HubWindow.Hub(id: route, name: name, web: p.rules.localWeb, files: p.rules.localFiles,
                                              launchSecret: p.secret, to: call.getString("to")), proxy: p, updateApp: updateApp)
            } catch {
                call.reject("proxy: \(error)", "channel")
            }
        }
    }

    /// One hub's client: its pinned channel, its device identity from the Keychain, its cookie jar there too.
    static func client(_ channel: Channel) -> HubClient {
        let route = channel.route
        return HubClient(channel: channel, identity: { Vault.identity(route) },
                         cookies: CookieJar(saved: Vault.get(route, "cookies")),
                         saveCookies: { Vault.put(route, "cookies", $0) })
    }

    private func show(_ call: CAPPluginCall, _ hub: HubWindow.Hub, proxy p: LoopbackProxy?, updateApp: Bool) {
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
            self.window = w
            host.addChild(w)
            w.view.frame = host.view.bounds
            w.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            host.view.addSubview(w.view)
            w.didMove(toParent: host)
            if updateApp { Toast.show(NSLocalizedString("update_app", tableName: "HubStrings", comment: ""), in: w.view) }
            var ret: [String: Any] = ["id": hub.id, "web": hub.web, "updateApp": updateApp]
            if let p { ret["ports"] = ["web": p.webPort, "files": p.filesPort] }
            call.resolve(ret)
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
            proxy?.stop()   // a new launch secret on the next open
            proxy = nil
            openRoute = nil
        }
        notifyListeners("closed", data: ["id": id, "why": why])
    }

    // LoopbackProxy.Events — of the open window's hub
    func failed(_ reason: String) { if let r = openRoute { failed(reason, route: r) } }
    func revoked() { if let r = openRoute { revoked(route: r) } }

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
