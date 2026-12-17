package com.icons8.hub.mobile.proxy

import java.io.IOException
import java.io.InputStream

/**
 * The keeper's connection to the hub (spec d3626933 §2.2): `GET /api/stream?delta=2` through the window's channel while
 * KeptStream wants it, each frame handed to it as it comes. One connection at a time, held by one thread; a new one —
 * when KeptStream asks (its patches outgrew the snapshot, a page could not use what was kept) — replaces it quietly: the
 * pages' streams go on and get its snapshot. A connection that fails ends the pages' streams (KeptStream.down: each
 * follows again and shows "connecting") and is tried again with a growing pause while a page follows.
 * reroute(): the way to the hub changed — a new connection opens beside, and takes over at its snapshot; none within
 * REROUTE_MS — the old one stays.
 */
class StreamKeeper(
    private val kept: KeptStream,
    /** GET /api/stream?delta=2 to the hub, on the way the proxy takes now (throws when it cannot) */
    private val open: () -> Hub,
    /** a thread of the proxy's pool */
    private val run: (Runnable) -> Unit,
    /** the hub answered (its snapshot): what waits in the outbox goes */
    private val onSnapshot: () -> Unit,
    /** the hub no longer knows this phone */
    private val onRevoked: () -> Unit,
    /** the pause between attempts (tests); null — a wait reroute() ends early */
    private val sleep: ((Long) -> Unit)? = null,
) {
    /** One answer of the hub to the stream's request: its status, its body (null when it has none), its JSON reason. */
    class Hub(val code: Int, val body: InputStream?, val revoked: Boolean, val close: () -> Unit)

    private class Conn(val hub: Hub) {
        val frames = SseFrames()
        @Volatile var restart = false
    }

    private enum class End { FAILED, NEW, UNWANTED, REPLACED, OFF }

    private val lock = Any()
    private var active: Conn? = null
    private var running = false
    private var stopped = false
    @Volatile private var fails = 0

    /** A page follows or left (or asked for a new snapshot): the connection starts when wanted, a new one when asked. */
    fun poke() {
        synchronized(lock) {
            if (stopped) return
            if (!running) {
                if (!kept.wanted()) return
                running = true
                run(Runnable { drive(null) })
                return
            }
            if (active == null) return   // between connections: the next one's pump takes what is asked
        }
        if (kept.takeNew()) restart()
    }

    /** The way to the hub changed (home, the service): a connection on the new way beside, taking over at its snapshot. */
    fun reroute() {
        synchronized(lock) {
            if (stopped) return
            // no connection now (the thread waits between attempts): the new way is tried at once
            if (active == null) {   // (only a thread waiting now: a flag left set would cut a later pause short)
                if (resting) { nudged = true; (lock as Object).notifyAll() }
                return
            }
        }
        run(Runnable { beside() })
    }
    private var nudged = false
    private var resting = false

    /** The window closes or its data goes: the connection ends, nothing more is written (KeptStream.stop first). */
    fun stop() {
        val c = synchronized(lock) {
            stopped = true
            (lock as Object).notifyAll()   // a thread waiting between attempts ends now
            active.also { active = null }
        } ?: return
        // on a thread of its own: the window stops its proxy on the main thread, and closing the hub's answer closes
        // its TLS socket, which writes to the network (Android ends the app for that on the main thread)
        Thread({ c.hub.close() }, "hub-keeper-close").apply { isDaemon = true }.start()
    }

    private fun restart() {
        val c = synchronized(lock) { active } ?: return
        c.restart = true
        c.hub.close()
    }

    /** The connection's thread: connect, read, again — until no page wants it, or another thread took over. */
    private fun drive(first: Conn?) {
        var c = first
        while (true) {
            if (c == null) {
                if (synchronized(lock) { stopped || !kept.wanted() }) { if (quit()) return else continue }
                c = connect()
                if (c == null) { down(); if (!rest(pause(fails++))) return; continue }
                synchronized(lock) {
                    // stopped, or a connection beside took over meanwhile: this one is not needed
                    if (stopped || active != null) { c!!.hub.close(); if (stopped) running = false; return }
                    active = c
                }
            }
            val why = pump(c!!)
            c.hub.close()
            synchronized(lock) {
                // another took over (a connection beside, at its snapshot): it drives now; this one only ends
                if (why == End.REPLACED || active !== c) return
                active = null
            }
            when (why) {
                End.NEW -> {}   // quietly: the pages' streams go on, the next snapshot comes to them
                End.OFF -> { synchronized(lock) { running = false }; return }
                End.UNWANTED -> { if (quit()) return }
                else -> { down(); if (!rest(pause(fails++))) return }
            }
            c = null
        }
    }

    /** The pages' streams end with the connection — unless this keeper was stopped: a stopped one never touches what
     *  the window keeps (iOS makes a new keeper over the same KeptStream after the background). */
    private fun down() { synchronized(lock) { if (!stopped) kept.down() } }

    /** No page wants the connection: the thread ends (what was kept is no longer live) — unless a page came to follow
     *  meanwhile (it found the thread still running, and nobody else starts one): then it goes on, its stream untouched.
     *  -> true when it ends. */
    private fun quit(): Boolean = synchronized(lock) {
        if (!stopped && kept.wanted()) return false
        if (!stopped) kept.down()
        running = false
        true
    }

    /** A pause; false — the window closed meanwhile (its pool's threads are interrupted): the thread ends. */
    private fun rest(ms: Long): Boolean = try {
        val s = sleep
        if (s != null) s(ms)
        else synchronized(lock) {   // ended early by reroute() (a new way: tried at once) or stop()
            val end = System.currentTimeMillis() + ms
            resting = true
            try {
                while (!nudged && !stopped) {
                    val left = end - System.currentTimeMillis()
                    if (left <= 0) break
                    (lock as Object).wait(left)
                }
            } finally {
                resting = false
                nudged = false
            }
        }
        synchronized(lock) { !stopped }
    } catch (e: InterruptedException) { false }

    private fun connect(): Conn? {
        // any failure to open is a failed attempt (OkHttp's own exceptions too): the thread lives on and tries again
        val h = try { open() } catch (e: InterruptedException) { return null } catch (e: Exception) { return null }
        if (h.code == 200 && h.body != null) return Conn(h)
        h.close()
        if (h.revoked) onRevoked()
        return null
    }

    /** Reads one connection until it ends; every frame to KeptStream. */
    private fun pump(c: Conn, buf: ByteArray = ByteArray(BUF)): End {
        val input = c.hub.body!!
        try {
            while (true) {
                val n = input.read(buf)
                if (n < 0) return gone(c)
                val frames = try { c.frames.feed(buf, 0, n) } catch (e: IllegalStateException) {
                    // a frame bigger than the keeper keeps: the pages' streams go to the hub as any — said by the
                    // connection still held only (a stopped or replaced one never touches what the window keeps)
                    synchronized(lock) { if (active !== c) return End.REPLACED; kept.disable() }
                    return End.OFF
                }
                for (f in frames) {
                    synchronized(lock) { if (active !== c) return End.REPLACED; kept.up(f) }
                    if (f.event == KeptStream.SNAPSHOT) { fails = 0; onSnapshot() }
                }
                synchronized(lock) { if (active !== c) return End.REPLACED }
                if (kept.takeNew()) return End.NEW
                if (!kept.wanted()) return End.UNWANTED
            }
        } catch (e: IOException) {
            return gone(c)
        }
    }

    private fun gone(c: Conn): End = when {
        synchronized(lock) { active !== c } -> End.REPLACED
        c.restart -> End.NEW
        else -> End.FAILED
    }

    /** reroute(): a connection on the new way; it takes over once its snapshot came within REROUTE_MS. */
    private fun beside() {
        val c = connect() ?: return
        val took = java.util.concurrent.atomic.AtomicBoolean(false)
        // not taken over within REROUTE_MS — closed, stopped meanwhile or not (its thread would wait on it for good)
        run(Runnable {
            try { (sleep ?: Thread::sleep)(REROUTE_MS) } catch (e: InterruptedException) { /* the window closed */ }
            if (!took.get()) c.hub.close()
        })
        val buf = ByteArray(BUF)
        try {
            while (true) {
                val n = c.hub.body!!.read(buf)
                if (n < 0) return c.hub.close()
                val frames = c.frames.feed(buf, 0, n)
                if (frames.isEmpty()) continue
                if (frames[0].event != KeptStream.SNAPSHOT) return c.hub.close()
                val old = synchronized(lock) {
                    if (stopped || active == null) return c.hub.close()
                    took.set(true)
                    active.also { active = c }
                }
                old?.hub?.close?.invoke()   // its thread sees it replaced and ends
                for (f in frames) synchronized(lock) { if (active === c) kept.up(f) }
                onSnapshot()
                break
            }
        } catch (e: Exception) {
            c.hub.close()
            return
        }
        drive(c)
    }

    companion object {
        private const val BUF = 64 * 1024
        const val REROUTE_MS = 10_000L
        /** 1, 2, 4, 8, then 15 s between attempts while a page follows. */
        fun pause(fails: Int): Long = minOf(15_000L, 1000L shl minOf(fails, 4))
    }
}
