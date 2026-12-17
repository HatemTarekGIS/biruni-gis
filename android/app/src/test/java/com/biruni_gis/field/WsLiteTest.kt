package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.EOFException
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.X509Certificate
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.TrustManagerFactory

/** A throw-away certificate for localhost (SAN: localhost, *.wild.test) and the contexts built from it. Test only. */
object TestTls {
    private val ks: KeyStore by lazy {
        val k = KeyStore.getInstance("PKCS12")
        TestTls::class.java.getResourceAsStream("/vt-test.p12")!!.use { k.load(it, "changeit".toCharArray()) }
        k
    }
    val cert: X509Certificate by lazy { ks.getCertificate(ks.aliases().nextElement()) as X509Certificate }

    fun server(): SSLContext {
        val kmf = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm())
        kmf.init(ks, "changeit".toCharArray())
        return SSLContext.getInstance("TLS").also { it.init(kmf.keyManagers, null, null) }
    }

    /** A client factory that trusts only this certificate. */
    fun client(): SSLSocketFactory {
        val t = KeyStore.getInstance("PKCS12")
        t.load(null)
        t.setCertificateEntry("test", cert)
        val tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        tmf.init(t)
        return SSLContext.getInstance("TLS").also { it.init(null, tmf.trustManagers, null) }.socketFactory
    }
}

/** One connection of a scripted WebSocket server over TLS. */
class WsConn(val inp: InputStream, val out: OutputStream) {
    var head = ""
    private var key = ""

    fun readHead() {
        val b = ByteArrayOutputStream()
        var last = 0
        while (true) {
            val c = inp.read()
            if (c < 0) throw EOFException()
            b.write(c)
            last = (last shl 8) or c
            if (last == 0x0d0a0d0a) break
        }
        head = String(b.toByteArray(), Charsets.ISO_8859_1)
        key = Regex("(?i)sec-websocket-key: (.*)\r\n").find(head)!!.groupValues[1].trim()
    }

    fun header(name: String): String? = Regex("(?i)\r\n$name: (.*)\r\n").find(head)?.groupValues?.get(1)?.trim()
    val requestLine: String get() = head.substringBefore("\r\n")

    fun handshake(status: String = "101 Switching Protocols", accept: String? = null, extra: String = "") {
        val a = accept ?: java.util.Base64.getEncoder().encodeToString(
            MessageDigest.getInstance("SHA-1").digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").toByteArray()))
        out.write(("HTTP/1.1 $status\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: $a\r\n$extra\r\n").toByteArray())
        out.flush()
    }

    fun frame(op: Int, payload: ByteArray, fin: Boolean = true, rsv: Int = 0, masked: Boolean = false) {
        val b = ByteArrayOutputStream()
        b.write((if (fin) 0x80 else 0) or rsv or op)
        val m = if (masked) 0x80 else 0
        when {
            payload.size < 126 -> b.write(m or payload.size)
            payload.size < 65536 -> { b.write(m or 126); b.write(payload.size ushr 8); b.write(payload.size and 255) }
            else -> { b.write(m or 127); for (i in 7 downTo 0) b.write(((payload.size.toLong() ushr (8 * i)) and 255).toInt()) }
        }
        if (masked) { b.write(byteArrayOf(1, 2, 3, 4)); b.write(ByteArray(payload.size) { (payload[it].toInt() xor (it % 4 + 1)).toByte() }) } else b.write(payload)
        out.write(b.toByteArray())
        out.flush()
    }

    fun text(s: String) = frame(1, s.toByteArray())

    /** A frame the client sent: its opcode and unmasked payload; fails when the client did not mask it. */
    fun readFrame(): Pair<Int, ByteArray> {
        val b0 = inp.read()
        val b1 = inp.read()
        if (b0 < 0 || b1 < 0) throw EOFException()
        check(b1 and 0x80 != 0) { "client frame not masked" }
        var len = (b1 and 0x7f).toLong()
        if (len == 126L) len = ((inp.read() shl 8) or inp.read()).toLong()
        else if (len == 127L) { len = 0; repeat(8) { len = (len shl 8) or inp.read().toLong() } }
        val mask = ByteArray(4).also { var o = 0; while (o < 4) o += inp.read(it, o, 4 - o) }
        val p = ByteArray(len.toInt())
        var o = 0
        while (o < p.size) { val n = inp.read(p, o, p.size - o); if (n < 0) throw EOFException(); o += n }
        for (i in p.indices) p[i] = (p[i].toInt() xor mask[i and 3].toInt()).toByte()
        return (b0 and 0x0f) to p
    }
}

class MiniWsServer(private val behave: (WsConn) -> Unit) : AutoCloseable {
    private val ss: ServerSocket = TestTls.server().serverSocketFactory.createServerSocket(0, 2, InetAddress.getByName("127.0.0.1"))
    val port: Int get() = ss.localPort
    @Volatile var error: Throwable? = null
    @Volatile var seenHead = ""
    private val t = Thread {
        try {
            (ss as SSLServerSocket)
            ss.accept().use { s ->
                s.soTimeout = 10_000
                val c = WsConn(s.getInputStream(), s.getOutputStream())
                c.readHead()
                seenHead = c.head
                behave(c)
            }
        } catch (e: Throwable) {
            error = e
        }
    }.also { it.isDaemon = true; it.start() }

    fun join() { t.join(10_000) }
    override fun close() { try { ss.close() } catch (e: Exception) {} }
}

class WsLiteTest {
    private val tls = TestTls.client()
    private fun open(s: MiniWsServer, host: String = "localhost", ssl: SSLSocketFactory? = tls, path: String = "/r/biruni0123") =
        WsLite.open(host, s.port, path, "https://photos.biruni-gis.com", ssl, connectMs = 3000, readMs = 3000)

    @Test(timeout = 20000) fun hostCheckRules() {
        val c = TestTls.cert
        assertTrue(HostCheck.matches("localhost", c))
        assertTrue(HostCheck.matches("LocalHost", c))
        assertTrue(HostCheck.matches("a.wild.test", c))
        assertFalse(HostCheck.matches("a.b.wild.test", c))     // one label only
        assertFalse(HostCheck.matches("wild.test", c))
        assertFalse(HostCheck.matches("evil.test", c))
        assertFalse(HostCheck.matches("localhost.", c))
        assertFalse(HostCheck.matches("127.0.0.1", c))
        assertFalse(HostCheck.matches("::1", c))
        assertFalse(HostCheck.matches("", c))
        assertFalse(HostCheck.matches("xwild.test", c))
    }

    @Test(timeout = 20000) fun handshakeSendsPathOriginAndMaskedFramesAndReadsAnAnswer() {
        MiniWsServer { c ->
            c.handshake()
            val (op, p) = c.readFrame()
            assertEquals(1, op)
            c.text("echo:" + String(p))
        }.use { s ->
            open(s).use { ws ->
                ws.sendText("hello مرحبا")
                assertEquals("echo:hello مرحبا", ws.receiveText(5000))
            }
            s.join()
            assertNull(s.error)
            assertEquals("GET /r/biruni0123 HTTP/1.1", s.seenHead.substringBefore("\r\n"))
            assertTrue(s.seenHead.contains("\r\nOrigin: https://photos.biruni-gis.com\r\n"))
            assertTrue(s.seenHead.contains("\r\nHost: localhost:${s.port}\r\n"))
            assertTrue(s.seenHead.contains("\r\nSec-WebSocket-Version: 13\r\n"))
        }
    }

    @Test(timeout = 20000) fun aLargeFrameIsMaskedAndLengthCoded() {
        val big = "x".repeat(70_000)
        MiniWsServer { c ->
            c.handshake()
            val (_, p) = c.readFrame()
            c.text(p.size.toString())
        }.use { s ->
            open(s).use { ws ->
                ws.sendText(big)
                assertEquals("70000", ws.receiveText(5000))
            }
            assertNull(s.error)
        }
    }

    @Test(timeout = 20000) fun fragmentsAreJoinedAndAPingIsAnsweredInBetween() {
        MiniWsServer { c ->
            c.handshake()
            c.frame(1, "abc".toByteArray(), fin = false)
            c.frame(9, "p".toByteArray())
            c.frame(0, "def".toByteArray(), fin = true)
            val (op, p) = c.readFrame()                       // the pong
            assertEquals(10, op)
            assertEquals("p", String(p))
        }.use { s ->
            open(s).use { ws -> assertEquals("abcdef", ws.receiveText(5000)) }
            s.join()
            assertNull(s.error)
        }
    }

    @Test(timeout = 20000) fun silenceEndsWithNullWhenTheWaitIsOver() {
        MiniWsServer { c -> c.handshake(); Thread.sleep(2000) }.use { s ->
            open(s).use { ws ->
                val t0 = System.nanoTime()
                assertNull(ws.receiveText(400))
                val ms = (System.nanoTime() - t0) / 1_000_000
                assertTrue("$ms", ms in 300..1500)
            }
        }
    }

    private fun refused(script: (WsConn) -> Unit, expect: Class<out Exception> = IOException::class.java) {
        MiniWsServer { c -> c.handshake(); script(c); Thread.sleep(300) }.use { s ->
            open(s).use { ws ->
                try {
                    ws.receiveText(3000)
                    fail("accepted")
                } catch (e: IOException) {
                    assertTrue(expect.isInstance(e))
                    assertNull(e.cause)
                }
            }
        }
    }

    @Test(timeout = 20000) fun anOversizedMessageIsRefusedBeforeItIsRead() = refused({ c ->
        // only the header of a 300 KB frame: the client must not wait for (or allocate) the body
        c.out.write(byteArrayOf(0x81.toByte(), 127, 0, 0, 0, 0, 0, 4, 0x93.toByte(), 0xe0.toByte())); c.out.flush()
    })

    @Test(timeout = 20000) fun fragmentsThatAddUpToTooMuchAreRefused() = refused({ c ->
        repeat(3) { c.frame(if (it == 0) 1 else 0, ByteArray(100_000) { 'a'.code.toByte() }, fin = false) }
    })

    @Test(timeout = 20000) fun aMaskedFrameFromTheServerIsRefused() = refused({ c -> c.frame(1, "x".toByteArray(), masked = true) })
    @Test(timeout = 20000) fun reservedBitsAreRefused() = refused({ c -> c.frame(1, "x".toByteArray(), rsv = 0x40) })
    @Test(timeout = 20000) fun aLongControlFrameIsRefused() = refused({ c -> c.frame(9, ByteArray(126)) })
    @Test(timeout = 20000) fun aFragmentedControlFrameIsRefused() = refused({ c -> c.frame(9, ByteArray(2), fin = false) })
    @Test(timeout = 20000) fun anUnknownOpcodeIsRefused() = refused({ c -> c.frame(3, ByteArray(2)) })
    @Test(timeout = 20000) fun aContinuationWithoutAStartIsRefused() = refused({ c -> c.frame(0, "x".toByteArray()) })
    @Test(timeout = 20000) fun invalidUtf8IsRefused() = refused({ c -> c.frame(1, byteArrayOf(0xc3.toByte(), 0x28)) })

    @Test(timeout = 20000) fun aCloseFrameEndsTheConversationAndIsAnswered() {
        MiniWsServer { c ->
            c.handshake()
            c.frame(8, byteArrayOf(0x03, 0xe8.toByte()))
            val (op, _) = c.readFrame()
            assertEquals(8, op)
        }.use { s ->
            open(s).use { ws ->
                try { ws.receiveText(3000); fail() } catch (e: EOFException) { assertNull(e.cause) }
            }
            s.join()
            assertNull(s.error)
        }
    }

    @Test(timeout = 20000) fun binaryFramesAreSkipped() {
        MiniWsServer { c -> c.handshake(); c.frame(2, byteArrayOf(1, 2)); c.text("after") }.use { s ->
            open(s).use { ws -> assertEquals("after", ws.receiveText(3000)) }
        }
    }

    private fun badHandshake(status: String = "101 Switching Protocols", accept: String? = null, extra: String = "") {
        MiniWsServer { c -> c.handshake(status, accept, extra); Thread.sleep(300) }.use { s ->
            try {
                open(s).close()
                fail("accepted")
            } catch (e: IOException) {
                assertNull(e.cause)
                assertFalse(e.message!!.contains("localhost"))
            }
        }
    }

    @Test(timeout = 20000) fun aWrongAcceptKeyIsRefused() = badHandshake(accept = "AAAAAAAAAAAAAAAAAAAAAAAAAAA=")
    @Test(timeout = 20000) fun aNon101AnswerIsRefused() = badHandshake(status = "200 OK")
    @Test(timeout = 20000) fun anExtensionNobodyAskedForIsRefused() = badHandshake(extra = "Sec-WebSocket-Extensions: permessage-deflate\r\n")
    @Test(timeout = 20000) fun aProtocolNobodyAskedForIsRefused() = badHandshake(extra = "Sec-WebSocket-Protocol: chat\r\n")

    @Test(timeout = 20000) fun aServerThatNeverAnswersTheHandshakeTimesOut() {
        MiniWsServer { Thread.sleep(6000) }.use { s ->
            val t0 = System.nanoTime()
            try {
                WsLite.open("localhost", s.port, "/r/x", "https://photos.biruni-gis.com", tls, connectMs = 1000, readMs = 700)
                fail()
            } catch (e: IOException) {
                assertNull(e.cause)
            }
            assertTrue((System.nanoTime() - t0) / 1_000_000 < 4000)
        }
    }

    @Test(timeout = 20000) fun aHostNameThatIsNotInTheCertificateIsRefused() {
        MiniWsServer { c -> c.handshake() }.use { s ->
            try { open(s, host = "127.0.0.1").close(); fail("accepted") } catch (e: IOException) { assertNull(e.cause) }
        }
    }

    @Test(timeout = 20000) fun aCertificateTheSystemDoesNotTrustIsRefused() {
        MiniWsServer { c -> c.handshake() }.use { s ->
            try { open(s, ssl = null).close(); fail("accepted") } catch (e: IOException) { assertNull(e.cause) }
        }
    }

    @Test(timeout = 20000) fun nothingListeningIsAnIoError() {
        val port = ServerSocket(0).use { it.localPort }
        try { WsLite.open("localhost", port, "/r/x", "o", tls, connectMs = 1000, readMs = 1000); fail() } catch (e: IOException) { assertNull(e.cause) }
    }

    @Test(timeout = 20000) fun aTooBigSendIsRefused() {
        MiniWsServer { c -> c.handshake(); Thread.sleep(500) }.use { s ->
            open(s).use { ws ->
                try { ws.sendText("x".repeat(WsLite.MAX_SEND + 1)); fail() } catch (e: IOException) {}
            }
        }
    }

    // ---- the relay carrier

    @Test(timeout = 20000) fun theRelayCarrierConnectsToTheTopicSendsAndWaitsForTheAck() {
        val topic = "biruni" + "a".repeat(40)
        MiniWsServer { c ->
            c.handshake()
            val (_, p) = c.readFrame()
            c.text("noise")
            c.text("ack:" + String(p))
            Thread.sleep(200)
        }.use { s ->
            val seen = ArrayList<String>()
            val r = RelayCarrier(topic, "localhost", s.port, tls, 5000).exchange("SEALED-1") { seen.add(it); it.startsWith("ack:") }
            assertTrue(r)
            assertEquals(listOf("noise", "ack:SEALED-1"), seen)
            assertEquals("GET /r/$topic HTTP/1.1", s.seenHead.substringBefore("\r\n"))
            assertTrue(s.seenHead.contains("\r\nOrigin: ${Origins.ORIGIN}\r\n"))
        }
    }

    @Test(timeout = 20000) fun theRelayCarrierGivesUpAfterTheWaitButStillCountsAsReached() {
        MiniWsServer { c -> c.handshake(); c.readFrame(); Thread.sleep(2000) }.use { s ->
            var called = 0
            val t0 = System.nanoTime()
            assertTrue(RelayCarrier("biruni" + "b".repeat(40), "localhost", s.port, tls, 500).exchange("S") { called++; false })
            assertEquals(0, called)
            assertTrue((System.nanoTime() - t0) / 1_000_000 < 3000)
        }
    }

    @Test(timeout = 20000) fun theRelayCarrierFailsWhenTheServerDropsOrIsNotThere() {
        MiniWsServer { c -> c.handshake(); c.readFrame(); c.frame(8, byteArrayOf(3, 232.toByte())) }.use { s ->
            assertFalse(RelayCarrier("biruni" + "c".repeat(40), "localhost", s.port, tls, 3000).exchange("S") { false })
        }
        val port = ServerSocket(0).use { it.localPort }
        assertFalse(RelayCarrier("biruni" + "c".repeat(40), "localhost", port, tls, 500).exchange("S") { false })
    }

    @Test(timeout = 20000) fun theRelayCarrierIgnoresOverlongAnswers() {
        MiniWsServer { c -> c.handshake(); c.readFrame(); c.text("y".repeat(141_000)); c.text("ok"); Thread.sleep(200) }.use { s ->
            val seen = ArrayList<Int>()
            RelayCarrier("biruni" + "d".repeat(40), "localhost", s.port, tls, 3000).exchange("S") { seen.add(it.length); it == "ok" }
            assertEquals(listOf(2), seen)
        }
    }

    @Test fun theCertificateObjectIsAsExpected() {
        assertNotNull(TestTls.cert.subjectAlternativeNames)
    }
}
