import XCTest

/// The phone app end to end on the iOS simulator (spec §11), the steps a person takes, one test method per step. The
/// orchestrator (mobile/e2e/ios_sim.py) runs them one at a time in this order, with the stand (the hub's page, the hub's
/// end of the channel) on the Mac, and between them does what a test inside the simulator cannot: reads the stand's
/// files, seals and sends pushes, changes the hub's key. Env (TEST_RUNNER_ prefix on the xcodebuild side): HUB_E2E_LINK
/// — the pairing link.
final class HubE2E: XCTestCase {
    let app = XCUIApplication()
    let env = ProcessInfo.processInfo.environment
    let hubName = "Stand hub"

    override func setUp() {
        continueAfterFailure = false
        // the system's own questions (notifications, the microphone): allowed, as a person would
        addUIInterruptionMonitor(withDescription: "system alert") { alert in
            for b in ["Allow", "OK", "Allow While Using App"] where alert.buttons[b].exists {
                alert.buttons[b].tap()
                return true
            }
            return false
        }
    }

    // a failed step leaves the screen's tree for the orchestrator (HUB_E2E_DIR is the stand's folder on the Mac,
    // which a simulator's process reads and writes)
    override func tearDown() {
        if testRun?.hasSucceeded == false, let dir = env["HUB_E2E_DIR"] {
            let name = String(describing: name).replacingOccurrences(of: "[^A-Za-z0-9]", with: "", options: .regularExpression)
            try? app.debugDescription.write(toFile: "\(dir)/tree-\(name).txt", atomically: true, encoding: .utf8)
        }
    }

    func launch() {
        app.launch()
        XCTAssertTrue(text("Hubs"), "the shell's list")
    }

    func text(_ part: String, _ timeout: TimeInterval = 30) -> Bool {
        app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", part)).firstMatch
            .waitForExistence(timeout: timeout)
    }

    func openHub() {
        let b = app.buttons[hubName]
        XCTAssertTrue(b.waitForExistence(timeout: 20), "the hub in the list")
        b.tap()   // (no tap anywhere else: one in the middle of the list would press its "Add" and hide the shell's note)
    }

    func windowURL(_ timeout: TimeInterval = 30) -> String {
        let probe = app.descendants(matching: .any)["hub-url"]
        let t0 = Date()
        while Date().timeIntervalSince(t0) < timeout {
            if probe.exists, probe.label.hasPrefix("http://127.0.0.1:") { return probe.label }
            Thread.sleep(forTimeInterval: 0.25)
        }
        return probe.exists ? probe.label : ""
    }

    func back() {
        // the left edge swipe: the window closes when the page has nowhere to go back to
        let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.0, dy: 0.5))
        let end = app.coordinate(withNormalizedOffset: CGVector(dx: 0.6, dy: 0.5))
        for _ in 0..<5 {
            start.press(forDuration: 0.05, thenDragTo: end)
            if text("Hubs", 3) { return }
        }
        XCTFail("back in the list")
    }

    func test1PairingAsksFirstThenPairs() throws {
        launch()
        let link = try XCTUnwrap(env["HUB_E2E_LINK"].flatMap(URL.init(string:)))
        app.open(link)
        XCTAssertTrue(text("Stand"), "the question names the hub")
        app.buttons["Pair"].tap()
        XCTAssertTrue(text("Paired with \(hubName)"), "paired")
        // after the first pairing the app asks for notifications (not on its first start): allowed, as a person would
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let allow = springboard.buttons["Allow"]
        XCTAssertTrue(allow.waitForExistence(timeout: 20), "the notifications question after pairing")
        allow.tap()
        shot("paired")
    }

    /// The screen now, into the stand's folder (the orchestrator brings it back with the logs).
    func shot(_ name: String) {
        guard let dir = env["HUB_E2E_DIR"] else { return }
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: "\(dir)/shot-\(name).png"))
    }

    func test2WindowProbe() {
        launch()
        openHub()
        XCTAssertTrue(text("probe done", 60), "the stand's probe page ran in the window")
        back()
    }

    func test3WindowPage() {
        launch()
        openHub()
        XCTAssertTrue(windowURL().hasPrefix("http://127.0.0.1:"), "the window on the proxy")
        Thread.sleep(forTimeInterval: 5)   // the page and its resources (the stand logs them)
        shot("page")
        back()
    }

    func test4PushShownInTheHubsWords() {
        // the orchestrator sent the push before this test; the banner is in the notification centre
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        springboard.activate()
        let top = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.0))
        top.press(forDuration: 0.1, thenDragTo: springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.7)))
        let banner = springboard.descendants(matching: .any)
            .matching(NSPredicate(format: "label CONTAINS %@", "Ship the tile cache")).firstMatch
        XCTAssertTrue(banner.waitForExistence(timeout: 30), "the banner in the hub's words")
        banner.tap()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 20))
        let t0 = Date()
        var url = ""
        while Date().timeIntervalSince(t0) < 30 {
            url = windowURL(2)
            if url.hasSuffix("#/s/maps/q12") { break }
        }
        XCTAssertTrue(url.hasSuffix("#/s/maps/q12"), "the tap opened the question: \(url)")
    }

    /// The page measured in the window (perf.js, added by the stand): the person only opens the hub and waits.
    func test45Perf() {
        launch()
        openHub()
        XCTAssertTrue(text("perf done", 240), "the page's measurements ran")
    }

    func test5NewerAppWanted() {
        launch()
        openHub()
        XCTAssertTrue(text("needs a newer app"), "the hub wants a newer app: the window says so")
        XCTAssertTrue(windowURL().hasPrefix("http://127.0.0.1:"), "and still opens")
    }

    func test6KeyChanged() {
        launch()
        openHub()
        XCTAssertTrue(text("key has changed"), "the hub's key changed: said, nothing opened")
    }

    func test7Unpaired() {
        launch()
        openHub()
        XCTAssertTrue(text("unpaired from the hub"), "the hub no longer knows the phone")
        XCTAssertFalse(app.buttons[hubName].exists, "the hub is gone from the list")
    }
}
