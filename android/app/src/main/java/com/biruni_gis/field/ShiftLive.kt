package com.biruni_gis.field

import java.util.concurrent.atomic.AtomicLong

/**
 * What the running shift tells the rest of the app (memory only, one process): the bridge reports it to the page and
 * MainActivity decides from it whether the page may rest behind another app. Pure, tested on the JVM.
 */
object ShiftLive {
    const val HEALTHY_MS = 10 * 60_000L

    @Volatile var kind = "person"
    /** Native sending runs for this shift (settings accepted, sender started). */
    @Volatile var native = false
    /** The policy's state letter: a, m, s, p, v for a vehicle; q, w, h, r for a walk shift; "" for any other shift or none. */
    @Volatile var st = ""
    /** The battery forecast last announced (BatteryForecast): when the battery runs out and when the shift ends (wall ms, 0 = not
     *  known), and whether it will not last to the shift's end. fcEnd 0 = nothing was said (the history is thin). */
    @Volatile var fcEnd = 0L
    @Volatile var fcSh = 0L
    @Volatile var fcSay = false
    /** When the office last acknowledged a native send, verified: wall ms for the page (0 = never), and the monotonic
     *  reading (SystemClock.elapsedRealtime) of the same moment for the health test. */
    @Volatile var okAt = 0L
    @Volatile var okMono = 0L

    fun reset() { kind = "person"; native = false; st = ""; okAt = 0; okMono = 0; fcEnd = 0; fcSh = 0; fcSay = false }

    /** Native sending is healthy: a verified acknowledgement in the last 10 minutes, or nothing waits. now: monotonic. */
    fun healthy(now: Long, waiting: Long): Boolean = native && ((okMono > 0 && now - okMono in 0..HEALTHY_MS) || waiting == 0L)

    /** The page may rest while the app is hidden: the shift sends by itself, well, and the page has nothing of its own
     *  to send (workS = the items the page says this phone must still send). */
    fun pageMayRest(now: Long, waiting: Long, workS: Int): Boolean = healthy(now, waiting) && workS == 0
}

/** Counters for our own battery measurement (no coordinates). */
object TrackStats {
    val fixes = AtomicLong()
    val flushes = AtomicLong()
    val wakeups = AtomicLong()
    /** GPS-on time already closed, in ms; the open interval is added by the service. */
    val gpsMs = AtomicLong()
    /** Time the sender held its wake lock, in ms (closed intervals; NativeSender adds each when it lets go). */
    val wlMs = AtomicLong()

    fun reset() { fixes.set(0); flushes.set(0); wakeups.set(0); gpsMs.set(0); wlMs.set(0) }
}
