package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SharedHoldTest {
    private var now = 1_000L
    private var heldMs = 0L

    /** A timed wake lock that is not reference counted, as Android's: one release lets go of everything. */
    private inner class Lock : SharedHold.Lock {
        var end = 0L
        var releases = 0
        override fun acquire(ms: Long) { end = now + ms }
        override fun release() { end = 0; releases++ }
        val held get() = now < end
    }

    private val lock = Lock()
    private val hold = SharedHold(lock, { now }) { heldMs += it }

    @Test fun theLastTaskLetsGo_NotTheFirst() {
        hold.take(150_000)                 // a flush runs
        now += 1_000
        hold.take(130_000)                 // the final flush waits behind it
        now += 5_000
        hold.drop()                        // the first is done
        assertTrue("the final flush still needs the phone awake", lock.held)
        now += 60_000
        assertTrue(lock.held)
        hold.drop()
        assertFalse(lock.held)
        assertEquals(1, lock.releases)
        assertEquals(66_000L, heldMs)
    }

    @Test fun aTaskThatWaitedStillHasItsWholeTime() {
        hold.take(150_000)
        now += 1_000
        hold.take(130_000)
        now += 140_000                     // the first used nearly all of its time
        hold.drop()
        now += 125_000                     // the second does too
        assertTrue(lock.held)
        hold.drop()
        assertFalse(lock.held)
    }

    @Test fun aStuckTaskCannotHoldItForEver() {
        hold.take(150_000)
        now += 150_000
        assertFalse(lock.held)
    }

    @Test fun clearLetsGoAndLateDropsAreHarmless() {
        hold.take(150_000)
        hold.take(150_000)
        hold.clear()
        assertFalse(lock.held)
        hold.drop(); hold.drop()
        assertEquals(1, lock.releases)
        hold.take(10_000)                  // it can be used again
        assertTrue(lock.held)
        hold.drop()
        assertFalse(lock.held)
        assertEquals(2, lock.releases)
    }
}
