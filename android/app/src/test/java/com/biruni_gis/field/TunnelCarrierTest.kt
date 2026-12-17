package com.biruni_gis.field

import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpsConfigurator
import com.sun.net.httpserver.HttpsServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.InetAddress
import java.net.InetSocketAddress
import java.util.concurrent.CopyOnWriteArrayList

/** The tunnel carrier against a local HTTPS server (no real network is touched). */
class TunnelCarrierTest {
    private class Hit(val method: String, val path: String, val query: String?, val type: String?, val body: String)

    private val hits = CopyOnWriteArrayList<Hit>()
    private val others = CopyOnWriteArrayList<String>()
    @Volatile private var answer: (HttpExchange) -> Unit = { send(it, 200, """{"a":1,"m":[]}""") }

    private val server: HttpsServer = HttpsServer.create(InetSocketAddress(InetAddress.getByName("127.0.0.1"), 0), 4).also { s ->
        s.httpsConfigurator = HttpsConfigurator(TestTls.server())
        s.createContext("/x/") { e ->
            hits.add(Hit(e.requestMethod, e.requestURI.path, e.requestURI.rawQuery, e.requestHeaders.getFirst("Content-Type"),
                String(e.requestBody.readBytes(), Charsets.UTF_8)))
            answer(e)
        }
        s.createContext("/other") { e -> others.add(e.requestURI.path); send(e, 200, "x") }
        s.start()
    }
    private val port get() = server.address.port
    private val topic = "biruni" + "e".repeat(40)

    @After fun stop() { server.stop(0) }

    private fun send(e: HttpExchange, code: Int, body: String, headers: Map<String, String> = emptyMap()) {
        val b = body.toByteArray(Charsets.UTF_8)
        for ((k, v) in headers) e.responseHeaders.add(k, v)
        e.sendResponseHeaders(code, if (b.isEmpty()) -1 else b.size.toLong())
        if (b.isNotEmpty()) e.responseBody.use { it.write(b) } else e.close()
    }

    private fun carrier(name: String = "abc-def-123", host: String = "localhost", ssl: javax.net.ssl.SSLSocketFactory? = TestTls.client()) =
        TunnelCarrier(topic, name, { "https://$host:$port" }, ssl)

    @Test(timeout = 20000) fun postsTheSealedTextToTheTopicAndOffersEveryAnswer() {
        answer = { send(it, 200, """{"a":5,"m":["one","two","three"]}""") }
        val seen = ArrayList<String>()
        val c = carrier()
        assertTrue(c.exchange("SEALED") { seen.add(it); it == "two" })
        assertEquals(listOf("one", "two"), seen)                    // stops at the awaited one
        val h = hits[0]
        assertEquals("POST", h.method)
        assertEquals("/x/$topic", h.path)
        assertEquals("a=0", h.query)
        assertEquals("text/plain", h.type)
        assertEquals("SEALED", h.body)
        assertTrue(c.exchange("AGAIN") { false })
        assertEquals("a=5", hits[1].query)                          // the cursor moved on
    }

    @Test(timeout = 20000) fun theCursorOnlyMovesForward() {
        val c = carrier()
        answer = { send(it, 200, """{"a":9,"m":[]}""") }
        c.exchange("S") { false }
        answer = { send(it, 200, """{"a":3,"m":[]}""") }
        c.exchange("S") { false }
        c.exchange("S") { false }
        assertEquals("a=9", hits.last().query)
    }

    @Test(timeout = 20000) fun aRedirectIsNotFollowed() {
        answer = { send(it, 302, "moved", mapOf("Location" to "https://localhost:$port/other")) }
        assertFalse(carrier().exchange("S") { true })
        assertTrue(others.isEmpty())
    }

    @Test(timeout = 20000) fun aNon200AnswerIsAFailure() {
        for (code in listOf(204, 400, 403, 404, 429, 500)) {
            answer = { send(it, code, "no") }
            assertFalse("$code", carrier().exchange("S") { true })
        }
    }

    @Test(timeout = 20000) fun anAnswerOverTwoHundredFiftySixKilobytesIsDropped() {
        answer = { send(it, 200, """{"a":2,"m":["${"z".repeat(300_000)}"]}""") }
        var called = false
        assertFalse(carrier().exchange("S") { called = true; true })
        assertFalse(called)
    }

    @Test(timeout = 20000) fun garbageAnswersAreAFailure() {
        for (body in listOf("not json", "[1,2]", "", "{")) {
            answer = { send(it, 200, body) }
            assertFalse(body, carrier().exchange("S") { true })
        }
    }

    @Test(timeout = 20000) fun anAnswerWithoutMessagesIsStillReached() {
        answer = { send(it, 200, """{"a":1}""") }
        var called = false
        assertTrue(carrier().exchange("S") { called = true; true })
        assertFalse(called)
    }

    @Test(timeout = 20000) fun onlySixtyFourMessagesAndNoOverlongOnesAreOffered() {
        val big = "q".repeat(140_001)
        val m = (1..100).joinToString(",") { "\"m$it\"" }
        answer = { send(it, 200, """{"a":1,"m":["$big",$m,5,null]}""") }
        val seen = ArrayList<String>()
        assertTrue(carrier().exchange("S") { seen.add(it); false })
        assertEquals(63, seen.size)                                  // 64 looked at; the overlong one skipped, the rest offered
        assertEquals("m1", seen[0])
    }

    @Test(timeout = 20000) fun aHostNotInTheCertificateIsRefusedBeforeAnythingIsSent() {
        assertFalse(carrier(host = "127.0.0.1").exchange("S") { true })
        assertTrue(hits.isEmpty())
    }

    @Test(timeout = 20000) fun aCertificateTheSystemDoesNotTrustIsRefused() {
        assertFalse(carrier(ssl = null).exchange("S") { true })
        assertTrue(hits.isEmpty())
    }

    @Test(timeout = 20000) fun aBadTunnelNameIsNeverContacted() {
        for (n in listOf("", "AB", "a b", "a.b.c", "x/../y", "UPPER-case", "a".repeat(81))) assertFalse(n, carrier(name = n).exchange("S") { true })
        assertTrue(hits.isEmpty())
    }

    @Test(timeout = 20000) fun theDefaultUrlIsTheTrycloudflareHostOnly() {
        // the real URL builder: only https://<name>.trycloudflare.com, and the name is validated first
        val f = TunnelCarrier::class.java.getDeclaredField("urlOf").also { it.isAccessible = true }
        @Suppress("UNCHECKED_CAST")
        val of = f.get(TunnelCarrier(topic, "abc-def-123")) as (String) -> String
        assertEquals("https://abc-def-123.trycloudflare.com", of("abc-def-123"))
    }

    @Test fun readCappedStopsAtTheLimit() {
        assertEquals("abc", TunnelCarrier.readCapped("abc".byteInputStream(), 3))
        assertEquals(null, TunnelCarrier.readCapped("abcd".byteInputStream(), 3))
    }
}
