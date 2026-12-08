import Capacitor
import UIKit

/// The shell's bridge with the app's own plugins: the hub's window (HubView) and pairing (HubPair). They live in the
/// app target, so they are registered here rather than found as packages.
final class HubBridgeController: CAPBridgeViewController {
    override func capacitorDidLoad() {
        bridge?.registerPluginInstance(HubViewPlugin())
        bridge?.registerPluginInstance(PairPlugin())
    }
}

/// A link of the app (icons8-hub://…) handed to the shell the way the system hands it: the App plugin's appUrlOpen.
enum HubLinks {
    static func open(_ url: URL) {
        SceneDelegateProxy.shared.handle(openURL: url)
    }
}
