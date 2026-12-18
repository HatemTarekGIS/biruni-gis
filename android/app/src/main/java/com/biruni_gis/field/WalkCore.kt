package com.biruni_gis.field

import android.content.Context
import org.json.JSONObject
import kotlin.math.max
import kotlin.math.min

/** Where the learned step length is kept between shifts of the same phone (private storage). The angle is never kept. */
interface LearnStore {
    fun load(): Pair<Double, Int>?
    fun save(length: Double, segs: Int)
}

class PrefsLearnStore(ctx: Context) : LearnStore {
    private val p = ctx.applicationContext.getSharedPreferences("walk-learn", Context.MODE_PRIVATE)

    override fun load(): Pair<Double, Int>? {
        if (!p.contains("len") || !p.contains("segs")) return null
        val len = try { Double.fromBits(p.getLong("len", 0L)) } catch (e: Exception) { return null }
        return len to p.getInt("segs", 0)
    }

    override fun save(length: Double, segs: Int) {
        p.edit().putLong("len", length.toBits()).putInt("segs", segs).apply()
    }
}

/**
 * A walk shift without Android (tested on the JVM): WalkPolicy driven by the monotonic clock, whose items are put back on
 * the wall clock as they leave (the same clock mapping as VehicleCore). It owns
 *  - the learner: the step length it learned is kept across shifts in [keep]; the angle is not, and is unknown again after a
 *    carry change, a pause or a restart;
 *  - the sensor feed: the step detector, the step counter and the game rotation vector arrive in batches from the sensor thread
 *    ([feedStep], [feedCount], [feedRotation]); the heading of a step is the twist about gravity of the rotation at that step
 *    against the reference rotation (WalkFit.yawFromQuat), made into one byte; the carry watch tells when the phone changed
 *    place (pocket / hand), and then the segment breaks and the reference is renewed. Every step up to a fix's time is fed to
 *    the policy before that fix;
 *  - the queue items: a fix, a segment chunk (g:4, at most 600 steps), a still beat (g:5), built by Items.
 * A shift whose sensors stay silent leaves [fallback] set, so the service goes back to timed fixes (mode "1") instead of
 * losing the track.
 */
class WalkCore(elapsed: Long, wall: Long, private val hasSensor: Boolean, battery: Double, charging: Boolean,
               private val keep: LearnStore? = null) {
    private val clock = ClockMap().also { it.observe(elapsed, wall) }
    private val base = wall - elapsed
    private var battery = battery
    private var charging = charging
    private var policy = newPolicy(elapsed + base, null)
    private val extras = LinkedHashMap<Long, Double?>()           // fix time -> altitude
    private var savedSegs = policy.learner.segs
    private var rejBase = 0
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

    /** Steps counted in this shift (for the battery log), and fixes rejected as jumps or rides. */
    val stepsTotal: Long get() = policy.stepCount()
    val rejected: Int get() = rejBase + policy.rej
    val learnedLength: Double? get() = policy.learner.length.takeIf { policy.learner.learned }

    private fun newPolicy(t: Long, from: WalkPolicy?): WalkPolicy {
        val p = WalkPolicy(t, hasSensor, battery, charging)
        if (from != null) {
            p.learner = from.learner.copyLength()
        } else {
            val k = try { keep?.load() } catch (e: Exception) { null }
            if (k != null) p.learner.restore(k.first, k.second)
        }
        return p
    }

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
        keepLearned()
        return out
    }

    private fun map(b: List<List<WalkPolicy.Item>>): List<List<JSONObject>> =
        b.map { batch -> batch.mapNotNull { body(it) } }.filter { it.isNotEmpty() }

    private fun body(i: WalkPolicy.Item): JSONObject? {
        val t = clock.wall(i.t - base)
        return when (i.k) {
            "p" -> Items.wpos(i.lat, i.lon, i.acc, extras[i.t], i.sp, t, i.st)
            "seg" -> Items.wseg(t, i.d, i.i, i.c, i.e, i.a, i.b, i.n, i.h, i.s, i.z, i.f, i.lost, i.why)
            "beat" -> Items.wbeat(t, i.sc, i.bat, i.chg)
            else -> null
        }
    }

    private fun keepLearned() {
        val l = policy.learner
        val len = l.length
        if (l.learned && len != null && l.segs != savedSegs) {
            savedSegs = l.segs
            try { keep?.save(len, l.segs) } catch (e: Exception) { /* a full or locked store never stops the shift */ }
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
        keepLearned()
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
        keepLearned()
        return pre + o
    }

    fun pause(elapsed: Long, wall: Long): List<List<JSONObject>> {
        if (paused) return emptyList()
        val o = stop(elapsed, wall)
        paused = true
        synchronized(lock) { clearBuffers() }
        return o
    }

    /** A fresh policy (the learned length stays, the angle is unknown again), a fresh heading reference. */
    fun resume(elapsed: Long, wall: Long) {
        if (!paused) return
        clock.observe(elapsed, wall)
        rejBase += policy.rej
        policy = newPolicy(elapsed + base, policy)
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
    /** The step-placed position now. r is null until the phone has learned a step length (and its angle); i and n name the open
     *  segment and the steps in it (the office later moves the point onto the closed segment); i is null when none is open. */
    class Estimate(val lat: Double, val lon: Double, val r: Double?, val i: Int?, val n: Int, val ageMs: Long)

    fun estimate(elapsed: Long): Estimate? {
        if (paused || fallback) return null
        val a = policy.lastFix ?: return null
        val age = max(0L, elapsed + base - a.t)
        val learned = policy.learner.learned
        val idx = policy.openIndex
        val start = policy.openStart
        if (idx == null || start == null) return Estimate(a.lat, a.lon, WalkFit.radius(0.0, null, learned, a.acc), null, 0, age)
        val bytes = policy.openHeadings()
        val n = bytes.size
        val z = policy.learner.z()
        if (z == null || n == 0) return Estimate(start[0], start[1], null, idx, n, age)
        val fl = WalkFit.fitLocal(DoubleArray(n) { WalkFit.byteToHeading(bytes[it]) }, null, z)
        val p = fl.pts.getOrNull(n) ?: return Estimate(start[0], start[1], null, idx, n, age)
        val ll = WalkFit.fromPlane(start[0], start[1], p.re, p.im)
        return Estimate(ll[0], ll[1], WalkFit.radius(n.toDouble(), null, true, start[2]), idx, n, age)
    }

    companion object {
        const val SLACK_MS = 400L
        const val ROT_MAX = 3000
        const val STEPS_PENDING_MAX = 20_000
        const val PENDING_MAX_MS = 30_000L
        const val SILENT_MS = 120_000L
        const val SILENT_HARD_MS = 600_000L
    }
}
