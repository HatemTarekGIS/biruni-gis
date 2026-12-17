package com.biruni_gis.field

import org.json.JSONObject
import java.math.BigInteger
import java.security.AlgorithmParameters
import java.security.KeyFactory
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.PrivateKey
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.security.spec.ECParameterSpec
import java.security.spec.ECPrivateKeySpec
import javax.crypto.Cipher
import javax.crypto.KeyAgreement
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/** The vectors the real envelope.py / ladder.py made (see _scratch/vt/gen_vectors.py), read from the test resources. */
object Vectors {
    val json: JSONObject by lazy {
        val s = Vectors::class.java.getResourceAsStream("/native_vectors.json") ?: error("native_vectors.json missing")
        JSONObject(String(s.readBytes(), Charsets.UTF_8))
    }

    fun resource(name: String): JSONObject? =
        Vectors::class.java.getResourceAsStream("/$name")?.let { JSONObject(String(it.readBytes(), Charsets.UTF_8)) }

    fun hex(s: String): ByteArray = ByteArray(s.length / 2) { s.substring(2 * it, 2 * it + 2).toInt(16).toByte() }

    val params: ECParameterSpec by lazy {
        val ap = AlgorithmParameters.getInstance("EC")
        ap.init(ECGenParameterSpec("secp256r1"))
        ap.getParameterSpec(ECParameterSpec::class.java)
    }

    fun privateFromScalar(d: BigInteger): PrivateKey = KeyFactory.getInstance("EC").generatePrivate(ECPrivateKeySpec(d, params))
}

/** A stand-in for the office computer: it can open what the phone sealed for it and sign acknowledgements, with a key
 *  of its own (so the phone's code is tested against something other than itself). */
class TestOffice(private val kp: KeyPair) {
    val raw: ByteArray = NativeCrypto.rawPoint(kp.public as ECPublicKey)
    val text: String = NativeCrypto.b64u(raw)
    val shortPin: String = NativeCrypto.b64u(NativeCrypto.sha256(raw)).substring(0, 22)

    fun sign(t: String): String {
        val s = Signature.getInstance("SHA256withECDSA")
        s.initSign(kp.private)
        s.update(t.toByteArray(Charsets.UTF_8))
        return NativeCrypto.b64u(rawFromDer(s.sign()))
    }

    private fun rawFromDer(der: ByteArray): ByteArray {
        var o = 2
        if (der[1].toInt() and 0x80 != 0) o += (der[1].toInt() and 0x7f)
        fun int(): ByteArray {
            require(der[o].toInt() == 2)
            val n = der[o + 1].toInt() and 0xff
            val b = der.copyOfRange(o + 2, o + 2 + n)
            o += 2 + n
            val v = BigInteger(1, b).toByteArray().let { if (it.size > 32) it.copyOfRange(it.size - 32, it.size) else it }
            return ByteArray(32 - v.size) + v
        }
        val r = int()
        val s = int()
        return r + s
    }

    /** The plaintext of an envelope v2 sealed for this office, or null. */
    fun open(blob: ByteArray): ByteArray? {
        if (blob.size < 2 || blob[0].toInt() != 2) return null
        val n = blob[1].toInt()
        val head = 2 + 65 + n * 56
        if (blob.size < head + 12 + 16) return null
        val eph = blob.copyOfRange(2, 67)
        val mine = NativeCrypto.kid(text)
        for (i in 0 until n) {
            val o = 67 + i * 56
            if (!blob.copyOfRange(o, o + 8).contentEquals(mine)) continue
            val ka = KeyAgreement.getInstance("ECDH")
            ka.init(kp.private)
            ka.doPhase(NativeCrypto.publicKey(eph), true)
            val kek = NativeCrypto.hkdf(ka.generateSecret(), eph + raw, "biruni-seal-2".toByteArray(), 32)
            val ck = try { gcm(kek, ByteArray(12), blob.copyOfRange(o + 8, o + 56), null) } catch (e: Exception) { return null }
            return try { gcm(ck, blob.copyOfRange(head, head + 12), blob.copyOfRange(head + 12, blob.size), blob.copyOfRange(0, head)) } catch (e: Exception) { null }
        }
        return null
    }

    private fun gcm(key: ByteArray, iv: ByteArray, data: ByteArray, aad: ByteArray?): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(128, iv))
        if (aad != null) c.updateAAD(aad)
        return c.doFinal(data)
    }

    /** The positions inside a sealed `lpos` v2 string (outer under `key`): [(q, item)], plus the outer's own fields. */
    fun read(key: ByteArray, sealed: String): Pair<JSONObject, List<Pair<Long, JSONObject>>>? {
        val outer = NativeCrypto.openRoom(key, sealed) ?: return null
        val x = NativeCrypto.unb64u(outer.getString("x")) ?: return null
        val plain = open(x) ?: return null
        val len = ((plain[0].toInt() and 0xff) shl 24) or ((plain[1].toInt() and 0xff) shl 16) or
            ((plain[2].toInt() and 0xff) shl 8) or (plain[3].toInt() and 0xff)
        val inner = JSONObject(String(plain, 4, len, Charsets.UTF_8))
        val b = inner.getJSONArray("b")
        val out = ArrayList<Pair<Long, JSONObject>>()
        for (i in 0 until b.length()) out.add(b.getJSONArray(i).let { it.getLong(0) to it.getJSONObject(1) })
        return outer to out
    }

    /** What the real ladder answers: lack with is, is2 and (optionally) the vehicle fields signed by ws. */
    fun lack(d: String, e: String, upto: Long, n: String, rn: String?, w: Int?, th: String?, u2: Long = 0): JSONObject {
        val o = JSONObject().put("t", "lack").put("d", d).put("e", e).put("upto", upto).put("u2", u2).put("n", n)
            .put("ts", 1).put("ip", text)
            .put("is", sign("BRLA1|$d|$e|$upto")).put("is2", sign("BRLA2|$d|$e|$upto|$u2"))
        if (rn != null) {
            o.put("rn", rn).put("th", th ?: "").put("w", w ?: 0)
            o.put("ws", sign("BRLA4|$d|$e|$rn|${th ?: ""}|${w ?: 0}"))
        }
        return o
    }

    companion object {
        fun create(): TestOffice {
            val g = KeyPairGenerator.getInstance("EC")
            g.initialize(ECGenParameterSpec("secp256r1"))
            return TestOffice(g.generateKeyPair())
        }
    }
}

/** A queue in memory. */
class FakeStore : RowStore {
    val rows = ArrayList<FixQueue.Row>()
    private var next = 1L

    fun add(item: JSONObject, sh: String = "shiftABC1"): Long {
        val i = next++
        rows.add(FixQueue.Row(i, Items.kind(item), item.optLong("t"), sh, item))
        return i
    }

    override fun drain(rt: String, after: Long, max: Int) = rows.filter { it.i > after }.take(max)
    override fun ack(rt: String, upto: Long): Int { val n = rows.size; rows.removeAll { it.i <= upto }; return n - rows.size }
    override fun count(rt: String) = rows.size.toLong()
}
