package com.biruni_gis.field

import org.json.JSONObject
import java.math.BigDecimal
import java.math.RoundingMode
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * Vehicle tracking rules that spare the battery: when the GPS runs, what is sent and when. A line-by-line copy of
 * app/plugins/biruni/gps/trackpolicy.py (same numbers, same results); tests/vectors/trackpolicy.json keeps the two
 * alike, so a change in one needs new vectors and the other. Pure Kotlin, no Android (tested on the JVM).
 *
 * Feed it fixes, motion triggers, the battery and the clock. Read gpsMs (null = GPS off), sensor(t), nextAlarm(t),
 * and take what it returns: a list of batches, each a list of items to store and send together.
 */
class TrackPolicy(t: Long, val hasSensor: Boolean = true, battery: Double = 1.0, charging: Boolean = false) {
    /** One thing the policy hands out. k: "p" position, "g" gap (nofix), "b" parked beat. Unused fields stay 0/null. */
    data class TItem(
        val k: String, val t: Long, val lat: Double = 0.0, val lon: Double = 0.0, val acc: Double = 0.0,
        val speed: Double = 0.0, val cog: Double? = null, val st: String? = null, val pe: Double = 0.0,
        val vm: Double = 0.0, val dur: Long = 0, val why: String? = null, val bat: Double = 0.0, val chg: Boolean = false,
    ) {
        /** The shape the Python twin uses (for the shared vectors). */
        fun toJson(): JSONObject = when (k) {
            "g" -> JSONObject().put("k", k).put("t", t).put("dur", dur).put("why", why)
            "b" -> JSONObject().put("k", k).put("t", t).put("st", st).put("bat", bat).put("chg", chg)
            else -> JSONObject().put("k", k).put("t", t).put("lat", lat).put("lon", lon).put("acc", acc)
                .put("speed", speed).put("cog", cog ?: JSONObject.NULL).put("st", st).put("pe", pe).put("vm", vm)
        }
    }

    var battery = battery
        private set
    var charging = charging
        private set
    var watched = false
    var state = ACQUIRE
        private set
    var since = t
        private set
    private var last: TItem? = null             // last sent position, the one the office extrapolates
    private var skipped: TItem? = null          // last fix that was not sent: sent before a correction, so corners survive
    private var anchor: TItem? = null           // where the vehicle stopped or parked
    private var vmax = 0.0
    private var recent: List<TItem> = emptyList()
    private var heard = t                       // the last usable fix: when, and the fix itself
    private var good: TItem? = null
    private var blind = false                   // no sky at the last look
    private var still = t                       // since when a stopped vehicle has not moved at all
    private var slowSince: Long? = null
    private var fastSince: Long? = null
    private var go = 0
    private var beatT = t
    private var checkT = t
    private var checking: Long? = null          // start of the single check fix
    private var woken: Long? = null
    private var trail = ArrayList<TItem>()
    private var falseTimes: List<Long> = emptyList()
    private var muted = 0L
    private var queue = ArrayList<TItem>()
    private var queueT: Long? = null
    private var flushT = t

    // ---- what the phone should have switched on now
    val saving get() = !charging && battery < BAT_SAVE
    val low get() = !charging && battery < BAT_LOW

    /** GPS interval in ms, null = GPS off. */
    val gpsMs: Long?
        get() {
            if (state == ACQUIRE || state == VERIFY || checking != null) return FIX_FAST_MS
            if (state == PARKED) return null
            if (low) return FIX_LOW_MS
            return if (charging) FIX_CHG_MS else FIX_MS
        }

    /** Whether the motion sensor should be armed. */
    fun sensor(t: Long) = hasSensor && state == PARKED && t >= muted

    /** The vehicle's own count of items still waiting in the policy (not yet handed out). */
    val waiting get() = queue.size

    // ---- inputs
    fun onFix(t: Long, lat: Double, lon: Double, acc: Double = 0.0, speed0: Double? = null, cog: Double? = null): List<List<TItem>> {
        val speed = max(0.0, speed0 ?: 0.0)
        val fix = TItem("p", t, lat, lon, acc, speed, cog)
        vmax = max(vmax, speed)
        recent = recent.filter { t - it.t <= SMOOTH_MS } + fix
        if (acc != 0.0 && acc > ACC_OK_M && state != MOVING) return tick(t)
        val quiet = t - heard
        heard = t
        good = fix
        blind = false
        if ((state == MOVING || state == STOPPED) && quiet >= GAP_MS + (gpsMs ?: 0L)) gap(t, quiet)     // out of a tunnel
        if (checking != null && anchor == null) {
            checking = null
            to(ACQUIRE, t)
        }
        if (checking != null) {
            val seen = checkT
            checking = null
            checkT = t
            val a = anchor ?: return tick(t)
            if (distM(a.lat, a.lon, lat, lon) > VERIFY_M) {
                send(a.copy(t = seen, speed = 0.0))     // it still stood here at the last check
                to(MOVING, t)                           // towed, on a ferry, or the sensor missed the start
                send(fix)
                return flush(t)
            }
            return tick(t)
        }
        if (state == ACQUIRE) {
            to(if (speed >= GO_MS) MOVING else STOPPED, t)
            anchor = fix
            send(fix)
            return flush(t)
        }
        if (state == VERIFY) return verify(t, fix)
        if (state == STOPPED) {
            val a = anchor ?: return tick(t)
            go = if (speed > GO_MS) go + 1 else 0
            val far = distM(a.lat, a.lon, lat, lon) > max(GO_M, ACC_K * acc)
            if (go >= GO_FIXES || far) {
                to(MOVING, t)
                send(fix)
            } else if (speed >= STOP_MS) {
                still = t                               // creeping in a jam is not parking
            } else if (t - still >= PARK_AFTER_MS) {
                to(PARKED, t)
                send(a.copy(t = t, speed = 0.0))
                return flush(t)
            }
            if (state == STOPPED && t - (last?.t ?: t) >= BEAT_MOVING_MS) send(fix)     // a long jam: the phone is alive
            return tick(t)
        }
        if (state == MOVING) moving(t, fix)
        return tick(t)
    }

    /** The motion sensor fired (or the charger was plugged in): look, but do not call it a trip yet. */
    fun onMotion(t: Long): List<List<TItem>> {
        if (state == PARKED && t >= muted) {
            checking = null
            to(if (anchor != null) VERIFY else ACQUIRE, t)
            woken = t
            trail = ArrayList()
        }
        return tick(t)
    }

    fun onBattery(t: Long, battery: Double, charging: Boolean): List<List<TItem>> {
        val plugged = charging && !this.charging
        this.battery = battery
        this.charging = charging
        return if (plugged) onMotion(t) else tick(t)
    }

    /** The clock: call it at every fix and every alarm. */
    fun tick(t: Long): List<List<TItem>> {
        val age = t - since
        if ((state == ACQUIRE || state == MOVING || state == STOPPED) && t - heard >= lostAfter()) {
            // an underground garage, or a long tunnel: the GPS may not search for hours; the sensor and the check wake it
            gap(t, t - heard)
            anchor = good
            to(PARKED, t)
            blind = true
            return flush(t)
        } else if (state == VERIFY && age >= VERIFY_MAX_MS) {
            falseAlarm(t)
        } else if (state == PARKED) {
            val c = checking
            if (c == null && t - checkT >= every()) {
                checking = t
            } else if (c != null && t - c >= CHECK_MAX_MS) {
                checking = null
                checkT = t                              // no sky in a garage: try again later
                blind = true
            }
            if (t - beatT >= BEAT_PARKED_MS) {
                beatT = t
                queue(TItem("b", t, st = PARKED, bat = round(battery, 2), chg = charging))
                return flush(t)
            }
        }
        if (queue.isEmpty()) return emptyList()
        if (watched) return if (t - flushT >= FLUSH_WATCHED_MS) flush(t) else emptyList()
        if (t - (queueT ?: t) >= flushWait() || queue.size >= FLUSH_ITEMS) return flush(t)
        return emptyList()
    }

    /** When a parked phone must wake by itself (beat, check, end of the mute); null while the GPS runs. */
    fun nextAlarm(t: Long): Long? {
        if (state != PARKED || checking != null) return null
        var due = min(beatT + BEAT_PARKED_MS, checkT + every())
        if (muted > t) due = min(due, muted)
        return max(t, due)
    }

    /** Kotlin only (not in the vectors): the earliest moment something is due even while no fix arrives (a deadline
     *  of ACQUIRE, VERIFY or a check, or a waiting batch), so an alarm can wake a sleeping phone for it. */
    fun nextDue(t: Long): Long? {
        val due = ArrayList<Long>()
        nextAlarm(t)?.let { due.add(it) }
        if (state == ACQUIRE || state == MOVING || state == STOPPED) due.add(heard + lostAfter())
        if (state == VERIFY) due.add(since + VERIFY_MAX_MS)
        checking?.let { due.add(it + CHECK_MAX_MS) }
        if (queue.isNotEmpty()) due.add(if (watched) flushT + FLUSH_WATCHED_MS else (queueT ?: t) + flushWait())
        return due.minOrNull()?.let { max(t, it) }
    }

    /** End of the shift (or a pause): whatever waits goes out. */
    fun stop(t: Long): List<List<TItem>> = flush(t)

    // ---- inside
    private fun flushWait() = if (charging) FLUSH_CHG_MS else if (saving) FLUSH_LOW_MS else FLUSH_MS

    private fun every() = if (hasSensor) CHECK_MS else if (blind) CHECK_BLIND_MS else CHECK_NOSENSOR_MS

    private fun lostAfter() = if (state == ACQUIRE) ACQUIRE_MAX_MS else LOST_MS + (gpsMs ?: 0L)

    private fun gap(t: Long, dur: Long) {
        skipped?.let { send(it) }                       // the last place seen before the silence
        queue(TItem("g", t, dur = dur, why = "nofix"))
    }

    private fun to(s: String, t: Long) {
        if (s == ACQUIRE) heard = t
        state = s
        since = t
        still = t
        slowSince = null
        fastSince = null
        go = 0
        if (s == PARKED) {
            beatT = t
            checkT = t
            checking = null
        }
    }

    private fun bound(acc: Double): Double {
        val low = if (saving) BOUND_LOW_M else BOUND_M
        return min(BOUND_MAX_M, max(low, ACC_K * acc))
    }

    private fun moving(t: Long, fix: TItem) {
        val slow = fix.speed < STOP_MS
        slowSince = if (slow) (slowSince ?: t) else null
        if (slow && t - (slowSince ?: t) >= STOP_FOR_MS) {
            to(STOPPED, t)
            anchor = fix
            send(fix)
            return
        }
        val last = this.last ?: return
        val (lat, lon) = predict(last, t)
        val off = distM(lat, lon, fix.lat, fix.lon) > bound(fix.acc)
        var turn = false
        val fc = fix.cog
        val lc = last.cog
        if (fc != null && lc != null && fix.speed >= GO_MS) turn = abs(mod360(fc - lc + 180) - 180) > TURN_DEG
        if (off || turn) {
            skipped?.let { if (it.t > last.t) send(it) }
            send(fix)
        } else if (t - last.t >= BEAT_MOVING_MS) {
            send(fix)
        } else {
            skipped = fix
        }
    }

    private fun verify(t: Long, fix: TItem): List<List<TItem>> {
        val fast = fix.speed >= VERIFY_MS
        fastSince = if (fast) (fastSince ?: t) else null
        val a = anchor ?: return tick(t)
        val far = distM(a.lat, a.lon, fix.lat, fix.lon) > VERIFY_M
        if (trail.isEmpty() || t - trail.last().t >= TRAIL_MS) trail.add(fix)
        if (far || (fast && t - (fastSince ?: t) >= VERIFY_FOR_MS)) {
            val w = woken ?: t
            to(MOVING, t)
            send(a.copy(t = w, speed = 0.0))            // the trip began when the sensor fired
            for (f in trail) if (f.t < t) send(f)       // and its first metres are kept
            send(fix)
            falseTimes = emptyList()
            return flush(t)
        }
        return tick(t)
    }

    /** Someone moved the phone in a parked vehicle: the GPS goes off again, the sensor rests after three. */
    private fun falseAlarm(t: Long) {
        val beat = beatT
        val check = checkT
        to(PARKED, t)
        beatT = beat
        checkT = check
        falseTimes = falseTimes.filter { t - it < FALSE_WINDOW_MS } + t
        if (falseTimes.size >= FALSE_MAX) {
            falseTimes = emptyList()
            muted = t + MUTE_MS
        }
    }

    private fun send(fix: TItem) {
        var item = fix
        if (state == MOVING && fix.t == recent.last().t) {
            val (v, c) = course(recent)
            item = item.copy(speed = v, cog = c)
        }
        item = item.copy(st = state, pe = round(bound(fix.acc), 1), vm = round(vmax, 1))
        vmax = 0.0
        skipped = null
        last = item
        queue(item)
    }

    private fun queue(item: TItem) {
        if (queue.isEmpty()) queueT = item.t
        queue.add(item)
    }

    private fun flush(t: Long): List<List<TItem>> {
        if (queue.isEmpty()) return emptyList()
        val out: List<TItem> = queue
        queue = ArrayList()
        flushT = t
        return listOf(out)
    }

    companion object {
        const val ACQUIRE = "a"
        const val MOVING = "m"
        const val STOPPED = "s"
        const val PARKED = "p"
        const val VERIFY = "v"

        const val FIX_MS = 5000L
        const val FIX_CHG_MS = 2000L
        const val FIX_FAST_MS = 1000L
        const val FIX_LOW_MS = 300000L
        const val ACQUIRE_MAX_MS = 120000L
        const val ACC_OK_M = 50.0
        const val STOP_MS = 0.5
        const val STOP_FOR_MS = 20000L
        const val GO_MS = 1.5
        const val GO_FIXES = 2
        const val GO_M = 25.0
        const val PARK_AFTER_MS = 120000L
        const val VERIFY_MAX_MS = 45000L
        const val VERIFY_MS = 3.0
        const val VERIFY_FOR_MS = 10000L
        const val VERIFY_M = 150.0
        const val FALSE_MAX = 3
        const val FALSE_WINDOW_MS = 600000L
        const val MUTE_MS = 120000L
        const val BEAT_PARKED_MS = 900000L
        const val BEAT_MOVING_MS = 60000L
        const val CHECK_MS = 1800000L
        const val CHECK_NOSENSOR_MS = 60000L
        const val CHECK_BLIND_MS = 300000L
        const val GAP_MS = 60000L
        const val LOST_MS = 300000L
        const val CHECK_MAX_MS = 45000L
        const val BOUND_M = 30.0
        const val BOUND_LOW_M = 60.0
        const val BOUND_MAX_M = 100.0
        const val ACC_K = 2.0
        const val TURN_DEG = 25.0
        const val HORIZON_MS = 120000L
        const val SMOOTH_MS = 20000L
        const val SMOOTH_DEG = 12.0
        const val TRAIL_MS = 5000L
        const val FLUSH_MS = 60000L
        const val FLUSH_CHG_MS = 15000L
        const val FLUSH_LOW_MS = 120000L
        const val FLUSH_ITEMS = 40
        const val FLUSH_WATCHED_MS = 5000L
        const val BAT_SAVE = 0.30
        const val BAT_LOW = 0.15
        const val M_DEG = 111320.0

        /** Every number above by its Python name, for the test that compares them with the vectors. */
        val PARAMS: Map<String, Double> = mapOf(
            "FIX_MS" to FIX_MS.toDouble(), "FIX_CHG_MS" to FIX_CHG_MS.toDouble(), "FIX_FAST_MS" to FIX_FAST_MS.toDouble(),
            "FIX_LOW_MS" to FIX_LOW_MS.toDouble(), "ACQUIRE_MAX_MS" to ACQUIRE_MAX_MS.toDouble(), "ACC_OK_M" to ACC_OK_M,
            "STOP_MS" to STOP_MS, "STOP_FOR_MS" to STOP_FOR_MS.toDouble(), "GO_MS" to GO_MS, "GO_FIXES" to GO_FIXES.toDouble(),
            "GO_M" to GO_M, "PARK_AFTER_MS" to PARK_AFTER_MS.toDouble(), "VERIFY_MAX_MS" to VERIFY_MAX_MS.toDouble(),
            "VERIFY_MS" to VERIFY_MS, "VERIFY_FOR_MS" to VERIFY_FOR_MS.toDouble(), "VERIFY_M" to VERIFY_M,
            "FALSE_MAX" to FALSE_MAX.toDouble(), "FALSE_WINDOW_MS" to FALSE_WINDOW_MS.toDouble(), "MUTE_MS" to MUTE_MS.toDouble(),
            "BEAT_PARKED_MS" to BEAT_PARKED_MS.toDouble(), "BEAT_MOVING_MS" to BEAT_MOVING_MS.toDouble(),
            "CHECK_MS" to CHECK_MS.toDouble(), "CHECK_NOSENSOR_MS" to CHECK_NOSENSOR_MS.toDouble(),
            "CHECK_BLIND_MS" to CHECK_BLIND_MS.toDouble(), "GAP_MS" to GAP_MS.toDouble(), "LOST_MS" to LOST_MS.toDouble(),
            "CHECK_MAX_MS" to CHECK_MAX_MS.toDouble(), "BOUND_M" to BOUND_M, "BOUND_LOW_M" to BOUND_LOW_M,
            "BOUND_MAX_M" to BOUND_MAX_M, "ACC_K" to ACC_K, "TURN_DEG" to TURN_DEG, "HORIZON_MS" to HORIZON_MS.toDouble(),
            "SMOOTH_MS" to SMOOTH_MS.toDouble(), "SMOOTH_DEG" to SMOOTH_DEG, "TRAIL_MS" to TRAIL_MS.toDouble(),
            "FLUSH_MS" to FLUSH_MS.toDouble(), "FLUSH_CHG_MS" to FLUSH_CHG_MS.toDouble(), "FLUSH_LOW_MS" to FLUSH_LOW_MS.toDouble(),
            "FLUSH_ITEMS" to FLUSH_ITEMS.toDouble(), "FLUSH_WATCHED_MS" to FLUSH_WATCHED_MS.toDouble(),
            "BAT_SAVE" to BAT_SAVE, "BAT_LOW" to BAT_LOW,
        )

        fun distM(lat0: Double, lon0: Double, lat1: Double, lon1: Double): Double {
            val k = max(1e-6, abs(cos(Math.toRadians(lat0))))
            return hypot((lon1 - lon0) * M_DEG * k, (lat1 - lat0) * M_DEG)
        }

        /** Where the office draws the vehicle at t from the last sent position; it freezes at the horizon. */
        fun predict(item: TItem, t: Long): Pair<Double, Double> {
            val cog = item.cog
            if (item.st != MOVING || cog == null) return item.lat to item.lon
            val d = item.speed * max(0L, min(t - item.t, HORIZON_MS)) / 1000.0
            val r = Math.toRadians(cog)
            val k = max(1e-6, abs(cos(Math.toRadians(item.lat))))
            return (item.lat + d * cos(r) / M_DEG) to (item.lon + d * Math.sin(r) / (M_DEG * k))
        }

        /** (speed, cog) averaged over the last fixes back to the last sharp turn (see the Python twin). */
        fun course(recent: List<TItem>): Pair<Double, Double?> {
            val end = recent.last()
            val ec = end.cog ?: return end.speed to null
            var sd = 0.0
            var sv = 0.0
            var n = 0
            for (f in recent.asReversed()) {
                val fc = f.cog
                if (fc == null || end.t - f.t > SMOOTH_MS) break
                val d = mod360(fc - ec + 180) - 180
                if (abs(d) > SMOOTH_DEG) break
                sd += d
                sv += f.speed
                n++
            }
            val v = sv / n
            return (if (abs(v - end.speed) < 1) v else end.speed) to mod360(ec + sd / n)
        }

        /** Python's float % 360 (the result is never negative). */
        private fun mod360(x: Double): Double {
            val r = x % 360.0
            return if (r < 0) r + 360.0 else r
        }

        /** Python's round(x, d): the exact binary value, ties to even. */
        private fun round(x: Double, d: Int): Double =
            if (!x.isFinite()) x else BigDecimal(x).setScale(d, RoundingMode.HALF_EVEN).toDouble()
    }
}
