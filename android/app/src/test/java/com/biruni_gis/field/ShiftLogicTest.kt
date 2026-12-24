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

    /** The phone sleeps through the end of the hours, so no tick came: a fix that arrives then is not recorded. */
    @Test fun aFixAfterTheHoursIsNotRecordedEvenWithoutATick() {
        val h = HoursPolicy.parse("[[0,480,540]]", 0)        // 08:00-09:00
        for (m in listOf("live", "1", "5", "15")) {
            val l = ShiftLogic(m, h, sun0800, 12 * 3_600_000L, sun0800)
            assertEquals(1, l.onFix(sun0800 + 5_000, pos(sun0800 + 5_000)).items.size)
            assertTrue(m, l.onFix(sun0800 + 3_600_000L, pos(sun0800 + 3_600_000L)).items.isEmpty())
            assertEquals(ShiftLogic.Action.PAUSE, l.tick(sun0800 + 3_600_000L).action)
        }
    }

    @Test fun aFixAfterTheCapIsNotRecordedEvenWithoutATick() {
        val l = ShiftLogic("15", always, sun0800, 3_600_000L, sun0800)
        assertTrue(l.onFix(sun0800 + 3_600_000L, pos(sun0800 + 3_600_000L)).items.isEmpty())
    }

    /** What the service sets its alarm for: one per change of the hours, and the cap. Nothing in between. */
    @Test fun theNextChangeOfTheClock() {
        val h = HoursPolicy.parse("[[0,480,1020],[1,480,1020]]", 0)        // Sunday and Monday 08:00-17:00
        val end = sun0800 + 9 * 3_600_000L
        val l = ShiftLogic("5", h, sun0800, 12 * 3_600_000L, sun0800)
        assertEquals(end, l.nextChange(sun0800))
        assertEquals(end, l.nextChange(end - 1))
        assertEquals(ShiftLogic.Action.NONE, l.tick(end - 1).action)
        assertEquals(ShiftLogic.Action.PAUSE, l.tick(end).action)
        assertEquals("the cap comes before Monday", sun0800 + 12 * 3_600_000L, l.nextChange(end))
        assertEquals(ShiftLogic.Action.STOP, l.tick(l.nextChange(end)).action)
        // a split day: the alarm for the second start brings the shift back
        val two = ShiftLogic("5", HoursPolicy.parse("[[0,480,540],[0,600,660]]", 0), sun0800, 12 * 3_600_000L, sun0800)
        val p = two.nextChange(sun0800)
        assertEquals(sun0800 + 3_600_000L, p)
        assertEquals(ShiftLogic.Action.PAUSE, two.tick(p).action)
        val r = two.nextChange(p)
        assertEquals(sun0800 + 2 * 3_600_000L, r)
        assertEquals(ShiftLogic.Action.RESUME, two.tick(r).action)
        assertEquals(1, two.onFix(r + 5_000, pos(r + 5_000)).items.size)       // and the break is no gap
    }

    @Test fun aWorkersPauseWaitsOnlyForTheCap() {
        val h = HoursPolicy.parse("[[0,480,540]]", 0)
        val l = ShiftLogic("live", h, sun0800, 12 * 3_600_000L, sun0800)
        l.userPause(sun0800 + 1_000)
        assertEquals(sun0800 + 12 * 3_600_000L, l.nextChange(sun0800 + 1_000))
    }

    @Test fun withoutHoursOnlyTheCapIsLeft() {
        val l = ShiftLogic("live", always, sun0800, 3_600_000L, sun0800)
        assertEquals(sun0800 + 3_600_000L, l.nextChange(sun0800))
    }

    @Test fun hoursStartAndEndAreFoundFromEveryMinuteOfTheWeek() {
        val rows = listOf("[[0,480,1020]]" to 0, "[[5,1320,1440],[6,0,360]]" to 180, "[[1,0,1],[3,1439,1440]]" to -300, "[[2,600,600],[4,60,120]]" to 330)
        for ((r, tz) in rows) {
            val h = HoursPolicy.parse(r, tz)
            var t = sun0800 + 17_000L
            while (t < sun0800 + 8 * 86_400_000L) {
                val n = h.nextChange(t)!!
                assertTrue(n > t && n - t <= 7 * 86_400_000L)
                assertEquals("$r $t", h.inHours(t), h.inHours(n - 1))
                assertEquals("$r $t", !h.inHours(t), h.inHours(n))
                t += 7 * 60_000L
            }
        }
        assertNull(always.nextChange(sun0800))
        assertNull(HoursPolicy.parse("[[0,0,1440],[1,0,1440],[2,0,1440],[3,0,1440],[4,0,1440],[5,0,1440],[6,0,1440]]", 0).nextChange(sun0800))
        assertNull(HoursPolicy.parse("[[2,600,600]]", 0).nextChange(sun0800))       // hours that never come
    }

    @Test fun theEndOfAKilledShiftIsStillTold() {
        val s = ShiftState(on = true, rt = "0123456789abcdef0123456789abcdef", sh = "AbCd1234", since = sun0800)
        val e = ShiftLogic.lateEnd(s, sun0800 + 5_000, "killed").single()
        assertEquals("end", e.getString("ev"))
        assertEquals("killed", e.getString("why"))
        assertEquals(sun0800 + 5_000, e.getLong("t"))
        assertTrue(ShiftLogic.lateEnd(s.copy(on = false), sun0800, "user").isEmpty())      // ended already: not twice
        assertTrue(ShiftLogic.lateEnd(s.copy(sh = "bad id"), sun0800, "user").isEmpty())
        assertTrue(ShiftLogic.lateEnd(s, sun0800, "<x>").isEmpty())
    }

    /** End was pressed and the last positions are going out: the office gets one `end`, and nothing behind it. */
    @Test fun nothingComesAfterTheEnd() {
        val l = ShiftLogic("live", always, sun0800, 12 * 3_600_000L, sun0800)
        assertEquals("end", l.stop(sun0800 + 5_000, "user").items.single().getString("ev"))
        for (s in listOf(l.stop(sun0800 + 6_000, "user"), l.userPause(sun0800 + 7_000), l.userResume(sun0800 + 8_000),
            l.tick(sun0800 + 13 * 3_600_000L), l.onFix(sun0800 + 9_000, pos(sun0800 + 9_000)))) {
            assertTrue(s.items.isEmpty())
            assertEquals(ShiftLogic.Action.NONE, s.action)
        }
        val c = ShiftLogic("live", always, sun0800, 3_600_000L, sun0800)
        assertEquals(1, c.tick(sun0800 + 3_600_000L).items.size)
        assertTrue(c.stop(sun0800 + 3_600_001L, "user").items.isEmpty())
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
