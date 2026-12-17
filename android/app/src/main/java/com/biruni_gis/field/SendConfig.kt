package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject

/**
 * What the page hands the app for native sending ("send" of shiftStart), validated as a whole: one bad field and the
 * whole object is refused (the page then relays as it always did). Nothing in here is logged or put into a message.
 *  key  the room's bridge key (32 bytes)        pin  the office's identity: a 65-byte P-256 point, or its 22-character
 *  to   1..8 recipient keys (65-byte points)         short pin (what the page's ID.pin holds)
 *  dev  this phone's id · who  the name shown · sk  surveyor key or ""
 *  tun  tunnel name or "" · own  our own relay ("wss://relay.biruni-gis.com") or ""
 * No other host is ever contacted: the tunnel only as https://<tun>.trycloudflare.com, the relay only at OWN_HOST.
 */
data class SendConfig(
    val key: ByteArray, val pin: String, val to: List<String>, val dev: String, val who: String, val sk: String,
    val tun: String, val own: String,
) {
    fun toJson(): JSONObject = JSONObject().put("key", NativeCrypto.b64u(key)).put("pin", pin).put("to", JSONArray(to))
        .put("dev", dev).put("who", who).put("sk", sk).put("tun", tun).put("own", own)

    val topic: String get() = NativeCrypto.topic(key)

    companion object {
        /** The only relay host the app talks to (bridge.py OWN). */
        const val OWN_HOST = "relay.biruni-gis.com"
        const val MAX_TO = 8
        val DEV_RE = Regex("^[A-Za-z0-9_-]{8,64}$")
        val TUN_RE = Regex("^[a-z0-9-]{3,80}$")
        private val SHORT_PIN = Regex("^[A-Za-z0-9_-]{22}$")

        /** The same office key, whether the pin is written as the 65-byte point or as its 22-character short form. */
        fun samePin(a: String, b: String): Boolean {
            if (a == b) return true
            fun short(p: String): String? =
                if (SHORT_PIN.matches(p)) p else NativeCrypto.unb64u(p)?.let { NativeCrypto.b64u(NativeCrypto.sha256(it)).substring(0, 22) }
            return short(a) != null && short(a) == short(b)
        }

        fun validTun(s: String?) = s != null && TUN_RE.matches(s)

        private fun text(o: JSONObject, name: String, max: Int): String? {
            val v = o.opt(name)
            if (v == null || v == JSONObject.NULL) return ""
            if (v !is String || v.length > max || v.any { it < ' ' || it == '\u007f' }) return null
            return v
        }

        /** A pin as the page keeps it, or null. */
        fun validPin(s: String?): String? {
            if (s == null) return null
            if (SHORT_PIN.matches(s)) return s
            val raw = NativeCrypto.unb64u(s) ?: return null
            return if (NativeCrypto.publicKey(raw) != null) s else null
        }

        /** The list of recipient keys: 1..8 distinct points on the curve, each in its canonical text. */
        fun validTo(a: JSONArray?): List<String>? {
            if (a == null || a.length() < 1 || a.length() > MAX_TO) return null
            val out = ArrayList<String>()
            val kids = HashSet<String>()
            for (i in 0 until a.length()) {
                val s = a.opt(i) as? String ?: return null
                val raw = NativeCrypto.unb64u(s) ?: return null
                if (NativeCrypto.publicKey(raw) == null) return null
                if (!kids.add(NativeCrypto.hex(NativeCrypto.kid(s)))) return null
                out.add(s)
            }
            return out
        }

        /** "wss://relay.biruni-gis.com" (a trailing "/" or "/r/" is allowed) -> the same host; "" -> ""; anything else null. */
        fun validOwn(s: String?): String? {
            if (s == null || s == "") return ""
            return if (s == "wss://$OWN_HOST" || s == "wss://$OWN_HOST/" || s == "wss://$OWN_HOST/r" || s == "wss://$OWN_HOST/r/") "wss://$OWN_HOST" else null
        }

        fun parse(o: JSONObject?): SendConfig? {
            if (o == null) return null
            val key = NativeCrypto.unb64u(o.opt("key") as? String)?.takeIf { it.size == 32 } ?: return null
            val pin = validPin(o.opt("pin") as? String) ?: return null
            val to = validTo(o.opt("to") as? JSONArray) ?: return null
            val dev = (o.opt("dev") as? String)?.takeIf { DEV_RE.matches(it) } ?: return null
            val who = text(o, "who", 40) ?: return null
            val sk = text(o, "sk", 64) ?: return null
            val tunRaw = o.opt("tun")
            val tun = if (tunRaw == null || tunRaw == JSONObject.NULL) "" else (tunRaw as? String)?.takeIf { it == "" || TUN_RE.matches(it) } ?: return null
            val ownRaw = o.opt("own")
            val own = if (ownRaw == null || ownRaw == JSONObject.NULL) "" else validOwn(ownRaw as? String) ?: return null
            return SendConfig(key, pin, to, dev, who, sk, tun, own)
        }
    }
}
