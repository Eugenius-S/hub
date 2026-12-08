package com.icons8.hub.mobile.channel

import java.io.File
import java.nio.file.Files
import java.security.KeyStore
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Where a pairing lives (the audit, 08.12): pairing again writes the next slot and turns to it in one step. */
class SlotsTest {
    private val route = "abcdefghijklmnopqrstuvwxyz"
    private fun store() = KeyStore.getInstance("PKCS12").apply { load(null, null) }

    @Test
    fun aPhonePairedByAnEarlierBuildIsTheEmptySlot() {
        val hub = Files.createTempDirectory("hub").toFile()
        File(hub, "device").writeText("d")
        assertEquals("", Slots.of(hub))
        assertEquals(hub, Slots.dir(hub))
        assertEquals("device-$route", Slots.alias(route, ""))
        File(hub, "slot").writeText("x")   // not a slot: the files of before
        assertEquals("", Slots.of(hub))
    }

    @Test
    fun theTurnIsOneRenameAndTheSlotOfBeforeGoesWithItsFilesNotTheCookies() {
        val hub = Files.createTempDirectory("hub").toFile()
        listOf("push.key", "device", "channel.json", "cookies.bin").forEach { File(hub, it).writeText(it) }
        File(hub, "a").mkdirs()
        File(hub, "a/device").writeText("new")
        Slots.turn(hub, "a")
        assertEquals("a", Slots.of(hub))
        assertFalse(File(hub, "slot.new").exists())
        assertEquals("new", File(Slots.dir(hub), "device").readText())
        assertEquals("device-$route-a", Slots.alias(route, Slots.of(hub)))
        Slots.drop(store(), hub, route, "")
        assertFalse(File(hub, "device").exists())
        assertTrue(File(hub, "cookies.bin").exists())
        assertTrue(File(hub, "a/device").exists())
        Slots.drop(store(), hub, route, "b")   // nothing there: nothing happens
        assertTrue(File(hub, "a/device").exists())
    }
}
