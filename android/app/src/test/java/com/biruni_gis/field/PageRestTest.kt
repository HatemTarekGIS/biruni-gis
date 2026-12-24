package com.biruni_gis.field

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PageRestTest {
    /** The timers of the process, as WebView keeps them: one switch for every page of the app. */
    private class Process : PageRest.Timers {
        var stopped = false
        override fun pauseAll() { stopped = true }
        override fun resumeAll() { stopped = false }
    }

    @Test fun aNewActivityStartsThePageAnOlderOneLeftResting() {
        val p = Process()
        val first = PageRest(p)
        first.wake()                    // its page was made
        first.rest()                    // behind another app; then swiped away while the shift's service keeps the process
        assertTrue(p.stopped)
        val second = PageRest(p)
        assertFalse(second.resting)     // it remembers nothing of the first
        second.wake()                   // its page was made
        assertFalse(p.stopped)
    }

    @Test fun theEndOfAnActivityLeavesNothingStopped() {
        val p = Process()
        val r = PageRest(p)
        r.rest()
        r.wake()                        // onDestroy
        assertFalse(p.stopped)
        assertFalse(r.resting)
    }

    @Test fun restAndWakeCanRepeat() {
        val p = Process()
        val r = PageRest(p)
        r.wake(); r.wake()
        r.rest(); r.rest()
        assertTrue(r.resting && p.stopped)
        r.wake()
        assertFalse(r.resting || p.stopped)
    }
}
