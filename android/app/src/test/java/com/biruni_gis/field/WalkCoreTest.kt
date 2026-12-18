package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** WalkCore: the clock mapping, pause and resume, chunking, the order of steps and fixes, a carry change, what is learned. */
class WalkCoreTest {
    private val lat0 = 24.7
    private val lon0 = 46.7
    private val wall0 = 1_800_000_000_000L

    private class MemStore : LearnStore {
        var kept: Pair<Double, Int>? = null
        var saves = 0
        override fun load() = kept
        override fun save(length: Double, segs: Int) { kept = length to segs; saves++ }
    }

    private fun qz(rad: Double) = doubleArrayOf(0.0, 0.0, Math.sin(rad / 2), Math.cos(rad / 2))

    private fun qmul(a: DoubleArray, b: DoubleArray): DoubleArray {
        val (ax, ay, az, aw) = a.toList()
        val (bx, by, bz, bw) = b.toList()
        return doubleArrayOf(aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)
    }

    /** A walker: 0.7 m steps every 555 ms along a heading, the phone's rotation vector at 5 Hz, a fix when the policy asks for one. */
    private inner class Sim(val store: LearnStore? = null, var core: WalkCore = WalkCore(5_000L, wall0, true, 0.9, false, store)) {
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

        fun dump(from: Int = 0) = items.drop(from).joinToString(" | ") { "g${it.optInt("g")}@${(it.getLong("t") - wall0) / 1000}${if (it.optInt("g") == 4) "[n${it.getInt("n")} c${it.getInt("c")} f${it.getInt("f")} b${it.has("b")} z${it.has("z")} ${it.optString("why")}]" else ""}" }

        fun segs() = items.filter { it.optInt("g") == 4 }
        fun fixes() = items.filter { it.optInt("g") == 0 }
    }

    // ---- a walk becomes fixes and segments, and the step length is learned

    @Test fun aWalkGivesFixesAndClosedSegmentsAndLearnsTheStepLength() {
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
        }
        // the closed ones are fitted, with the true step length once it is learned; a segment has its own closing fix
        val closed = segs.filter { it.has("b") }
        assertTrue(closed.size >= 6)
        assertTrue(closed.all { it.getInt("f") in 1..2 })
        val learned = core(s).learnedLength
        assertNotNull(learned)
        assertEquals(0.7, learned!!, 0.02)
        assertTrue("later segments carry z", segs.last { it.has("b") }.has("z"))
        assertEquals(s.items.map { it.getLong("t") }.sorted(), s.items.map { it.getLong("t") }.sortedBy { it })
        for (p in s.fixes()) assertTrue(p.getString("st") in Items.WALK_ST)
    }

    private fun core(s: Sim) = s.core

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

    @Test fun pauseHandsOutWhatWaitsAndResumeStartsFreshButKeepsTheLength() {
        val store = MemStore()
        val s = Sim(store)
        s.run(900)
        val len = core(s).learnedLength
        assertNotNull(len)
        assertTrue("kept: ${store.kept}", store.kept != null && store.saves >= 1)
        s.take(core(s).pause(s.e, s.w))
        assertTrue(core(s).paused)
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
        assertEquals(len!!, core(s).learnedLength!!, 1e-12)
        val mark = s.items.size
        s.run(400)
        val fresh = s.segs().filter { s.items.indexOf(it) >= mark }
        assertTrue(s.dump(mark), fresh.isNotEmpty())
        assertFalse("the first segment after a resume has no angle yet", fresh.first().has("z"))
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

    @Test fun theLearnedAngleIsForgottenAtACarryChangeButTheLengthStays() {
        val s = Sim()
        s.run(600)
        assertNotNull(core(s).learnedLength)
        s.tiltRad = Math.toRadians(70.0)
        s.run(300)
        assertNotNull(core(s).learnedLength)
        s.take(core(s).stop(s.e, s.w))
        val all = s.segs()
        val ix = all.indexOfFirst { it.optString("why") == "carry" }
        assertTrue(s.dump(), ix >= 1)
        assertTrue("before the change the angle was known: ${s.dump()}", all.take(ix).last { it.has("b") }.has("z"))
        val firstAfter = all.drop(ix + 1).firstOrNull { it.has("b") }
        assertNotNull(s.dump(), firstAfter)
        assertFalse("no z until a segment has been fitted again: ${s.dump()}", firstAfter!!.has("z"))
    }

    // ---- the length survives a shift

    @Test fun theLearnedLengthIsKeptForTheNextShiftButTheAngleIsNot() {
        val store = MemStore()
        val a = Sim(store)
        a.run(900)
        val kept = store.kept
        assertNotNull(kept)
        assertEquals(0.7, kept!!.first, 0.02)
        a.take(core(a).stop(a.e, a.w))
        val b = Sim(store, WalkCore(9_000L, wall0 + 86_400_000L, true, 0.8, false, store))
        assertEquals(kept.first, b.core.learnedLength!!, 1e-12)
        b.e = 9_000L; b.w = wall0 + 86_400_000L; b.nextStep = 10_000L; b.nextRot = 9_200L
        b.run(150)
        b.take(b.core.stop(b.e, b.w))
        assertTrue(b.segs().isNotEmpty())
        assertFalse("no angle is carried over", b.segs().first().has("z"))
        // a store with nonsense is not believed
        val bad = MemStore().also { it.kept = 9.0 to 50 }
        assertNull(WalkCore(0, wall0, true, 1.0, false, bad).learnedLength)
        val few = MemStore().also { it.kept = 0.7 to 2 }
        assertNull(WalkCore(0, wall0, true, 1.0, false, few).learnedLength)
    }

    // ---- the photo under a poor sky

    @Test fun theEstimateIsNullBeforeAFixAndHasNoRadiusUntilCalibrated() {
        val s = Sim()
        assertNull(core(s).estimate(s.e))
        s.run(60)
        val est = core(s).estimate(s.e)
        assertNotNull(est)
        assertNull("not calibrated yet: no radius", est!!.r)
        assertNotNull(est.i)
    }

    @Test fun onceCalibratedTheEstimateFollowsTheStepsAndHasARadius() {
        val s = Sim()
        s.run(900)
        s.e += 1000; s.w += 1000
        s.feed(s.e)
        s.take(core(s).pump(s.e, s.w, force = true))
        val est = core(s).estimate(s.e)
        assertNotNull(est)
        est!!
        assertNotNull("calibrated: a radius", est.r)
        val truth = WalkFit.fromPlane(lat0, lon0, s.x, s.y)
        val off = WalkFit.distM(truth[0], truth[1], est.lat, est.lon)
        assertTrue("estimate off by $off m", off < 3.0)
        assertTrue(est.ageMs in 0..130_000L)
        assertTrue(est.n >= 0)
    }

    @Test fun theEstimateIsNullWhilePaused() {
        val s = Sim()
        s.run(60)
        s.take(core(s).pause(s.e, s.w))
        assertNull(core(s).estimate(s.e))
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
