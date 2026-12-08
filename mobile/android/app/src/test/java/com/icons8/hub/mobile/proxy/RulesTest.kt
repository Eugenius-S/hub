package com.icons8.hub.mobile.proxy

import java.io.ByteArrayInputStream
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RulesTest {
    @Test
    fun theLogGetsTheBrokenDirectiveOfACspReportAndNothingElse() {
        val f = listOf("../../test/csp-reports.json", "../test/csp-reports.json").map { java.io.File(it) }.first { it.exists() }
        val cases = org.json.JSONObject(f.readText()).getJSONArray("cases")
        for (i in 0 until cases.length()) {
            val c = cases.getJSONObject(i)
            assertEquals(c.getString("body"), c.getString("want"), Rules.cspCategory(c.getString("body").toByteArray()))
        }
    }

    private val secret = "a".repeat(64)
    private val r = Rules(40001, 40002, "https://abcdefghijklmnopqrstuvwxyz.s1.example.test",
        "https://abcdefghijklmnopqrstuvwxyz-f.s1.example.test", secret)

    @Test
    fun onlyTheWindowWithTheLaunchSecretAndItsOwnHostGetsIn() {
        assertTrue(r.admitted(40001, "127.0.0.1:40001", "x=1; hub_launch=$secret"))
        assertTrue(r.admitted(40002, "127.0.0.1:40002", "hub_launch=$secret"))
        assertFalse(r.admitted(40001, "127.0.0.1:40001", null))
        assertFalse(r.admitted(40001, "127.0.0.1:40001", "hub_launch=" + "b".repeat(64)))
        assertFalse(r.admitted(40001, "127.0.0.1:40001", "hub_launch="))
        assertFalse(r.admitted(40001, "example.test", "hub_launch=$secret"))       // DNS rebinding: another Host
        assertFalse(r.admitted(40001, "127.0.0.1:40002", "hub_launch=$secret"))    // the other port's name
        assertFalse(r.admitted(40001, "localhost:40001", "hub_launch=$secret"))
    }

    @Test
    fun theHubSeesItsOwnAddressesAndNoCookieOfTheWebView() {
        val up = r.upstreamHeaders(listOf("Host" to "127.0.0.1:40001", "Cookie" to "hub_launch=$secret",
            "Origin" to "http://127.0.0.1:40001", "Referer" to "http://127.0.0.1:40002/home/x?y=1",
            "Accept-Encoding" to "gzip, br", "Connection" to "keep-alive", "Content-Length" to "3", "X-Hub" to "1"))
        assertEquals(listOf("Origin" to "https://abcdefghijklmnopqrstuvwxyz.s1.example.test",
            "Referer" to "https://abcdefghijklmnopqrstuvwxyz-f.s1.example.test/home/x?y=1", "X-Hub" to "1"), up)
    }

    @Test
    fun theWebViewSeesTheProxysAddressesAndNoCookieOfTheHub() {
        val down = r.downstreamHeaders(listOf("Set-Cookie" to "hub_pass=1; HttpOnly", "Content-Length" to "10",
            "Location" to "https://abcdefghijklmnopqrstuvwxyz-f.s1.example.test/home/x/a.png",
            "Content-Type" to "text/html", "Transfer-Encoding" to "chunked"))
        assertEquals(listOf("Location" to "http://127.0.0.1:40002/home/x/a.png", "Content-Type" to "text/html"), down)
        // only a whole origin is swapped
        assertEquals("https://abcdefghijklmnopqrstuvwxyz.s1.example.test.evil.example/",
            r.toLocal("https://abcdefghijklmnopqrstuvwxyz.s1.example.test.evil.example/"))
        assertEquals("http://127.0.0.1:40001#/s/maps", r.toLocal("https://abcdefghijklmnopqrstuvwxyz.s1.example.test#/s/maps"))
    }

    @Test
    fun thePagesPolicyOnItsTopDocumentEnforcedOnlyWithTheHubsHashes() {
        val html = listOf("Content-Type" to "text/html; charset=utf-8")
        val only = r.withPolicy(html, 40001, "document")
        assertEquals("Content-Security-Policy-Report-Only", only.last().first)
        assertTrue(only.last().second.contains("connect-src 'self' http://127.0.0.1:40002"))
        val hash = "'sha256-" + "A".repeat(43) + "='"
        val enforced = r.withPolicy(html + ("X-Hub-Script-Hashes" to "$hash 'unsafe-inline' bogus"), 40001, "document")
        assertEquals("Content-Security-Policy", enforced.last().first)
        assertTrue(enforced.last().second.contains("script-src 'self' $hash;"))
        assertFalse(enforced.last().second.contains("bogus"))
        assertEquals(html, r.withPolicy(html, 40002, "document"))     // Files: its own documents, not the page
        assertEquals(html, r.withPolicy(html, 40001, "iframe"))
        assertEquals(listOf("Content-Type" to "application/json"), r.withPolicy(listOf("Content-Type" to "application/json"), 40001, "document"))
    }

    @Test
    fun requestsAreReadAsTheyComeChunkedOrNotAndNothingElse() {
        val raw = "POST /api/x?a=1 HTTP/1.1\r\nHost: 127.0.0.1:40001\r\nContent-Length: 3\r\n\r\nabc" +
            "PUT /b HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nhi\r\n1;x=y\r\n!\r\n0\r\n\r\n"
        val input = ByteArrayInputStream(raw.toByteArray())
        val a = Http.read(input)!!
        assertEquals("POST", a.method); assertEquals("/api/x?a=1", a.target); assertEquals("abc", String(a.body!!))
        val b = Http.read(input)!!
        assertEquals("hi!", String(b.body!!))
        assertNull(Http.read(input))
        for (bad in listOf("GET http://example.test/ HTTP/1.1\r\n\r\n", "CONNECT example.test:443 HTTP/1.1\r\n\r\n",
            "GET / HTTP/1.1\r\nBad Header\r\n\r\n", "GET / HTTP/1.1\r\nContent-Length: -1\r\n\r\n", "GET /\r\n\r\n")) {
            try {
                Http.read(ByteArrayInputStream(bad.toByteArray()))
                throw AssertionError("read: $bad")
            } catch (e: BadRequest) { /* refused */ }
        }
    }
}
