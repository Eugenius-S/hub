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

    @Test
    fun theHubsPushesOpenToTheirExactText() {
        val vs = v.getJSONArray("vectors")
        for (i in 0 until vs.length()) {
            val got = PushOpen.open(vs.getJSONObject(i).getString("h"), key, v.getString("route"), v.getString("device"))
            assertEquals(JSONObject(vs.getJSONObject(i).getString("plain")).toString(), got.toString())
        }
    }

    @Test
    fun anotherHubAnotherDeviceOrABrokenBlobOpensNothing() {
        val h = v.getJSONArray("vectors").getJSONObject(0).getString("h")
        assertNull(PushOpen.open(h, key, "a".repeat(26), v.getString("device")))
        assertNull(PushOpen.open(h, key, v.getString("route"), "b".repeat(26)))
        assertNull(PushOpen.open(h, ByteArray(32) { 7 }, v.getString("route"), v.getString("device")))
        assertNull(PushOpen.open(h.dropLast(4) + "AAAA", key, v.getString("route"), v.getString("device")))
        assertNull(PushOpen.open("not base64 !", key, v.getString("route"), v.getString("device")))
    }

    @Test
    fun oldSeenOrMalformedPushesAreDroppedAndClosedClearsOnlyTheOlder() {
        val now = 1796000100L
        val r = PushRules(HashSet()) { now }
        val vs = v.getJSONArray("vectors")
        val q = JSONObject(vs.getJSONObject(0).getString("plain"))
        val shown = r.judge(q)
        assertTrue(shown is PushRules.Verdict.Show)
        assertEquals("#/s/maps/q12", (shown as PushRules.Verdict.Show).url)
        assertTrue(r.judge(q) is PushRules.Verdict.Drop)                 // seen
        val closed = r.judge(JSONObject(vs.getJSONObject(1).getString("plain")))
        assertEquals(PushRules.Verdict.Clear(listOf("q12"), 1796000060L), closed)
        val old = JSONObject(q.toString()).put("id", "1".repeat(32)).put("ts", now - 25 * 3600)
        assertTrue(r.judge(old) is PushRules.Verdict.Drop)               // older than a day
        val future = JSONObject(q.toString()).put("id", "2".repeat(32)).put("ts", now + 3600)
        assertTrue(r.judge(future) is PushRules.Verdict.Drop)
        val badUrl = JSONObject(q.toString()).put("id", "3".repeat(32)).put("url", "javascript:alert(1)")
        assertEquals("", (r.judge(badUrl) as PushRules.Verdict.Show).url)
        assertTrue(r.judge(JSONObject(q.toString()).put("id", "short")) is PushRules.Verdict.Drop)
    }
}
