package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The walk gates, the saving mode's effect on a shift's mode, the key of the battery log's mode column, and the end of the hours. */
class ShiftStateTest {
    private fun sensor(kind: String, fifo: Int = 100, present: Boolean = true, wake: Boolean = false) =
        SensorInfo(kind, present, "x", "y", wake, 0, fifo, 0.1f)

    private val all = listOf(sensor("step_detector"), sensor("step_counter", 0), sensor("game_rotation"), sensor("significant_motion"))

    // ---- the three gates

    @Test fun allThreeGatesOpenMakeAWalkShift() {
        val d = WalkGate.decide(officeWk = true, policyWalk = true, person = true, mode = "1", hasSensors = true, hasPermission = true)
        assertTrue(d.walk)
        assertEquals("", d.why)
    }

    @Test fun theOfficeMissingGivesTheOneMinuteMode() {
        val d = WalkGate.decide(false, true, true, "1", true, true)
        assertFalse(d.walk)
        assertEquals("", d.why)
    }

    @Test fun thePolicyMissingGivesTheOneMinuteMode() {
        val d = WalkGate.decide(true, false, true, "1", true, true)
        assertFalse(d.walk)
        assertEquals("", d.why)
    }

    @Test fun thePhoneMissingTheSensorsGivesTheOneMinuteModeAndSaysWhy() {
        val d = WalkGate.decide(true, true, true, "1", hasSensors = false, hasPermission = true)
        assertFalse(d.walk)
        assertEquals("sensor", d.why)
    }

    @Test fun thePhoneMissingThePermissionGivesTheOneMinuteModeAndSaysWhy() {
        val d = WalkGate.decide(true, true, true, "1", hasSensors = true, hasPermission = false)
        assertFalse(d.walk)
        assertEquals("perm", d.why)
        // both missing: the sensors are named first (the permission would not help)
        assertEquals("sensor", WalkGate.decide(true, true, true, "1", false, false).why)
    }

    @Test fun onlyAPersonsShiftInTheOneMinuteModeCanWalk() {
        assertFalse(WalkGate.decide(true, true, person = false, mode = "1", hasSensors = true, hasPermission = true).walk)
        for (m in listOf("live", "5", "15", "", "walk", "x")) {
            val d = WalkGate.decide(true, true, true, m, true, true)
            assertFalse(m, d.walk)
            assertEquals(m, "", d.why)                 // the page did not ask for a walk in this mode: nothing to explain
        }
    }

    @Test fun everyCombinationOfTheGatesGivesAWalkOnlyWhenAllHold() {
        for (a in listOf(false, true)) for (b in listOf(false, true)) for (c in listOf(false, true)) for (d in listOf(false, true)) {
            val r = WalkGate.decide(a, b, true, "1", c, d)
            assertEquals("$a $b $c $d", a && b && c && d, r.walk)
        }
    }

    // ---- the sensors a walk needs

    @Test fun theSensorsNeedAFifoOnTheStepDetectorAndTheRotationVector() {
        assertTrue(WalkGate.usable(all))
        assertFalse(WalkGate.usable(emptyList()))
        assertFalse("no rotation vector", WalkGate.usable(all.filter { it.kind != "game_rotation" }))
        assertFalse("no step counter", WalkGate.usable(all.filter { it.kind != "step_counter" }))
        assertFalse("no FIFO on the detector", WalkGate.usable(all.map { if (it.kind == "step_detector") sensor("step_detector", 0) else it }))
        assertFalse("no FIFO on the rotation", WalkGate.usable(all.map { if (it.kind == "game_rotation") sensor("game_rotation", 0) else it }))
        assertTrue("the counter needs none", WalkGate.usable(all.map { if (it.kind == "step_counter") sensor("step_counter", 0) else it }))
        assertTrue("a wake-up variant counts", WalkGate.usable(listOf(sensor("step_detector_wake", wake = true), sensor("step_counter"),
            sensor("game_rotation_wake", wake = true))))
        assertFalse("an absent sensor does not count", WalkGate.usable(all.map { if (it.kind == "game_rotation") sensor("game_rotation", present = false) else it }))
    }

    // ---- the saving mode

    @Test fun theSavingModeSlowsAPersonByOneStep() {
        assertEquals("5", WalkGate.savedMode("live"))
        assertEquals("5", WalkGate.savedMode("1"))
        assertEquals("15", WalkGate.savedMode("5"))
        assertEquals("15", WalkGate.savedMode("15"))
    }

    @Test fun aShiftsEffectiveModeFollowsTheSaver() {
        assertEquals("1", ShiftState(mode = "1").effMode)
        assertEquals("5", ShiftState(mode = "1", saver = true).effMode)
        assertEquals("5", ShiftState(mode = "live", saver = true).effMode)
        assertEquals("15", ShiftState(mode = "5", saver = true).effMode)
        assertEquals("live", ShiftState(mode = "live").effMode)
        // a vehicle has its own tiers: the saving mode never touches it
        assertEquals("1", ShiftState(mode = "1", kind = "vehicle", saver = true).effMode)
        assertEquals(ShiftState.intervalMs("5"), ShiftState.intervalMs(ShiftState(mode = "1", saver = true).effMode))
    }

    @Test fun theWalkIsInForceOnlyWhileTheEffectiveModeIsOne() {
        assertTrue(ShiftState(mode = "1", walk = true).walkOn)
        assertFalse("not a walk shift", ShiftState(mode = "1").walkOn)
        assertFalse("the page changed the mode", ShiftState(mode = "5", walk = true).walkOn)
        assertFalse("the saving mode is on", ShiftState(mode = "1", walk = true, saver = true).walkOn)
        assertFalse("a vehicle", ShiftState(mode = "1", walk = true, kind = "vehicle").walkOn)
        assertTrue("back to normal", ShiftState(mode = "1", walk = true, saver = false).walkOn)
    }

    @Test fun theBatteryLogsModeKeyNamesTheWayOfWorking() {
        assertEquals("walk", ShiftState(mode = "1", walk = true).modeKey)
        assertEquals("1", ShiftState(mode = "1").modeKey)
        assertEquals("live", ShiftState(mode = "live").modeKey)
        assertEquals("5", ShiftState(mode = "1", walk = true, saver = true).modeKey)
        assertEquals("veh", ShiftState(kind = "vehicle", mode = "1").modeKey)
        for (k in listOf("walk", "veh", "live", "1", "5", "15")) assertTrue(k, k.length <= 12 && k.all { it.isLetterOrDigit() })
    }

    // ---- the end of the working hours (the forecast's shift end)

    private val sun = 3L * 86_400_000L                        // 1970-01-04, a Sunday, 00:00 UTC
    private fun at(h: Int, m: Int = 0, s: Int = 0) = sun + h * 3_600_000L + m * 60_000L + s * 1000L

    @Test fun theEndOfTheCurrentBlockIsTheEndOfTheHours() {
        val h = HoursPolicy.parse("[[0,480,1020]]", 0)         // Sunday 08:00 to 17:00
        assertEquals(at(17), h.endAfter(at(9, 30, 15)))
        assertEquals(at(17), h.endAfter(at(8)))
        assertNull("outside the hours", h.endAfter(at(7, 59)))
        assertNull("at the end minute itself", h.endAfter(at(17)))
        assertNull("no hours means always: the cap decides", HoursPolicy.parse("[]", 0).endAfter(at(9)))
    }

    @Test fun touchingBlocksCountAsOneAndMidnightIsCrossed() {
        val split = HoursPolicy.parse("[[0,480,720],[0,720,1020]]", 0)
        assertEquals(at(17), split.endAfter(at(9)))
        val night = HoursPolicy.parse("[[0,1200,1440],[1,0,360]]", 0)       // Sunday 20:00 to Monday 06:00
        assertEquals(at(30), night.endAfter(at(21)))
        val gap = HoursPolicy.parse("[[0,480,720],[0,780,1020]]", 0)         // a lunch break: the first block ends at 12:00
        assertEquals(at(12), gap.endAfter(at(9)))
    }

    @Test fun theZoneShiftsTheBlockAndAFullWeekHasNoEnd() {
        val cairo = HoursPolicy.parse("[[0,600,660]]", 120)       // 10:00 to 11:00 in UTC+2 = 08:00 to 09:00 UTC
        assertEquals(at(9), cairo.endAfter(at(8, 10)))
        val week = HoursPolicy.parse("[" + (0..6).joinToString(",") { "[$it,0,1440]" } + "]", 0)
        assertNull(week.endAfter(at(3)))
    }
}
