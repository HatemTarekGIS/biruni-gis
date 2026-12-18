package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * WalkCore: the clock mapping, pause and resume, chunking, the order of steps and fixes, a carry change, the live estimate
 * (what it says with one, two, three and more anchors) and that nothing is kept for the next shift.
 */
class WalkCoreTest {
    private val lat0 = 24.7
    private val lon0 = 46.7
    private val wall0 = 1_800_000_000_000L

    private fun qz(rad: Double) = doubleArrayOf(0.0, 0.0, Math.sin(rad / 2), Math.cos(rad / 2))

    private fun qmul(a: DoubleArray, b: DoubleArray): DoubleArray {
        val (ax, ay, az, aw) = a.toList()
        val (bx, by, bz, bw) = b.toList()
        return doubleArrayOf(aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)
    }

    /** A walker: 0.7 m steps every 555 ms along a heading, the phone's rotation vector at 5 Hz, a fix when the policy asks for one. */
    private inner class Sim(var core: WalkCore = WalkCore(5_000L, wall0, true, 0.9, false)) {
        var e = 5_000L
        var w = wall0
        val items = ArrayList<JSONObject>()
        var x = 0.0
        var y = 0.0
        var heading = 0.0               // radians, counter-clockwise from east: the phone's yaw is the same (reference at the first sample)
        var tiltRad = 0.0
        var steps = 0L
        var nextStep = 6_000L
        var nextRot = 5_200L
        val fixSteps = ArrayList<Long>()     // the steps walked when each accepted fix was handed in
        var fixLat = 0.0                     // the last fix handed in
        var fixLon = 0.0

        fun take(b: List<List<JSONObject>>) { for (x in b) items.addAll(x) }

        fun feed(upTo: Long) {
            while (nextRot <= upTo) {
                val q = qmul(qz(heading), doubleArrayOf(Math.sin(tiltRad / 2), 0.0, 0.0, Math.cos(tiltRad / 2)))
                core.feedRotation(nextRot, q[0].toFloat(), q[1].toFloat(), q[2].toFloat(), q[3].toFloat())
                nextRot += 200
            }
            while (nextStep <= upTo) {
                x += 0.7 * Math.cos(heading); y += 0.7 * Math.sin(heading)
                steps++
                core.feedStep(nextStep)
                core.feedCount(nextStep, steps)
                nextStep += 555
            }
        }

        fun fix(acc: Double = 5.0) {
            val ll = WalkFit.fromPlane(lat0, lon0, x, y)
            fixSteps.add(steps)
            fixLat = ll[0]; fixLon = ll[1]
            take(core.onFix(e, w, ll[0], ll[1], acc, 600.0, 1.2))
        }

        /** One second of walking; a fix is given when the policy wants one and `fixes` is true. */
        fun second(fixes: Boolean = true) {
            e += 1000; w += 1000
            feed(e)
            take(core.tick(e, w))
            if (fixes && core.gpsMs != null) fix()
        }

        fun run(seconds: Int, fixes: Boolean = true) { repeat(seconds) { second(fixes) } }

        /** Walks until the run holds n anchors (stops right after the fix that made it so). */
        fun untilAnchors(n: Int) {
            var guard = 0
            while (core.runAnchors < n && guard++ < 4000) second()
            assertEquals("the run reached $n anchors", n, core.runAnchors)
        }

        fun dump(from: Int = 0) = items.drop(from).joinToString(" | ") { "g${it.optInt("g")}@${(it.getLong("t") - wall0) / 1000}${if (it.optInt("g") == 4) "[n${it.getInt("n")} c${it.getInt("c")} f${it.getInt("f")} b${it.has("b")} ${it.optString("why")}]" else ""}" }

        fun segs() = items.filter { it.optInt("g") == 4 }
        fun fixes() = items.filter { it.optInt("g") == 0 }
    }

    private fun core(s: Sim) = s.core

    // ---- a walk becomes fixes and segments, and nothing is learned

    @Test fun aWalkGivesFixesAndClosedSegmentsAndSendsNoLearnedZ() {
        val s = Sim()
        s.run(900)
        s.take(core(s).stop(s.e, s.w))
        val segs = s.segs()
        assertTrue("${segs.size} segments", segs.size >= 8)
        assertTrue(s.fixes().size >= 8)
        for (g in segs) {
            assertEquals(Items.SEG, Items.kind(g))
            assertEquals(g.getInt("n"), WalkFit.b64uDecode(g.getString("h"))!!.size)
            assertEquals(g.getInt("n"), WalkFit.b64uDecode(g.getString("s"))!!.size)
            assertTrue(g.getLong("t") >= wall0)
            assertFalse("no z on a chunk: nothing is learned", g.has("z"))
            assertTrue("f is 0 or 1, never 2", g.getInt("f") in 0..1)
        }
        // the closed ones are fitted by the two-fix check; a segment has its own closing fix
        val closed = segs.filter { it.has("b") }
        assertTrue(closed.size >= 6)
        assertTrue(closed.count { it.getInt("f") == 1 } >= 6)
        assertEquals(s.items.map { it.getLong("t") }.sorted(), s.items.map { it.getLong("t") }.sortedBy { it })
        for (p in s.fixes()) assertTrue(p.getString("st") in Items.WALK_ST)
        assertEquals("a clean walk is never warned about", 0, core(s).warned)
        assertEquals(0, core(s).rejected)
    }

    @Test fun everyStepUpToAFixComesBeforeTheFix() {
        val s = Sim()
        s.run(120)                                      // a walk under way, a segment open
        var guard = 0
        while (core(s).gpsMs == null && guard++ < 600) s.second(fixes = false)
        assertTrue("a fix is due at last: ${s.dump()}", core(s).gpsMs != null)
        val last = s.fixSteps.last()
        // one more second of sensor data arrives, but nobody pumps it: the fix itself must bring those steps in first
        s.e += 1000; s.w += 1000
        s.feed(s.e)
        s.fix()
        s.take(core(s).stop(s.e, s.w))                  // the policy hands its items out in batches: this takes the waiting batch
        val closing = s.segs().last { it.has("b") }
        assertEquals("steps in the segment: ${s.dump()}", (s.steps - last).toInt(), closing.getInt("n"))
        // and the fix item comes after the segment that it closes
        val ixSeg = s.items.indexOf(closing)
        val ixFix = s.items.indexOfLast { it.optInt("g") == 0 }
        assertTrue(ixSeg < ixFix)
    }

    // ---- the wall clock

    @Test fun aWallClockJumpDoesNotInventTimeOrStretchASegment() {
        val s = Sim()
        s.run(40)
        val before = s.items.size
        s.w += 3_600_000L                                // the owner (or the network) sets the clock an hour ahead
        s.run(120)
        s.take(core(s).stop(s.e, s.w))
        val late = s.items.drop(before)
        assertTrue(late.isNotEmpty())
        for (it in s.items) {
            val t = it.getLong("t")
            assertTrue("$t", t in wall0..(wall0 + 3_600_000L + 200_000L))
            assertFalse("no item may land inside the jump: $t", t > wall0 + 100_000L && t < wall0 + 3_600_000L)
        }
        for (g in s.segs()) assertTrue("${g.getLong("d")}", g.getLong("d") <= 200_000L)       // durations are elapsed time
        assertEquals(s.items.map { it.getLong("t") }.sorted(), s.items.map { it.getLong("t") })
    }

    // ---- pause and resume

    @Test fun pauseHandsOutWhatWaitsAndResumeStartsFresh() {
        val s = Sim()
        s.run(900)
        assertTrue("the run had anchors", core(s).runAnchors >= 2)
        s.take(core(s).pause(s.e, s.w))
        assertTrue(core(s).paused)
        assertEquals("a pause ends the run", 0, core(s).runAnchors)
        assertNull(core(s).gpsMs)
        assertNull(core(s).dueElapsed(s.e))
        val n = s.items.size
        s.e += 5000; s.w += 5000
        s.feed(s.e)                                      // sensor events while paused are not kept
        assertTrue(core(s).tick(s.e, s.w).isEmpty())
        assertTrue(core(s).onFix(s.e, s.w, lat0, lon0, 5.0, null, null).isEmpty())
        assertEquals(n, s.items.size)
        core(s).resume(s.e, s.w)
        assertFalse(core(s).paused)
        assertEquals("q", core(s).state)
        assertEquals("a new policy: no anchors yet", 0, core(s).runAnchors)
        assertNull("and nothing to say about the position", core(s).estimate(s.e))
        val mark = s.items.size
        s.run(400)
        val fresh = s.segs().filter { s.items.indexOf(it) >= mark }
        assertTrue(s.dump(mark), fresh.isNotEmpty())
        assertTrue(fresh.none { it.has("z") })
    }

    // ---- chunking at 600

    @Test fun aLongSegmentIsSentInChunksOfAtMostSixHundredSteps() {
        val s = Sim()
        s.run(3)                                         // the first fix
        s.run(740, fixes = false)                        // about 1330 steps with no fix at all
        s.take(core(s).stop(s.e, s.w))
        val ch = s.segs().sortedBy { it.getInt("c") }
        assertEquals(listOf(0, 1, 2), ch.map { it.getInt("c") })
        assertEquals(listOf(600, 600), ch.take(2).map { it.getInt("n") })
        assertEquals(s.steps - s.fixSteps[0], ch.sumOf { it.getInt("n").toLong() })
        assertEquals(1, ch.map { it.getInt("i") }.toSet().size)
        assertTrue(ch[0].has("a") && !ch[1].has("a") && !ch[2].has("a"))
        assertEquals(listOf(0, 0, 1), ch.map { it.getInt("e") })
        assertEquals("cap", ch[0].getString("why"))
        assertEquals("end", ch[2].getString("why"))
        assertFalse(ch[2].has("b"))
        assertTrue(ch.all { it.getInt("n") in 1..600 })
    }

    // ---- a carry change

    @Test fun aCarryChangeClosesTheSegmentAndRenewsTheHeadingReference() {
        val s = Sim()
        s.run(200)
        s.tiltRad = Math.toRadians(70.0)                  // out of the pocket into the hand: the phone's tilt changes and stays
        s.run(300)
        s.take(core(s).stop(s.e, s.w))
        val carried = s.segs().filter { it.optString("why") == "carry" }
        assertEquals("one segment broke for the carry: ${s.dump()}", 1, carried.size)
        assertFalse("a carry break has no closing fix", carried[0].has("b"))
        // the heading bytes after the change are against the new reference: a walk on the same heading reads the same bytes
        val ix = s.items.indexOf(carried[0])
        val after = s.items.drop(ix).filter { it.optInt("g") == 4 && it.has("b") }
        assertTrue(s.dump(), after.isNotEmpty())
        for (g in after) {
            val bytes = WalkFit.b64uDecode(g.getString("h"))!!
            assertTrue("headings stay near the walk's own (0): ${bytes.map { it.toInt() and 0xFF }.toSet()}",
                bytes.all { val v = it.toInt() and 0xFF; v <= 3 || v >= 253 })
        }
    }

    @Test fun aCarryChangeEmptiesTheRunSoTheEstimateIsTheLastFixUntilTheNextOne() {
        val s = Sim()
        s.untilAnchors(4)
        assertTrue(core(s).estimate(s.e)!!.k >= 3)
        s.tiltRad = Math.toRadians(70.0)
        var guard = 0
        while (core(s).runAnchors > 0 && guard++ < 120) s.second(fixes = false)
        assertEquals("the carry change emptied the run", 0, core(s).runAnchors)
        val est = core(s).estimate(s.e)!!
        assertEquals("only the last fix is left", 1, est.k)
        assertNull(est.r)
        assertNull(est.el)
        assertEquals(s.fixLat, est.lat, 1e-9)
        assertEquals(s.fixLon, est.lon, 1e-9)
        // the next fix starts a run again, with one anchor
        var more = 0
        while (core(s).runAnchors == 0 && more++ < 400) s.second()
        assertEquals(1, core(s).runAnchors)
        s.take(core(s).stop(s.e, s.w))
        val carried = s.segs().filter { it.optString("why") == "carry" }
        assertEquals("the open segment was closed by the carry change: ${s.dump()}", 1, carried.size)
        assertFalse(carried[0].has("b"))
    }

    // ---- nothing is kept for the next shift

    @Test fun nothingIsKeptForTheNextShift() {
        val a = Sim()
        a.run(900)
        assertTrue(core(a).runAnchors >= 3)
        a.take(core(a).stop(a.e, a.w))
        assertEquals("the end of the shift empties the run", 0, core(a).runAnchors)
        val b = Sim(WalkCore(9_000L, wall0 + 86_400_000L, true, 0.8, false))
        b.e = 9_000L; b.w = wall0 + 86_400_000L; b.nextStep = 10_000L; b.nextRot = 9_200L
        assertEquals(0, b.core.runAnchors)
        assertEquals(0, b.core.warned)
        assertEquals(0, b.core.rejected)
        assertNull("no position before the first fix", b.core.estimate(b.e))
        b.untilAnchors(1)
        val est = b.core.estimate(b.e)!!
        assertEquals("the first fix of a shift is one anchor, whatever the shift before knew", 1, est.k)
        assertNull(est.r)
        b.run(150)
        b.take(b.core.stop(b.e, b.w))
        assertTrue(b.segs().isNotEmpty())
        assertTrue(b.segs().none { it.has("z") })
    }

    // ---- the photo under a poor sky

    @Test fun theEstimateIsNullBeforeAFix() {
        val s = Sim()
        assertNull(core(s).estimate(s.e))
        s.second(fixes = false)
        assertNull(core(s).estimate(s.e))
    }

    @Test fun oneAnchorGivesTheAnchorItselfWithNoRadius() {
        val s = Sim()
        s.untilAnchors(1)
        val est = core(s).estimate(s.e)!!
        assertEquals(1, est.k)
        assertNull(est.r)
        assertNull(est.el)
        assertEquals(s.fixLat, est.lat, 1e-9)
        assertEquals(s.fixLon, est.lon, 1e-9)
        assertNotNull(est.i)
        assertTrue(est.ageMs in 0..5_000L)
    }

    @Test fun twoAnchorsGiveAPositionWithNoRadius() {
        val s = Sim()
        s.untilAnchors(2)
        val est = core(s).estimate(s.e)!!
        assertEquals(2, est.k)
        assertNull("two anchors: no radius", est.r)
        assertNull("and no ellipse", est.el)
        val truth = WalkFit.fromPlane(lat0, lon0, s.x, s.y)
        assertTrue(WalkFit.distM(truth[0], truth[1], est.lat, est.lon) < 5.0)
    }

    @Test fun threeOrMoreAnchorsGiveARadiusAndAnEllipseAndKStopsAtSix() {
        val s = Sim()
        for (n in 3..8) {
            s.untilAnchors(n)
            s.e += 1000; s.w += 1000
            s.feed(s.e)
            s.take(core(s).pump(s.e, s.w, force = true))
            val est = core(s).estimate(s.e)!!
            assertEquals("anchors $n", minOf(n, WalkFit.WIN_MAX), est.k)
            assertNotNull("a radius with $n anchors", est.r)
            val el = est.el
            assertNotNull("an ellipse with $n anchors", el)
            assertEquals(3, el!!.size)
            assertEquals("r is the ellipse's major semi-axis", est.r!!, el[0], 1e-12)
            assertTrue("0 <= minor <= major: ${el.toList()}", el[1] >= 0.0 && el[1] <= el[0])
            assertTrue("bearing in [0, 180): ${el[2]}", el[2] >= 0.0 && el[2] < 180.0)
            assertTrue("a radius of ${est.r}", est.r!! > 0.0 && est.r!! < 100.0)
            val truth = WalkFit.fromPlane(lat0, lon0, s.x, s.y)
            val off = WalkFit.distM(truth[0], truth[1], est.lat, est.lon)
            assertTrue("estimate off by $off m with $n anchors", off < 4.0)
            assertTrue(est.n >= 0)
        }
    }

    @Test fun theEstimateIsNullWhilePaused() {
        val s = Sim()
        s.run(60)
        s.take(core(s).pause(s.e, s.w))
        assertNull(core(s).estimate(s.e))
    }

    // ---- a fix far beyond the steps

    @Test fun aFixFarBeyondTheStepsIsKeptAndOnlyCounted() {
        val s = Sim()
        s.run(300)
        var guard = 0
        while (core(s).gpsMs == null && guard++ < 600) s.second(fixes = false)
        assertTrue(core(s).gpsMs != null)
        val ll = WalkFit.fromPlane(lat0, lon0, s.x + 330.0, s.y)             // 330 m away, a few dozen steps since the last fix
        s.take(core(s).onFix(s.e, s.w, ll[0], ll[1], 5.0, null, 1.2))
        s.take(core(s).stop(s.e + 1, s.w + 1))
        assertEquals("the far fix is counted", 1, core(s).warned)
        assertEquals("and never rejected", 0, core(s).rejected)
        assertEquals("it went out like any other fix", 1,
            s.fixes().count { Math.abs(it.getDouble("lat") - ll[0]) < 1e-6 && Math.abs(it.getDouble("lon") - ll[1]) < 1e-6 })
    }

    // ---- what the bridge hands to the page (walkFix)

    private fun est(k: Int, r: Double?, el: DoubleArray?, i: Int? = 3) = WalkCore.Estimate(24.70000004, 46.7, r, i, 40, 2_460L, k, el)

    @Test fun walkFixHasNoRadiusBelowThreeAnchorsAndAnEllipseExactlyWhenItHasARadius() {
        for (k in 0..2) {
            val o = NativeBridge.walkEstJson(est(k, 7.0, doubleArrayOf(7.0, 3.0, 40.0)), "sh1")        // even a stray r is not sent
            assertTrue("k=$k r", o.isNull("r"))
            assertTrue("k=$k el", o.isNull("el"))
            assertEquals(k, o.getInt("k"))
        }
        val o = NativeBridge.walkEstJson(est(4, 6.1, doubleArrayOf(6.1, 3.2, 45.0)), "sh1")
        assertEquals(6.1, o.getDouble("r"), 0.0)
        val el = o.getJSONArray("el")
        assertEquals(3, el.length())
        assertEquals(listOf(6.1, 3.2, 45.0), listOf(el.getDouble(0), el.getDouble(1), el.getDouble(2)))
        assertEquals(4, o.getInt("k"))
        assertEquals("sh1", o.getString("sh"))
        assertEquals(3, o.getInt("i"))
        assertEquals(40, o.getInt("n"))
        assertEquals(2.5, o.getDouble("age"), 0.0)
        assertEquals(24.7, o.getDouble("lat"), 1e-9)
        // an ellipse that cannot be bounded is sent as no radius at all, so r and el still go together
        val bad = NativeBridge.walkEstJson(est(5, 4.0, doubleArrayOf(4.0, Double.NaN, 10.0)), "sh1")
        assertTrue(bad.isNull("r") && bad.isNull("el"))
        val none = NativeBridge.walkEstJson(est(5, null, null, i = null), "sh1")
        assertTrue(none.isNull("r") && none.isNull("el") && none.isNull("i"))
        assertEquals("k is never above six", 6, NativeBridge.walkEstJson(est(9, 4.0, doubleArrayOf(4.0, 3.0, 10.0)), "sh1").getInt("k"))
    }

    @Test fun theEllipseIsRoundedToATenthAndKeptInsideTheOfficesBounds() {
        val e = WalkCore.boundEllipse(doubleArrayOf(5.04, 3.06, 179.96))!!
        assertEquals(listOf(5.0, 3.1, 0.0), e.toList())                          // 179.96 rounds to 180.0, which wraps to 0
        assertEquals(listOf(100_000.0, 0.0, 0.0), WalkCore.boundEllipse(doubleArrayOf(100_000.04, -0.04, 0.0))!!.toList())
        assertNull("more than 100000 m", WalkCore.boundEllipse(doubleArrayOf(100_000.06, 1.0, 1.0)))
        assertNull("minor above major", WalkCore.boundEllipse(doubleArrayOf(3.0, 3.1, 10.0)))
        assertNull("a negative minor", WalkCore.boundEllipse(doubleArrayOf(3.0, -0.2, 10.0)))
        assertNull("not finite", WalkCore.boundEllipse(doubleArrayOf(3.0, Double.NaN, 10.0)))
        assertNull("not finite", WalkCore.boundEllipse(doubleArrayOf(Double.POSITIVE_INFINITY, 1.0, 10.0)))
        assertNull("not three numbers", WalkCore.boundEllipse(doubleArrayOf(3.0, 2.0)))
        assertNull(WalkCore.boundEllipse(null))
    }

    @Test fun theCapsAndTheWarnedCountAreAnnounced() {
        assertTrue("walk2" in NativeBridge.capsFor(true))
        assertTrue("walk1" in NativeBridge.capsFor(true))
        assertFalse("walk2" in NativeBridge.capsFor(false))
        assertFalse("walk1" in NativeBridge.capsFor(false))
        assertEquals(0, NativeBridge.wnOf(-3))
        assertEquals(7, NativeBridge.wnOf(7))
        assertEquals(999, NativeBridge.wnOf(5000))
    }

    // ---- silent sensors and hostile input

    @Test fun sensorsThatStayQuietSendTheWalkBackToTimedFixes() {
        val c = WalkCore(0, wall0, true, 1.0, false)
        c.sensorsStarted(0)
        assertFalse(c.checkSilence(60_000L, afterFlush = true))
        assertTrue(c.gpsMs != null)
        assertTrue(c.checkSilence(130_000L, afterFlush = true))
        assertTrue(c.fallback)
        assertNull(c.gpsMs)
        val d = WalkCore(0, wall0, true, 1.0, false)
        assertFalse("without a flush the limit is longer", d.checkSilence(300_000L, afterFlush = false))
        assertTrue(d.checkSilence(700_000L, afterFlush = false))
        val e = WalkCore(0, wall0, true, 1.0, false)
        e.feedRotation(100_000L, 0f, 0f, 0f, 1f)
        assertFalse("a sample in the last two minutes is life", e.checkSilence(150_000L, afterFlush = true))
    }

    @Test fun hostileSensorValuesNeverBreakTheCore() {
        val c = WalkCore(0, wall0, true, 1.0, false)
        c.feedRotation(1000, Float.NaN, 0f, 0f, 1f)
        c.feedRotation(2000, 0f, 0f, 0f, 0f)                  // a zero quaternion: no heading, the step is dropped
        c.feedRotation(1500, 0f, 0f, 0f, 1f)                  // out of order: ignored
        c.feedCount(1000, -5)
        repeat(30_000) { c.feedStep(3000L + it) }              // more than can wait: the oldest go
        val o = c.pump(40_000, wall0 + 40_000, force = true)
        assertTrue(o.all { b -> b.all { it.optInt("g") in 0..5 } })
        assertFalse(c.paused)
    }

    @Test fun aWalkWithoutStepsSendsNoSegments() {
        val s = Sim()
        repeat(5) { s.e += 1000; s.w += 1000; s.take(core(s).tick(s.e, s.w)); if (core(s).gpsMs != null) s.fix() }
        s.take(core(s).stop(s.e, s.w))
        assertTrue(s.segs().isEmpty())
        assertTrue(s.fixes().isNotEmpty())
    }
}
