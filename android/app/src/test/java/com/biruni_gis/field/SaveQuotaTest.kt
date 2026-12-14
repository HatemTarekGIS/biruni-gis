package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SaveQuotaTest {
    private val day0 = 20_800L * 86_400_000L          // some UTC midnight
    private val noon = day0 + 12 * 3_600_000L
    private val mb = 1024L * 1024
    private val gb = 1024 * mb

    @Test fun limitsAreTheDecidedOnes() {
        assertEquals(32, SaveQuota.MAX_DAY_FILES)
        assertEquals(2 * gb, SaveQuota.MAX_DAY_BYTES)
        assertEquals(6 * gb, SaveQuota.MAX_TOTAL_BYTES)
        assertEquals(3_600_000L, SaveQuota.PENDING_MAX_AGE_MS)
    }

    @Test fun anEmptyDayAllowsAFile() {
        assertTrue(SaveQuota.allows(SaveQuota.Day(0, 0, 0), noon, 5 * mb, 0))
        assertFalse(SaveQuota.allows(SaveQuota.Day(0, 0, 0), noon, 0, 0))        // nothing to keep
        assertFalse(SaveQuota.allows(SaveQuota.Day(0, 0, 0), noon, -1, 0))
    }

    @Test fun thirtyTwoFilesPerDay() {
        var d = SaveQuota.Day(0, 0, 0)
        for (i in 1..32) {
            assertTrue("file $i", SaveQuota.allows(d, noon, mb, 0))
            d = SaveQuota.add(d, noon, mb)
        }
        assertEquals(32, d.files)
        assertFalse(SaveQuota.allows(d, noon, mb, 0))
    }

    @Test fun twoGibPerDay() {
        var d = SaveQuota.Day(0, 0, 0)
        d = SaveQuota.add(d, noon, 256L * mb)
        d = SaveQuota.add(d, noon, 256L * mb)
        d = SaveQuota.add(d, noon, 256L * mb)
        d = SaveQuota.add(d, noon, 256L * mb)         // 1 GiB so far
        assertTrue(SaveQuota.allows(d, noon, 1 * gb, 0))               // exactly 2 GiB
        assertFalse(SaveQuota.allows(d, noon, 1 * gb + 1, 0))
        val big = SaveQuota.add(d, noon, 1 * gb)
        assertFalse(SaveQuota.allows(big, noon, 1, 0))
    }

    @Test fun theNextUtcDayStartsAgain() {
        val full = SaveQuota.Day(SaveQuota.dayOf(noon), 32, 2 * gb)
        assertFalse(SaveQuota.allows(full, noon + 1000, mb, 0))
        assertFalse(SaveQuota.allows(full, day0 + 86_399_999L, mb, 0))   // the last millisecond of the day
        assertTrue(SaveQuota.allows(full, day0 + 86_400_000L, mb, 0))    // the first of the next
        val d = SaveQuota.add(full, day0 + 86_400_000L, 3 * mb)
        assertEquals(SaveQuota.dayOf(day0) + 1, d.day)
        assertEquals(1, d.files)
        assertEquals(3 * mb, d.bytes)
        assertEquals(SaveQuota.Day(SaveQuota.dayOf(noon), 0, 0), SaveQuota.today(SaveQuota.Day(5, 9, 9), noon))
    }

    @Test fun sixGibInTheFolderInAll() {
        val d = SaveQuota.Day(0, 0, 0)
        assertTrue(SaveQuota.allows(d, noon, 1 * gb, 5 * gb))
        assertFalse(SaveQuota.allows(d, noon, 1 * gb + 1, 5 * gb))
        assertFalse(SaveQuota.allows(d, noon, 1, 6 * gb))
        assertTrue(SaveQuota.allows(d, noon, 1, -5))                      // a bad total never blocks by itself
    }

    @Test fun neededAtTheEnd() {
        assertEquals(10L + 8 * mb, SaveQuota.needAtEnd(10))
    }

    @Test fun stalePendingRows() {
        val now = 10 * 3_600_000L
        assertFalse(SaveQuota.stalePending(now - 3_600_000L, now))
        assertTrue(SaveQuota.stalePending(now - 3_600_001L, now))
        assertFalse(SaveQuota.stalePending(now, now))
    }

    @Test fun aKeptCopyNeverReplacesAnother() {
        assertEquals("a.bfx", SaveQuota.freeName("a.bfx") { false })
        assertEquals("a-2.bfx", SaveQuota.freeName("a.bfx") { it == "a.bfx" })
        assertEquals("a-3.bfx", SaveQuota.freeName("a.bfx") { it == "a.bfx" || it == "a-2.bfx" })
        assertEquals("x-2", SaveQuota.freeName("x") { it == "x" })
        assertEquals("shot.2-2.jpg", SaveQuota.freeName("shot.2.jpg") { it == "shot.2.jpg" })
        val taken = HashSet<String>()
        for (i in 1..50) {
            val n = SaveQuota.freeName("b.jpg") { it in taken }
            assertTrue(taken.add(n))
        }
    }
}
