import SwiftUI
import Capacitor

@main
struct CapacitorApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var appDelegate

    var body: some Scene {
        WindowGroup {
            CapacitorView()
                .ignoresSafeArea()
                .onOpenURL { url in
                    #if DEBUG
                    // e2e: the simulator has no hub-connect domain to tie a Universal Link to; the test hands the
                    // https link here and it comes in the way iOS would give it (a browsing activity), nowhere else
                    if url.scheme == "icons8-hub", url.host == "e2e-universal",
                       let inner = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?
                           .first(where: { $0.name == "u" })?.value.flatMap(URL.init(string:)) {
                        let a = NSUserActivity(activityType: NSUserActivityTypeBrowsingWeb)
                        a.webpageURL = inner
                        SceneDelegateProxy.shared.handle(userActivity: a)
                        return
                    }
                    #endif
                    SceneDelegateProxy.shared.handle(openURL: url)
                }
                .onContinueUserActivity(NSUserActivityTypeBrowsingWeb) { activity in
                    SceneDelegateProxy.shared.handle(userActivity: activity)
                }
        }
    }
}
