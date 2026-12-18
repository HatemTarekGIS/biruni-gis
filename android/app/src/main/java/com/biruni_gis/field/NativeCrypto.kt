package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.math.BigInteger
import java.security.AlgorithmParameters
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.SecureRandom
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.ECParameterSpec
import java.security.spec.ECPoint
import java.security.spec.ECPublicKeySpec
import java.util.zip.Deflater
import java.util.zip.Inflater
import javax.crypto.Cipher
import javax.crypto.KeyAgreement
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * The phone's side of the bridge protocol, with nothing but javax.crypto / java.security (API 26), tested on the JVM
 * against vectors made by the real envelope.py / ladder.py:
 *  - the room key's message: b64url( iv(12) | AES-256-GCM( flag | body ) ), flag 0 = JSON, 1 = deflate-raw JSON (bridge.py seal)
 *  - the topic the relays and the office tunnel see (bridge.py bridgeKey)
 *  - envelope v2: 0x02 | n | eph(65) | n x [kid(8) | wrap(48)] | iv(12) | ct, sealed for the office keys (envelope.py)
 *  - ECDSA P-256 signatures as raw r || s, to check the office's acknowledgements
 * Nothing here logs, prints or puts a key or a payload into an exception message.
 */
object NativeCrypto {
    private val rnd = SecureRandom()
    private val B64U = Regex("^[A-Za-z0-9_-]*$")
    private val ROOM_INFO = "biruni-seal-2".toByteArray(Charsets.US_ASCII)
    private const val MAX_INFLATE = 1 shl 20
    private const val EPH = 65
    private const val KID = 8
    private const val WRAP = 48
    private const val IV = 12
    private const val TAG = 16

    // NIST P-256
    private val P = BigInteger("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff", 16)
    private val B = BigInteger("5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b", 16)

    private val params: ECParameterSpec by lazy {
        val ap = AlgorithmParameters.getInstance("EC")
        ap.init(ECGenParameterSpec("secp256r1"))
        ap.getParameterSpec(ECParameterSpec::class.java)
    }

    // ---- base64url, strict: no padding, no other characters, canonical (the same text comes back out of the bytes)
    fun b64u(b: ByteArray): String = java.util.Base64.getUrlEncoder().withoutPadding().encodeToString(b)

    fun unb64u(s: String?): ByteArray? {
        if (s == null || s.length % 4 == 1 || !B64U.matches(s)) return null
        return try {
            val b = java.util.Base64.getUrlDecoder().decode(s)
            if (b64u(b) == s) b else null
        } catch (e: IllegalArgumentException) {
            null
        }
    }

    fun sha256(b: ByteArray): ByteArray = MessageDigest.getInstance("SHA-256").digest(b)

    fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it) }

    /** The meeting name the relays and the office tunnel see: "biruni" + the first 40 hex digits of SHA-256("biruni-bridge-1:" + key). */
    fun topic(key: ByteArray): String =
        "biruni" + hex(sha256("biruni-bridge-1:".toByteArray(Charsets.US_ASCII) + key)).substring(0, 40)

    // ---- the room key's message
    fun randomBytes(n: Int): ByteArray = ByteArray(n).also { rnd.nextBytes(it) }

    /** json -> the string the tunnel and the relays carry. Compressed (flag 1) only when that is shorter. iv: tests only. */
    fun sealRoom(key: ByteArray, json: String, iv: ByteArray? = null, compress: Boolean = true): String {
        var body = json.toByteArray(Charsets.UTF_8)
        var flag = 0
        if (compress) {
            val c = deflate(body)
            if (c.size < body.size) { body = c; flag = 1 }
        }
        val v = iv ?: randomBytes(IV)
        require(v.size == IV)
        return b64u(v + gcm(key, v, byteArrayOf(flag.toByte()) + body, null, true))
    }

    /** The JSON object inside a room message, or null for anything that is not one (wrong key, damaged, too big). */
    fun openRoom(key: ByteArray, s: String): JSONObject? {
        if (s.length > 400_000) return null
        val raw = unb64u(s) ?: return null
        if (raw.size < IV + 1 + TAG) return null
        val pt = try { gcm(key, raw.copyOfRange(0, IV), raw.copyOfRange(IV, raw.size), null, false) } catch (e: Exception) { return null }
        if (pt.isEmpty()) return null
        val body = when (pt[0].toInt()) {
            0 -> pt.copyOfRange(1, pt.size)
            1 -> inflate(pt.copyOfRange(1, pt.size)) ?: return null
            else -> return null
        }
        return try { JSONObject(String(body, Charsets.UTF_8)) } catch (e: Exception) { null }
    }

    private fun gcm(key: ByteArray, iv: ByteArray, data: ByteArray, aad: ByteArray?, enc: Boolean): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(if (enc) Cipher.ENCRYPT_MODE else Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, iv))
        if (aad != null) c.updateAAD(aad)
        return c.doFinal(data)
    }

    private fun deflate(b: ByteArray): ByteArray {
        val d = Deflater(Deflater.DEFAULT_COMPRESSION, true)
        try {
            d.setInput(b)
            d.finish()
            val out = ByteArrayOutputStream()
            val buf = ByteArray(4096)
            while (!d.finished()) out.write(buf, 0, d.deflate(buf))
            return out.toByteArray()
        } finally {
            d.end()
        }
    }

    private fun inflate(b: ByteArray): ByteArray? {
        val inf = Inflater(true)
        try {
            inf.setInput(b)
            val out = ByteArrayOutputStream()
            val buf = ByteArray(4096)
            while (!inf.finished()) {
                val n = inf.inflate(buf)
                if (n == 0 && (inf.needsInput() || inf.needsDictionary())) return null
                out.write(buf, 0, n)
                if (out.size() > MAX_INFLATE) return null
            }
            return out.toByteArray()
        } catch (e: Exception) {
            return null
        } finally {
            inf.end()
        }
    }

    // ---- public keys and signatures
    /** A 65-byte uncompressed P-256 point that is really on the curve, or null. */
    fun publicKey(raw: ByteArray?): ECPublicKey? {
        if (raw == null || raw.size != EPH || raw[0].toInt() != 4) return null
        val x = BigInteger(1, raw.copyOfRange(1, 33))
        val y = BigInteger(1, raw.copyOfRange(33, 65))
        if (x >= P || y >= P) return null
        val lhs = y.multiply(y).mod(P)
        val rhs = x.multiply(x).mod(P).multiply(x).subtract(x.multiply(BigInteger.valueOf(3))).add(B).mod(P)
        if (lhs != rhs) return null
        return try {
            KeyFactory.getInstance("EC").generatePublic(ECPublicKeySpec(ECPoint(x, y), params)) as ECPublicKey
        } catch (e: Exception) {
            null
        }
    }

    fun rawPoint(k: ECPublicKey): ByteArray = byteArrayOf(4) + fixed32(k.w.affineX) + fixed32(k.w.affineY)

    private fun fixed32(v: BigInteger): ByteArray {
        val b = v.toByteArray()
        return when {
            b.size == 32 -> b
            b.size > 32 -> b.copyOfRange(b.size - 32, b.size)
            else -> ByteArray(32 - b.size) + b
        }
    }

    /** ECDSA P-256 / SHA-256 over the UTF-8 text, the signature as raw r || s (64 bytes), like the office's `sign`. */
    fun verify(pub: ECPublicKey, text: String, sigRaw: ByteArray): Boolean {
        if (sigRaw.size != 64) return false
        return try {
            val s = Signature.getInstance("SHA256withECDSA")
            s.initVerify(pub)
            s.update(text.toByteArray(Charsets.UTF_8))
            s.verify(derFromRaw(sigRaw))
        } catch (e: Exception) {
            false
        }
    }

    private fun derInt(v: ByteArray): ByteArray {
        var i = 0
        while (i < v.size - 1 && v[i].toInt() == 0) i++
        var b = v.copyOfRange(i, v.size)
        if (b[0] < 0) b = byteArrayOf(0) + b
        return byteArrayOf(2, b.size.toByte()) + b
    }

    private fun derFromRaw(raw: ByteArray): ByteArray {
        val body = derInt(raw.copyOfRange(0, 32)) + derInt(raw.copyOfRange(32, 64))
        return byteArrayOf(0x30, body.size.toByte()) + body
    }

    // ---- envelope v2 (envelope.py)
    /** The 8-byte id of a recipient's key, from the same base64url text the page and the office use. */
    fun kid(pubText: String): ByteArray =
        sha256(("biruni-drive-kid-1:" + pubText).toByteArray(Charsets.UTF_8)).copyOfRange(0, KID)

    /** HKDF-SHA256 (RFC 5869) with Mac only. */
    fun hkdf(ikm: ByteArray, salt: ByteArray, info: ByteArray, len: Int): ByteArray {
        require(len in 1..32 * 255)
        val prk = hmac(salt, ikm)
        val out = ByteArrayOutputStream()
        var t = ByteArray(0)
        var i = 1
        while (out.size() < len) {
            t = hmac(prk, t + info + byteArrayOf(i.toByte()))
            out.write(t)
            i++
        }
        return out.toByteArray().copyOfRange(0, len)
    }

    private fun hmac(key: ByteArray, data: ByteArray): ByteArray {
        val m = Mac.getInstance("HmacSHA256")
        m.init(SecretKeySpec(if (key.isEmpty()) ByteArray(32) else key, "HmacSHA256"))
        return m.doFinal(data)
    }

    /** Inputs a test fixes so the bytes are the same as the Python twin's (the real code leaves them out). */
    class Fixed(val ephPriv: PrivateKey, val ephRaw: ByteArray, val ck: ByteArray, val iv: ByteArray)

    /** plain sealed once for every recipient (base64url texts of 65-byte points, 1..12, no repeats). */
    fun sealEnvelope(pubs: List<String>, plain: ByteArray, fx: Fixed? = null): ByteArray {
        require(pubs.size in 1..12)
        val kids = pubs.map { kid(it) }
        require(kids.map { hex(it) }.toSet().size == kids.size)
        val ephPriv: PrivateKey
        val ephRaw: ByteArray
        if (fx != null) {
            ephPriv = fx.ephPriv
            ephRaw = fx.ephRaw
        } else {
            val g = KeyPairGenerator.getInstance("EC")
            g.initialize(ECGenParameterSpec("secp256r1"), rnd)
            val kp = g.generateKeyPair()
            ephPriv = kp.private
            ephRaw = rawPoint(kp.public as ECPublicKey)
        }
        val ck = fx?.ck ?: randomBytes(32)
        val iv = fx?.iv ?: randomBytes(IV)
        require(ck.size == 32 && iv.size == IV && ephRaw.size == EPH)
        val head = ByteArrayOutputStream()
        head.write(byteArrayOf(2, pubs.size.toByte()))
        head.write(ephRaw)
        for ((i, p) in pubs.withIndex()) {
            val rr = unb64u(p)
            val pk = publicKey(rr) ?: throw IllegalArgumentException("bad recipient")
            val ka = KeyAgreement.getInstance("ECDH")
            ka.init(ephPriv)
            ka.doPhase(pk, true)
            val shared = ka.generateSecret()
            val kek = hkdf(shared, ephRaw + rr!!, ROOM_INFO, 32)
            head.write(kids[i])
            head.write(gcm(kek, ByteArray(IV), ck, null, true))     // 32 + 16 tag; each KEK is used once, so the zero nonce is safe
        }
        val h = head.toByteArray()
        return h + iv + gcm(ck, iv, plain, h, true)
    }

    // ---- the position envelope the office takes (ladder.py take / _inner)
    /** The sealed `lpos` v2 string: inner = uint32 BE length | JSON {b:[[q,item],...]} sealed for `to`; outer under the room key.
     *  Fixed values (the two ivs, the envelope's inputs) are for tests.
     *  sk = the clock offset (ms) that was added to the phone's wall clock to make ts, 0 when none: the office can take it off again
     *  to see the phone's own clock. */
    fun lpos(
        key: ByteArray, to: List<String>, dev: String, epoch: String, lo: Long, bl: Long,
        items: List<Pair<Long, JSONObject>>, nonce: String, ts: Long, sk: Long = 0L, fx: Fixed? = null, outerIv: ByteArray? = null,
    ): String {
        val b = JSONArray()
        for ((q, item) in items) b.put(JSONArray().put(q).put(item))
        val m = JSONObject().put("b", b).toString().toByteArray(Charsets.UTF_8)
        val n = byteArrayOf((m.size ushr 24).toByte(), (m.size ushr 16).toByte(), (m.size ushr 8).toByte(), m.size.toByte())
        val x = b64u(sealEnvelope(to, n + m, fx))
        val outer = JSONObject().put("t", "lpos").put("v", 2).put("d", dev).put("e", epoch).put("lo", lo).put("bl", bl)
            .put("x", x).put("n", nonce).put("ts", ts).put("sk", sk)
        return sealRoom(key, outer.toString(), outerIv)
    }
}
