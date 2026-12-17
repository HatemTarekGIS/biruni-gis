package com.biruni_gis.field

import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.EOFException
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.net.SocketTimeoutException
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.X509Certificate
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory

/** Does a server certificate name this host? Subject alternative DNS names only (no common-name fallback), one wildcard
 *  label at the front, never a wildcard over a top-level name. */
object HostCheck {
    fun matches(host: String, cert: X509Certificate): Boolean {
        val h = host.lowercase()
        if (h.isEmpty() || h.endsWith(".") || h.all { it.isDigit() || it == '.' || it == ':' }) return false   // no IP literals
        val names = try { cert.subjectAlternativeNames } catch (e: Exception) { null } ?: return false
        for (e in names) {
            if (e.size < 2 || e[0] != 2) continue
            val n = (e[1] as? String)?.lowercase() ?: continue
            if (n == h) return true
            if (n.startsWith("*.") && n.indexOf('.', 2) > 0) {
                val dot = h.indexOf('.')
                if (dot > 0 && h.substring(dot) == n.substring(1)) return true
            }
        }
        return false
    }
}

/**
 * A minimal RFC 6455 client over TLS for the one thing the app needs: connect to our own relay, send one text frame,
 * read text frames for a short while, close. No extensions, no sub-protocols, no proxies, no redirects.
 * The certificate chain is checked by the system trust store, the host name twice (the TLS layer and HostCheck).
 * Limits: a message of at most 256 KB (assembled from fragments), control frames of at most 125 bytes, no reserved bits,
 * no masked frame from the server, every wait bounded by a timeout. Nothing read here goes into a log or an exception text.
 */
class WsLite private constructor(private val sock: Socket, private val inp: InputStream, private val out: OutputStream) : Closeable {
    private val rnd = SecureRandom()
    private var closed = false

    fun sendText(s: String) {
        val b = s.toByteArray(Charsets.UTF_8)
        if (b.size > MAX_SEND) throw IOException("too big")
        writeFrame(OP_TEXT, b)
    }

    /** The next text message, or null when `waitMs` ran out. Pings are answered; anything else odd ends it with an IOException. */
    fun receiveText(waitMs: Long): String? {
        val end = System.nanoTime() + waitMs * 1_000_000L
        var frag: ByteArrayOutputStream? = null
        while (true) {
            val left = (end - System.nanoTime()) / 1_000_000L
            if (left <= 0) return null
            sock.soTimeout = minOf(left, READ_MS).toInt().coerceAtLeast(1)
            val b0: Int
            try {
                b0 = inp.read()
            } catch (e: SocketTimeoutException) {
                continue
            }
            if (b0 < 0) throw EOFException("closed")
            val b1 = inp.read()
            if (b1 < 0) throw EOFException("closed")
            val fin = b0 and 0x80 != 0
            val op = b0 and 0x0f
            if (b0 and 0x70 != 0) throw IOException("reserved bits")
            if (b1 and 0x80 != 0) throw IOException("masked frame from the server")
            var len = (b1 and 0x7f).toLong()
            if (len == 126L) len = (readByte().toLong() shl 8) or readByte().toLong()
            else if (len == 127L) {
                len = 0
                for (i in 0 until 8) len = (len shl 8) or readByte().toLong()
                if (len < 0) throw IOException("length")
            }
            if (op >= 8 && (!fin || len > 125)) throw IOException("control frame")
            if (len > MAX_MSG) throw IOException("too big")
            val payload = ByteArray(len.toInt())
            readFully(payload)
            when (op) {
                OP_CONT, OP_TEXT -> {
                    if (op == OP_TEXT) {
                        if (frag != null) throw IOException("fragment order")
                        frag = ByteArrayOutputStream()
                    } else if (frag == null) {
                        throw IOException("fragment order")
                    }
                    val f = frag!!
                    if (f.size() + payload.size > MAX_MSG) throw IOException("too big")
                    f.write(payload)
                    if (fin) {
                        val dec = Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                            .onUnmappableCharacter(CodingErrorAction.REPORT)
                        return try { dec.decode(ByteBuffer.wrap(f.toByteArray())).toString() } catch (e: Exception) { throw IOException("text") }
                    }
                }
                OP_BIN -> { if (frag != null) throw IOException("fragment order") }   // the relay sends none: skipped
                OP_PING -> writeFrame(OP_PONG, payload)
                OP_PONG -> {}
                OP_CLOSE -> {
                    try { writeFrame(OP_CLOSE, payload.copyOfRange(0, minOf(2, payload.size))) } catch (e: Exception) {}
                    throw EOFException("closed")
                }
                else -> throw IOException("opcode")
            }
        }
    }

    private fun readByte(): Int {
        val b = inp.read()
        if (b < 0) throw EOFException("closed")
        return b
    }

    private fun readFully(b: ByteArray) {
        var o = 0
        while (o < b.size) {
            val n = inp.read(b, o, b.size - o)
            if (n < 0) throw EOFException("closed")
            o += n
        }
    }

    @Synchronized
    private fun writeFrame(op: Int, payload: ByteArray) {
        val head = ByteArrayOutputStream(14)
        head.write(0x80 or op)
        when {
            payload.size < 126 -> head.write(0x80 or payload.size)
            payload.size < 65536 -> { head.write(0x80 or 126); head.write(payload.size ushr 8); head.write(payload.size and 0xff) }
            else -> { head.write(0x80 or 127); for (i in 7 downTo 0) head.write(((payload.size.toLong() ushr (8 * i)) and 0xff).toInt()) }
        }
        val mask = ByteArray(4).also { rnd.nextBytes(it) }
        head.write(mask)
        val body = ByteArray(payload.size) { (payload[it].toInt() xor mask[it and 3].toInt()).toByte() }
        out.write(head.toByteArray() + body)
        out.flush()
    }

    override fun close() {
        if (!closed) {
            closed = true
            try { writeFrame(OP_CLOSE, byteArrayOf(0x03, 0xe8.toByte())) } catch (e: Exception) {}
            try { sock.close() } catch (e: Exception) {}
        }
    }

    companion object {
        const val OP_CONT = 0
        const val OP_TEXT = 1
        const val OP_BIN = 2
        const val OP_CLOSE = 8
        const val OP_PING = 9
        const val OP_PONG = 10
        const val MAX_MSG = 256 * 1024
        const val MAX_SEND = 128 * 1024
        const val READ_MS = 15_000L
        private const val GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        private const val MAX_HEAD = 8192

        /** Connects over TLS and does the opening handshake. `ssl`: tests only (the real code uses the system's). */
        fun open(host: String, port: Int, path: String, origin: String, ssl: SSLSocketFactory? = null,
                 connectMs: Int = 15_000, readMs: Int = 15_000): WsLite {
            val raw = Socket()
            var tls: SSLSocket? = null
            try {
                raw.connect(InetSocketAddress(host, port), connectMs)
                raw.soTimeout = readMs
                val f = ssl ?: (SSLSocketFactory.getDefault() as SSLSocketFactory)
                tls = f.createSocket(raw, host, port, true) as SSLSocket
                val p = tls.sslParameters
                p.endpointIdentificationAlgorithm = "HTTPS"
                tls.sslParameters = p
                tls.soTimeout = readMs
                tls.startHandshake()
                val cert = tls.session.peerCertificates.firstOrNull() as? X509Certificate
                if (cert == null || !HostCheck.matches(host, cert)) throw IOException("certificate")
                val inp = BufferedInputStream(tls.inputStream, 8192)
                val out = tls.outputStream
                val key = java.util.Base64.getEncoder().encodeToString(NativeCrypto.randomBytes(16))
                val hostHdr = if (port == 443) host else "$host:$port"
                val req = "GET $path HTTP/1.1\r\nHost: $hostHdr\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n" +
                    "Sec-WebSocket-Key: $key\r\nSec-WebSocket-Version: 13\r\nOrigin: $origin\r\n\r\n"
                out.write(req.toByteArray(Charsets.US_ASCII))
                out.flush()
                val head = readHead(inp)
                val lines = head.split("\r\n")
                if (!lines[0].startsWith("HTTP/1.1 101")) throw IOException("handshake")
                val h = HashMap<String, String>()
                for (l in lines.drop(1)) {
                    val i = l.indexOf(':')
                    if (i > 0) h[l.substring(0, i).trim().lowercase()] = l.substring(i + 1).trim()
                }
                val accept = java.util.Base64.getEncoder().encodeToString(
                    MessageDigest.getInstance("SHA-1").digest((key + GUID).toByteArray(Charsets.US_ASCII)))
                if (h["upgrade"]?.lowercase() != "websocket" || h["connection"]?.lowercase()?.contains("upgrade") != true ||
                    h["sec-websocket-accept"] != accept || h.containsKey("sec-websocket-extensions") ||
                    h.containsKey("sec-websocket-protocol")) throw IOException("handshake")
                return WsLite(tls, inp, out)
            } catch (e: Exception) {
                try { (tls ?: raw).close() } catch (x: Exception) {}
                // the cause is never passed on: it can name hosts or certificates, nothing the caller needs
                throw if (e is SocketTimeoutException) SocketTimeoutException("timeout") else IOException("connect")
            }
        }

        private fun readHead(inp: InputStream): String {
            val b = ByteArrayOutputStream()
            var last4 = 0
            while (true) {
                val c = inp.read()
                if (c < 0) throw EOFException("closed")
                b.write(c)
                if (b.size() > MAX_HEAD) throw IOException("handshake")
                last4 = (last4 shl 8) or c
                if (last4 == 0x0d0a0d0a) break
            }
            return String(b.toByteArray(), Charsets.ISO_8859_1).removeSuffix("\r\n\r\n")
        }
    }
}
