package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ShiftLogicTest {
    // 2026-12-13 was a Sunday; 08:00 UTC
    private val sun0800 = 1_797_148_800_000L
    private val always = HoursPolicy.parse("[]", 0)

    private fun pos(t: Long) = Items.pos(30.0, 31.0, 5f, null, null, null, t)

    @Test fun hoursMatchThePage() {
        val h = HoursPolicy.parse("[[0,480,1020]]", 0)       // Sunday 08:00-17:00
        assertTrue(h.inHours(sun0800))
        assertFalse(h.inHours(sun0800 - 60_000))
        assertFalse(h.inHours(sun0800 + 9 * 3_600_000L))      // 17:00 is outside (to is exclusive)
        assertFalse(h.inHours(sun0800 + 86_400_000L))         // Monday
        val cairo = HoursPolicy.parse("[[0,600,660]]", 120)  // 10:00-11:00 at UTC+2 = 08:00-09:00 UTC
        assertTrue(cairo.inHours(sun0800 + 30 * 60_000L))
        assertTrue(HoursPolicy.parse("not json", 0).inHours(sun0800))
        assertTrue(HoursPolicy.parse("[[9,0,10],[0,-5,3000]]", 0).inHours(sun0800))   // bad rows ignored -> always
    }

    @Test fun silenceBecomesAGap() {
        val l = ShiftLogic("live", always, sun0800, 12 * 3_600_000L, sun0800)
        assertEquals(1, l.onFix(sun0800 + 5_000, pos(sun0800 + 5_000)).items.size)
        val s = l.onFix(sun0800 + 95_000, pos(sun0800 + 95_000))
        assertEquals(2, s.items.size)
        assertEquals(1, s.items[0].getInt("g"))
        assertEquals("nofix", s.items[0].getString("why"))
        assertEquals(90_000L, s.items[0].getLong("dur"))
    }

    @Test fun gpsOffIsNamed() {
        val l = ShiftLogic("live", always, sun0800, 12 * 3_600_000L, sun0800)
        l.providerOff()
        assertEquals("gpsoff", l.onFix(sun0800 + 120_000, pos(sun0800 + 120_000)).items[0].getString("why"))
        assertEquals("nofix", l.onFix(sun0800 + 300_000, pos(sun0800 + 300_000)).items[0].getString("why"))   // used once
    }

    @Test fun intervalModesAllowTheirInterval() {
        val l = ShiftLogic("5", always, sun0800, 12 * 3_600_000L, sun0800)
        assertEquals(1, l.onFix(sun0800 + 300_000, pos(sun0800 + 300_000)).items.size)
        assertEquals(2, l.onFix(sun0800 + 300_000 + 400_000, pos(sun0800 + 700_000)).items.size)
    }

    @Test fun pausesOutsideHoursAndResumes() {
        val h = HoursPolicy.parse("[[0,480,540]]", 0)        // 08:00-09:00
        val l = ShiftLogic("live", h, sun0800, 8 * 86_400_000L, sun0800)   // cap longer than the week below
        assertEquals(ShiftLogic.Action.NONE, l.tick(sun0800 + 60_000).action)
        val p = l.tick(sun0800 + 3_600_000L)
        assertEquals(ShiftLogic.Action.PAUSE, p.action)
        assertEquals("pause", p.items[0].getString("ev"))
        assertTrue(l.onFix(sun0800 + 3_700_000L, pos(sun0800 + 3_700_000L)).items.isEmpty())   // nothing while paused
        val r = l.tick(sun0800 + 7 * 86_400_000L)             // next Sunday 08:00
        assertEquals(ShiftLogic.Action.RESUME, r.action)
        assertEquals(1, l.onFix(sun0800 + 7 * 86_400_000L + 5_000, pos(sun0800 + 7 * 86_400_000L + 5_000)).items.size)
    }

    @Test fun userPauseIsNotUndoneByTheClock() {
        val l = ShiftLogic("live", always, sun0800, 12 * 3_600_000L, sun0800)
        assertEquals(ShiftLogic.Action.PAUSE, l.userPause(sun0800 + 1_000).action)
        assertEquals(ShiftLogic.Action.NONE, l.tick(sun0800 + 60_000).action)
        assertTrue(l.paused)
        val r = l.userResume(sun0800 + 600_000)
        assertEquals(ShiftLogic.Action.RESUME, r.action)
        assertEquals(1, l.onFix(sun0800 + 605_000, pos(sun0800 + 605_000)).items.size)     // no gap for the pause
    }

    @Test fun endsAfterMax() {
        val l = ShiftLogic("live", always, sun0800, 3_600_000L, sun0800)
        val s = l.tick(sun0800 + 3_600_000L)
        assertEquals(ShiftLogic.Action.STOP, s.action)
        assertEquals("cap", s.items[0].getString("why"))
    }

    @Test fun itemsRefuseNonsense() {
        assertNull(Items.pos(Double.NaN, 31.0, null, null, null, null, 1))
        assertNull(Items.pos(91.0, 31.0, null, null, null, null, 1))
        assertNull(Items.gap(1000, 14 * 3_600_000L, "nofix"))
        assertNull(Items.gap(1000, 5000, "<x>"))
        assertNull(Items.event(1000, "erase", "user"))
        assertEquals(Items.GAP, Items.kind(Items.gap(1000, 5000, "nofix")!!))
        assertEquals(Items.POS, Items.kind(pos(1000)!!))
    }

    @Test fun ids() {
        assertTrue(ShiftState.validShift("AbCd1234"))
        assertFalse(ShiftState.validShift("bad id"))
        assertTrue(ShiftState.validRoom("0123456789abcdef0123456789abcdef"))
        assertFalse(ShiftState.validRoom("0123"))
    }
}
