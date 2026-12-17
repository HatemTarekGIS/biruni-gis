package com.biruni_gis.field

import org.json.JSONObject
import java.security.interfaces.ECPublicKey

/**
 * Decides whether a message from the office may delete rows from the phone's queue (or move its clock). Only a message
 * that proves it comes from the office this phone was told about is believed: the key in `ip` must be the pinned one,
 * and the signatures must verify with it. The room key alone (any teammate has it) is never enough.
 *
 * `lack` is believed when: it is for this device and epoch · `n` is new · key `ip` is the pin · `is` verifies
 * BRLA1|d|e|upto · `is2` verifies BRLA2|d|e|upto|u2 · upto and u2 are not above the highest row id ever sent.
 * Its `w` (watched live) and `th` (tunnel name) count only when `ws` verifies BRLA4|d|e|rn|th|w and `rn` is the
 * nonce of an envelope sent in the last 2 minutes. `ltime` (this phone's clock is off) needs `is2` over BRLT2|now|rn
 * with such an `rn`; it moves only the time stamp of the envelopes, never the positions' times.
 * Pure: the same rules as the page's IDOK checks (bridge.py), tested on the JVM.
 */
class AckGuard(pin: String, private val dev: String, private val epoch: String) {
    sealed class Verdict {
        object Refused : Verdict()
        /** upto: rows up to here are safe at the office · watched: null = not said (or not signed) · tunnel: null = none. */
        class Ack(val upto: Long, val watched: Boolean?, val tunnel: String?) : Verdict()
        /** The office's clock minus this phone's, in ms. */
        class Clock(val offsetMs: Long) : Verdict()
    }

    private val shortPin: String? = if (pin.length == 22) pin else null
    private val pinRaw: ByteArray? = if (pin.length == 22) null else NativeCrypto.unb64u(pin)
    private val seen = LinkedHashSet<String>()

    /** The office's key from `ip` if it is the pinned one, else null. */
    private fun office(ip: Any?): ECPublicKey? {
        val raw = NativeCrypto.unb64u(ip as? String) ?: return null
        if (raw.size != 65) return null
        if (shortPin != null) {
            if (NativeCrypto.b64u(NativeCrypto.sha256(raw)).substring(0, 22) != shortPin) return null
        } else if (pinRaw == null || !pinRaw.contentEquals(raw)) {
            return null
        }
        return NativeCrypto.publicKey(raw)
    }

    private fun signed(k: ECPublicKey, sig: Any?, text: String): Boolean {
        val raw = NativeCrypto.unb64u(sig as? String) ?: return false
        return NativeCrypto.verify(k, text, raw)
    }

    /** A JSON number that is a whole, non-negative number below 2^53, or null (strings and fractions are not numbers here). */
    private fun whole(v: Any?): Long? = when (v) {
        is Int -> v.toLong()
        is Long -> v
        is Double -> if (v.isFinite() && v == Math.floor(v) && v >= 0 && v < 9.007199254740992E15) v.toLong() else null
        else -> null
    }?.takeIf { it >= 0 }

    private fun nonceOk(n: Any?): String? = (n as? String)?.takeIf { it.isNotEmpty() && it.length <= 64 && NativeCrypto.unb64u(it) != null }

    /**
     * @param sent nonce -> when it was sent (ms, the same clock as now) of the envelopes sent lately
     * @param highSent the highest row id ever put into an envelope
     * @param wallNow the wall clock (ms): the office's clock is compared with it (now may be a monotonic clock)
     */
    fun check(o: JSONObject?, highSent: Long, sent: Map<String, Long>, now: Long, wallNow: Long = now): Verdict {
        if (o == null) return Verdict.Refused
        val n = nonceOk(o.opt("n")) ?: return Verdict.Refused
        if (n in seen) return Verdict.Refused                    // replayed
        val v = when (o.opt("t")) {
            "lack" -> lack(o, highSent, sent, now)
            "ltime" -> ltime(o, sent, now, wallNow)
            else -> Verdict.Refused
        }
        if (v !is Verdict.Refused) {
            seen.add(n)
            if (seen.size > 256) seen.remove(seen.first())
        }
        return v
    }

    private fun lack(o: JSONObject, highSent: Long, sent: Map<String, Long>, now: Long): Verdict {
        if (o.opt("d") != dev || o.opt("e") != epoch) return Verdict.Refused      // another phone's, or another epoch
        val upto = whole(o.opt("upto")) ?: return Verdict.Refused
        val u2 = if (o.has("u2")) whole(o.opt("u2")) ?: return Verdict.Refused else 0L
        if (upto > highSent || u2 > highSent) return Verdict.Refused               // rows this phone never numbered
        val k = office(o.opt("ip")) ?: return Verdict.Refused
        if (!signed(k, o.opt("is"), "BRLA1|$dev|$epoch|$upto")) return Verdict.Refused
        if (!o.has("is2") || !signed(k, o.opt("is2"), "BRLA2|$dev|$epoch|$upto|$u2")) return Verdict.Refused
        var watched: Boolean? = null
        var tunnel: String? = null
        val rn = o.opt("rn")
        if (o.has("ws") && rn is String && sent[rn]?.let { now - it in 0..NONCE_MS } == true) {
            val th = if (o.has("th")) o.opt("th") as? String else ""
            val w = if (o.has("w")) whole(o.opt("w"))?.takeIf { it <= 1 } else 0L
            if (th != null && w != null && (th == "" || SendConfig.validTun(th)) &&
                signed(k, o.opt("ws"), "BRLA4|$dev|$epoch|$rn|$th|$w")) {
                watched = w == 1L
                tunnel = th.ifEmpty { null }
            }
        }
        return Verdict.Ack(upto, watched, tunnel)
    }

    private fun ltime(o: JSONObject, sent: Map<String, Long>, now: Long, wallNow: Long): Verdict {
        val rn = o.opt("rn") as? String ?: return Verdict.Refused
        if (sent[rn]?.let { now - it in 0..NONCE_MS } != true) return Verdict.Refused
        val theirs = whole(o.opt("now")) ?: return Verdict.Refused
        val k = office(o.opt("ip")) ?: return Verdict.Refused
        if (!o.has("is2") || !signed(k, o.opt("is2"), "BRLT2|$theirs|$rn")) return Verdict.Refused
        val off = theirs - wallNow
        if (Math.abs(off) > MAX_OFFSET_MS) return Verdict.Refused
        return Verdict.Clock(off)
    }

    companion object {
        const val NONCE_MS = 120_000L
        const val MAX_OFFSET_MS = 400L * 86_400_000L
    }
}
