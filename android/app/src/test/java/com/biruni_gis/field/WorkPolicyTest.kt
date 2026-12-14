package com.biruni_gis.field

import com.biruni_gis.field.WorkPolicy.Kind
import com.biruni_gis.field.WorkPolicy.Work
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WorkPolicyTest {
    private fun msg(on: Boolean, n: Int, s: Int) = JSONObject().put("on", on).put("n", n).put("s", s)
    private val t0 = 1_000_000L

    @Test fun parseClampsAndKeepsSendingBelowTotal() {
        val w = WorkPolicy.parse(msg(true, 500_000, 700_000), Work(), t0)
        assertEquals(WorkPolicy.MAX_COUNT, w.n)
        assertEquals(WorkPolicy.MAX_COUNT, w.s)
        val neg = WorkPolicy.parse(msg(true, -5, -1), Work(), t0)
        assertEquals(0, neg.n)
        assertEquals(0, neg.s)
        val over = WorkPolicy.parse(msg(true, 3, 9), Work(), t0)
        assertEquals(3, over.n)
        assertEquals(3, over.s)       // s can never be more than n
        val none = WorkPolicy.parse(JSONObject(), Work(on = true, n = 4, s = 2), t0)
        assertFalse(none.on)
        assertEquals(0, none.n)
    }

    @Test fun changedMovesOnlyWhenSomethingDiffers() {
        val a = WorkPolicy.parse(msg(true, 5, 3), Work(), t0)
        assertEquals(t0, a.changed)
        val same = WorkPolicy.parse(msg(true, 5, 3), a.copy(missed = 7), t0 + 60_000)
        assertEquals(t0, same.changed)
        assertEquals(0, same.missed)         // the page spoke: the silence count starts again
        assertEquals(t0 + 60_000, WorkPolicy.parse(msg(true, 5, 2), same, t0 + 60_000).changed)
        assertEquals(t0 + 60_000, WorkPolicy.parse(msg(true, 4, 3), same, t0 + 60_000).changed)
        assertEquals(t0 + 60_000, WorkPolicy.parse(msg(false, 5, 3), same, t0 + 60_000).changed)
    }

    @Test fun startRules() {
        val busy = Work(on = true, n = 2, s = 1, changed = t0)
        assertTrue(WorkPolicy.start(busy, shiftRunning = false, notify = true))
        assertFalse(WorkPolicy.start(busy, shiftRunning = true, notify = true))      // a shift has its own service
        assertFalse(WorkPolicy.start(busy, shiftRunning = false, notify = false))    // no notification, no service
        assertFalse(WorkPolicy.start(busy.copy(missed = WorkPolicy.STALE), false, true))
        assertTrue(WorkPolicy.start(busy.copy(missed = WorkPolicy.STALE - 1), false, true))
        assertFalse(WorkPolicy.start(Work(), false, true))                           // idle and empty
        assertTrue(WorkPolicy.start(Work(on = true), false, true))                   // working, nothing queued yet
        assertTrue(WorkPolicy.start(Work(n = 1), false, true))                       // items waiting for the office
    }

    @Test fun keepStaysWhileSendingThenExpires() {
        val sending = Work(on = true, n = 3, s = 3, changed = t0)
        assertTrue(WorkPolicy.keep(sending, hiddenAt = t0, now = t0 + 90 * 60_000L))     // never idle-expires
        val waiting = Work(on = true, n = 3, s = 0, changed = t0)
        assertTrue(WorkPolicy.keep(waiting, t0, t0 + WorkPolicy.IDLE_MS - 1))
        assertFalse(WorkPolicy.keep(waiting, t0, t0 + WorkPolicy.IDLE_MS))
        // the idle time counts from the later of: the app going behind, the last change
        assertTrue(WorkPolicy.keep(waiting, hiddenAt = t0 + 500_000, now = t0 + WorkPolicy.IDLE_MS + 400_000))
        assertTrue(WorkPolicy.keep(waiting.copy(changed = t0 + 900_000), t0, t0 + WorkPolicy.IDLE_MS + 800_000))
        assertFalse(WorkPolicy.keep(waiting.copy(changed = t0 + 900_000), t0, t0 + 900_000 + WorkPolicy.IDLE_MS))
    }

    @Test fun twoHoursIsTheCeilingWhateverThePageSays() {
        val sending = Work(on = true, n = 3, s = 3, changed = t0)
        assertEquals(7_200_000L, WorkPolicy.MAX_KEEP_MS)
        assertTrue(WorkPolicy.keep(sending, t0, t0 + WorkPolicy.MAX_KEEP_MS))
        assertFalse(WorkPolicy.keep(sending, t0, t0 + WorkPolicy.MAX_KEEP_MS + 1))
        // a page that keeps changing its counts (so `changed` keeps moving) still ends at the ceiling
        val moving = sending.copy(changed = t0 + WorkPolicy.MAX_KEEP_MS)
        assertFalse(WorkPolicy.keep(moving, t0, t0 + WorkPolicy.MAX_KEEP_MS + 1))
        val waiting = Work(on = true, n = 3, s = 0, changed = t0 + 7_000_000L)
        assertFalse(WorkPolicy.keep(waiting, t0, t0 + WorkPolicy.MAX_KEEP_MS + 1))
    }

    @Test fun wakeLockStopsAtTheCeilingToo() {
        val w = Work(on = true, n = 4, s = 4, changed = t0 + WorkPolicy.MAX_KEEP_MS)
        val now = t0 + WorkPolicy.MAX_KEEP_MS + 1
        assertTrue(WorkPolicy.wake(w, now))                      // no hidden time given: only the count's own rule
        assertFalse(WorkPolicy.wake(w, now, hiddenAt = t0))      // 2 h behind: released even though the count moved
        assertTrue(WorkPolicy.wake(w, t0 + WorkPolicy.MAX_KEEP_MS, hiddenAt = t0))
    }

    @Test fun silentPageEndsEvenWhileSending() {
        val sending = Work(on = true, n = 3, s = 3, changed = t0)
        assertTrue(WorkPolicy.keep(sending.copy(missed = WorkPolicy.STALE - 1), t0, t0))
        assertFalse(WorkPolicy.keep(sending.copy(missed = WorkPolicy.STALE), t0, t0))
    }

    @Test fun wakeLockDropsWithoutProgressAndReArms() {
        val w = Work(on = true, n = 4, s = 4, changed = t0)
        assertTrue(WorkPolicy.wake(w, t0 + WorkPolicy.PROGRESS_MS - 1))
        assertFalse(WorkPolicy.wake(w, t0 + WorkPolicy.PROGRESS_MS))
        val moved = WorkPolicy.parse(msg(true, 4, 3), w, t0 + WorkPolicy.PROGRESS_MS)
        assertTrue(WorkPolicy.wake(moved, t0 + WorkPolicy.PROGRESS_MS + 1))             // one item went: held again
        assertFalse(WorkPolicy.wake(Work(on = true, n = 4, s = 0, changed = t0), t0))   // nothing for the phone to send
    }

    @Test fun kindFollowsWhatIsLeft() {
        assertEquals(Kind.SENDING, WorkPolicy.kind(Work(n = 5, s = 2)))
        assertEquals(Kind.WAITING, WorkPolicy.kind(Work(n = 5, s = 0)))
        assertEquals(Kind.READY, WorkPolicy.kind(Work(on = true)))
    }
}
