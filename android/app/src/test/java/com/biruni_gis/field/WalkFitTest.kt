package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The Kotlin copy of walkfit.py against the shared vectors (tests/vectors/walkfit.json). Tolerances are the ones stated in the
 * vector file: 1e-3 m, 1e-4 rad (1e-2 degrees), 1.5e-7 degrees of latitude and longitude; bytes, text, flags and counts exactly.
 */
class WalkFitTest {
    private val vec: JSONObject by lazy { WalkVectors.load("walkfit.json") }
    private val cases: JSONObject get() = vec.getJSONObject("cases")
    private val tolM get() = vec.getJSONObject("tolerance").getDouble("m")
    private val tolRad get() = vec.getJSONObject("tolerance").getDouble("rad")
    private val tolDeg get() = vec.getJSONObject("tolerance").getDouble("deg")
    private val tolLL get() = vec.getJSONObject("tolerance").getDouble("latlon_deg")

    private fun cpx(r: Double, deg: Double) = Cx(r * Math.cos(Math.toRadians(deg)), r * Math.sin(Math.toRadians(deg)))

    private fun bytes(a: JSONArray) = ByteArray(a.length()) { a.getInt(it).toByte() }

    @Test fun everyNumberMatchesThePythonTwin() {
        val p = vec.getJSONObject("params")
        assertEquals(p.length(), WalkFit.PARAMS.size)
        for (k in p.keys()) {
            val mine = WalkFit.PARAMS[k]
            assertNotNull("missing parameter $k", mine)
            assertEquals(k, p.getDouble(k), mine!!, 0.0)
        }
    }

    // ---- codec
    @Test fun base64urlRoundTripsAndRejectsLikePython() {
        val c = cases.getJSONObject("codec")
        val b = c.getJSONArray("b64")
        assertTrue(b.length() >= 7)
        for (i in 0 until b.length()) {
            val e = b.getJSONObject(i)
            val data = bytes(e.getJSONArray("bytes"))
            assertEquals("encode #$i", e.getString("text"), WalkFit.b64uEncode(data))
            assertTrue("decode #$i", data.contentEquals(WalkFit.b64uDecode(e.getString("text"))))
        }
        val r = c.getJSONArray("reject")
        assertTrue(r.length() >= 13)
        for (i in 0 until r.length()) {
            val e = r.getJSONObject(i)
            val got = WalkFit.b64uDecode(e.getString("text"))
            if (e.isNull("bytes")) assertNull("reject #$i ${e.getString("text")}", got)
            else assertTrue("accept #$i", bytes(e.getJSONArray("bytes")).contentEquals(got))
        }
        assertNull(WalkFit.b64uDecode(null))
        assertNull(WalkFit.b64uDecode("A".repeat(9), 8))             // longer than the cap
    }

    @Test fun headingAndIntervalBytes() {
        val c = cases.getJSONObject("codec")
        val h = c.getJSONArray("heading")
        for (i in 0 until h.length()) {
            val e = h.getJSONObject(i)
            val got = if (e.isNull("rad")) WalkFit.headingToByte(Double.NaN) else WalkFit.headingToByte(e.getDouble("rad"))
            if (e.isNull("byte")) assertNull("heading #$i", got) else assertEquals("heading #$i", e.getInt("byte"), got)
        }
        assertNull(WalkFit.headingToByte(Double.POSITIVE_INFINITY))
        val d = c.getJSONArray("dt")
        for (i in 0 until d.length()) {
            val e = d.getJSONObject(i)
            assertEquals("dt #$i", e.getInt("byte"), WalkFit.dtToByte(e.getDouble("ms")))
        }
        assertNull(WalkFit.dtToByte(Double.NaN))
        assertEquals(64.0 * 360 / 256, Math.toDegrees(WalkFit.byteToHeading(64)) , 1e-9)
        assertEquals(100, WalkFit.byteToDt(5))
    }

    @Test fun stepTextsAreStrictAboutLengthAndCount() {
        val steps = cases.getJSONObject("codec").getJSONArray("steps")
        for (i in 0 until steps.length()) {
            val e = steps.getJSONObject(i)
            val n = e.getInt("n")
            val ok = e.getBoolean("decoded_ok")
            if (e.has("s_text")) {
                assertEquals("steps #$i", ok, WalkFit.decodeSteps(e.getString("h_text"), e.getString("s_text"), n) != null)
                continue
            }
            if (e.isNull("h")) {                                            // the 600-step case of the generator
                val enc = WalkFit.encodeSteps(IntArray(600), IntArray(600) { 255 })
                assertNotNull(enc)
                assertEquals(e.getString("h_text"), enc!!.first.take(12))
                assertEquals(ok, WalkFit.decodeSteps(enc.first, enc.second, n) != null)
                continue
            }
            val h = WalkVectors.ints(e.getJSONArray("h"))
            if (e.isNull("h_text")) {                                       // the generator's s had another length: no text at all
                assertNull("steps #$i", WalkFit.encodeSteps(h, IntArray(h.size + 1)))
                assertFalse(ok)
                continue
            }
            assertEquals("steps #$i text", e.getString("h_text"), WalkFit.b64uEncode(ByteArray(h.size) { h[it].toByte() }).take(12))
            assertEquals("steps #$i ok", ok, WalkFit.decodeSteps(e.getString("h_text"), e.getString("h_text"), n) != null)
        }
        assertNull(WalkFit.encodeSteps(IntArray(0), IntArray(0)))
        assertNull(WalkFit.encodeSteps(IntArray(601), IntArray(601)))
        assertNull(WalkFit.encodeSteps(intArrayOf(256), intArrayOf(1)))
        val dec = WalkFit.decodeSteps("AQID", "BAUG", 3)
        assertEquals(listOf(1, 2, 3), dec!!.first.toList())
        assertEquals(listOf(4, 5, 6), dec.second.toList())
    }

    // ---- heading from the rotation vector
    @Test fun yawIsTheTwistAboutGravity() {
        val y = cases.getJSONArray("yaw")
        assertTrue(y.length() >= 12)
        for (i in 0 until y.length()) {
            val e = y.getJSONObject(i)
            val got = WalkFit.yawFromQuat(WalkVectors.doubles(e.getJSONArray("q")), WalkVectors.doubles(e.getJSONArray("q0")))
            val name = e.getString("name")
            if (e.isNull("yaw")) assertNull("yaw $name", got)
            else {
                assertNotNull("yaw $name", got)
                assertTrue("yaw $name: ${e.getDouble("yaw")} vs $got", Math.abs(e.getDouble("yaw") - got!!) <= tolRad)
            }
        }
    }

    // ---- the fit
    private fun cx(a: JSONArray?) = if (a == null) null else Cx(a.getDouble(0), a.getDouble(1))

    private fun zCheck(path: String, exp: JSONArray?, got: DoubleArray?) {
        if (exp == null) { assertNull("$path z", got); return }
        assertNotNull("$path z", got)
        assertEquals("$path |z|", exp.getDouble(0), got!![0], tolM)
        val d = Math.abs(exp.getDouble(1) - got[1])
        assertTrue("$path arg z ${exp.getDouble(1)} vs ${got[1]}", Math.min(d, 360.0 - d) <= tolDeg)
    }

    @Test fun theFitMatchesTheVectors() {
        val fit = cases.getJSONArray("fit")
        assertTrue(fit.length() >= 12)
        for (i in 0 until fit.length()) {
            val e = fit.getJSONObject(i)
            val name = e.getString("name")
            val heads = WalkVectors.ints(e.getJSONArray("h")).map { WalkFit.byteToHeading(it) }.toDoubleArray()
            val r = WalkFit.fitLocal(heads, if (e.isNull("b")) null else cx(e.getJSONArray("b")), if (e.isNull("learned")) null else cx(e.getJSONArray("learned")))
            assertEquals("$name f", e.getInt("f"), r.f)
            assertEquals("$name state", e.getString("state"), r.state)
            zCheck(name, if (e.isNull("z")) null else e.getJSONArray("z"), r.z?.let { doubleArrayOf(it.abs, Math.toDegrees(it.arg).mod(360.0)) })
            val pts = e.getJSONArray("pts")
            assertEquals("$name points", pts.length(), r.pts.size)
            for (k in 0 until pts.length()) {
                assertEquals("$name x[$k]", pts.getJSONArray(k).getDouble(0), r.pts[k].re, tolM)
                assertEquals("$name y[$k]", pts.getJSONArray(k).getDouble(1), r.pts[k].im, tolM)
            }
        }
    }

    private fun segOf(o: JSONObject) = WalkFit.Seg(WalkVectors.optDoubles(o, "a")!!, WalkVectors.optDoubles(o, "b"), o.getInt("n"),
        o.getString("h"), o.getString("s"), WalkVectors.optDoubles(o, "z"), o.getLong("t"), o.getLong("d"))

    @Test fun theFitInLatitudeAndLongitudeMatchesTheVectors() {
        val fit = cases.getJSONArray("fit_latlon")
        assertTrue(fit.length() >= 3)
        for (i in 0 until fit.length()) {
            val e = fit.getJSONObject(i)
            val name = e.getString("name")
            val r = WalkFit.fitSegment(segOf(e.getJSONObject("seg")))
            assertNotNull(name, r)
            assertEquals("$name f", e.getInt("f"), r!!.f)
            assertEquals("$name state", e.getString("state"), r.state)
            zCheck(name, e.getJSONArray("z"), r.z)
            val pts = e.getJSONArray("pts")
            assertEquals("$name points", pts.length(), r.pts.size)
            for (k in 0 until pts.length()) {
                assertEquals("$name lat[$k]", pts.getJSONArray(k).getDouble(0), r.pts[k][0], tolLL)
                assertEquals("$name lon[$k]", pts.getJSONArray(k).getDouble(1), r.pts[k][1], tolLL)
            }
        }
    }

    @Test fun aBrokenSegmentIsNotFitted() {
        val seg = segOf(cases.getJSONArray("fit_latlon").getJSONObject(0).getJSONObject("seg"))
        assertNotNull(WalkFit.fitSegment(seg))
        assertNull(WalkFit.fitSegment(WalkFit.Seg(seg.a, seg.b, seg.n + 1, seg.h, seg.s, null, seg.t, seg.d)))         // count != text
        assertNull(WalkFit.fitSegment(WalkFit.Seg(doubleArrayOf(95.0, 0.0, 1.0), seg.b, seg.n, seg.h, seg.s, null, seg.t, seg.d)))
        assertNull(WalkFit.fitSegment(WalkFit.Seg(seg.a, seg.b, seg.n, "A", seg.s, null, seg.t, seg.d)))
        assertNull(WalkFit.fitSegment(WalkFit.Seg(doubleArrayOf(24.7, Double.NaN, 1.0), seg.b, seg.n, seg.h, seg.s, null, seg.t, seg.d)))
        assertNull(WalkFit.fitSegment(null))
    }

    // ---- the learner
    @Test fun theLearnerMatchesTheVectors() {
        val learn = cases.getJSONArray("learn")
        assertTrue(learn.length() >= 4)
        for (i in 0 until learn.length()) {
            val e = learn.getJSONObject(i)
            val name = e.getString("name")
            val ops = e.getJSONArray("ops")
            val steps = e.getJSONArray("steps")
            assertEquals(ops.length(), steps.length())
            val le = WalkFit.Learner()
            for (k in 0 until ops.length()) {
                val op = ops.getJSONArray(k)
                if (op.getString(0) == "u") le.update(cpx(op.getDouble(1), op.getDouble(2))) else le.resetAngle()
                val s = steps.getJSONObject(k)
                val at = "$name#$k"
                assertEquals("$at learned", s.getBoolean("learned"), le.learned)
                assertEquals("$at segs", s.getInt("segs"), le.segs)
                if (s.isNull("len")) assertNull(le.length) else assertEquals("$at len", s.getDouble("len"), le.length!!, tolM)
                if (s.isNull("ang_deg")) assertNull(le.ang) else assertEquals("$at ang", s.getDouble("ang_deg"), Math.toDegrees(le.ang!!), tolDeg)
                val w = le.wire()
                if (s.isNull("wire")) assertNull("$at wire", w)
                else {
                    assertNotNull("$at wire", w)
                    assertEquals("$at wire m", s.getJSONArray("wire").getDouble(0), w!![0], tolM)
                    assertEquals("$at wire deg", s.getJSONArray("wire").getDouble(1), w[1], 0.1 + 1e-9)    // the wire rounds to 0.1 degree
                }
            }
        }
    }

    @Test fun aKeptStepLengthIsTakenBackWithoutItsAngle() {
        val le = WalkFit.Learner()
        le.restore(0.66, 12)
        assertTrue(le.learned)
        assertNull(le.ang)
        assertNull(le.wire())                         // calibrated length, angle still unknown: no z on the wire
        le.update(cpx(0.7, 30.0))
        assertNotNull(le.wire())
        val bad = WalkFit.Learner()
        bad.restore(2.5, 12)                          // out of range
        bad.restore(0.7, 2)                           // too few segments to count as learned
        bad.restore(Double.NaN, 12)
        assertFalse(bad.learned)
        assertNull(bad.length)
    }

    // ---- radius and points
    @Test fun theRadiusMatchesTheVectors() {
        val r = cases.getJSONArray("radius")
        assertTrue(r.length() >= 9)
        for (i in 0 until r.length()) {
            val e = r.getJSONObject(i)
            val got = WalkFit.radius(e.getDouble("since"), if (e.isNull("to")) null else e.getDouble("to"), e.getBoolean("learned"), e.getDouble("acc"))
            if (e.isNull("r")) assertNull("radius #$i", got) else assertEquals("radius #$i", e.getDouble("r"), got!!, tolM)
        }
    }

    private fun pointCheck(path: String, e: JSONObject?, p: WalkFit.Point?) {
        if (e == null) { assertNull("$path point", p); return }
        assertNotNull("$path point", p)
        assertEquals("$path lat", e.getDouble("lat"), p!!.lat, tolLL)
        assertEquals("$path lon", e.getDouble("lon"), p.lon, tolLL)
        if (e.isNull("r")) assertNull("$path r", p.r) else assertEquals("$path r", e.getDouble("r"), p.r!!, tolM)
        assertEquals("$path state", e.getString("state"), p.state)
        assertEquals("$path since", e.getInt("since"), p.since)
        if (e.isNull("to")) assertNull("$path to", p.to) else assertEquals("$path to", e.getInt("to"), p.to)
        assertEquals("$path n", e.getInt("n"), p.n)
    }

    @Test fun pointsOfASegmentMatchTheVectors() {
        val at = cases.getJSONArray("at")
        val segE = (0 until at.length()).map { at.getJSONObject(it) }.last { it.has("seg") }
        val seg = segOf(segE.getJSONObject("seg"))
        var checked = 0
        for (i in 0 until at.length()) {
            val e = at.getJSONObject(i)
            if (e.has("seg")) continue
            val pt = if (e.isNull("pt")) null else e.getJSONObject("pt")
            when {
                e.has("t") -> pointCheck("at t=${e.getLong("t")}", pt, WalkFit.pointAtTime(seg, e.getLong("t")))
                e.optString("name") == "open without z" -> {
                    val s2 = WalkFit.Seg(seg.a, null, seg.n, seg.h, seg.s, null, seg.t, seg.d)
                    pointCheck("open without z", pt, WalkFit.pointAt(s2, e.getInt("n")))
                }
                e.optString("name") == "closed without z" -> {
                    val s3 = WalkFit.Seg(seg.a, seg.b, seg.n, seg.h, seg.s, null, seg.t, seg.d)
                    pointCheck("closed without z", pt, WalkFit.pointAt(s3, e.getInt("n")))
                }
                else -> pointCheck("at n=${e.getInt("n")}", pt, WalkFit.pointAt(seg, e.getInt("n")))
            }
            checked++
        }
        assertTrue(checked >= 12)
    }

    @Test fun stepTimesStartAtTheSegmentStartAndAreHeldAtTheEnd() {
        val at = cases.getJSONArray("at")
        val seg = segOf((0 until at.length()).map { at.getJSONObject(it) }.last { it.has("seg") }.getJSONObject("seg"))
        val times = WalkFit.stepTimes(seg)!!
        assertEquals(seg.n, times.size)
        assertEquals(seg.t - seg.d + 500, times[0])               // the vector's steps come every 500 ms
        assertTrue(times.all { it <= seg.t })
        assertEquals(times.sorted(), times.toList())
    }

    @Test fun learnedAngleIsCarriedAsTheWireFormat() {
        val w = WalkFit.zToWire(0.70049, Math.toRadians(-10.0))
        assertEquals(0.7, w[0], 1e-12)
        assertEquals(350.0, w[1], 1e-9)
        val z = WalkFit.zFromWire(w)!!
        assertEquals(0.7, z.abs, 1e-9)
        assertNull(WalkFit.zFromWire(doubleArrayOf(2.0, 10.0)))                 // outside 0.30..1.20
        assertNull(WalkFit.zFromWire(doubleArrayOf(0.7)))
        assertNull(WalkFit.zFromWire(doubleArrayOf(Double.NaN, 1.0)))
    }
}
