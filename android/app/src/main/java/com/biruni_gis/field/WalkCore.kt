package com.biruni_gis.field

import org.json.JSONObject
import kotlin.math.max

/**
 * A walk shift without Android (tested on the JVM): WalkPolicy driven by the monotonic clock, whose items are put back on
 * the wall clock as they leave (the same clock mapping as VehicleCore). Nothing is kept between shifts, and after a carry
 * change, a pause or a restart the run of anchors starts again (the policy does it). It owns
 *  - the sensor feed: the step detector, the step counter and the game rotation vector arrive in batches from the sensor thread
 *    ([feedStep], [feedCount], [feedRotation]); the heading of a step is the twist about gravity of the rotation at that step
 *    against the reference rotation (WalkFit.yawFromQuat), made into one byte; the carry watch tells when the phone changed
 *    place (pocket / hand), and then the segment breaks and the reference is renewed. Every step up to a fix's time is fed to
 *    the policy before that fix;
 *  - the queue items: a fix, a segment chunk (g:4, at most 600 steps), a still beat (g:5), built by Items.
 * A shift whose sensors stay silent leaves [fallback] set, so the service goes back to timed fixes (mode "1") instead of
 * losing the track.
 */
class WalkCore(elapsed: Long, wall: Long, private val hasSensor: Boolean, battery: Double, charging: Boolean) {
    private val clock = ClockMap().also { it.observe(elapsed, wall) }
    private val base = wall - elapsed
    private var battery = battery
    private var charging = charging
    private var policy = newPolicy(elapsed + base)
    private val extras = LinkedHashMap<Long, Double?>()           // fix time -> altitude
    private var rejBase = 0
    private var warnedBase = 0
    @Volatile var paused = false
        private set
    @Volatile var fallback = false
        private set

    // the sensor buffers: the sensor thread appends, whoever pumps takes (all under one lock)
    private val lock = Any()
    private val rotT = ArrayList<Long>()
    private val rotQ = ArrayList<DoubleArray>()
    private var rotFed = 0
    private val stepT = ArrayList<Long>()
    private var stepsUnsorted = false
    private var counter: Long? = null
    private var qRef: DoubleArray? = null
    private var carry = WalkPolicy.CarryWatch()
    private var lastRotEl = elapsed
    private var lastCountEl = 0L
    @Volatile private var sensorsAt = elapsed

    var watched: Boolean
        get() = policy.watched
        set(v) { policy.watched = v }

    val state get() = policy.state
    val gpsMs: Long? get() = if (paused || fallback) null else policy.gpsMs
    fun sensorArmed(@Suppress("UNUSED_PARAMETER") elapsed: Long) = !paused && !fallback && policy.sensor

    /** When (elapsed ms) the policy needs a wake-up even if nothing comes; null = none. */
    fun dueElapsed(@Suppress("UNUSED_PARAMETER") elapsed: Long): Long? = if (paused || fallback) null else policy.due?.let { it - base }

    /** Steps counted in this shift (for the battery log), fixes held back as rides, and warned fixes (accepted all the same). */
    val stepsTotal: Long get() = policy.stepCount()
    val rejected: Int get() = rejBase + policy.rej
    val warned: Int get() = warnedBase + policy.warned
    /** The anchors in the current run (0 right after a carry change, a pause, a stand or a restart). */
    val runAnchors: Int get() = policy.runN

    /** A policy with nothing learned: the run of anchors is empty and the heading reference is new. */
    private fun newPolicy(t: Long): WalkPolicy = WalkPolicy(t, hasSensor, battery, charging)

    // ---- the sensors (any thread)
    fun feedStep(elMs: Long) {
        synchronized(lock) {
            if (!paused) {
                if (stepT.isNotEmpty() && elMs < stepT.last()) stepsUnsorted = true
                if (stepT.size >= STEPS_PENDING_MAX) stepT.removeAt(0)
                stepT.add(elMs)
            }
        }
    }

    fun feedCount(elMs: Long, count: Long) {
        synchronized(lock) {
            if (!paused && count >= 0) {
                counter = count
                lastCountEl = elMs
            }
        }
    }

    fun feedRotation(elMs: Long, x: Float, y: Float, z: Float, w: Float) {
        synchronized(lock) {
            val usable = !paused && x.isFinite() && y.isFinite() && z.isFinite() && w.isFinite() &&
                (rotT.isEmpty() || elMs >= rotT.last())          // an out-of-order sample is useless
            if (usable) {
                rotT.add(elMs)
                rotQ.add(doubleArrayOf(x.toDouble(), y.toDouble(), z.toDouble(), w.toDouble()))
                if (rotT.size > ROT_MAX) {
                    val cut = rotT.size - ROT_MAX
                    rotT.subList(0, cut).clear()
                    rotQ.subList(0, cut).clear()
                    rotFed = max(0, rotFed - cut)
                }
                lastRotEl = max(lastRotEl, elMs)
            }
        }
    }

    /** The newest rotation sample's time (elapsed ms), or the start of the shift when none came. */
    fun lastSampleAt(): Long = synchronized(lock) { lastRotEl }

    /** Whether the sensors have been silent too long: after a completed flush two minutes without a sample is a dead sensor; without
     *  a flush the limit is ten minutes. Sets [fallback] (the walk goes back to timed fixes) and answers it. */
    fun checkSilence(elapsed: Long, afterFlush: Boolean): Boolean {
        if (paused) return false
        val quiet = elapsed - synchronized(lock) { lastRotEl }
        if (quiet > (if (afterFlush) SILENT_MS else SILENT_HARD_MS)) fallback = true
        return fallback
    }

    /** Marks the moment the sensors were registered (the quiet time counts from here). */
    fun sensorsStarted(elapsed: Long) = synchronized(lock) { sensorsAt = elapsed; lastRotEl = max(lastRotEl, elapsed) }

    // ---- turning what the sensors said into what the policy takes
    private fun headingAt(t: Long): Int? {
        val ref = qRef ?: return null
        if (rotT.isEmpty()) return null
        var lo = 0
        var hi = rotT.size - 1
        var idx = 0
        while (lo <= hi) {                       // the last sample at or before t (the first one when all are later)
            val mid = (lo + hi) ushr 1
            if (rotT[mid] <= t) { idx = mid; lo = mid + 1 } else hi = mid - 1
        }
        val yaw = WalkFit.yawFromQuat(rotQ[idx], ref) ?: return null
        return WalkFit.headingToByte(yaw)
    }

    /** Hands the policy every pending step up to upTo (elapsed ms), in time order. */
    private fun deliver(nowEl: Long, upTo: Long, out: MutableList<List<JSONObject>>) {
        if (stepsUnsorted) { stepT.sort(); stepsUnsorted = false }
        val ready = ArrayList<WalkPolicy.Step>()
        var k = 0
        while (k < stepT.size && stepT[k] <= upTo) {
            val t = stepT[k]
            if (qRef == null || rotT.isEmpty()) {
                if (t < nowEl - PENDING_MAX_MS) { k++; continue }         // no rotation for half a minute: the step cannot be placed
                break
            }
            headingAt(t)?.let { ready.add(WalkPolicy.Step(t + base, it)) }
            k++
        }
        if (k > 0) stepT.subList(0, k).clear()
        val ctr = if (stepT.isEmpty()) counter else null            // the counter only when the detector's steps are all in
        out.addAll(map(policy.onSteps(nowEl + base, ready, ctr)))
    }

    /**
     * Feeds the policy what the sensors delivered: carry changes first (the steps before each, then the change), then the
     * steps whose rotation is known. force = also the steps newer than the newest rotation sample, but none newer than `elapsed` (a fix
     * or the end of the shift is waiting; a step after that moment belongs to the next call). Returns the items the policy handed out, on the wall clock.
     */
    fun pump(elapsed: Long, wall: Long, force: Boolean = false): List<List<JSONObject>> {
        if (paused) return emptyList()
        clock.observe(elapsed, wall)
        val out = ArrayList<List<JSONObject>>()
        synchronized(lock) {
            if (qRef == null && rotT.isNotEmpty()) qRef = rotQ[0]
            var idx = rotFed
            while (idx < rotT.size) {
                val q = rotQ[idx]
                val tq = rotT[idx]
                if (carry.feed(tq, q)) {
                    deliver(elapsed, tq, out)
                    out.addAll(map(policy.onCarry(tq + base)))
                    qRef = q                                  // the heading reference is the phone's new carry
                }
                idx++
            }
            rotFed = rotT.size
            deliver(elapsed, if (force) elapsed else lastRotEl + SLACK_MS, out)
        }
        return out
    }

    private fun map(b: List<List<WalkPolicy.Item>>): List<List<JSONObject>> =
        b.map { batch -> batch.mapNotNull { body(it) } }.filter { it.isNotEmpty() }

    private fun body(i: WalkPolicy.Item): JSONObject? {
        val t = clock.wall(i.t - base)
        return when (i.k) {
            "p" -> Items.wpos(i.lat, i.lon, i.acc, extras[i.t], i.sp, t, i.st)
            "seg" -> Items.wseg(t, i.d, i.i, i.c, i.e, i.a, i.b, i.n, i.h, i.s, i.f, i.lost, i.why)
            "beat" -> Items.wbeat(t, i.sc, i.bat, i.chg)
            else -> null
        }
    }

    // ---- the shift
    fun onFix(elapsed: Long, wall: Long, lat: Double, lon: Double, acc: Double, alt: Double?, speed: Double?): List<List<JSONObject>> {
        if (paused) return emptyList()
        val pre = pump(elapsed, wall, force = true)            // every step up to the fix comes before it
        val t = elapsed + base
        extras[t] = alt
        while (extras.size > 64) extras.remove(extras.keys.first())
        val o = map(policy.onFix(t, lat, lon, acc, speed))
        return pre + o
    }

    fun onMotion(elapsed: Long, wall: Long): List<List<JSONObject>> {
        if (paused) return emptyList()
        clock.observe(elapsed, wall)
        return map(policy.onMotion(elapsed + base))
    }

    fun onBattery(elapsed: Long, wall: Long, level: Double, charging: Boolean): List<List<JSONObject>> {
        clock.observe(elapsed, wall)
        battery = level
        this.charging = charging
        if (paused) return emptyList()
        return map(policy.onBattery(elapsed + base, level, charging))
    }

    fun tick(elapsed: Long, wall: Long): List<List<JSONObject>> = pump(elapsed, wall, force = false)

    /** What waits goes out (end of the shift, a pause, or the walk ending for a fallback). */
    fun stop(elapsed: Long, wall: Long): List<List<JSONObject>> {
        clock.observe(elapsed, wall)
        val pre = if (paused) emptyList() else pump(elapsed, wall, force = true)
        val o = if (paused) emptyList() else map(policy.stop(elapsed + base))
        return pre + o
    }

    fun pause(elapsed: Long, wall: Long): List<List<JSONObject>> {
        if (paused) return emptyList()
        val o = stop(elapsed, wall)
        paused = true
        synchronized(lock) { clearBuffers() }
        return o
    }

    /** A fresh policy (an empty run of anchors, nothing carried over) and a fresh heading reference. */
    fun resume(elapsed: Long, wall: Long) {
        if (!paused) return
        clock.observe(elapsed, wall)
        rejBase += policy.rej
        warnedBase += policy.warned
        policy = newPolicy(elapsed + base)
        extras.clear()
        synchronized(lock) { clearBuffers(); lastRotEl = elapsed; sensorsAt = elapsed }
        paused = false
    }

    private fun clearBuffers() {
        rotT.clear(); rotQ.clear(); rotFed = 0; stepT.clear(); stepsUnsorted = false
        counter = null; qRef = null; carry = WalkPolicy.CarryWatch()
    }

    /** True when the wall clock jumped since the last reading (the service notes it in the battery log). */
    fun observe(elapsed: Long, wall: Long): Boolean = clock.observe(elapsed, wall)

    // ---- a photo under a poor sky
    /**
     * The step-placed position now: the window fit of the run's last anchors (WalkFit.windowFit) carried on by the steps since
     * the last one. k = the anchors behind it (0..6); r = the printed radius in metres, null when k < 3 (one anchor: the last
     * fix; two: a position, no radius); el = [major, minor, bearing] of the same 95% ellipse in metres and degrees, there exactly
     * when r is, both to 0.1 and inside the bounds the office checks (0 <= minor <= major <= 100000, 0 <= bearing < 180).
     * i and n name the open segment and the steps in it (the office later moves the point onto the adjusted track); i is null
     * when none is open.
     */
    class Estimate(val lat: Double, val lon: Double, val r: Double?, val i: Int?, val n: Int, val ageMs: Long,
                   val k: Int, val el: DoubleArray?)

    fun estimate(elapsed: Long): Estimate? {
        if (paused || fallback) return null
        val a = policy.lastFix ?: return null
        val age = max(0L, elapsed + base - a.t)
        val idx = policy.openIndex
        val n = if (idx == null) 0 else policy.openSteps
        val lv = policy.live() ?: return Estimate(a.lat, a.lon, null, idx, n, age, 1, null)   // no run (a carry change, a stand): the last fix
        val k = lv.live.k.coerceIn(0, WalkFit.WIN_MAX)
        val el = if (k >= 3) boundEllipse(lv.live.el) else null
        return Estimate(lv.lat, lv.lon, el?.get(0), idx, n, age, k, el)
    }

    companion object {
        /** The ellipse as it may leave the phone: all three numbers finite, rounded to 0.1 (the bearing may not reach 180),
         *  0 <= minor <= major <= 100000. Null when it cannot be put inside those bounds. */
        fun boundEllipse(el: DoubleArray?): DoubleArray? {
            if (el == null || el.size != 3 || !el.all { it.isFinite() }) return null
            val major = WalkFit.rnd(el[0] * 10.0) / 10.0
            val minor = WalkFit.rnd(el[1] * 10.0) / 10.0
            var bearing = WalkFit.rnd(el[2] * 10.0) / 10.0
            if (bearing >= 180.0) bearing -= 180.0
            if (bearing < 0.0 || minor < 0.0 || major < minor || major > 100_000.0) return null
            return doubleArrayOf(major, minor, bearing)
        }

        const val SLACK_MS = 400L
        const val ROT_MAX = 3000
        const val STEPS_PENDING_MAX = 20_000
        const val PENDING_MAX_MS = 30_000L
        const val SILENT_MS = 120_000L
        const val SILENT_HARD_MS = 600_000L
    }
}
