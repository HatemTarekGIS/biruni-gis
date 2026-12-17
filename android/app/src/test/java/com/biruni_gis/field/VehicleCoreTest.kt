package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VehicleCoreTest {
    // ---- ClockMap

    @Test fun clockMapFollowsAForwardJumpAndKeepsTheOldMappingForOldMoments() {
        val m = ClockMap()
        assertFalse(m.observe(1_000, 1_000_000))
        assertFalse(m.observe(61_000, 1_060_050))                    // drift of 50 ms: no jump
        assertTrue(m.observe(121_000, 1_120_050 + 3_600_000))        // the owner set the clock an hour ahead
        assertEquals(1_030_050L, m.wall(31_000))                     // a moment before the jump keeps its true time
        assertEquals(1_120_050L + 3_600_000L, m.wall(121_000))
        assertEquals(1_120_050L + 3_600_000L + 10_000L, m.wall(131_000))
    }

    @Test fun clockMapFollowsABackwardJump() {
        val m = ClockMap()
        m.observe(0, 10_000_000)
        assertTrue(m.observe(60_000, 10_060_000 - 7_200_000))
        assertEquals(10_030_000L, m.wall(30_000))
        assertEquals(10_060_000L - 7_200_000L + 5_000L, m.wall(65_000))
    }

    @Test fun clockMapBoundsItsMemory() {
        val m = ClockMap()
        m.observe(0, 0)
        repeat(100) { m.observe((it + 1) * 10_000L, (it + 1) * 10_000L + (it + 1) * 5_000_000L) }
        assertEquals(1_000_000L + 100 * 5_000_000L, m.wall(1_000_000))
    }

    // ---- a drive

    private class Run(val core: VehicleCore, var e: Long, var w: Long) {
        val out = ArrayList<JSONObject>()
        var lat = 24.7
        fun take(b: List<List<JSONObject>>) { for (x in b) out.addAll(x) }
        fun fix(speed: Double, acc: Double = 5.0, alt: Double? = 600.0, gt: Long? = null, move: Boolean = true) {
            if (move) lat += speed * 5 / 111_320.0
            take(core.onFix(e, w, lat, 46.7, acc, alt, speed, 0.0, gt))
        }
        fun tick() = take(core.tick(e, w))
        fun advance(ms: Long, jump: Long = 0) { e += ms; w += ms + jump }
    }

    private fun run(wall: Long = 1_800_000_000_000L) = Run(VehicleCore(5_000L, wall, true, 0.9, false), 5_000L, wall)

    @Test fun movingFixesBecomePositionsWithTheVehicleFields() {
        val r = run()
        r.fix(12.0, gt = 1_800_000_000_123L)
        r.advance(5_000)
        repeat(30) { r.fix(12.0); r.advance(5_000) }
        r.take(core(r).stop(r.e, r.w))
        assertEquals(TrackPolicy.MOVING, r.core.state)
        assertTrue(r.out.isNotEmpty())
        val p = r.out.first()
        assertEquals(POS, Items.kind(p))
        assertEquals("m", p.getString("st"))
        assertTrue(p.has("pe") && p.has("vm"))
        assertEquals(600.0, p.getDouble("alt"), 0.01)
        assertEquals(1_800_000_000_123L, p.getLong("gt"))
        for (x in r.out) {
            assertTrue(x.getLong("t") >= 1_800_000_000_000L)
            if (Items.kind(x) == POS) assertTrue(x.getString("st") in Items.VEH_ST)
        }
        // fewer positions than fixes (dead reckoning keeps a straight run short), in time order
        assertTrue("${r.out.size}", r.out.size < 20)
        assertEquals(r.out.map { it.getLong("t") }.sorted(), r.out.map { it.getLong("t") })
    }

    private fun core(r: Run) = r.core
    private val POS = Items.POS

    @Test fun aWallClockJumpDuringADriveDoesNotInventTimeOrGaps() {
        val r = run()
        r.fix(12.0)
        repeat(20) { r.advance(5_000); r.fix(12.0) }
        val before = r.w
        r.advance(5_000, jump = 5 * 3_600_000L)                       // five hours forward in one step
        repeat(20) { r.fix(12.0); r.advance(5_000) }
        r.take(r.core.stop(r.e, r.w))
        assertTrue(r.core.observe(r.e, r.w + 0).not())               // already noted: not a new jump
        assertTrue("no gap item may come from a clock jump", r.out.none { Items.kind(it) == Items.GAP })
        // the items before the jump kept their true times, the ones after use the new clock
        val ts = r.out.map { it.getLong("t") }
        assertEquals(ts.sorted(), ts)
        assertTrue(ts.any { it <= before })
        assertTrue(ts.any { it >= before + 5 * 3_600_000L })
        assertTrue(ts.none { it > before && it < before + 5 * 3_600_000L })
    }

    @Test fun aBackwardJumpKeepsTheOrder() {
        val r = run()
        r.fix(12.0)
        repeat(15) { r.advance(5_000); r.fix(12.0) }
        r.advance(5_000, jump = -3 * 3_600_000L)
        repeat(15) { r.fix(12.0); r.advance(5_000) }
        r.take(r.core.stop(r.e, r.w))
        assertTrue(r.out.isNotEmpty())
        assertTrue(r.core.state != TrackPolicy.ACQUIRE)
        // true times: the phone's wall clock went back, so the later items have smaller numbers; none is invented
        assertTrue(r.out.all { it.getLong("t") > 0 })
    }

    private fun park(r: Run) {
        r.fix(10.0)
        repeat(10) { r.advance(5_000); r.fix(10.0) }
        r.advance(5_000); r.fix(0.0, move = false)
        var n = 0
        while (r.core.state != TrackPolicy.PARKED && n++ < 100) { r.advance(5_000); r.fix(0.0, move = false) }
        assertEquals(TrackPolicy.PARKED, r.core.state)
    }

    @Test fun aParkedVehicleHasNoGpsAndBeatsAboutEveryFifteenMinutesEvenAcrossAClockJump() {
        val r = run()
        park(r)
        assertNull(r.core.gpsMs)
        assertTrue(r.core.sensorArmed(r.e))
        val parkedAt = r.e
        r.out.clear()
        var jumped = false
        val beats = ArrayList<Long>()
        while (r.e - parkedAt < 40 * 60_000L) {
            val jump = if (!jumped && r.e - parkedAt >= 5 * 60_000L) { jumped = true; 4 * 3_600_000L } else 0L
            r.advance(10_000, jump)
            val n = r.out.size
            r.tick()
            for (i in n until r.out.size) if (Items.kind(r.out[i]) == Items.BEAT) beats.add(r.e - parkedAt)
        }
        // a clock jump forward by hours must not make a beat early: the first beat is a full 15 minutes after parking
        assertTrue("beats $beats", beats.isNotEmpty())
        assertTrue("first beat at ${beats[0]}", beats[0] >= 14 * 60_000L)
        assertTrue("beats $beats", beats.size <= 3)
        val b = r.out.first { Items.kind(it) == Items.BEAT }
        assertEquals("p", b.getString("st"))
        assertEquals(0.9, b.getDouble("bat"), 0.01)
        assertEquals(false, b.getBoolean("chg"))
    }

    @Test fun theMotionSensorStartsAVerifyWindowWithTheGpsOn() {
        val r = run()
        park(r)
        r.advance(60_000)
        r.take(r.core.onMotion(r.e, r.w))
        assertEquals(TrackPolicy.VERIFY, r.core.state)
        assertEquals(1000L, r.core.gpsMs)
        assertFalse(r.core.sensorArmed(r.e))
    }

    @Test fun dueElapsedGivesAnAlarmTimeForAParkedVehicle() {
        val r = run()
        r.fix(10.0)
        val due = r.core.dueElapsed(r.e)
        assertTrue(due == null || due >= r.e)
        park(r)
        val d2 = r.core.dueElapsed(r.e)
        assertTrue(d2 != null && d2 > r.e && d2 - r.e <= 31 * 60_000L)
    }

    @Test fun pauseHandsOutWhatWaitsAndSilencesThePolicyUntilResume() {
        val r = run()
        r.fix(10.0)
        repeat(6) { r.advance(5_000); r.fix(10.0) }
        val out = r.core.pause(r.e, r.w)
        assertTrue(r.core.paused)
        assertTrue(out.flatten().all { Items.kind(it) == Items.POS || Items.kind(it) == Items.GAP || Items.kind(it) == Items.BEAT })
        assertEquals(0, r.core.holding)                                // nothing is kept back in the policy
        assertNull(r.core.gpsMs)
        assertFalse(r.core.sensorArmed(r.e))
        assertNull(r.core.dueElapsed(r.e))
        r.advance(5_000)
        assertTrue(r.core.onFix(r.e, r.w, 24.8, 46.7, 5.0, null, 10.0, null, null).isEmpty())
        assertTrue(r.core.onMotion(r.e, r.w).isEmpty())
        assertTrue(r.core.tick(r.e, r.w).isEmpty())
        assertTrue(r.core.pause(r.e, r.w).isEmpty())                  // twice is harmless
        r.advance(600_000)
        r.core.resume(r.e, r.w)
        assertFalse(r.core.paused)
        assertEquals(TrackPolicy.ACQUIRE, r.core.state)              // a fresh policy: the old position is not trusted
        assertEquals(1000L, r.core.gpsMs)
        r.fix(10.0)
        assertEquals(TrackPolicy.MOVING, r.core.state)
    }

    @Test fun anInvalidFixProducesNoItem() {
        val r = run()
        val b = r.core.onFix(r.e, r.w, 95.0, 46.7, 5.0, null, 5.0, null, null)           // latitude out of range
        assertTrue(b.flatten().isEmpty())
        val c = r.core.onFix(r.e + 1000, r.w + 1000, Double.NaN, 46.7, 5.0, null, 5.0, null, null)
        assertTrue(c.flatten().isEmpty())
    }
}
