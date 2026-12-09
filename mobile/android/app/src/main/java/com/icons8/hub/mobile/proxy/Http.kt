package com.icons8.hub.mobile.proxy

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream

/**
 * One HTTP/1.1 request as the WebView sent it to the loopback proxy: a request line, headers, a body. A small body is
 * read whole ([body]); a big one (a video, a long recording) is not: [stream] is what is left of it on the connection and
 * [streamLength] its length, so that it goes to the hub as it comes and never sits in memory.
 */
class Request(val method: String, val target: String, val headers: List<Pair<String, String>>, val body: ByteArray?,
              val stream: BoundedInput? = null) {
    fun header(name: String): String? = headers.firstOrNull { it.first.equals(name, true) }?.second
    val keepAlive get() = !(header("Connection")?.contains("close", true) ?: false)
}

open class BadRequest(message: String) : IOException(message)

/** A request the proxy will not carry: its body is over what it can hold or pass (answered 413). */
class TooLarge(message: String) : BadRequest(message)

/** The next [length] bytes of a connection, no more: a big request body passed on as it is read. */
class BoundedInput(private val source: InputStream, val length: Long) : InputStream() {
    var remaining = length
        private set

    override fun read(): Int {
        if (remaining <= 0) return -1
        val b = source.read()
        if (b >= 0) remaining -= 1
        return b
    }

    override fun read(b: ByteArray, off: Int, len: Int): Int {
        if (remaining <= 0) return -1
        val k = source.read(b, off, minOf(len.toLong(), remaining).toInt())
        if (k > 0) remaining -= k
        return k
    }
}

/** The plain HTTP/1.1 the WebView speaks to 127.0.0.1: read a request, write a response — no more than that needs. */
object Http {
    const val MAX_HEAD = 64 * 1024
    const val MAX_BODY = 4L * 1024 * 1024 * 1024   // what is passed on: the hub's own upload limit (up to 2 GB) answers first
    const val STREAM_FROM = 4L * 1024 * 1024        // a body over this goes through as it is read, not held
    const val MAX_BUFFERED = 32L * 1024 * 1024      // a chunked body has no length to decide by: held up to this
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
        var body: ByteArray? = null
        var stream: BoundedInput? = null
        when {
            chunked -> body = readChunked(input)
            length != null -> {
                val n = length.toLongOrNull() ?: throw BadRequest("length")
                if (n < 0) throw BadRequest("length")
                if (n > MAX_BODY) throw TooLarge("length")
                if (n > STREAM_FROM) stream = BoundedInput(input, n) else body = readExactly(input, n.toInt())
            }
        }
        return Request(parts[0], target, headers, body, stream)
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
            if (out.size().toLong() + size > MAX_BUFFERED) throw TooLarge("chunked body too long")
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
