package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs
import kotlin.math.max

/**
 * The Kotlin copy of walkfit.py against the shared vectors (tests/vectors/walkfit.json and the six reference cases of the
 * similarity fit, tests/vectors/ref_stepfit.json). Tolerances are the ones stated in the vector file: 1e-3 m, 1e-4 rad (1e-2
 * degrees), 1.5e-7 degrees of latitude and longitude, 1e-6 relative for the unit-less fit sums; bytes, text, flags and counts
 * exactly.
 */
class WalkFitTest {
    private val vec: JSONObject by lazy { WalkVectors.load("walkfit.json") }
    private val cases: JSONObject get() = vec.getJSONObject("cases")
    private val tolM get() = vec.getJSONObject("tolerance").getDouble("m")
    private val tolRad get() = vec.getJSONObject("tolerance").getDouble("rad")
    private val tolDeg get() = vec.getJSONObject("tolerance").getDouble("deg")
    private val tolLL get() = vec.getJSONObject("tolerance").getDouble("latlon_deg")
    private val tolRel get() = vec.getJSONObject("tolerance").getDouble("rel")

    private fun bytes(a: JSONArray) = ByteArray(a.length()) { a.getInt(it).toByte() }

    private fun heads(a: JSONArray) = WalkVectors.ints(a).map { WalkFit.byteToHeading(it) }.toDoubleArray()

    private fun cx(a: JSONArray) = Cx(a.getDouble(0), a.getDouble(1))

    private fun cxs(a: JSONArray) = List(a.length()) { cx(a.getJSONArray(it)) }

    private fun relNear(path: String, exp: Double, got: Double) {
        assertTrue("$path: expected $exp, got $got", abs(exp - got) <= max(1e-9, tolRel * abs(exp)))
    }

    private fun cxNear(path: String, exp: JSONArray, got: Cx, tol: Double) {
        WalkVectors.near("$path re", exp.getDouble(0), got.re, tol)
        WalkVectors.near("$path im", exp.getDouble(1), got.im, tol)
    }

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

    // ---- the two-fix fit
    private fun zCheck(path: String, exp: JSONArray?, got: DoubleArray?) {
        if (exp == null) { assertNull("$path z", got); return }
        assertNotNull("$path z", got)
        assertEquals("$path |z|", exp.getDouble(0), got!![0], tolM)
        val d = Math.abs(exp.getDouble(1) - got[1])
        assertTrue("$path arg z ${exp.getDouble(1)} vs ${got[1]}", Math.min(d, 360.0 - d) <= tolDeg)
    }

    @Test fun theFitMatchesTheVectors() {
        val fit = cases.getJSONArray("fit")
        assertTrue(fit.length() >= 9)
        for (i in 0 until fit.length()) {
            val e = fit.getJSONObject(i)
            val name = e.getString("name")
            val r = WalkFit.fitLocal(heads(e.getJSONArray("h")), if (e.isNull("b")) null else cx(e.getJSONArray("b")))
            assertEquals("$name f", e.getInt("f"), r.f)
            assertEquals("$name state", e.getString("state"), r.state)
            zCheck(name, if (e.isNull("z")) null else e.getJSONArray("z"), r.z?.let { doubleArrayOf(it.abs, Math.toDegrees(it.arg).mod(360.0)) })
            val pts = e.getJSONArray("pts")
            assertEquals("$name points", pts.length(), r.pts.size)
            for (k in 0 until pts.length()) {
                assertEquals("$name x[$k]", pts.getJSONArray(k).getDouble(0), r.pts[k].re, tolM)
                assertEquals("$name y[$k]", pts.getJSONArray(k).getDouble(1), r.pts[k].im, tolM)
            }
            assertTrue("$name never f = 2", r.f in 0..1)
        }
    }

    private fun segOf(o: JSONObject) = WalkFit.Seg(WalkVectors.optDoubles(o, "a")!!, WalkVectors.optDoubles(o, "b"), o.getInt("n"),
        o.getString("h"), o.getString("s"), o.getLong("t"), o.getLong("d"))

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
            zCheck(name, if (e.isNull("z")) null else e.getJSONArray("z"), r.z)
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
        assertNull(WalkFit.fitSegment(WalkFit.Seg(seg.a, seg.b, seg.n + 1, seg.h, seg.s, seg.t, seg.d)))         // count != text
        assertNull(WalkFit.fitSegment(WalkFit.Seg(doubleArrayOf(95.0, 0.0, 1.0), seg.b, seg.n, seg.h, seg.s, seg.t, seg.d)))
        assertNull(WalkFit.fitSegment(WalkFit.Seg(seg.a, seg.b, seg.n, "A", seg.s, seg.t, seg.d)))
        assertNull(WalkFit.fitSegment(WalkFit.Seg(doubleArrayOf(24.7, Double.NaN, 1.0), seg.b, seg.n, seg.h, seg.s, seg.t, seg.d)))
        assertNull(WalkFit.fitSegment(null))
    }

    // ---- points of a closed segment
    private fun pointCheck(path: String, e: JSONObject?, p: WalkFit.Point?) {
        if (e == null) { assertNull("$path point", p); return }
        assertNotNull("$path point", p)
        assertEquals("$path lat", e.getDouble("lat"), p!!.lat, tolLL)
        assertEquals("$path lon", e.getDouble("lon"), p.lon, tolLL)
        assertNull("$path r (the two-fix fit has no radius)", p.r)
        assertTrue("$path r in the vector", e.isNull("r"))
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
                e.optString("name") == "open" -> {
                    val s2 = WalkFit.Seg(seg.a, null, seg.n, seg.h, seg.s, seg.t, seg.d)
                    pointCheck("open", pt, WalkFit.pointAt(s2, e.getInt("n")))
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

    // ---- the weighted similarity fit
    @Test fun theNominalPathAndTheAnchorSigmaMatchTheVectors() {
        val sim = cases.getJSONObject("sim")
        val nom = sim.getJSONArray("nominal")
        assertTrue(nom.length() >= 3)
        for (i in 0 until nom.length()) {
            val e = nom.getJSONObject(i)
            val pts = e.getJSONArray("pts")
            val got = if (e.isNull("step")) WalkFit.nominalPath(heads(e.getJSONArray("h"))) else WalkFit.nominalPath(heads(e.getJSONArray("h")), e.getDouble("step"))
            assertEquals("nominal #$i", pts.length(), got.size)
            for (k in 0 until pts.length()) cxNear("nominal #$i[$k]", pts.getJSONArray(k), got[k], tolM)
        }
        val sg = sim.getJSONArray("sigma")
        assertTrue(sg.length() >= 8)
        for (i in 0 until sg.length()) {
            val e = sg.getJSONObject(i)
            assertEquals("sigma #$i", e.getDouble("sigma"), WalkFit.anchorSigma(if (e.isNull("acc")) Double.NaN else e.getDouble("acc")), 1e-12)
        }
    }

    private fun simCheck(name: String, exp: JSONObject?, got: WalkFit.Sim?) {
        if (exp == null) { assertNull("$name fit", got); return }
        assertNotNull("$name fit", got)
        got!!
        cxNear("$name z", exp.getJSONArray("z"), got.z, tolRel * max(1.0, got.z.abs))
        cxNear("$name t", exp.getJSONArray("t"), got.t, tolM)
        cxNear("$name pbar", exp.getJSONArray("pbar"), got.pbar, tolM)
        assertEquals("$name n", exp.getInt("n"), got.n)
        assertEquals("$name dof", exp.getInt("dof"), got.dof)
        if (exp.isNull("s0")) assertNull("$name s0", got.s0) else relNear("$name s0", exp.getDouble("s0"), got.s0!!)
        relNear("$name W", exp.getDouble("W"), got.sumW)
        relNear("$name S", exp.getDouble("S"), got.spread)
        val w = exp.getJSONArray("w")
        assertEquals("$name weights", w.length(), got.w.size)
        for (k in 0 until w.length()) relNear("$name w[$k]", w.getDouble(k), got.w[k])
    }

    @Test fun theSimilarityFitMatchesTheVectors() {
        val fits = cases.getJSONObject("sim").getJSONArray("fit")
        assertTrue(fits.length() >= 7)
        for (i in 0 until fits.length()) {
            val e = fits.getJSONObject(i)
            val w = if (e.isNull("w")) null else WalkVectors.doubles(e.getJSONArray("w"))
            val got = WalkFit.similarityFit(cxs(e.getJSONArray("p")), cxs(e.getJSONArray("q")), WalkVectors.doubles(e.getJSONArray("sigma"))!!, w)
            simCheck(e.getString("name"), if (e.isNull("fit")) null else e.getJSONObject("fit"), got)
        }
    }

    @Test fun theSimilarityFitRefusesWhatCannotBeFitted() {
        val p = listOf(Cx(0.0, 0.0), Cx(5.0, 0.0), Cx(9.0, 4.0))
        val q = p.map { it * Cx(0.8, 0.3) + Cx(2.0, 1.0) }
        val ok = WalkFit.similarityFit(p, q, doubleArrayOf(2.0, 2.0, 2.0))
        assertNotNull(ok)
        assertEquals(0.8, ok!!.z.re, 1e-12)
        assertEquals(0.3, ok.z.im, 1e-12)
        assertEquals(2.0, ok.t.re, 1e-9)
        assertTrue(ok.s0!! < 1e-9)
        assertNull(WalkFit.similarityFit(p, q.take(2), doubleArrayOf(2.0, 2.0, 2.0)))        // unequal lists
        assertNull(WalkFit.similarityFit(p, q, doubleArrayOf(2.0, 2.0)))
        assertNull(WalkFit.similarityFit(p, q, doubleArrayOf(2.0, 2.0, 2.0), doubleArrayOf(1.0, 1.0)))
        assertNull(WalkFit.similarityFit(p, q, doubleArrayOf(2.0, 2.0, 0.0)))                  // a zero sigma is an infinite weight
        assertNull(WalkFit.similarityFit(p, q, doubleArrayOf(2.0, Double.NaN, 2.0)))
        assertNull(WalkFit.similarityFit(p, q, doubleArrayOf(2.0, 2.0, 2.0), doubleArrayOf(1.0, -1.0, 1.0)))
        assertNull(WalkFit.similarityFit(listOf(Cx.ZERO), listOf(Cx.ZERO), doubleArrayOf(1.0)))
        // a large offset of the coordinates does not change z
        val far = WalkFit.similarityFit(p.map { it + Cx(5e5, 0.0) }, q.map { it + Cx(5e5, 3e6) }, doubleArrayOf(2.0, 2.0, 2.0))
        assertEquals(0.8, far!!.z.re, 1e-9)
    }

    @Test fun thePathCovarianceMatchesTheVectors() {
        val pcs = cases.getJSONObject("sim").getJSONArray("pathcov")
        assertTrue(pcs.length() >= 6)
        for (i in 0 until pcs.length()) {
            val e = pcs.getJSONObject(i)
            val got = WalkFit.pathCov(heads(e.getJSONArray("h")), e.getInt("i0"), e.getInt("i1"))
            val exp = e.getJSONArray("pc")
            for (k in 0 until 3) assertTrue("pathcov #$i[$k]: ${exp.getDouble(k)} vs ${got[k]}", abs(exp.getDouble(k) - got[k]) <= 1e-9 + tolRel * abs(exp.getDouble(k)))
        }
    }

    /** The fit of the first four anchors of the made-up run behind the ellipse vectors (the "five" fit lists its anchors). */
    private fun ellipseFixture(): Triple<DoubleArray, List<Cx>, WalkFit.Sim?> {
        val sim = cases.getJSONObject("sim")
        val h = heads(sim.getJSONArray("pathcov").getJSONObject(0).getJSONArray("h"))
        val five = (0 until sim.getJSONArray("fit").length()).map { sim.getJSONArray("fit").getJSONObject(it) }.first { it.getString("name") == "five" }
        val nodes = intArrayOf(0, 60, 130, 190, 255)
        val path = WalkFit.nominalPath(h)
        val q = cxs(five.getJSONArray("q"))
        val sg = WalkVectors.doubles(five.getJSONArray("sigma"))!!
        fun fit(k: Int) = WalkFit.windowFit((0 until k).map { WalkFit.Anchor(path[nodes[it]], q[it], sg[it], nodes[it]) })
        return Triple(h, path.toList(), fit(4)).also { assertNotNull(fit(2)) }
    }

    @Test fun theEllipseMatchesTheVectors() {
        val (h, path, f4) = ellipseFixture()
        val nodes = intArrayOf(0, 60, 130, 190)
        val ell = cases.getJSONObject("sim").getJSONArray("ellipse")
        var checked = 0
        for (i in 0 until ell.length()) {
            val e = ell.getJSONObject(i)
            if (e.has("two_anchors")) continue
            val node = e.getInt("node")
            val near = nodes.minWith(compareBy({ abs(it - node) }, { it }))
            assertEquals("near of node $node", e.getInt("near"), near)
            val got = WalkFit.ellipse95(f4, path[node], WalkFit.pathCov(h, near, node))
            if (e.isNull("ell")) { assertNull("ellipse at $node", got); continue }
            assertNotNull("ellipse at $node", got)
            val exp = e.getJSONArray("ell")
            WalkVectors.near("major at $node", exp.getDouble(0), got!![0], tolM)
            WalkVectors.near("minor at $node", exp.getDouble(1), got[1], tolM)
            if (exp.getDouble(0) - exp.getDouble(1) >= 0.0015) WalkVectors.near("bearing at $node", exp.getDouble(2), got[2], tolDeg)
            else assertTrue("bearing of a near-circle at $node: ${got[2]}", got[2] >= 0.0 && got[2] < 180.0)
            checked++
        }
        assertTrue(checked >= 5)
    }

    @Test fun twoAnchorsHaveNoEllipse() {
        val (h, path, _) = ellipseFixture()
        val sim = cases.getJSONObject("sim")
        val five = (0 until sim.getJSONArray("fit").length()).map { sim.getJSONArray("fit").getJSONObject(it) }.first { it.getString("name") == "five" }
        val q = cxs(five.getJSONArray("q"))
        val sg = WalkVectors.doubles(five.getJSONArray("sigma"))!!
        val f2 = WalkFit.windowFit(listOf(WalkFit.Anchor(path[0], q[0], sg[0], 0), WalkFit.Anchor(path[60], q[1], sg[1], 60)))
        assertNotNull(f2)
        assertNull(f2!!.s0)
        assertNull(WalkFit.ellipse95(f2, path[30], WalkFit.pathCov(h, 0, 30)))
        assertNull(WalkFit.ellipse95(null, path[30], WalkFit.pathCov(h, 0, 30)))
        val f4 = ellipseFixture().third
        assertNull(WalkFit.ellipse95(f4, path[30], doubleArrayOf(0.0, 0.0)))                       // a covariance that is not 3 numbers
        assertNull(WalkFit.ellipse95(f4, path[30], doubleArrayOf(0.0, Double.NaN, 0.0)))
        assertNull(WalkFit.ellipse95(f4, Cx(Double.NaN, 0.0), doubleArrayOf(0.0, 0.0, 0.0)))
    }

    @Test fun theSixReferenceCasesAreReproduced() {
        val ref = WalkVectors.load("ref_stepfit.json").getJSONArray("cases")
        assertEquals(6, ref.length())
        val oE = 500000.0
        val oN = 3000000.0
        var worstMu = 0.0; var worstAlpha = 0.0; var worstT = 0.0; var worstS0 = 0.0; var worstSa = 0.0; var worstAxis = 0.0; var worstBearing = 0.0
        for (ci in 0 until ref.length()) {
            val c = ref.getJSONObject(ci)
            val name = c.getString("name")
            val st = c.getJSONObject("steps")
            val hd = st.getJSONArray("heading_deg")
            val th = DoubleArray(hd.length()) { Math.toRadians(90.0 - hd.getDouble(it)) }       // the reference is clockwise from north
            val lens = st.getJSONArray("length_m")
            for (k in 0 until lens.length()) assertEquals(0.7, lens.getDouble(k), 1e-12)
            val path = WalkFit.nominalPath(th, 0.7)
            val ctl = c.getJSONArray("control")
            val nodes = IntArray(ctl.length()) { ctl.getJSONObject(it).getInt("node") }
            val fit = WalkFit.similarityFit(List(ctl.length()) { path[nodes[it]] },
                List(ctl.length()) { Cx(ctl.getJSONObject(it).getDouble("x") - oE, ctl.getJSONObject(it).getDouble("y") - oN) },
                DoubleArray(ctl.length()) { ctl.getJSONObject(it).getDouble("sigma_m") })
            assertNotNull(name, fit)
            fit!!
            val e = c.getJSONObject("expected")
            worstMu = max(worstMu, abs(fit.z.abs - e.getDouble("mu")))
            val dAlpha = (Math.toDegrees(fit.z.arg) - e.getDouble("alpha_deg") + 180.0).mod(360.0) - 180.0
            worstAlpha = max(worstAlpha, abs(dAlpha))
            worstT = max(worstT, max(abs(fit.t.re + oE - e.getDouble("tx")), abs(fit.t.im + oN - e.getDouble("ty"))))
            if (e.isNull("sigma0")) {
                assertEquals("$name dof", 0, fit.dof)
                assertEquals("$name dof expected", 0, e.getInt("dof"))
                assertNull("$name s0", fit.s0)
            } else {
                assertEquals("$name dof", e.getInt("dof"), fit.dof)
                val sa = Math.toDegrees(fit.s0!! / (fit.z.abs * Math.sqrt(fit.spread)))
                worstS0 = max(worstS0, abs(fit.s0 - e.getDouble("sigma0")))
                worstSa = max(worstSa, abs(sa - e.getDouble("sigma_alpha_deg")))
            }
            val exps = c.getJSONArray("ellipse95_m")
            for (k in 0 until exps.length()) {
                val ex = exps.getJSONObject(k)
                val n = ex.getInt("node")
                val near = nodes.minWith(compareBy({ abs(it - n) }, { it }))
                val got = WalkFit.ellipse95(fit, path[n], WalkFit.pathCov(th, near, n, 0.7))
                if (ex.isNull("major")) { assertNull("$name node $n: no ellipse", got); continue }
                assertNotNull("$name node $n", got)
                worstAxis = max(worstAxis, max(abs(got!![0] - ex.getDouble("major")), abs(got[1] - ex.getDouble("minor"))))
                if (ex.getDouble("major") - ex.getDouble("minor") >= 0.0015) {
                    worstBearing = max(worstBearing, abs((got[2] - ex.getDouble("bearing_deg") + 90.0).mod(180.0) - 90.0))
                }
            }
        }
        assertTrue("scale mu to $worstMu", worstMu < 1e-6)
        assertTrue("rotation alpha to $worstAlpha degrees", worstAlpha < 1e-4)
        assertTrue("translation to $worstT m", worstT < 0.002)
        assertTrue("sigma0 to $worstS0, sigma_alpha to $worstSa", worstS0 < 1e-5 && worstSa < 1e-5)
        assertTrue("ellipse axes to $worstAxis m", worstAxis < 0.001)
        assertTrue("ellipse bearings to $worstBearing degrees", worstBearing < 0.05)
    }

    // ---- the window fit
    private fun anchorsOf(h: DoubleArray, a: JSONArray): List<WalkFit.Anchor> {
        val path = WalkFit.nominalPath(h)
        return List(a.length()) {
            val r = a.getJSONArray(it)
            WalkFit.Anchor(path[r.getInt(0)], Cx(r.getDouble(1), r.getDouble(2)), r.getDouble(3), r.getInt(0))
        }
    }

    @Test fun theWindowFitMatchesTheVectors() {
        val win = cases.getJSONArray("window")
        assertTrue(win.length() >= 9)
        val got = HashMap<String, WalkFit.Sim?>()
        for (i in 0 until win.length()) {
            val e = win.getJSONObject(i)
            val fit = WalkFit.windowFit(anchorsOf(heads(e.getJSONArray("h")), e.getJSONArray("anchors")))
            got[e.getString("name")] = fit
            simCheck(e.getString("name"), if (e.isNull("fit")) null else e.getJSONObject("fit"), fit)
        }
        assertEquals(4, got["four"]!!.n)
        assertEquals(6, got["six"]!!.n)
        assertEquals("only the last six anchors", 6, got["seven uses the last six"]!!.n)
        assertNotNull(got["two"])
        assertNull("two anchors with few steps", got["two, few steps"])
        assertNull("a step length out of range", got["scale too long"])
        assertNull("one anchor", got["one"])
        assertNull("no spread", got["same node"])
    }

    @Test fun aDisplacedAnchorLosesWeightAndNothingIsRejected() {
        val e = (0 until cases.getJSONArray("window").length()).map { cases.getJSONArray("window").getJSONObject(it) }
            .first { it.getString("name") == "six, one displaced" }
        val fit = WalkFit.windowFit(anchorsOf(heads(e.getJSONArray("h")), e.getJSONArray("anchors")))!!
        assertEquals(6, fit.n)                                                  // every anchor stays in the fit
        val base = 1.0 / (2.5 * 2.5)
        assertEquals("the displaced anchor has the smallest weight", 3, fit.w.indices.minByOrNull { fit.w[it] })
        assertTrue("and it lost most of it: ${fit.w[3] / base}", fit.w[3] < 0.1 * base)
        assertTrue(fit.w.all { it > 0.0 })
        // fewer than four anchors: no re-weighting at all
        val three = anchorsOf(heads(e.getJSONArray("h")), e.getJSONArray("anchors")).take(3)
        val f3 = WalkFit.windowFit(three)!!
        for (k in three.indices) assertEquals(1.0 / (three[k].sigma * three[k].sigma), f3.w[k], 1e-12)
    }

    // ---- the live estimate, inflation, turning, bound
    @Test fun theLiveEstimateMatchesTheVectors() {
        val live = cases.getJSONArray("live")
        assertTrue(live.length() >= 9)
        for (i in 0 until live.length()) {
            val e = live.getJSONObject(i)
            val name = e.getString("name")
            val h = heads(e.getJSONArray("h"))
            val an = e.getJSONArray("anchors")
            val anchors = anchorsOf(h, an)
            val k = e.getInt("k")
            val now = e.getInt("now")
            val path = WalkFit.nominalPath(h)
            val fit = if (name == "fit missing") null else WalkFit.windowFit(anchors)
            val lastRow = an.getJSONArray(an.length() - 1)
            val got = WalkFit.liveEstimate(fit, k, path[now], WalkFit.pathCov(h, lastRow.getInt(0), now), Cx(lastRow.getDouble(1), lastRow.getDouble(2)))
            if (e.isNull("est")) { assertNull("live $name", got); continue }
            assertNotNull("live $name", got)
            got!!
            val exp = e.getJSONObject("est")
            WalkVectors.near("$name x", exp.getDouble("x"), got.x, tolM)
            WalkVectors.near("$name y", exp.getDouble("y"), got.y, tolM)
            assertEquals("$name k", exp.getInt("k"), got.k)
            if (exp.isNull("r")) {
                assertNull("$name r", got.r)
                assertNull("$name el", got.el)
            } else {
                assertEquals("$name r", exp.getDouble("r"), got.r!!, 1e-9)
                assertNotNull("$name el", got.el)
                val el = exp.getJSONArray("el")
                WalkVectors.near("$name major", el.getDouble(0), got.el!![0], tolM)
                WalkVectors.near("$name minor", el.getDouble(1), got.el[1], tolM)
                WalkVectors.near("$name bearing", el.getDouble(2), got.el[2], tolDeg)
            }
        }
    }

    @Test fun theRadiusIsTheMajorSemiAxisTimesTheInflationOfTheAnchorCount() {
        val live = cases.getJSONArray("live")
        val seen = HashSet<Int>()
        for (i in 0 until live.length()) {
            val e = live.getJSONObject(i)
            if (e.isNull("est") || e.getJSONObject("est").isNull("r")) continue
            val h = heads(e.getJSONArray("h"))
            val an = e.getJSONArray("anchors")
            val fit = WalkFit.windowFit(anchorsOf(h, an))
            val last = an.getJSONArray(an.length() - 1).getInt(0)
            val k = e.getInt("k")
            val raw = WalkFit.ellipse95(fit, WalkFit.nominalPath(h)[e.getInt("now")], WalkFit.pathCov(h, last, e.getInt("now")))!!
            val f = WalkFit.inflation(k)!!
            val got = WalkFit.liveEstimate(fit, k, WalkFit.nominalPath(h)[e.getInt("now")], WalkFit.pathCov(h, last, e.getInt("now")), null)!!
            assertEquals("r at k=$k", WalkFit.rnd(raw[0] * f * 10.0) / 10.0, got.r!!, 1e-12)
            assertEquals("minor at k=$k", raw[1] * f, got.el!![1], 1e-9)
            assertEquals("bearing at k=$k", raw[2], got.el[2], 1e-9)
            seen.add(k)
        }
        assertTrue("k = 3, 4, 5 and 6 are all in the vectors: $seen", seen.containsAll(listOf(3, 4, 5, 6)))
    }

    @Test fun theLiveEstimateSaysNothingItCannotSay() {
        val pc = doubleArrayOf(0.0, 0.0, 0.0)
        assertNull(WalkFit.liveEstimate(null, 0, Cx.ZERO, pc, Cx(1.0, 1.0)))
        assertNull(WalkFit.liveEstimate(null, -2, Cx.ZERO, pc, Cx(1.0, 1.0)))
        assertNull("one anchor and no position of it", WalkFit.liveEstimate(null, 1, Cx.ZERO, pc, null))
        val one = WalkFit.liveEstimate(null, 3, Cx.ZERO, pc, Cx(4.0, 5.0))!!                      // no valid fit: the last anchor, as k = 1
        assertEquals(1, one.k)
        assertEquals(4.0, one.x, 0.0)
        assertNull(one.r)
        assertNull(one.el)
    }

    @Test fun inflationFollowsTheTable() {
        val inf = cases.getJSONArray("inflation")
        assertTrue(inf.length() >= 10)
        for (i in 0 until inf.length()) {
            val e = inf.getJSONObject(i)
            val n = e.getInt("n")
            if (e.isNull("f")) assertNull("n=$n", WalkFit.inflation(n))
            else {
                assertEquals("n=$n", e.getDouble("f"), WalkFit.inflation(n)!!, 1e-12)
                assertEquals("n=$n understated", e.getDouble("f_under"), WalkFit.inflation(n, true)!!, 1e-12)
            }
        }
        assertEquals(listOf(1.60, 1.5225, 1.3103, 1.30, 1.30), listOf(3, 4, 5, 6, 40).map { WalkFit.inflation(it) })
        assertEquals(1.61, WalkFit.inflation(3, true)!!, 0.0)
        assertEquals(1.61, WalkFit.inflation(8, true)!!, 0.0)
        assertNull(WalkFit.inflation(2, true))
    }

    @Test fun turningMatchesTheVectors() {
        val t = cases.getJSONArray("turn")
        assertTrue(t.length() >= 10)
        for (i in 0 until t.length()) {
            val e = t.getJSONObject(i)
            assertEquals("turn ${e.getString("name")}", e.getDouble("deg"), WalkFit.turningDeg(heads(e.getJSONArray("h"))), tolDeg)
        }
        // an incomplete trailing block of 6 steps is ignored
        val h = DoubleArray(11) { WalkFit.byteToHeading(10) }
        for (k in 6 until 11) h[k] = WalkFit.byteToHeading(100)
        assertEquals(0.0, WalkFit.turningDeg(h), 0.0)
    }

    @Test fun theBoundOnlyRaisesAWarning() {
        val b = cases.getJSONArray("bound")
        assertTrue(b.length() >= 12)
        for (i in 0 until b.length()) {
            val e = b.getJSONObject(i)
            val got = WalkFit.boundExceeded(if (e.isNull("dist")) Double.NaN else e.getDouble("dist"), e.getDouble("steps"), e.getDouble("lost"),
                if (e.isNull("acc_a")) Double.POSITIVE_INFINITY else e.getDouble("acc_a"), e.getDouble("acc_b"))
            assertEquals("bound #$i", e.getBoolean("exceeded"), got)
        }
    }
}
