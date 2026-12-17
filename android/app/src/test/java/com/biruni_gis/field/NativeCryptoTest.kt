package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.math.BigInteger

/** The phone's crypto against the real envelope.py / ladder.py (vectors made by _scratch/vt/gen_vectors.py), and against itself. */
class NativeCryptoTest {
    private val v = Vectors.json
    private val key = NativeCrypto.unb64u(v.getString("key"))!!

    @Test fun topicMatchesBridgeKey() {
        assertEquals(v.getString("topic"), NativeCrypto.topic(key))
        val t = v.getJSONArray("topics").getJSONObject(0)
        assertEquals(t.getString("topic"), NativeCrypto.topic(NativeCrypto.unb64u(t.getString("key"))!!))
        assertEquals(46, NativeCrypto.topic(key).length)
    }

    @Test fun base64UrlIsStrict() {
        assertNull(NativeCrypto.unb64u("ab=="))          // padding
        assertNull(NativeCrypto.unb64u("a+b/"))          // the other alphabet
        assertNull(NativeCrypto.unb64u("abcde"))         // a length no byte string has
        assertNull(NativeCrypto.unb64u("AB"))            // trailing bits that are not zero: not the canonical text
        assertNull(NativeCrypto.unb64u(null))
        assertArrayEquals(byteArrayOf(1, 2, 3), NativeCrypto.unb64u(NativeCrypto.b64u(byteArrayOf(1, 2, 3))))
        assertEquals(0, NativeCrypto.unb64u("")!!.size)
    }

    @Test fun roomMessagesPythonMadeAreOpened() {
        val cases = v.getJSONArray("room_open")
        for (i in 0 until cases.length()) {
            val c = cases.getJSONObject(i)
            val got = NativeCrypto.openRoom(key, c.getString("sealed"))
            if (c.isNull("obj")) assertNull("case $i", got)
            else {
                assertNotNull("case $i", got)
                assertEquals("case $i", c.getJSONObject("obj").toString().length, got!!.toString().length)
                for (k in c.getJSONObject("obj").keys()) assertEquals("case $i $k", c.getJSONObject("obj").get(k).toString(), got.get(k).toString())
            }
        }
        // the second case is a deflate-raw one (flag 1): the compressed path is really exercised
        assertEquals(4000, NativeCrypto.openRoom(key, cases.getJSONObject(1).getString("sealed"))!!.getString("pad").length)
    }

    @Test fun roomSealWithFixedIvEqualsPythons() {
        val f = v.getJSONObject("room_fixed")
        val s = NativeCrypto.sealRoom(key, f.getString("json"), Vectors.hex(f.getString("iv")), compress = false)
        assertEquals(f.getString("sealed"), s)
    }

    @Test fun roomSealRoundTripAndCompression() {
        val o = JSONObject().put("t", "x").put("pad", "abcdefghij".repeat(400)).put("ar", "مرحبا")
        val s = NativeCrypto.sealRoom(key, o.toString())
        assertTrue(s.length < o.toString().length)        // compressed
        val back = NativeCrypto.openRoom(key, s)!!
        assertEquals(o.getString("pad"), back.getString("pad"))
        assertEquals(o.getString("ar"), back.getString("ar"))
        val plain = NativeCrypto.sealRoom(key, "{\"a\":1}")
        assertEquals(1, NativeCrypto.openRoom(key, plain)!!.getInt("a"))
        assertNull(NativeCrypto.openRoom(ByteArray(32), s))                         // another key
        assertNull(NativeCrypto.openRoom(key, s.dropLast(2) + "AA"))                // damaged
        assertNull(NativeCrypto.openRoom(key, "abc"))
        assertNull(NativeCrypto.openRoom(key, "x".repeat(400_001)))
    }

    @Test fun aBombIsNotInflated() {
        // 2 MB of zeros deflate to about 2 KB; the limit is 1 MB
        val d = java.util.zip.Deflater(9, true)
        d.setInput(ByteArray(2 * 1024 * 1024))
        d.finish()
        val out = java.io.ByteArrayOutputStream()
        val buf = ByteArray(4096)
        while (!d.finished()) out.write(buf, 0, d.deflate(buf))
        val iv = ByteArray(12)
        val c = javax.crypto.Cipher.getInstance("AES/GCM/NoPadding")
        c.init(javax.crypto.Cipher.ENCRYPT_MODE, javax.crypto.spec.SecretKeySpec(key, "AES"), javax.crypto.spec.GCMParameterSpec(128, iv))
        val s = NativeCrypto.b64u(iv + c.doFinal(byteArrayOf(1) + out.toByteArray()))
        assertNull(NativeCrypto.openRoom(key, s))
    }

    @Test fun hkdfMatchesRfc5869() {
        val ikm = ByteArray(22) { 0x0b }
        val salt = Vectors.hex("000102030405060708090a0b0c")
        val info = Vectors.hex("f0f1f2f3f4f5f6f7f8f9")
        assertEquals("3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf",
            NativeCrypto.hex(NativeCrypto.hkdf(ikm, salt, info, 32)))
    }

    @Test fun envelopeV2IsByteForByteWithPython() {
        val arr = v.getJSONArray("env_fixed")
        assertEquals(2, arr.length())
        for (i in 0 until arr.length()) {
            val c = arr.getJSONObject(i)
            val pubs = (0 until c.getJSONArray("pubs").length()).map { c.getJSONArray("pubs").getString(it) }
            val fx = NativeCrypto.Fixed(Vectors.privateFromScalar(BigInteger(c.getString("eph_d"), 16)),
                NativeCrypto.unb64u(c.getString("eph_raw"))!!, Vectors.hex(c.getString("ck")), Vectors.hex(c.getString("iv")))
            val mine = NativeCrypto.sealEnvelope(pubs, NativeCrypto.unb64u(c.getString("plain"))!!, fx)
            assertEquals("case $i", c.getString("sealed"), NativeCrypto.b64u(mine))
        }
    }

    @Test fun envelopeShapeAndRefusals() {
        val s = v.getJSONObject("env_shape")
        val blob = NativeCrypto.unb64u(s.getString("sealed"))!!
        assertEquals(2, blob[0].toInt())
        assertEquals(2, blob[1].toInt())
        val pubs = listOf(s.getJSONArray("pubs").getString(0), s.getJSONArray("pubs").getString(1))
        assertEquals(s.getJSONArray("kids").getString(0), NativeCrypto.hex(NativeCrypto.kid(pubs[0])))
        val mine = NativeCrypto.sealEnvelope(pubs, ByteArray(10))
        assertEquals(2 + 65 + 2 * 56 + 12 + 10 + 16, mine.size)
        try { NativeCrypto.sealEnvelope(emptyList(), ByteArray(1)); org.junit.Assert.fail() } catch (e: IllegalArgumentException) {}
        try { NativeCrypto.sealEnvelope(listOf(pubs[0], pubs[0]), ByteArray(1)); org.junit.Assert.fail() } catch (e: IllegalArgumentException) {}
        val bad = NativeCrypto.b64u(ByteArray(65).also { it[0] = 4 })      // not on the curve
        try { NativeCrypto.sealEnvelope(listOf(bad), ByteArray(1)); org.junit.Assert.fail() } catch (e: IllegalArgumentException) {}
    }

    @Test fun anOfficeOpensWhatThePhoneSealed() {
        val a = TestOffice.create()
        val b = TestOffice.create()
        val c = TestOffice.create()
        val plain = "positions".toByteArray()
        val blob = NativeCrypto.sealEnvelope(listOf(a.text, b.text), plain)
        assertArrayEquals(plain, a.open(blob))
        assertArrayEquals(plain, b.open(blob))
        assertNull(c.open(blob))                                            // not a recipient
        val damaged = blob.copyOf().also { it[it.size - 1] = (it[it.size - 1].toInt() xor 1).toByte() }
        assertNull(a.open(damaged))
        val header = blob.copyOf().also { it[70] = (it[70].toInt() xor 1).toByte() }   // the header is authenticated
        assertNull(a.open(header))
    }

    @Test fun publicKeysMustBeOnTheCurve() {
        val o = TestOffice.create()
        assertNotNull(NativeCrypto.publicKey(o.raw))
        assertNull(NativeCrypto.publicKey(o.raw.copyOf().also { it[64] = (it[64].toInt() xor 1).toByte() }))
        assertNull(NativeCrypto.publicKey(o.raw.copyOf().also { it[0] = 2 }))
        assertNull(NativeCrypto.publicKey(o.raw.copyOfRange(0, 64)))
        assertNull(NativeCrypto.publicKey(null))
        assertNull(NativeCrypto.publicKey(ByteArray(65).also { it[0] = 4 }))
    }

    @Test fun signaturesAreRawRS() {
        val o = TestOffice.create()
        val pk = NativeCrypto.publicKey(o.raw)!!
        val sig = NativeCrypto.unb64u(o.sign("BRLA1|d|e|3"))!!
        assertEquals(64, sig.size)
        assertTrue(NativeCrypto.verify(pk, "BRLA1|d|e|3", sig))
        assertFalse(NativeCrypto.verify(pk, "BRLA1|d|e|4", sig))
        assertFalse(NativeCrypto.verify(pk, "BRLA1|d|e|3", sig.copyOf().also { it[10] = (it[10].toInt() xor 1).toByte() }))
        assertFalse(NativeCrypto.verify(pk, "BRLA1|d|e|3", sig.copyOfRange(0, 63)))
        assertFalse(NativeCrypto.verify(pk, "BRLA1|d|e|3", ByteArray(64)))
        assertFalse(NativeCrypto.verify(NativeCrypto.publicKey(TestOffice.create().raw)!!, "BRLA1|d|e|3", sig))
        // many signatures: r and s with leading zero bytes or a high bit must all survive the DER conversion
        repeat(60) { i -> assertTrue(NativeCrypto.verify(pk, "t$i", NativeCrypto.unb64u(o.sign("t$i"))!!)) }
    }

    @Test fun theRealOfficesSignatureVerifies() {
        // the pin of the real ladder (ladder.py) and a real signature in one of its acknowledgements
        val ack = NativeCrypto.openRoom(key, v.getJSONObject("acks").getJSONObject("plain").getString("sealed"))!!
        val pk = NativeCrypto.publicKey(NativeCrypto.unb64u(ack.getString("ip")))!!
        assertEquals(v.getString("pin_full"), ack.getString("ip"))
        assertTrue(NativeCrypto.verify(pk, "BRLA1|${ack.getString("d")}|${ack.getString("e")}|${ack.getLong("upto")}",
            NativeCrypto.unb64u(ack.getString("is"))!!))
    }

    @Test fun lposEnvelopeIsOpenedByTheOfficeAndKeepsEveryItem() {
        val o = TestOffice.create()
        val items = (1..5).map { q -> q.toLong() to JSONObject().put("lat", 24.7 + q).put("lon", 46.7).put("t", 1_700_000_000_000L + q)
            .put("id", "dev-aaaa-0001").put("name", "زياد").put("src", "app") }
        val s = NativeCrypto.lpos(key, listOf(o.text), "dev-aaaa-0001", "ep1", 1, 5, items, "nonce12345678", 1_700_000_000_500L)
        val (outer, got) = o.read(key, s)!!
        assertEquals("lpos", outer.getString("t"))
        assertEquals(2, outer.getInt("v"))
        assertEquals("dev-aaaa-0001", outer.getString("d"))
        assertEquals("ep1", outer.getString("e"))
        assertEquals(1, outer.getLong("lo"))
        assertEquals(5, outer.getLong("bl"))
        assertEquals("nonce12345678", outer.getString("n"))
        assertEquals(1_700_000_000_500L, outer.getLong("ts"))
        assertFalse(outer.has("b"))                      // the positions are only in the sealed part
        assertEquals(items.map { it.first }, got.map { it.first })
        assertEquals("زياد", got[2].second.getString("name"))
        assertEquals(27.7, got[2].second.getDouble("lat"), 1e-9)
        assertFalse(s.contains("24.7"))
    }

    /** Written for the Python side to open (see _scratch/vt/check_kotlin.py): what the phone really sends. */
    @Test fun writesASealedSampleForPython() {
        val office = v.getJSONArray("office")
        val to = listOf(office.getString(0), office.getString(1))
        val dev = v.getString("dev")
        val epoch = "ep-kotlin-01"
        val items = (1..12).map { q ->
            q.toLong() to JSONObject().put("lat", 24.7 + q * 1e-5).put("lon", 46.7 + q * 1e-5).put("acc", 5.0).put("speed", 8.0)
                .put("cog", 90.0).put("t", v.getLong("now") - 1000L * (12 - q)).put("st", "m").put("pe", 30.0).put("vm", 8.4)
                .put("id", dev).put("name", "Ziad").put("sh", "shiftABC1").put("src", "app")
        }
        val nonce = "kotlinNonce01"
        val s = NativeCrypto.lpos(key, to, dev, epoch, 1, 12, items, nonce, System.currentTimeMillis())
        val dir = File("build/vt").also { it.mkdirs() }
        File(dir, "kotlin_sealed.json").writeText(JSONObject().put("key", v.getString("key")).put("sealed", s).put("dev", dev)
            .put("epoch", epoch).put("n", nonce).put("count", items.size).put("first_lat", items[0].second.getDouble("lat"))
            .put("pin_full", v.getString("pin_full")).toString(), Charsets.UTF_8)
        assertTrue(s.length in 200..90_000)
    }

    @Test fun theRealAckOfAKotlinSealedSampleIsAccepted() {
        val sample = Vectors.resource("kotlin_sealed_sample.json") ?: return        // made by check_kotlin.py (Python opens it, answers it)
        val ack = Vectors.resource("ack_for_kotlin_sample.json") ?: return
        val g = AckGuard(sample.getString("pin_full"), sample.getString("dev"), sample.getString("epoch"))
        val r = g.check(NativeCrypto.openRoom(NativeCrypto.unb64u(sample.getString("key"))!!, ack.getString("sealed")),
            sample.getLong("count"), mapOf(sample.getString("n") to 1000L), 2000L)
        assertTrue(r is AckGuard.Verdict.Ack)
        assertEquals(sample.getLong("count"), (r as AckGuard.Verdict.Ack).upto)
        assertEquals(true, r.watched)
        assertEquals("abc-def-123", r.tunnel)
    }
}
