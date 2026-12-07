package com.icons8.hub.mobile.proxy

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream

/** One HTTP/1.1 request as the WebView sent it to the loopback proxy: a request line, headers, a body. */
class Request(val method: String, val target: String, val headers: List<Pair<String, String>>, val body: ByteArray?) {
    fun header(name: String): String? = headers.firstOrNull { it.first.equals(name, true) }?.second
    val keepAlive get() = !(header("Connection")?.contains("close", true) ?: false)
}

class BadRequest(message: String) : IOException(message)

/** The plain HTTP/1.1 the WebView speaks to 127.0.0.1: read a request, write a response — no more than that needs. */
object Http {
    const val MAX_HEAD = 64 * 1024
    const val MAX_BODY = 512L * 1024 * 1024   // the hub's own upload limit is lower; this only stops a runaway client
    private val TOKEN = Regex("^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")

    /** The next request on a kept-alive connection, or null when the client closed it before a new one. */
    fun read(input: InputStream): Request? {
        val head = readHead(input) ?: return null
        val lines = head.split("\r\n")
        val parts = lines[0].split(" ")
        if (parts.size != 3 || !TOKEN.matches(parts[0]) || !parts[2].startsWith("HTTP/1.")) throw BadRequest("request line")
        val target = parts[1]
        if (!target.startsWith("/")) throw BadRequest("target")   // origin-form only: no absolute URLs, no CONNECT
        val headers = ArrayList<Pair<String, String>>()
        for (line in lines.drop(1)) {
            if (line.isEmpty()) continue
            val i = line.indexOf(':')
            if (i <= 0 || !TOKEN.matches(line.substring(0, i))) throw BadRequest("header")
            headers += line.substring(0, i) to line.substring(i + 1).trim()
        }
        val r = Request(parts[0], target, headers, null)
        val chunked = r.header("Transfer-Encoding")?.contains("chunked", true) == true
        val length = r.header("Content-Length")
        val body = when {
            chunked -> readChunked(input)
            length != null -> {
                val n = length.toLongOrNull() ?: throw BadRequest("length")
                if (n < 0 || n > MAX_BODY) throw BadRequest("length")
                readExactly(input, n.toInt())
            }
            else -> null
        }
        return Request(parts[0], target, headers, body)
    }

    private fun readHead(input: InputStream): String? {
        val buf = ByteArrayOutputStream()
        var state = 0
        while (true) {
            val b = input.read()
            if (b < 0) {
                if (buf.size() == 0) return null
                throw BadRequest("eof in head")
            }
            buf.write(b)
            if (buf.size() > MAX_HEAD) throw BadRequest("head too long")
            state = when {
                state == 0 && b == '\r'.code -> 1
                state == 1 && b == '\n'.code -> 2
                state == 2 && b == '\r'.code -> 3
                state == 3 && b == '\n'.code -> return String(buf.toByteArray(), Charsets.ISO_8859_1).removeSuffix("\r\n\r\n")
                b == '\r'.code -> 1
                else -> 0
            }
        }
    }

    private fun readExactly(input: InputStream, n: Int): ByteArray {
        val out = ByteArray(n)
        var got = 0
        while (got < n) {
            val k = input.read(out, got, n - got)
            if (k < 0) throw BadRequest("eof in body")
            got += k
        }
        return out
    }

    private fun readLine(input: InputStream): String {
        val b = StringBuilder()
        while (true) {
            val c = input.read()
            if (c < 0) throw BadRequest("eof in chunk")
            if (c == '\n'.code) return b.toString().trimEnd('\r')
            b.append(c.toChar())
            if (b.length > 1024) throw BadRequest("chunk line")
        }
    }

    private fun readChunked(input: InputStream): ByteArray {
        val out = ByteArrayOutputStream()
        while (true) {
            val size = readLine(input).substringBefore(';').trim().toIntOrNull(16) ?: throw BadRequest("chunk size")
            if (size == 0) {
                while (readLine(input).isNotEmpty()) { /* trailers */ }
                return out.toByteArray()
            }
            if (out.size() + size > MAX_BODY) throw BadRequest("body too long")
            out.write(readExactly(input, size))
            readLine(input)
        }
    }

    fun writeHead(out: OutputStream, status: Int, reason: String, headers: List<Pair<String, String>>) {
        val sb = StringBuilder("HTTP/1.1 ").append(status).append(' ').append(reason.ifEmpty { "-" }).append("\r\n")
        for ((k, v) in headers) {
            if (k.contains('\r') || k.contains('\n') || v.contains('\r') || v.contains('\n')) continue
            sb.append(k).append(": ").append(v).append("\r\n")
        }
        sb.append("\r\n")
        out.write(sb.toString().toByteArray(Charsets.ISO_8859_1))
    }

    /** A short answer of the proxy itself (403, 502…), no body unless given. */
    fun writeSimple(out: OutputStream, status: Int, reason: String, body: ByteArray = ByteArray(0), type: String? = null,
                    keepAlive: Boolean = false) {
        val h = mutableListOf("Content-Length" to body.size.toString(), "Cache-Control" to "no-store")
        if (type != null) h += "Content-Type" to type
        h += "Connection" to if (keepAlive) "keep-alive" else "close"
        writeHead(out, status, reason, h)
        out.write(body)
        out.flush()
    }

    /** A streamed body in chunks: flushed on every piece, so EventSource sees each event as the hub sends it. */
    fun copyChunked(input: InputStream, out: OutputStream) {
        val buf = ByteArray(16 * 1024)
        while (true) {
            val n = input.read(buf)
            if (n < 0) break
            if (n == 0) continue
            out.write((Integer.toHexString(n) + "\r\n").toByteArray())
            out.write(buf, 0, n)
            out.write("\r\n".toByteArray())
            out.flush()
        }
        out.write("0\r\n\r\n".toByteArray())
        out.flush()
    }
}
