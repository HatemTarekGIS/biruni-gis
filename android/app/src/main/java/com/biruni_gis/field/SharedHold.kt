package com.biruni_gis.field

/**
 * One wake lock for several tasks that may wait behind one another: it is let go when the last of them is done, never by the
 * first. Each task brings its own limit and the limits add up, so a task that waited still has its whole time, and a task that
 * never ends still cannot keep the phone awake. Pure, tested on the JVM (`lock` is the real one's acquire and release).
 */
class SharedHold(private val lock: Lock, private val clock: () -> Long, private val onHeld: (Long) -> Unit = {}) {
    interface Lock {
        /** Held from now for at most this long; a second call replaces the time of the first. */
        fun acquire(ms: Long)
        fun release()
    }

    private var tasks = 0
    private var since = 0L
    private var until = 0L

    @Synchronized
    fun take(ms: Long) {
        val now = clock()
        if (tasks++ == 0) { since = now; until = now }
        until = maxOf(until, now) + ms
        lock.acquire(until - now)
    }

    /** One task is done. */
    @Synchronized
    fun drop() {
        if (tasks > 0 && --tasks == 0) letGo()
    }

    /** Nothing may hold it any more, whatever still runs. */
    @Synchronized
    fun clear() {
        if (tasks > 0) { tasks = 0; letGo() }
    }

    private fun letGo() {
        lock.release()
        onHeld(clock() - since)
    }
}
