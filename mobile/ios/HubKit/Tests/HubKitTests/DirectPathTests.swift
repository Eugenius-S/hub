import Foundation
import XCTest
@testable import HubKit

/// The direct way at home (hub spec d3212826 §5): hello's `direct` and the way of a destination — the same cases as the
/// Android side's DirectPathTest.
final class DirectPathTests: XCTestCase {
    // addresses from their numbers: private ranges are not written as text in the tests
    private func ip(_ n: Int...) -> String { n.map(String.init).joined(separator: ".") }

    func testHelloNamesOnlyPrivateAddressesAndRealPorts() {
        let home = ip(192, 168, 1, 20)
        let d = Direct.parse(["addrs": [home, "203.0.113.5", ip(127, 0, 0, 1), ip(10, 0, 0, 5), home], "web": 51234, "files": 51235])
        XCTAssertEqual(d, Direct(addrs: [home, ip(10, 0, 0, 5)], web: 51234, files: 51235))
        XCTAssertNil(Direct.parse(nil))
        XCTAssertNil(Direct.parse(["addrs": ["203.0.113.5"], "web": 1]))
        XCTAssertNil(Direct.parse(["addrs": [home], "web": 0]))
        XCTAssertNil(Direct.parse(["addrs": [home], "web": 51234])?.files)
        for a in [ip(172, 16, 0, 1), ip(172, 31, 9, 9), ip(10, 255, 255, 255)] { XCTAssertTrue(Direct.isPrivate(a), a) }
        for a in [ip(172, 32, 0, 1), ip(100, 64, 0, 1), ip(169, 254, 1, 1), "fe80::1", "1.2.3", ip(192, 168, 1, 256), "+" + ip(10, 1, 1, 1)] {
            XCTAssertFalse(Direct.isPrivate(a), a)
        }
        XCTAssertEqual(Direct.read(d!.json), d)                     // kept and read back as hello gave it
        XCTAssertNil(Direct.read(Data()))                           // kept as nothing: none
        let hello = try! JSONSerialization.data(withJSONObject: ["v": 1, "direct": ["addrs": [home], "web": 51234]])
        XCTAssertEqual(Direct.of(hello: hello)?.web, 51234)
    }

    func testAProbeBesideTheServiceDecidesTheWay() {
        let s = PathState()
        XCTAssertEqual(s.plan(canDirect: false).0, .relay)
        XCTAssertEqual(s.way, .unknown)
        let (plan, g) = s.plan(canDirect: true)
        XCTAssertEqual(plan, .relayAndProbe)
        XCTAssertEqual(s.plan(canDirect: true).0, .relay)           // one probe at a time
        XCTAssertTrue(s.probed(g, ok: true))
        XCTAssertEqual(s.plan(canDirect: true).0, .direct)
        s.directFailed()
        XCTAssertEqual(s.plan(canDirect: true).0, .relay)
        s.reset()
        XCTAssertEqual(s.plan(canDirect: true).0, .relayAndProbe)
    }

    func testAProbeOfAnEarlierNetworkDoesNotDecideTheNewOne() {
        let s = PathState()
        let (_, g) = s.plan(canDirect: true)
        s.reset()
        XCTAssertFalse(s.probed(g, ok: true))
        XCTAssertEqual(s.way, .unknown)
    }

    func testTheServiceGoneSendsTheNextTryDirect() {
        let s = PathState()
        let (_, g) = s.plan(canDirect: true)
        s.probed(g, ok: false)
        XCTAssertEqual(s.plan(canDirect: true).0, .relay)
        XCTAssertTrue(s.relayFailed())
        let (again, g2) = s.plan(canDirect: true)
        XCTAssertEqual(again, .relayAndProbe)
        XCTAssertTrue(s.probed(g2, ok: true))
        XCTAssertFalse(s.relayFailed())                             // direct stays direct
    }
}
