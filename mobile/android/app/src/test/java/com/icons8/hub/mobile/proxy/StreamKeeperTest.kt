package com.icons8.hub.mobile.proxy

import java.io.File
import java.io.IOException
import java.io.PipedInputStream
import java.io.PipedOutputStream
import java.nio.file.Files
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import javax.crypto.KeyGenerator
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The keeper's connection to the hub (spec d3626933 §2.2), against a hub of the test: it starts when a page follows,
 * hands every frame on, ends the pages' streams when it fails and tries again; a new connection asked for replaces it
 * with no break of the pages' streams; a new way takes over at its snapshot, and the old one stays when it brings none.
 */
class StreamKeeperTest {
    private val dir: File = Files.createTempDirectory("hub-keeper").toFile()
    private val key = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()

    @After fun clean() { dir.deleteRecursively() }

    // snapshots big beside the patches here: a journal over twice its snapshot asks a new connection (FrameStore.GROW)
    private val S1 = "S1-" + "s".repeat(400)
    private val S2 = "S2-" + "s".repeat(400)

    /** One connection of the test's hub: the test writes the stream, or closes it. */
    private class Line(val code: Int = 200, val revoked: Boolean = false) {
        val out = PipedOutputStream()
        val input = PipedInputStream(out, 1 shl 20)
        @Volatile var closed = false
        @Volatile var closedOn: Thread? = null
        fun hub() = StreamKeeper.Hub(code, if (code == 200) input else null, revoked) {
            closedOn = Thread.currentThread()
            closed = true
            try { out.close(); input.close() } catch (e: IOException) {}
        }
        fun say(event: String, data: String) { out.write("event: $event\ndata: $data\n\n".toByteArray()); out.flush() }
        fun end() = out.close()
    }

    private val lines = LinkedBlockingQueue<Line>()
    private val opened = AtomicInteger()
    private val snapshots = AtomicInteger()
    private val revoked = AtomicInteger()
    private val kept = KeptStream(FrameStore(dir, key))
    private val keeper = StreamKeeper(kept, {
        opened.incrementAndGet()
        (lines.poll(5, TimeUnit.SECONDS) ?: throw IOException("no hub")).hub()
    }, { r -> Thread(r).apply { isDaemon = true }.start() }, { snapshots.incrementAndGet() }, { revoked.incrementAndGet() },
        { Thread.sleep(5) })

    /** The next thing the page gets: [event, data], ["end"], or null for nothing within ms. */
    private fun next(p: KeptStream.Follower, ms: Long = 5000): List<String>? {
        val b = p.next(ms)
        if (b === KeptStream.QUIET) return null
        if (b === KeptStream.END) return listOf("end")
        val f = SseFrames().feed(b as ByteArray).single()
        return listOf(f.event, String(f.data))
    }

    private fun follow(fresh: Boolean = false): KeptStream.Follower {
        val p = kept.follow(fresh)!!
        keeper.poke()
        assertEquals("kept", next(p)!![0])
        while (next(p)!![0] != "kept-end") { /* what was kept */ }
        return p
    }

    @Test fun stoppedFromTheWindowsThreadTheConnectionClosesOnAThreadOfItsOwn() {
        // the full Android e2e: the window stops its proxy on the main thread, and closing the hub's answer there wrote to
        // the TLS socket — Android ended the app (NetworkOnMainThreadException) at every window closed with the keeper on
        val a = Line()
        lines.put(a)
        val p = follow()
        a.say("snapshot", S1)
        assertEquals(listOf("snapshot", S1), next(p))
        keeper.stop()
        var n = 0
        while (!a.closed && n++ < 100) Thread.sleep(20)
        assertTrue("the connection closed", a.closed)
        assertTrue("not on the stopping thread", a.closedOn !== Thread.currentThread())
        kept.stop()
    }

    @Test fun aPageFollowingGetsTheConnectionsFramesAndItsFailureEndsTheStream() {
        val a = Line()
        lines.put(a)
        val p = follow()
        a.say("snapshot", S1)
        a.say("patch", "p1")
        assertEquals(listOf("snapshot", S1), next(p))
        assertEquals(listOf("patch", "p1"), next(p))
        assertEquals(1, snapshots.get())
        val b = Line()
        lines.put(b)
        a.end()   // the network dropped it
        assertEquals(listOf("end"), next(p))
        val q = follow()   // the page follows again
        b.say("snapshot", S2)
        assertEquals(listOf("snapshot", S2), next(q))
        assertEquals(2, opened.get())
        keeper.stop()
        kept.stop()
    }

    @Test fun aNewConnectionAskedForReplacesItWithNoBreakOfThePagesStream() {
        val a = Line()
        lines.put(a)
        val p = follow()
        a.say("snapshot", S1)
        assertEquals(listOf("snapshot", S1), next(p))
        val b = Line()
        lines.put(b)
        val fresh = kept.follow(true)!!   // another page could not use what was kept
        keeper.poke()
        b.say("snapshot", S2)
        assertEquals(listOf("snapshot", S2), next(p))   // no end in between
        assertTrue(a.closed)
        while (next(fresh)!![0] != "kept-end") { /* nothing kept */ }
        assertEquals(listOf("snapshot", S2), next(fresh))
        keeper.stop()
        kept.stop()
    }

    @Test fun aNewWayTakesOverAtItsSnapshotAndTheOldStaysWhenItBringsNone() {
        val a = Line()
        lines.put(a)
        val p = follow()
        a.say("snapshot", S1)
        assertEquals(listOf("snapshot", S1), next(p))
        val b = Line()
        lines.put(b)
        keeper.reroute()
        b.say("snapshot", S2)
        assertEquals(listOf("snapshot", S2), next(p))
        assertTrue("the old way goes", a.closed)
        b.say("patch", "p2")
        assertEquals(listOf("patch", "p2"), next(p))
        val c = Line()
        lines.put(c)
        keeper.reroute()
        c.end()   // the new way brings nothing
        b.say("patch", "p3")
        assertEquals(listOf("patch", "p3"), next(p))
        assertTrue(!b.closed)
        keeper.stop()
        kept.stop()
    }

    @Test fun aNewWayEndsThePauseBetweenAttempts() {
        // review of the layer: a change of way while the hub was out waited out the keeper's pause (up to 15 s)
        val tries = java.util.concurrent.CopyOnWriteArrayList<Long>()
        val k = KeptStream(FrameStore(java.io.File(dir, "nudge"), key))
        val s = StreamKeeper(k, { tries += System.currentTimeMillis(); throw IOException("no hub") },
            { r -> Thread(r).apply { isDaemon = true }.start() }, {}, {})   // the real pause (no sleep of the test)
        k.follow(false)
        s.poke()
        var n = 0
        while (tries.size < 3 && n++ < 200) Thread.sleep(20)   // 1 s, then 2 s: the third pause is 4 s
        assertEquals(3, tries.size)
        Thread.sleep(200)
        val at = System.currentTimeMillis()
        s.reroute()
        n = 0
        while (tries.size < 4 && n++ < 100) Thread.sleep(20)
        assertTrue("tried at once, not after the 4 s pause", tries.size == 4 && tries[3] - at < 1000)
        s.stop()
        k.stop()
    }

    @Test fun aKeeperStoppedInItsPauseLeavesTheNextKeepersPagesAlone() {
        // review: iOS makes a new keeper over the same KeptStream after the background; the old one, waking from its
        // pause after a failed attempt, ended the new one's pages and stopped the frames going to the disk
        val woke = java.util.concurrent.CountDownLatch(1)
        val paused = java.util.concurrent.CountDownLatch(1)
        val old = StreamKeeper(kept, { throw IOException("no hub") }, { r -> Thread(r).apply { isDaemon = true }.start() }, {}, {},
            { paused.countDown(); woke.await() })
        val first = kept.follow(false)!!
        old.poke()
        assertTrue(paused.await(5, TimeUnit.SECONDS))
        old.stop()   // the background
        val a = Line()
        lines.put(a)
        val p = follow()   // the next keeper (setUp's), the page following again
        a.say("snapshot", S1)
        assertEquals(listOf("snapshot", S1), next(p))
        woke.countDown()   // the old one wakes
        Thread.sleep(300)
        a.say("patch", "p1")
        assertEquals("the page goes on", listOf("patch", "p1"), next(p))
        // the page that followed before any connection was live waits on: a failed attempt ends no waiting page
        assertTrue(drain(first).none { it == listOf("end") })
        keeper.stop()
        kept.stop()
    }

    private fun drain(p: KeptStream.Follower): List<List<String>> {
        val out = mutableListOf<List<String>>()
        while (true) out += (next(p, 0) ?: return out)
    }

    @Test fun aRevokedPhoneIsSaidAndAFrameTooBigTurnsTheKeeperOff() {
        lines.put(Line(403, revoked = true))
        follow()
        var n = 0
        while (revoked.get() == 0 && n++ < 100) Thread.sleep(50)
        assertTrue(revoked.get() >= 1)
        val big = Line()
        lines.put(big)
        follow()
        big.out.write("data: ".toByteArray())
        val chunk = ByteArray(1 shl 20) { 'x'.code.toByte() }
        Thread { try { repeat(70) { big.out.write(chunk) } } catch (e: IOException) { /* closed */ } }.start()
        var off = false
        repeat(100) { if (!off) { off = kept.follow(false) == null; if (!off) Thread.sleep(100) } }
        assertTrue("off: the page's stream goes to the hub as any", off)
        assertNull(kept.follow(false))
        keeper.stop()
        kept.stop()
    }
}
