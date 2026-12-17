package com.biruni_gis.field

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.URL
import java.net.UnknownHostException
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLSocketFactory

/** The office's tunnel: POST the sealed string to https://<name>.trycloudflare.com/x/<topic>?a=<cursor>; the signed
 *  acknowledgement comes back in the same answer ({a, m:[sealed...]}). System trust store, no redirects, 15 s timeouts. */
class TunnelCarrier(
    private val topic: String,
    private val name: String,
    private val urlOf: (String) -> String = { "https://$it.trycloudflare.com" },      // tests only
    private val ssl: SSLSocketFactory? = null,                                          // tests only
) : Carrier {
    @Volatile private var cursor = 0L

    override fun exchange(sealed: String, accept: (String) -> Boolean): Boolean {
        if (!SendConfig.validTun(name)) return false
        var c: HttpsURLConnection? = null
        try {
            val body = sealed.toByteArray(Charsets.US_ASCII)
            c = URL(urlOf(name) + "/x/" + topic + "?a=" + cursor).openConnection() as HttpsURLConnection
            if (ssl != null) c.sslSocketFactory = ssl
            c.instanceFollowRedirects = false
            c.connectTimeout = TIMEOUT_MS
            c.readTimeout = TIMEOUT_MS
            c.useCaches = false
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "text/plain")
            c.setFixedLengthStreamingMode(body.size)
            c.outputStream.use { it.write(body) }
            if (c.responseCode != 200) return false
            val text = readCapped(c.inputStream, MAX_ANSWER) ?: return false
            val j = JSONObject(text)
            val a = j.opt("a")
            val arr = j.optJSONArray("m")
            // the cursor moves on only after the answer was read whole
            if (a is Number && a.toLong() > cursor) cursor = a.toLong()
            if (arr != null) {
                for (i in 0 until minOf(arr.length(), MAX_MSGS)) {
                    val m = arr.opt(i) as? String ?: continue
                    if (m.length <= MAX_FRAME && accept(m)) break
                }
            }
            return true
        } catch (e: Exception) {
            return false
        } finally {
            try { c?.disconnect() } catch (e: Exception) {}
        }
    }

    companion object {
        const val TIMEOUT_MS = 15_000
        const val MAX_ANSWER = 256 * 1024
        const val MAX_MSGS = 64
        const val MAX_FRAME = 140_000

        /** At most `max` bytes as text; null when there is more. */
        fun readCapped(s: InputStream, max: Int): String? {
            val out = ByteArrayOutputStream()
            val buf = ByteArray(8192)
            while (true) {
                val n = s.read(buf)
                if (n < 0) break
                out.write(buf, 0, n)
                if (out.size() > max) return null
            }
            return String(out.toByteArray(), Charsets.UTF_8)
        }
    }
}

/** Our own relay: connect, send the same string as a text frame, wait up to 20 s for the acknowledgement, close. The
 *  relay checks the page's Origin, so the app sends it (relay/worker.js). The caller keeps the quota (24 a day). */
class RelayCarrier(
    private val topic: String,
    private val host: String = SendConfig.OWN_HOST,
    private val port: Int = 443,
    private val ssl: SSLSocketFactory? = null,                                          // tests only
    private val waitMs: Long = 20_000L,
) : Carrier {
    @Volatile override var reached = true
        private set

    override fun exchange(sealed: String, accept: (String) -> Boolean): Boolean {
        reached = true
        val ws = try {
            WsLite.open(host, port, "/r/$topic", Origins.ORIGIN, ssl)
        } catch (e: IOException) {
            reached = !(e is UnknownHostException || e is ConnectException || e is NoRouteToHostException)
            return false
        }
        try {
            ws.sendText(sealed)
            val end = System.nanoTime() + waitMs * 1_000_000L
            while (true) {
                val left = (end - System.nanoTime()) / 1_000_000L
                if (left <= 0) break
                val m = ws.receiveText(left) ?: break
                if (m.length <= TunnelCarrier.MAX_FRAME && accept(m)) break
            }
            return true
        } catch (e: IOException) {
            return false
        } finally {
            ws.close()
        }
    }
}
