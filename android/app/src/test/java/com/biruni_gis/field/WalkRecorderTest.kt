package com.biruni_gis.field

import android.Manifest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class WalkRecorderTest {
    private fun tmp(): File = File.createTempFile("walkrec", ".txt").also { it.deleteOnExit() }

    // ---- the rows
    @Test fun theHeaderIsFixed() {
        assertEquals("#biruni-walkrec 1", WalkRecFormat.HEADER)
    }

    @Test fun aGpsRowHasElevenFieldsInTheContractsOrder() {
        val r = WalkRecFormat.g(123_456_789_000L, 1_760_000_000_123L, 24.7136, 46.6753, 4.5f, 1.25f, 0.5f, 270f, 612.3, 1_760_000_000_000L)!!
        assertEquals("G,123456789000,1760000000123,24.7136000,46.6753000,4.5,1.25,0.50,270.0,612.3,1760000000000", r)
        assertEquals(11, r.split(',').size)
    }

    @Test fun missingGpsValuesAreEmptyFieldsNotZeros() {
        val r = WalkRecFormat.g(5, 6, 24.0, 46.0, null, null, null, null, null, 0)!!
        assertEquals("G,5,6,24.0000000,46.0000000,,,,,,", r)
        assertEquals(11, r.split(',').size)
        // NaN and infinity count as missing too
        val n = WalkRecFormat.g(5, 6, 24.0, 46.0, Float.NaN, Float.POSITIVE_INFINITY, Float.NEGATIVE_INFINITY, Float.NaN, Double.NaN, -3)!!
        assertEquals("G,5,6,24.0000000,46.0000000,,,,,,", n)
    }

    @Test fun theOtherRowTypes() {
        assertEquals("S,42", WalkRecFormat.s(42))
        assertEquals("C,42,12345", WalkRecFormat.c(42, 12_345))
        assertEquals("R,42,0.12346,-0.50000,0.00000,0.85000", WalkRecFormat.r(42, 0.123456f, -0.5f, 0f, 0.85f))
        assertEquals("B,42,2500000,71", WalkRecFormat.b(42, 2_500_000, 71))
        assertEquals("B,42,-1,-1", WalkRecFormat.b(42, 0, 500))              // an unknown charge or level is -1, never a guess
        assertEquals("M,42", WalkRecFormat.m(42))
    }

    @Test fun numbersNeverUseTheLocalesComma() {
        val old = java.util.Locale.getDefault()
        try {
            java.util.Locale.setDefault(java.util.Locale.forLanguageTag("ar-EG"))
            assertEquals("R,1,0.50000,0.50000,0.50000,0.50000", WalkRecFormat.r(1, 0.5f, 0.5f, 0.5f, 0.5f))
            assertTrue(WalkRecFormat.g(1, 2, 24.5, 46.5, 3.5f, null, null, null, null, 0)!!.startsWith("G,1,2,24.5000000,46.5000000,3.5,"))
        } finally { java.util.Locale.setDefault(old) }
    }

    @Test fun aMalformedValueNeverThrowsAndDropsTheRow() {
        assertNull(WalkRecFormat.g(1, 2, Double.NaN, 46.0, null, null, null, null, null, 0))
        assertNull(WalkRecFormat.g(1, 2, 24.0, Double.POSITIVE_INFINITY, null, null, null, null, null, 0))
        assertNull(WalkRecFormat.g(1, 2, 91.0, 46.0, null, null, null, null, null, 0))
        assertNull(WalkRecFormat.g(1, 2, 24.0, 181.0, null, null, null, null, null, 0))
        assertNull(WalkRecFormat.g(-1, 2, 24.0, 46.0, null, null, null, null, null, 0))
        assertNull(WalkRecFormat.g(1, -2, 24.0, 46.0, null, null, null, null, null, 0))
        assertNull(WalkRecFormat.s(-1))
        assertNull(WalkRecFormat.c(1, -5))
        assertNull(WalkRecFormat.c(-1, 5))
        assertNull(WalkRecFormat.r(1, Float.NaN, 0f, 0f, 1f))
        assertNull(WalkRecFormat.r(1, 0f, 0f, 0f, Float.POSITIVE_INFINITY))
        assertNull(WalkRecFormat.b(-1, 1, 1))
        assertNull(WalkRecFormat.m(-1))
        // the extreme values are fine
        assertNotNull(WalkRecFormat.g(Long.MAX_VALUE, Long.MAX_VALUE, -90.0, -180.0, Float.MAX_VALUE, Float.MIN_VALUE, 0f, 360f, 1e9, Long.MAX_VALUE))
        assertNotNull(WalkRecFormat.c(Long.MAX_VALUE, Long.MAX_VALUE))
    }

    @Test fun noRowHasALineBreakOrAComma_beyondItsFields() {
        val rows = listOf(WalkRecFormat.s(1), WalkRecFormat.c(1, 2), WalkRecFormat.r(1, 0f, 0f, 0f, 1f), WalkRecFormat.b(1, 2, 3), WalkRecFormat.m(1),
            WalkRecFormat.g(1, 2, 3.0, 4.0, 5f, 6f, 7f, 8f, 9.0, 10))
        for (r in rows) { assertNotNull(r); assertFalse(r!!.contains('\n')); assertFalse(r.contains('\r')) }
        assertEquals(listOf(2, 3, 6, 4, 2, 11), rows.map { it!!.split(',').size })
    }

    // ---- the file
    @Test fun theFileHasTheHeaderThenTheInventoryThenTheRows() {
        val f = tmp()
        val w = WalkRecWriter(f)
        assertTrue(w.open("#sensors step_detector|none"))
        assertTrue(w.write(WalkRecFormat.s(1)))
        assertTrue(w.write(WalkRecFormat.g(2, 3, 24.0, 46.0, 1f, null, null, null, null, 0)))
        assertTrue(w.write(WalkRecFormat.c(3, 100)))
        assertTrue(w.write(WalkRecFormat.r(4, 0f, 0f, 0f, 1f)))
        assertTrue(w.write(WalkRecFormat.b(5, 1, 50)))
        assertTrue(w.write(WalkRecFormat.m(6)))
        w.close()
        val lines = f.readLines()
        assertEquals("#biruni-walkrec 1", lines[0])
        assertEquals("#sensors step_detector|none", lines[1])
        assertEquals(listOf("S", "G", "C", "R", "B", "M"), lines.drop(2).map { it.substringBefore(',') })
        assertEquals(f.length(), w.bytes)
        assertTrue(f.readText().endsWith("\n"))
    }

    @Test fun aNullRowIsDroppedAndTheFileGoesOn() {
        val f = tmp()
        val w = WalkRecWriter(f)
        w.open("#sensors")
        assertTrue(w.write(null))
        assertTrue(w.write("S,1\nS,2"))                       // a row with a line break is not written
        assertTrue(w.write("S,3"))
        w.close()
        assertEquals(listOf("#biruni-walkrec 1", "#sensors", "S,3"), f.readLines())
        assertEquals(2L, w.dropped)
    }

    @Test fun theByteCapStopsTheFileAtWholeRows() {
        val f = tmp()
        val cap = 200L
        val w = WalkRecWriter(f, cap)
        assertTrue(w.open("#sensors"))
        var n = 0
        while (w.write(WalkRecFormat.s(1_000_000L + n))) n++
        assertTrue(n in 5..40)
        assertTrue(w.full)
        assertFalse(w.write(WalkRecFormat.s(1)))               // nothing after the cap
        w.close()
        assertTrue("${f.length()}", f.length() <= cap)
        assertEquals(f.length(), w.bytes)
        assertTrue(f.readLines().all { it.startsWith("#") || it.matches(Regex("S,\\d+")) })    // no half row
        assertEquals(n, f.readLines().count { it.startsWith("S,") })
    }

    @Test fun theRealCapsAre16MegabytesAndSixtyMinutes() {
        assertEquals(16L * 1024 * 1024, WalkRecCaps.MAX_BYTES)
        assertEquals(60L * 60_000L, WalkRecCaps.MAX_MS)
    }

    @Test fun theTwoCapsWhicheverComesFirst() {
        val s = 1_000_000L
        assertNull(WalkRecCaps.reason(0, s, s))
        assertNull(WalkRecCaps.reason(WalkRecCaps.MAX_BYTES - 1, s, s + WalkRecCaps.MAX_MS - 1))
        assertEquals("time", WalkRecCaps.reason(10, s, s + WalkRecCaps.MAX_MS))
        assertEquals("size", WalkRecCaps.reason(WalkRecCaps.MAX_BYTES, s, s + 1000))
        assertEquals("time", WalkRecCaps.reason(WalkRecCaps.MAX_BYTES, s, s + WalkRecCaps.MAX_MS))   // both at once: time is named
        assertNull(WalkRecCaps.reason(0, s, s - 5_000))                 // a clock that went back is no time passed
        assertEquals("time", WalkRecCaps.reason(0, 0, 5_000, maxMs = 5_000))
        assertEquals("size", WalkRecCaps.reason(7, 0, 0, maxBytes = 7))
    }

    @Test fun anUnwritablePathDoesNotThrow() {
        val w = WalkRecWriter(File(tmp().parentFile, "no-such/x/y.txt"))
        // the folder is created; to make it unwritable use a name that is a folder
        val dir = File(tmp().parentFile, "walkrec-dir-" + System.nanoTime()).also { it.mkdirs(); it.deleteOnExit() }
        val bad = WalkRecWriter(dir)                              // a directory cannot be opened as a file
        assertFalse(bad.open("#sensors"))
        assertTrue(bad.failed)
        assertFalse(bad.write("S,1"))
        bad.flush(); bad.close()                                  // never throws
        w.close()
    }

    @Test fun writingBeforeOpenIsRefusedNotAnError() {
        val w = WalkRecWriter(tmp())
        assertFalse(w.write("S,1"))
        w.flush(); w.close()
    }

    // ---- file names
    @Test fun theFileNameIsTheStartTimeAndNothingTheUserTyped() {
        val n = WalkRecFiles.nameFor(1_760_000_000_000L)
        assertTrue(n, WalkRecFiles.validName(n))
        assertTrue(n.startsWith("walkrec-") && n.endsWith(".txt"))
        assertFalse(WalkRecFiles.validName("../walkrec-20260101-000000.txt"))
        assertFalse(WalkRecFiles.validName("walkrec-1.txt"))
        assertFalse(WalkRecFiles.validName("battery.log"))
    }

    // ---- the permission chain
    @Test fun permissionsAreAskedInTheShiftsOrderWithStepsLast() {
        val have = HashSet<String>()
        fun next(sdk: Int) = WalkPerms.next(sdk) { it in have }
        assertEquals("location", next(35)!!.why)
        have.add(Manifest.permission.ACCESS_FINE_LOCATION)
        assertEquals("notify", next(35)!!.why)
        have.add(Manifest.permission.POST_NOTIFICATIONS)
        assertEquals("steps", next(35)!!.why)
        assertEquals(listOf(Manifest.permission.ACTIVITY_RECOGNITION), next(35)!!.perms.toList())
        have.add(Manifest.permission.ACTIVITY_RECOGNITION)
        assertNull(next(35))
    }

    @Test fun oldAndroidAsksOnlyWhatExists() {
        val have = hashSetOf(Manifest.permission.ACCESS_FINE_LOCATION)
        // 8-9: no run-time activity permission and no notification permission
        assertNull(WalkPerms.next(26) { it in have })
        assertNull(WalkPerms.next(28) { it in have })
        // 10-12: the activity permission is asked, notifications are not
        assertEquals("steps", WalkPerms.next(29) { it in have }!!.why)
        assertEquals("steps", WalkPerms.next(32) { it in have }!!.why)
        // 13+: notifications first
        assertEquals("notify", WalkPerms.next(33) { it in have }!!.why)
    }

    @Test fun locationIsAskedWithTheCoarseOneLikeTheShiftDoes() {
        val n = WalkPerms.next(34) { false }!!
        assertEquals(listOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION), n.perms.toList())
    }

    // ---- the bridge op
    @Test fun onlyTheFiveCommandsAreKnown() {
        for (c in listOf("start", "stop", "state", "share", "delete")) assertEquals(c, WalkRecOps.parse(c))
        for (c in listOf("", "START", "start ", "restart", "x", "../", null)) assertNull(c, WalkRecOps.parse(c))
    }

    @Test fun theCapWrec1IsAdvertisedOnlyWithTheThreeSensors() {
        assertFalse("wrec1" in NativeBridge.capsFor(false))
        assertTrue("wrec1" in NativeBridge.capsFor(true))
        assertEquals(NativeBridge.CAPS, NativeBridge.capsFor(false))                // nothing else changes
        assertEquals(NativeBridge.CAPS + listOf("wrec1", "walk1", "walk2", "fc1"), NativeBridge.capsFor(true))
    }

    // ---- the live state
    @Test fun elapsedTimeFreezesWhenTheRecordingEnds() {
        WalkRecState.reset(1_000)
        assertEquals(500, WalkRecState.elapsedMs(1_500))
        WalkRecState.endedEl = 4_000
        WalkRecState.on = false
        assertEquals(3_000, WalkRecState.elapsedMs(99_999))
        assertEquals(0, WalkRecState.fixes.get())
    }

    // ---- the complete-recording mode
    @Test fun theHeaderLinesSayHowTheFileWasMade() {
        for (wake in listOf(true, false)) {
            val f = tmp()
            val w = WalkRecWriter(f)
            assertTrue(w.open("#sensors x|none", listOf(WalkRecFormat.wake(wake), WalkRecFormat.variant(false))))
            w.write(WalkRecFormat.s(1))
            w.close()
            val l = f.readLines()
            assertEquals(listOf("#biruni-walkrec 1", "#sensors x|none", if (wake) "#wake 1" else "#wake 0", "#variant default", "S,1"), l)
        }
        assertEquals("#variant wake", WalkRecFormat.variant(true))
        assertEquals("#variant default", WalkSensors.RECORDER.wake.let { WalkRecFormat.variant(it) })
    }

    @Test fun theStartLineNamesTheModeInItsWhy() {
        for (w in listOf("rec-start-w1", "rec-start-w0")) {
            val s = BatteryLog.line(1, 2, 3, 4, false, "rec", 0, 0, 0, 0, w, mode = "rec")
            assertEquals(w, BatteryLog.parse(BatteryLog.HEADER + "\n" + s)[0].why)
        }
    }

    @Test fun theBridgeWakeDefaultsToTrueAndIgnoresNonBooleans() {
        assertTrue(WalkRecOps.wakeOf(org.json.JSONObject()))
        assertTrue(WalkRecOps.wakeOf(org.json.JSONObject("""{"wake":true}""")))
        assertFalse(WalkRecOps.wakeOf(org.json.JSONObject("""{"wake":false}""")))
        assertTrue(WalkRecOps.wakeOf(org.json.JSONObject("""{"wake":"false"}""")))
        assertTrue(WalkRecOps.wakeOf(org.json.JSONObject("""{"wake":0}""")))
        assertTrue(WalkRecOps.wakeOf(org.json.JSONObject("""{"wake":null}""")))
    }

    private class FakeStore : FlagStore {
        var v: Boolean? = null
        override fun get() = v
        override fun set(v: Boolean) { this.v = v }
    }

    @Test fun theSwitchIsOnByDefaultAndRemembered() {
        val st = FakeStore()
        assertTrue(WalkWakePref(st).get())
        WalkWakePref(st).set(false)
        assertFalse(WalkWakePref(st).get())         // a new object over the same store: it was remembered
        WalkWakePref(st).set(true)
        assertTrue(WalkWakePref(st).get())
    }

    private class FakeLock(val failAcquire: Boolean = false, val failRelease: Boolean = false) : HeldLock {
        var acquired = 0; var released = 0; var timeout = -1L
        override fun acquire(timeoutMs: Long) { if (failAcquire) throw RuntimeException("no"); acquired++; timeout = timeoutMs }
        override fun release() { released++; if (failRelease) throw RuntimeException("no") }
    }

    @Test fun theLockHasATimeoutAboveTheSixtyMinuteCap() {
        assertTrue(WakeGuard.TIMEOUT_MS > WalkRecCaps.MAX_MS)
        assertTrue(WakeGuard.TIMEOUT_MS <= WalkRecCaps.MAX_MS + 5 * 60_000L)       // only a little above
        val l = FakeLock()
        val g = WakeGuard(l)
        g.take()
        assertEquals(WakeGuard.TIMEOUT_MS, l.timeout)
        assertTrue(g.held)
    }

    @Test fun theLockIsGivenBackOnceNoMatterHowOftenItIsDropped() {
        // every way out of the service (stop, caps, error, onDestroy) calls drop(): the second and third are harmless
        val l = FakeLock()
        val g = WakeGuard(l)
        g.take(); g.take()
        assertEquals(1, l.acquired)                  // taking twice takes once
        g.drop(); g.drop(); g.drop()
        assertEquals(1, l.released)
        assertFalse(g.held)
        g.take(); g.drop()                           // and a later recording takes it again
        assertEquals(2, l.acquired); assertEquals(2, l.released)
    }

    @Test fun aRecordingWithoutTheSwitchTakesNoLock() {
        val g = WakeGuard(null)
        g.take(); g.drop()
        assertFalse(g.held)
        assertEquals(0, g.takes)
    }

    @Test fun aLockThatCannotBeTakenOrReleasedNeverThrows() {
        val bad = FakeLock(failAcquire = true)
        val g = WakeGuard(bad)
        g.take()
        assertFalse(g.held)
        g.drop()
        assertEquals(0, bad.released)                // nothing was held, nothing is released
        val l2 = FakeLock(failRelease = true)
        val g2 = WakeGuard(l2)
        g2.take(); g2.drop()
        assertFalse(g2.held)                          // released as far as the app can tell; the timeout is the backstop
    }

    @Test fun theStateReportsTheMode() {
        WalkRecState.reset(10, false)
        assertFalse(WalkRecState.wake)
        WalkRecState.reset(10, true)
        assertTrue(WalkRecState.wake)
        WalkRecState.on = false
    }
}
