package com.icons8.hub.mobile.push

import java.io.File
import java.util.Base64
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The shared vectors mobile/test/push-vectors.json: what the hub seals, the phone opens byte for byte. */
class PushTest {
    private val v: JSONObject by lazy {
        val f = listOf("../../test/push-vectors.json", "../test/push-vectors.json").map { File(it) }.first { it.exists() }
        JSONObject(f.readText())
    }
    private val key by lazy { Base64.getUrlDecoder().decode(v.getString("private")) }
    private fun vector(i: Int) = v.getJSONArray("vectors").getJSONObject(i)
    private fun plain(i: Int) = JSONObject(vector(i).getString("plain"))

    @Test
    fun theHubsPushesOpenToTheirExactText() {
        for (i in 0 until v.getJSONArray("vectors").length()) {
            val got = PushOpen.open(vector(i).getString("h"), key, v.getString("route"), v.getString("device"))
            assertEquals(plain(i).toString(), got.toString())
        }
    }

    @Test
    fun anotherHubAnotherDeviceOrABrokenBlobOpensNothing() {
        val h = vector(0).getString("h")
        assertNull(PushOpen.open(h, key, "a".repeat(26), v.getString("device")))
        assertNull(PushOpen.open(h, key, v.getString("route"), "b".repeat(26)))
        assertNull(PushOpen.open(h, ByteArray(32) { 7 }, v.getString("route"), v.getString("device")))
        assertNull(PushOpen.open(h.dropLast(4) + "AAAA", key, v.getString("route"), v.getString("device")))
        assertNull(PushOpen.open("not base64 !", key, v.getString("route"), v.getString("device")))
    }

    @Test
    fun aBannerByTheHubsKeyClosedAndNoLongerOpenOnesGoOldAndSeenOnesAreDropped() {
        val now = 1796000100L
        val r = PushRules(LinkedHashSet()) { now }
        val shown = r.judge(plain(0), "alert") as PushRules.Verdict.Show
        assertEquals("k12", shown.key)
        assertEquals("#/s/maps/q12", shown.url)
        assertEquals(listOf("k12"), shown.clear.open)
        assertTrue(r.judge(plain(0), "alert") is PushRules.Verdict.Drop)                 // seen
        assertEquals(PushRules.Verdict.Clear(listOf("k12"), emptyList(), 1796000060L), r.judge(plain(1), "clear"))
        val third = r.judge(plain(2), "alert") as PushRules.Verdict.Show                // carries closed/open as well
        assertEquals(listOf("k12"), third.clear.keys)
        val old = JSONObject(plain(0).toString()).put("id", "1".repeat(32)).put("ts", now - 25 * 3600)
        assertTrue(r.judge(old, "alert") is PushRules.Verdict.Drop)                      // older than a day
        val future = JSONObject(plain(0).toString()).put("id", "2".repeat(32)).put("ts", now + 3600)
        assertTrue(r.judge(future, "alert") is PushRules.Verdict.Drop)
        val badUrl = JSONObject(plain(0).toString()).put("id", "3".repeat(32)).put("url", "javascript:alert(1)")
        assertEquals("", (r.judge(badUrl, "alert") as PushRules.Verdict.Show).url)
        assertTrue(r.judge(JSONObject(plain(0).toString()).put("id", "short"), "alert") is PushRules.Verdict.Drop)
        assertTrue(r.judge(JSONObject(plain(0).toString()).put("id", "x/y+z" + "a".repeat(12)), "alert") is PushRules.Verdict.Drop)
        // the hub's connect module writes the id as base64url of 12 random bytes: a banner all the same
        assertTrue(r.judge(JSONObject(plain(0).toString()).put("id", "Ab3_x-9QzK1mPw2L"), "alert") is PushRules.Verdict.Show)
        assertTrue(r.judge(JSONObject(plain(0).toString()).put("id", "4".repeat(32)).remove("hub").let {
            JSONObject(plain(0).toString()).put("id", "4".repeat(32)).apply { remove("hub") } }, "alert") is PushRules.Verdict.Drop)
        // a banner push the FCM envelope calls "clear" is only a clearing
        assertTrue(r.judge(JSONObject(plain(2).toString()).put("id", "5".repeat(32)), "clear") is PushRules.Verdict.Clear)
    }
}
