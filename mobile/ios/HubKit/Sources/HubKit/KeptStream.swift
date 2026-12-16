import Foundation

/// The keeper of the hub's stream (spec d3626933 §2.2), with no network of its own: the frames of the connection the
/// keeper holds come in (up, down), the pages that follow the stream (follow) get the generation kept on the disk first —
/// `kept`, its frames as `kept-snapshot`/`kept-patch`, `kept-end` — then the live frames under their own names. It never
/// reads what a frame says (the page alone does). StreamKeeper holds the connection by what this asks for (wanted,
/// takeNew). The same as Android's KeptStream; the cases both check are mobile/test/kept-stream.json.
///
/// A generation is live while the disk holds every frame of the connection still open: a page that follows then is live
/// at `kept-end` ({"live":true}). Otherwise (no connection, a frame that did not reach the disk, one read back broken) it
/// is told {"live":false}, shows what was kept as kept and waits for the connection's next snapshot — asked for here.
public final class KeptStream {
    /// What a page following the stream gets next.
    public enum Item: Equatable {
        case bytes(Data)   // in the stream's own form
        case quiet         // none within the wait: the caller writes a ping
        case end           // its stream ends
    }

    /// A page following the stream: the bytes to write to it, as they come.
    public final class Follower {
        private let cond = NSCondition()
        private var queue: [Item] = []
        var waitSnapshot = false

        /// The next thing for the page, waiting up to `wait` seconds.
        public func next(wait: TimeInterval) -> Item {
            cond.lock()
            defer { cond.unlock() }
            let until = Date().addingTimeInterval(wait)
            while queue.isEmpty { if !cond.wait(until: until) { break } }
            return queue.isEmpty ? .quiet : queue.removeFirst()
        }

        func put(_ item: Item) {
            cond.lock()
            queue.append(item)
            cond.signal()
            cond.unlock()
        }

        func put(_ name: String, _ data: Data) { put(.bytes(SseFrames.write(name, data))) }
    }

    public static let snapshot = "snapshot", kept = "kept", keptEnd = "kept-end"
    public static let graceMs: Int64 = 10_000
    public static let brokenAgainMs: Int64 = 60_000

    private let store: FrameStore
    private let clock: () -> Int64
    private let lock = NSLock()
    private var followers: [Follower] = []
    private var live = false          // a connection is open and its snapshot came
    private var gen: Int64 = 0        // the generation of that connection on the disk (0: none)
    private var count = 0             // its frames on the disk
    private var whole = false         // the disk holds every frame of it
    private var broken = false        // the disk refused a frame of it: not asked anew by itself (it would refuse again)
    private var lastBrokenNew = Int64.min / 2
    private var wantNew = false
    private var leftAt = Int64.min / 2   // when the last page stopped following; none ever: nothing wanted yet
    private var stopped = false
    private var off = false

    public init(store: FrameStore, clock: @escaping () -> Int64 = { Int64(Date().timeIntervalSince1970 * 1000) }) {
        self.store = store
        self.clock = clock
    }

    /// One frame of the connection held now. A snapshot begins it: a new generation on the disk.
    public func up(_ f: FrameStore.Frame) {
        lock.lock()
        defer { lock.unlock() }
        if stopped || off { return }
        if f.event == Self.snapshot {
            live = true
            broken = false
            do { gen = try store.begin(f); whole = true } catch { gen = 0; whole = false; broken = true }
            count = 1
            for p in followers { p.waitSnapshot = false; p.put(Self.snapshot, f.data) }
            return
        }
        if !live { return }   // a frame before its connection's snapshot: no state to add it to
        if whole {
            if store.append(f) { count += 1 } else { whole = false; broken = true }
            if store.tooBig { wantNew = true }   // its patches outgrew its snapshot: a new connection starts small again
        }
        for p in followers where !p.waitSnapshot { p.put(f.event, f.data) }
    }

    /// The connection held ended (the network, the hub): the pages' streams end too — each follows again (kept=1) and
    /// shows what was kept with "connecting" until the next connection's snapshot. An attempt that failed with no live
    /// connection ends nothing: the pages that follow already wait for a snapshot (pinged meanwhile), and ending them at
    /// every attempt of an outage would have each read the whole kept generation again.
    public func down() {
        lock.lock()
        defer { lock.unlock() }
        let was = live
        live = false
        whole = false
        store.close()
        if was { endAll() }
    }

    /// A page follows the stream (kept=1; fresh — it could not apply what was kept: that goes, a new snapshot is asked
    /// for). nil — the keeper is off: the page's stream goes to the hub as any.
    public func follow(fresh: Bool) -> Follower? {
        lock.lock()
        defer { lock.unlock() }
        if stopped || off { return nil }
        if fresh {
            store.drop()
            whole = false
            if live { wantNew = true }
        }
        let kept = fresh ? nil : store.read()
        let liveKept = live && whole && kept != nil && kept!.gen == gen && kept!.frames.count == count
        if live && !liveKept && !fresh {
            // what the disk gives is not the connection held: broken on the way back (a new one heals it), or refused by
            // the disk (a new one would be refused too: at most one a minute, for a page that came)
            if !broken { wantNew = true } else if clock() - lastBrokenNew >= Self.brokenAgainMs { lastBrokenNew = clock(); wantNew = true }
        }
        let p = Follower()
        p.put(Self.kept, Data("{\"gen\":\(kept?.gen ?? 0)}".utf8))
        for f in kept?.frames ?? [] { p.put("kept-" + f.event, f.data) }
        p.put(Self.keptEnd, Data("{\"live\":\(liveKept)}".utf8))
        p.waitSnapshot = !liveKept
        followers.append(p)
        return p
    }

    /// The page stopped following (its stream closed).
    public func leave(_ p: Follower) {
        lock.lock()
        defer { lock.unlock() }
        let before = followers.count
        followers.removeAll { $0 === p }
        if followers.count < before && followers.isEmpty { leftAt = clock() }
    }

    /// Whether the keeper wants its connection now: a page follows, or one did a moment ago (graceMs: a page reloading
    /// or brought back gets the connection still open).
    public var wanted: Bool {
        lock.lock()
        defer { lock.unlock() }
        return !stopped && !off && (!followers.isEmpty || clock() - leftAt < Self.graceMs)
    }

    /// Whether the connection held should be replaced by a new one (asked once: the answer clears it). The connection
    /// asks it at every frame and ping: a page that waits for a snapshot while the disk refuses gets one once a minute.
    public func takeNew() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if !wantNew && live && broken && followers.contains(where: { $0.waitSnapshot }) && clock() - lastBrokenNew >= Self.brokenAgainMs {
            lastBrokenNew = clock()
            wantNew = true
        }
        let w = wantNew
        wantNew = false
        return w
    }

    /// A frame bigger than the keeper keeps: off for this window — the pages' streams end and go to the hub as any.
    public func disable() {
        lock.lock()
        defer { lock.unlock() }
        off = true
        live = false
        store.close()
        endAll()
    }

    /// The window closes, or its data goes (a sign-out): no frame is written after this.
    public func stop() {
        lock.lock()
        defer { lock.unlock() }
        stopped = true
        live = false
        store.close()
        endAll()
    }

    private func endAll() {
        for p in followers { p.put(.end) }
        followers.removeAll()
        leftAt = clock()
    }
}
