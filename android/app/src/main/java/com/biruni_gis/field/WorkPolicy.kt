package com.biruni_gis.field

import org.json.JSONObject

/**
 * When the work service (WorkService) may run and how long it stays, without Android (tested on the JVM).
 * The page says how many items are not yet safe (n) and how many of them the phone must still send itself (s).
 * The service exists only while the app is hidden; it stays while something is left to send, otherwise it goes
 * away 10 minutes after the last change. A page that stops talking (12 missed ticks) ends it.
 */
object WorkPolicy {
    const val IDLE_MS = 600_000L        // nothing left to send: stay this long after the last change, then stop
    const val PROGRESS_MS = 600_000L    // the wake lock drops after this long without the count moving
    const val MAX_KEEP_MS = 7_200_000L  // the service never outlives this long behind another app (2 h), whatever the page says
    const val STALE = 12                // ticks (15 s each) without a word from the page
    const val MAX_COUNT = 99_999

    enum class Kind { SENDING, WAITING, READY }

    /** on: the page is working (location running) · n: items not yet safe · s: items this phone must still send ·
     *  changed: when on, n or s last differed · missed: ticks since the page last spoke. */
    data class Work(val on: Boolean = false, val n: Int = 0, val s: Int = 0, val changed: Long = 0L, val missed: Int = 0)

    /** The page's {on, n, s}: counts clamped, s never above n, `changed` moves only when something differs. */
    fun parse(m: JSONObject, prev: Work, now: Long): Work {
        val on = m.optBoolean("on", false)
        val n = m.optInt("n", 0).coerceIn(0, MAX_COUNT)
        val s = m.optInt("s", 0).coerceIn(0, MAX_COUNT).coerceAtMost(n)
        val same = on == prev.on && n == prev.n && s == prev.s
        return Work(on, n, s, if (same) prev.changed else now, 0)
    }

    /** Whether hiding the app starts the service. Never beside a shift, never without notifications. */
    fun start(w: Work, shiftRunning: Boolean, notify: Boolean): Boolean =
        !shiftRunning && notify && w.missed < STALE && (w.on || w.n > 0)

    /** Whether a running service stays. hiddenAt: when the app went behind (the idle time counts from the later one).
     *  Never longer than MAX_KEEP_MS after hiddenAt, however the page's counts move. */
    fun keep(w: Work, hiddenAt: Long, now: Long): Boolean =
        now - hiddenAt <= MAX_KEEP_MS && w.missed < STALE && (w.s > 0 || now - maxOf(hiddenAt, w.changed) < IDLE_MS)

    /** The partial wake lock is held only while the count is still moving, and never past MAX_KEEP_MS after hiddenAt
     *  (omitted = no cap from the hidden time). */
    fun wake(w: Work, now: Long, hiddenAt: Long = now): Boolean =
        now - hiddenAt <= MAX_KEEP_MS && w.s > 0 && now - w.changed < PROGRESS_MS

    fun kind(w: Work): Kind = if (w.s > 0) Kind.SENDING else if (w.n > 0) Kind.WAITING else Kind.READY
}
