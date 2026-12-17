import CryptoKit
import Foundation
import XCTest
@testable import HubKit

/// The keeper's connection to the hub (spec d3626933 §2.2), against a hub of the test: it starts when a page follows,
/// hands every frame on, ends the pages' streams when it fails and tries again; a new connection asked for replaces it
/// with no break of the pages' streams; a new way takes over at its snapshot, and the old one stays when it brings none.
/// The same cases as Android's StreamKeeperTest.
final class StreamKeeperTests: XCTestCase {
    /// One connection of the test's hub: the test writes the stream, or ends it.
    final class Line {
        let status: Int
        let revoked: Bool
        private let cond = NSCondition()
        private var pieces: [Data?] = []
        private(set) var closed = false
        init(status: Int = 200, revoked: Bool = false) {
            self.status = status
            self.revoked = revoked
        }
        func say(_ event: String, _ data: String) { put(Data("event: \(event)\ndata: \(data)\n\n".utf8)) }
        func end() { put(nil) }
        func put(_ d: Data?) {
            cond.lock()
            pieces.append(d)
            cond.signal()
            cond.unlock()
        }
        func hub() -> StreamKeeper.Hub {
            StreamKeeper.Hub(status: status, next: { [self] in
                cond.lock()
                defer { cond.unlock() }
                while pieces.isEmpty && !closed { cond.wait() }
                if closed { throw POSIXError(.ECONNRESET) }
                return pieces.removeFirst()
            }, revoked: revoked, close: { [self] in
                cond.lock()
                closed = true
                cond.broadcast()
                cond.unlock()
            })
        }
    }

    var dir: URL!
    let key = SymmetricKey(size: .bits256)
    let lines = NSCondition()
    var waiting: [Line] = []
    var opened = 0, snapshots = 0, revoked = 0
    var kept: KeptStream!
    var keeper: StreamKeeper!
    // snapshots big beside the patches here: a journal over twice its snapshot asks a new connection (FrameStore.grow)
    let s1 = "S1-" + String(repeating: "s", count: 400), s2 = "S2-" + String(repeating: "s", count: 400)

    override func setUp() {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent("hub-keeper-\(UUID().uuidString)")
        kept = KeptStream(store: FrameStore(dir: dir, key: key))
        keeper = StreamKeeper(kept: kept, open: { [unowned self] in
            lines.lock()
            opened += 1
            let until = Date().addingTimeInterval(5)
            while waiting.isEmpty { if !lines.wait(until: until) { break } }
            let l = waiting.isEmpty ? nil : waiting.removeFirst()
            lines.unlock()
            guard let l else { throw POSIXError(.ETIMEDOUT) }
            return l.hub()
        }, run: { work in Thread { work() }.start() }, onSnapshot: { [unowned self] in snapshots += 1 },
           onRevoked: { [unowned self] in revoked += 1 }, sleep: { _ in Thread.sleep(forTimeInterval: 0.005) })
    }

    override func tearDown() {
        keeper.stop()
        kept.stop()
        try? FileManager.default.removeItem(at: dir)
    }

    func line(_ l: Line = Line()) -> Line {
        lines.lock()
        waiting.append(l)
        lines.signal()
        lines.unlock()
        return l
    }

    /// The next thing the page gets: [event, data], ["end"], or nil for nothing within the wait.
    func next(_ p: KeptStream.Follower, wait: TimeInterval = 5) -> [String]? {
        switch p.next(wait: wait) {
        case .quiet: return nil
        case .end: return ["end"]
        case .bytes(let b):
            let f = try! SseFrames().feed(b).first!
            return [f.event, String(decoding: f.data, as: UTF8.self)]
        }
    }

    func follow(fresh: Bool = false) -> KeptStream.Follower {
        let p = kept.follow(fresh: fresh)!
        keeper.poke()
        XCTAssertEqual(next(p)?[0], "kept")
        while next(p)?[0] != "kept-end" {}
        return p
    }

    func testAPageFollowingGetsTheConnectionsFramesAndItsFailureEndsTheStream() {
        let a = line()
        let p = follow()
        a.say("snapshot", s1)
        a.say("patch", "p1")
        XCTAssertEqual(next(p), ["snapshot", s1])
        XCTAssertEqual(next(p), ["patch", "p1"])
        XCTAssertEqual(snapshots, 1)
        let b = line()
        a.end()   // the network dropped it
        XCTAssertEqual(next(p), ["end"])
        let q = follow()   // the page follows again
        b.say("snapshot", s2)
        XCTAssertEqual(next(q), ["snapshot", s2])
        XCTAssertEqual(opened, 2)
    }

    func testANewConnectionAskedForReplacesItWithNoBreakOfThePagesStream() {
        let a = line()
        let p = follow()
        a.say("snapshot", s1)
        XCTAssertEqual(next(p), ["snapshot", s1])
        let b = line()
        let fresh = kept.follow(fresh: true)!   // another page could not use what was kept
        keeper.poke()
        b.say("snapshot", s2)
        XCTAssertEqual(next(p), ["snapshot", s2])   // no end in between
        XCTAssertTrue(a.closed)
        while next(fresh)?[0] != "kept-end" {}
        XCTAssertEqual(next(fresh), ["snapshot", s2])
    }

    func testANewWayTakesOverAtItsSnapshotAndTheOldStaysWhenItBringsNone() {
        let a = line()
        let p = follow()
        a.say("snapshot", s1)
        XCTAssertEqual(next(p), ["snapshot", s1])
        let b = line()
        keeper.reroute()
        b.say("snapshot", s2)
        XCTAssertEqual(next(p), ["snapshot", s2])
        XCTAssertTrue(a.closed, "the old way goes")
        b.say("patch", "p2")
        XCTAssertEqual(next(p), ["patch", "p2"])
        let c = line()
        keeper.reroute()
        c.end()   // the new way brings nothing
        b.say("patch", "p3")
        XCTAssertEqual(next(p), ["patch", "p3"])
        XCTAssertFalse(b.closed)
    }

    func testAKeeperStoppedInItsPauseLeavesTheNextKeepersPagesAlone() {
        // review: the proxy makes a new keeper over the same KeptStream after the background; the old one, waking from
        // its pause after a failed attempt, ended the new one's pages and stopped the frames going to the disk
        let woke = DispatchSemaphore(value: 0), paused = DispatchSemaphore(value: 0)
        let old = StreamKeeper(kept: kept, open: { throw POSIXError(.ENETDOWN) }, run: { work in Thread { work() }.start() },
                               onSnapshot: {}, onRevoked: {}, sleep: { _ in paused.signal(); woke.wait() })
        let first = kept.follow(fresh: false)!
        old.poke()
        XCTAssertEqual(paused.wait(timeout: .now() + 5), .success)
        old.stop()   // the background
        let a = line()
        let p = follow()   // the next keeper (setUp's), the page following again
        a.say("snapshot", s1)
        XCTAssertEqual(next(p), ["snapshot", s1])
        woke.signal()   // the old one wakes
        Thread.sleep(forTimeInterval: 0.3)
        a.say("patch", "p1")
        XCTAssertEqual(next(p), ["patch", "p1"], "the page goes on")
        // the page that followed before any connection was live waits on: a failed attempt ends no waiting page
        var got: [[String]] = []
        while let x = next(first, wait: 0) { got.append(x) }
        XCTAssertFalse(got.contains(["end"]))
    }

    func testARevokedPhoneIsSaidAndAFrameTooBigTurnsTheKeeperOff() {
        _ = line(Line(status: 403, revoked: true))
        _ = follow()
        for _ in 0..<100 where revoked == 0 { Thread.sleep(forTimeInterval: 0.05) }
        XCTAssertGreaterThanOrEqual(revoked, 1)
        let big = line()
        _ = follow()
        big.put(Data("data: ".utf8))
        let chunk = Data(repeating: UInt8(ascii: "x"), count: 1 << 20)
        for _ in 0..<70 { big.put(chunk) }
        var off = false
        for _ in 0..<100 where !off {
            off = kept.follow(fresh: false) == nil
            if !off { Thread.sleep(forTimeInterval: 0.1) }
        }
        XCTAssertTrue(off, "off: the page's stream goes to the hub as any")
    }
}
