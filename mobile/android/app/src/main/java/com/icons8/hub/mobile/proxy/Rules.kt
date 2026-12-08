package com.icons8.hub.mobile.proxy

import java.security.MessageDigest

/**
 * What the proxy decides about a request and a response, as pure functions (JVM tests check them without sockets):
 * who may come in, which headers pass each way, how the hub's addresses turn into the proxy's, and the page's content
 * policy — the same one the Mac window sets (desktop/src/csp.mjs).
 */
class Rules(
    val webPort: Int,
    val filesPort: Int,
    val hubWeb: String,     // "https://<route>.<s>[:port]"
    val hubFiles: String,   // "https://<route>-f.<s>[:port]"
    private val secret: String,
) {
    val localWeb = "http://127.0.0.1:$webPort"
    val localFiles = "http://127.0.0.1:$filesPort"

    /** The launch secret's cookie must be there and the Host must be this very port: else 403, the hub never asked. */
    fun admitted(port: Int, host: String?, cookie: String?): Boolean {
        if (host != "127.0.0.1:$port") return false
        val got = cookie?.split(';')?.map { it.trim() }?.firstOrNull { it.startsWith("$COOKIE=") }?.substringAfter('=')
            ?: return false
        return MessageDigest.isEqual(got.toByteArray(), secret.toByteArray())
    }

    /** The request's headers as they go to the hub: no hop-by-hop, no cookie of the WebView, Origin/Referer the hub's. */
    fun upstreamHeaders(headers: List<Pair<String, String>>): List<Pair<String, String>> =
        headers.filter { (k, _) -> k.lowercase() !in DROP_UP }.map { (k, v) ->
            when (k.lowercase()) {
                "origin", "referer" -> k to toHub(v)
                else -> k to v
            }
        }

    /** The response's headers as they go to the WebView: no Set-Cookie (the jar has it), no length, Location local. */
    fun downstreamHeaders(headers: List<Pair<String, String>>): List<Pair<String, String>> =
        headers.filter { (k, _) -> k.lowercase() !in DROP_DOWN }.map { (k, v) ->
            if (k.equals("Location", true) || k.equals("Content-Location", true)) k to toLocal(v) else k to v
        }

    fun toHub(v: String) = swap(v, localWeb, hubWeb).let { swap(it, localFiles, hubFiles) }
    fun toLocal(v: String) = swap(v, hubWeb, localWeb).let { swap(it, hubFiles, localFiles) }

    // an origin at the start of a URL, only as a whole origin (not "…:8787.evil.example")
    private fun swap(v: String, from: String, to: String): String =
        if (v == from || v.startsWith("$from/") || v.startsWith("$from?") || v.startsWith("$from#")) to + v.substring(from.length) else v

    /**
     * The page's policy on its top document (Sec-Fetch-Dest: document, text/html, from the page's port): enforced when
     * the hub names the hashes of its inline scripts, report-only otherwise (enforced, it would block the page's own
     * import map) — as the Mac does.
     */
    fun withPolicy(headers: List<Pair<String, String>>, port: Int, dest: String?): List<Pair<String, String>> {
        val type = headers.firstOrNull { it.first.equals("Content-Type", true) }?.second ?: ""
        if (port != webPort || dest != "document" || !type.startsWith("text/html")) return headers
        val named = headers.filter { it.first.equals(HASHES_HEADER, true) }.joinToString(" ") { it.second }
        val inline = named.split(Regex("\\s+")).filter { HASH.matches(it) }.distinct().take(64)
        val name = if (named.isNotEmpty()) "Content-Security-Policy" else "Content-Security-Policy-Report-Only"
        return headers + (name to policy(inline))
    }

    fun policy(inline: List<String>) = listOf(
        "default-src 'self'",
        (listOf("script-src 'self'") + inline).joinToString(" "),
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob: https: $localFiles",
        "media-src 'self' blob: data: $localFiles",
        "connect-src 'self' $localFiles",
        "font-src 'self' data:",
        "frame-src 'self' $localFiles",
        "worker-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'self'",
        "report-uri $REPORT",
    ).joinToString("; ")

    companion object {
        const val COOKIE = "hub_launch"
        const val REPORT = "/api/app/csp"
        const val HASHES_HEADER = "X-Hub-Script-Hashes"
        private val HASH = Regex("^'sha256-[A-Za-z0-9+/]{43}='$")
        private val HOP = setOf("connection", "keep-alive", "proxy-connection", "proxy-authorization", "proxy-authenticate",
            "te", "trailer", "transfer-encoding", "upgrade")
        val DROP_UP = HOP + setOf("host", "cookie", "accept-encoding", "content-length")
        val DROP_DOWN = HOP + setOf("set-cookie", "set-cookie2", "content-length", "content-encoding")
        private val DIRECTIVE = Regex("^[a-z][a-z-]{0,39}$")

        /** What the system log gets of the page's CSP report: the directive it broke, never its addresses or samples
         * (a document's URL may carry a session, a sample — the page's text; the audit, 08.12). */
        fun cspCategory(body: ByteArray): String {
            val j = try { org.json.JSONTokener(String(body, Charsets.UTF_8)).nextValue() } catch (e: Exception) { null }
            val r = when (j) {
                is org.json.JSONObject -> j.optJSONObject("csp-report")
                is org.json.JSONArray -> j.optJSONObject(0)?.optJSONObject("body")
                else -> null
            }
            val d = r?.optString("effective-directive")?.ifEmpty { null } ?: r?.optString("effectiveDirective")?.ifEmpty { null }
                ?: r?.optString("violated-directive")?.substringBefore(' ')
            return d?.takeIf { DIRECTIVE.matches(it) } ?: "unknown"
        }
    }
}
