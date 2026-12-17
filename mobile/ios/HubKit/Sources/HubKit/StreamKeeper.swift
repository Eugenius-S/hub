import Foundation

/// The keeper's connection to the hub (spec d3626933 §2.2): `GET /api/stream?delta=2` through the window's channel while
/// KeptStream wants it, each frame handed to it as it comes. One connection at a time, held by one thread; a new one —
/// when KeptStream asks (its patches outgrew the snapshot, a page could not use what was kept) — replaces it quietly: the
/// pages' streams go on and get its snapshot. A connection that fails ends the pages' streams (KeptStream.down: each
/// follows again and shows "connecting") and is tried again with a growing pause while a page follows.
/// reroute(): the way to the hub changed — a new connection opens beside, and takes over at its snapshot; none within
/// rerouteFor — the old one stays. The same as Android's StreamKeeper.
public final class StreamKeeper {
    /// One answer of the hub to the stream's request: its status, its body piece by piece (nil at its end), its JSON
    /// reason, and how to end it (a read waiting on it ends too).
    public struct Hub {
        public let status: Int
        public let next: () throws -> Data?
        public let revoked: Bool
        public let close: () -> Void
        public init(status: Int, next: @escaping () throws -> Data?, revoked: Bool, close: @escaping () -> Void) {
            self.status = status
            self.next = next
            self.revoked = revoked
            self.close = close
        }
    }

    private final class Conn {
        let hub: Hub
        let frames = SseFrames()
        var restart = false
        init(_ hub: Hub) { self.hub = hub }
    }

    private enum End { case failed, new, unwanted, replaced, off }

    public static let rerouteFor: TimeInterval = 10

    /// 1, 2, 4, 8, then 15 s between attempts while a page follows.
    public static func pause(_ fails: Int) -> TimeInterval { min(15, TimeInterval(1 << min(fails, 4))) }

    private let kept: KeptStream
    private let open: () throws -> Hub
    private let run: (@escaping () -> Void) -> Void
    private let onSnapshot: () -> Void
    private let onRevoked: () -> Void
    /// the pause between attempts (tests); nil — a wait reroute() and stop() end early
    private let sleep: ((TimeInterval) -> Void)?
    private let lock = NSCondition()
    private var nudged = false
    private var resting = false
    private var active: Conn?
    private var running = false
    private var stopped = false
    private var fails = 0

    public init(kept: KeptStream, open: @escaping () throws -> Hub, run: @escaping (@escaping () -> Void) -> Void,
                onSnapshot: @escaping () -> Void, onRevoked: @escaping () -> Void,
                sleep: ((TimeInterval) -> Void)? = nil) {
        self.kept = kept
        self.open = open
        self.run = run
        self.onSnapshot = onSnapshot
        self.onRevoked = onRevoked
        self.sleep = sleep
    }

    /// A page follows or left (or asked for a new snapshot): the connection starts when wanted, a new one when asked.
    public func poke() {
        lock.lock()
        if stopped { lock.unlock(); return }
        if !running {
            if kept.wanted {
                running = true
                lock.unlock()
                run { self.drive(nil) }
            } else {
                lock.unlock()
            }
            return
        }
        let between = active == nil   // between connections: the next one's pump takes what is asked
        lock.unlock()
        if !between && kept.takeNew() { restart() }
    }

    /// The way to the hub changed (home, the service): a connection on the new way beside, taking over at its snapshot.
    public func reroute() {
        lock.lock()
        // no connection now (the thread waits between attempts): the new way is tried at once
        // (only a thread waiting now: a flag left set would cut a later pause short)
        if !stopped && active == nil && resting { nudged = true; lock.broadcast() }
        let go = !stopped && active != nil
        lock.unlock()
        if go { run { self.beside() } }
    }

    /// The window closes, goes to the background, or its data goes: the connection ends, nothing more is written
    /// (KeptStream.stop first when it is for good).
    public func stop() {
        lock.lock()
        stopped = true
        lock.broadcast()   // a thread waiting between attempts ends now
        let c = active
        active = nil
        lock.unlock()
        c?.hub.close()
    }

    private func isActive(_ c: Conn) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return active === c
    }

    private func restart() {
        lock.lock()
        let c = active
        lock.unlock()
        guard let c else { return }
        c.restart = true
        c.hub.close()
    }

    private func finish() {
        lock.lock()
        running = false
        lock.unlock()
    }

    /// The connection's thread: connect, read, again — until no page wants it, or another thread took over.
    private func drive(_ first: Conn?) {
        var c = first
        while true {
            if c == nil {
                lock.lock()
                let unwanted = stopped || !kept.wanted
                lock.unlock()
                if unwanted { if quit() { return } else { continue } }
                guard let n = connect() else {
                    down()
                    if !rest(Self.pause(fails)) { return }
                    fails += 1
                    continue
                }
                lock.lock()
                // stopped, or a connection beside took over meanwhile: this one is not needed
                if stopped || active != nil {
                    if stopped { running = false }
                    lock.unlock()
                    n.hub.close()
                    return
                }
                active = n
                lock.unlock()
                c = n
            }
            let why = pump(c!)
            c!.hub.close()
            lock.lock()
            // another took over (a connection beside, at its snapshot): it drives now; this one only ends
            if case .replaced = why { lock.unlock(); return }
            if active !== c { lock.unlock(); return }
            active = nil
            lock.unlock()
            switch why {
            case .new: break   // quietly: the pages' streams go on, the next snapshot comes to them
            case .off: finish(); return
            case .unwanted: if quit() { return }
            default:
                down()
                if !rest(Self.pause(fails)) { return }
                fails += 1
            }
            c = nil
        }
    }

    /// The pages' streams end with the connection — unless this keeper was stopped: a stopped one never touches what the
    /// window keeps (the proxy makes a new keeper over the same KeptStream after the background).
    private func down() {
        lock.lock()
        defer { lock.unlock() }
        if !stopped { kept.down() }
    }

    /// No page wants the connection: the thread ends (what was kept is no longer live) — unless a page came to follow
    /// meanwhile (it found the thread still running, and nobody else starts one): then it goes on, its stream untouched.
    /// -> true when it ends.
    private func quit() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if !stopped && kept.wanted { return false }
        if !stopped { kept.down() }
        running = false
        return true
    }

    /// A pause; false — the keeper was stopped meanwhile: the thread ends.
    private func rest(_ t: TimeInterval) -> Bool {
        if let sleep {
            sleep(t)
        } else {   // ended early by reroute() (a new way: tried at once) or stop()
            lock.lock()
            let end = Date().addingTimeInterval(t)
            resting = true
            while !nudged && !stopped && lock.wait(until: end) {}
            resting = false
            nudged = false
            lock.unlock()
        }
        lock.lock()
        defer { lock.unlock() }
        return !stopped
    }

    private func connect() -> Conn? {
        guard let h = try? open() else { return nil }
        if h.status == 200 { return Conn(h) }
        h.close()
        if h.revoked { onRevoked() }
        return nil
    }

    /// Reads one connection until it ends; every frame to KeptStream.
    private func pump(_ c: Conn) -> End {
        do {
            while true {
                guard let piece = try c.hub.next() else { return gone(c) }
                let frames: [FrameStore.Frame]
                do { frames = try c.frames.feed(piece) } catch {
                    // a frame bigger than the keeper keeps: the pages' streams go to the hub as any — said by the
                    // connection still held only (a stopped or replaced one never touches what the window keeps)
                    lock.lock()
                    defer { lock.unlock() }
                    if active !== c { return .replaced }
                    kept.disable()
                    return .off
                }
                for f in frames {
                    lock.lock()
                    if active !== c { lock.unlock(); return .replaced }
                    kept.up(f)
                    lock.unlock()
                    if f.event == KeptStream.snapshot { fails = 0; onSnapshot() }
                }
                if !isActive(c) { return .replaced }
                if kept.takeNew() { return .new }
                if !kept.wanted { return .unwanted }
            }
        } catch {
            return gone(c)
        }
    }

    private func gone(_ c: Conn) -> End {
        if !isActive(c) { return .replaced }
        return c.restart ? .new : .failed
    }

    /// reroute(): a connection on the new way; it takes over once its snapshot came within rerouteFor.
    private func beside() {
        guard let c = connect() else { return }
        let took = NSLock()
        var done = false
        run {
            (self.sleep ?? { Thread.sleep(forTimeInterval: $0) })(Self.rerouteFor)
            took.lock()
            let close = !done
            took.unlock()
            if close { c.hub.close() }
        }
        do {
            while true {
                guard let piece = try c.hub.next() else { c.hub.close(); return }
                let frames = try c.frames.feed(piece)
                if frames.isEmpty { continue }
                if frames[0].event != KeptStream.snapshot { c.hub.close(); return }
                lock.lock()
                if stopped || active == nil { lock.unlock(); c.hub.close(); return }
                took.lock()
                done = true
                took.unlock()
                let old = active
                active = c
                lock.unlock()
                old?.hub.close()   // its thread sees it replaced and ends
                for f in frames {
                    lock.lock()
                    if active === c { kept.up(f) }
                    lock.unlock()
                }
                onSnapshot()
                break
            }
        } catch {
            c.hub.close()
            return
        }
        drive(c)
    }
}
