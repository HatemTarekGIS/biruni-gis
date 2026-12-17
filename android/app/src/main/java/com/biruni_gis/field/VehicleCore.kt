package com.biruni_gis.field

import org.json.JSONObject

/**
 * Wall clock against the monotonic clock. The wall clock can jump (the owner sets the time, a network sets it, a time
 * zone is not a jump but a bad set-up is); the monotonic one cannot. Each observation notes (wall - elapsed); a change
 * over a second and a half is a jump and starts a new segment, so a moment on the monotonic clock always maps to the
 * wall time that was true when it happened.
 */
class ClockMap {
    private val segs = ArrayList<LongArray>()      // [from (elapsed ms), offset (wall - elapsed)]

    /** Notes one reading; true = the wall clock jumped since the last one. */
    @Synchronized
    fun observe(elapsed: Long, wall: Long): Boolean {
        val off = wall - elapsed
        val last = segs.lastOrNull()
        if (last == null) { segs.add(longArrayOf(elapsed, off)); return false }
        if (Math.abs(off - last[1]) > JUMP_MS) {
            segs.add(longArrayOf(elapsed, off))
            while (segs.size > 32) segs.removeAt(0)
            return true
        }
        last[1] = off                               // a slow drift: the newest reading is the best
        return false
    }

    @Synchronized
    fun wall(elapsed: Long): Long {
        var off = segs.firstOrNull()?.get(1) ?: 0L
        for (s in segs) if (s[0] <= elapsed) off = s[1] else break
        return elapsed + off
    }

    companion object { const val JUMP_MS = 1_500L }
}

/**
 * A vehicle shift without Android (tested on the JVM): TrackPolicy driven by the monotonic clock (so a jump of the wall
 * clock cannot start a beat early, stop a check or make a negative age), whose items are put back on the wall clock as
 * they leave. Time given to the policy is elapsed + base, which starts at the wall time and never jumps, so it still
 * reads like wall-clock time. Pause hands out what waits and silences the policy; resume starts a fresh one.
 */
class VehicleCore(elapsed: Long, wall: Long, private val hasSensor: Boolean, battery: Double, charging: Boolean) {
    private val clock = ClockMap().also { it.observe(elapsed, wall) }
    private val base = wall - elapsed
    private var policy = TrackPolicy(elapsed + base, hasSensor, battery, charging)
    private var battery = battery
    private var charging = charging
    private val extras = LinkedHashMap<Long, Pair<Double?, Long?>>()     // fix time -> (altitude, GNSS time)
    @Volatile var paused = false
        private set

    var watched: Boolean
        get() = policy.watched
        set(v) { policy.watched = v }

    val state get() = policy.state
    /** Items the policy still holds (not yet handed out). */
    val holding get() = policy.waiting
    val gpsMs: Long? get() = if (paused) null else policy.gpsMs
    fun sensorArmed(elapsed: Long) = !paused && policy.sensor(elapsed + base)

    /** When (elapsed ms) the policy needs a wake-up even if no fix comes; null = none. */
    fun dueElapsed(elapsed: Long): Long? = if (paused) null else policy.nextDue(elapsed + base)?.let { it - base }

    private fun out(b: List<List<TrackPolicy.TItem>>): List<List<JSONObject>> =
        b.map { batch -> batch.mapNotNull { body(it) } }.filter { it.isNotEmpty() }

    private fun body(i: TrackPolicy.TItem): JSONObject? {
        val t = clock.wall(i.t - base)
        return when (i.k) {
            "p" -> {
                val x = extras[i.t]
                Items.vpos(i.lat, i.lon, i.acc, x?.first, i.speed, i.cog, t, i.st ?: "", i.pe, i.vm, x?.second)
            }
            "g" -> Items.gap(t, i.dur, i.why ?: "")
            "b" -> Items.beat(t, i.bat, i.chg)
            else -> null
        }
    }

    fun onFix(elapsed: Long, wall: Long, lat: Double, lon: Double, acc: Double, alt: Double?, speed: Double?,
              cog: Double?, gt: Long?): List<List<JSONObject>> {
        if (paused) return emptyList()
        clock.observe(elapsed, wall)
        val t = elapsed + base
        extras[t] = alt to gt
        while (extras.size > 64) extras.remove(extras.keys.first())
        return out(policy.onFix(t, lat, lon, acc, speed, cog))
    }

    fun onMotion(elapsed: Long, wall: Long): List<List<JSONObject>> {
        if (paused) return emptyList()
        clock.observe(elapsed, wall)
        return out(policy.onMotion(elapsed + base))
    }

    fun onBattery(elapsed: Long, wall: Long, level: Double, charging: Boolean): List<List<JSONObject>> {
        clock.observe(elapsed, wall)
        this.battery = level
        this.charging = charging
        if (paused) return emptyList()
        return out(policy.onBattery(elapsed + base, level, charging))
    }

    fun tick(elapsed: Long, wall: Long): List<List<JSONObject>> {
        if (paused) return emptyList()
        clock.observe(elapsed, wall)
        return out(policy.tick(elapsed + base))
    }

    /** What waits goes out (end of the shift, or a pause). */
    fun stop(elapsed: Long, wall: Long): List<List<JSONObject>> {
        clock.observe(elapsed, wall)
        return out(policy.stop(elapsed + base))
    }

    fun pause(elapsed: Long, wall: Long): List<List<JSONObject>> {
        if (paused) return emptyList()
        val o = stop(elapsed, wall)
        paused = true
        return o
    }

    fun resume(elapsed: Long, wall: Long) {
        if (!paused) return
        clock.observe(elapsed, wall)
        policy = TrackPolicy(elapsed + base, hasSensor, battery, charging)
        extras.clear()
        paused = false
    }

    /** True when the wall clock jumped since the last reading (the service notes it in the battery log). */
    fun observe(elapsed: Long, wall: Long): Boolean = clock.observe(elapsed, wall)
}
