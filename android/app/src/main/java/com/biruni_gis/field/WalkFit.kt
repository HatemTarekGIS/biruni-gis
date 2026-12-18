package com.biruni_gis.field

import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/** A complex number (x + iy): the walk fit turns a path of unit steps into metres with one of them. */
data class Cx(val re: Double, val im: Double) {
    operator fun plus(o: Cx) = Cx(re + o.re, im + o.im)
    operator fun minus(o: Cx) = Cx(re - o.re, im - o.im)
    operator fun times(o: Cx) = Cx(re * o.re - im * o.im, re * o.im + im * o.re)
    operator fun times(k: Double) = Cx(re * k, im * k)
    operator fun div(o: Cx): Cx {
        val d = o.re * o.re + o.im * o.im
        return Cx((re * o.re + im * o.im) / d, (im * o.re - re * o.im) / d)
    }
    val abs: Double get() = hypot(re, im)
    val arg: Double get() = atan2(im, re)

    companion object { val ZERO = Cx(0.0, 0.0) }
}

/**
 * The Kotlin copy of app/plugins/biruni/gps/walkfit.py: the step codec, the heading from the game rotation vector, the fit of
 * a step path onto two fixes, the learner and the radius. The shared vectors (tests/vectors/walkfit.json, run by
 * WalkFitTest) keep the two alike; a change here needs the Python file, new vectors and a new app.
 *
 * Conventions: local plane x east / y north in metres around the opening fix; angles counter-clockwise seen from above;
 * heading byte b = b * 360 / 256 degrees; rounding is half up ([rnd]); a quaternion is (x, y, z, w); times are integer
 * milliseconds of one monotonic clock. Nothing here states an accuracy: the radius is a rule with starting constants, and
 * it is null until the phone has learned a step length.
 */
object WalkFit {
    const val TAU = 2.0 * Math.PI
    const val M_DEG = 111320.0

    const val STEP_MIN_M = 0.30
    const val STEP_MAX_M = 1.20
    const val STEP_DEF_M = 0.70
    const val FIT_MIN_STEPS = 8
    const val CLOSE_RATIO = 0.25
    const val LEARN_ALPHA = 0.1
    const val LEARN_ALPHA_ANG = 0.5
    const val LEARN_MIN_SEGS = 5
    const val SEG_MAX_STEPS = 600
    const val CHUNKS_MAX = 64
    const val R_OPEN = 0.35
    const val R_CLOSED = 0.10

    /** The same table as walkfit.P (WalkFitTest compares it with the vectors' params). */
    val PARAMS: Map<String, Double> = mapOf(
        "STEP_MIN_M" to STEP_MIN_M, "STEP_MAX_M" to STEP_MAX_M, "STEP_DEF_M" to STEP_DEF_M,
        "FIT_MIN_STEPS" to FIT_MIN_STEPS.toDouble(), "CLOSE_RATIO" to CLOSE_RATIO, "LEARN_ALPHA" to LEARN_ALPHA,
        "LEARN_ALPHA_ANG" to LEARN_ALPHA_ANG, "LEARN_MIN_SEGS" to LEARN_MIN_SEGS.toDouble(),
        "SEG_MAX_STEPS" to SEG_MAX_STEPS.toDouble(), "CHUNKS_MAX" to CHUNKS_MAX.toDouble(),
        "R_OPEN" to R_OPEN, "R_CLOSED" to R_CLOSED,
    )

    private const val ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"

    /** Round half up (Python's round() is banker's; Math.round of a Double is half up, but only in a Long's range). */
    fun rnd(x: Double): Long = floor(x + 0.5).toLong()

    fun finite(vararg v: Double): Boolean = v.all { it.isFinite() }

    // ---- codec: base64url without padding, strict
    fun b64uEncode(data: ByteArray): String {
        val out = StringBuilder((data.size * 4 + 2) / 3)
        var i = 0
        while (i < data.size) {
            val n = minOf(3, data.size - i)
            var v = 0
            for (k in 0 until 3) v = (v shl 8) or (if (k < n) data[i + k].toInt() and 0xFF else 0)
            val text = charArrayOf(ALPHA[(v shr 18) and 63], ALPHA[(v shr 12) and 63], ALPHA[(v shr 6) and 63], ALPHA[v and 63])
            out.append(text, 0, n + 1)
            i += 3
        }
        return out.toString()
    }

    /** The bytes, or null when the text is not canonical unpadded base64url (a bad character, padding, a length that cannot
     *  be, leftover bits that are not zero, or longer than maxLen characters). */
    fun b64uDecode(text: String?, maxLen: Int = 70000): ByteArray? {
        if (text == null || text.length > maxLen || text.length % 4 == 1) return null
        val vals = IntArray(text.length)
        for (i in text.indices) {
            val v = ALPHA.indexOf(text[i])
            if (v < 0) return null
            vals[i] = v
        }
        val out = java.io.ByteArrayOutputStream(text.length * 3 / 4 + 3)
        var i = 0
        while (i < vals.size) {
            val g = minOf(4, vals.size - i)
            var n = 0
            for (k in 0 until g) n = (n shl 6) or vals[i + k]
            n = n shl (6 * (4 - g))
            val b = intArrayOf((n shr 16) and 0xFF, (n shr 8) and 0xFF, n and 0xFF)
            for (k in 0 until g - 1) out.write(b[k])
            i += 4
        }
        val data = out.toByteArray()
        return if (b64uEncode(data) == text) data else null
    }

    /** Heading in radians (any turn count) -> 0..255, or null when it is not a finite number. */
    fun headingToByte(rad: Double): Int? {
        if (!rad.isFinite()) return null
        return (rnd(rad.mod(TAU) / TAU * 256.0) % 256).toInt()
    }

    fun byteToHeading(b: Int): Double = (b % 256) * TAU / 256.0

    /** Time since the previous step -> 20 ms units, 255 = saturated (5100 ms or more). Null when not finite. */
    fun dtToByte(ms: Double): Int? {
        if (!ms.isFinite()) return null
        return max(0L, min(255L, rnd(ms / 20.0))).toInt()
    }

    fun dtToByte(ms: Long): Int = max(0L, min(255L, rnd(ms / 20.0))).toInt()

    fun byteToDt(b: Int): Int = (b % 256) * 20

    /** (h, s) strings for chunks of 1..SEG_MAX_STEPS steps; null when the lists differ in length, are empty or too long. */
    fun encodeSteps(h: IntArray, s: IntArray): Pair<String, String>? {
        val n = h.size
        if (n < 1 || n > SEG_MAX_STEPS || s.size != n) return null
        if (h.any { it < 0 || it > 255 } || s.any { it < 0 || it > 255 }) return null
        return b64uEncode(ByteArray(n) { h[it].toByte() }) to b64uEncode(ByteArray(n) { s[it].toByte() })
    }

    /** (h bytes, s bytes), or null: n outside 1..nMax, a bad character, or a decoded length that is not exactly n. */
    fun decodeSteps(h: String?, s: String?, n: Int, nMax: Int = SEG_MAX_STEPS): Pair<IntArray, IntArray>? {
        if (n < 1 || n > nMax) return null
        val hb = b64uDecode(h, 2 * nMax)
        val sb = b64uDecode(s, 2 * nMax)
        if (hb == null || sb == null || hb.size != n || sb.size != n) return null
        return IntArray(n) { hb[it].toInt() and 0xFF } to IntArray(n) { sb[it].toInt() and 0xFF }
    }

    // ---- heading from the game rotation vector
    /**
     * Heading change since the reference, in radians in [0, 2*pi), counter-clockwise seen from above; null when the input is
     * not two usable quaternions. q and q0 are (x, y, z, w) of the game rotation vector (device to world, z up). The result
     * is the twist about gravity of d = q * q0^-1, so it has no singularity when the phone stands upright in a pocket.
     */
    fun yawFromQuat(q: DoubleArray?, q0: DoubleArray?): Double? {
        if (q == null || q0 == null || q.size != 4 || q0.size != 4) return null
        if (!q.all { it.isFinite() } || !q0.all { it.isFinite() }) return null
        val na = sqrt(q.sumOf { it * it })
        val nb = sqrt(q0.sumOf { it * it })
        if (na < 1e-9 || nb < 1e-9) return null
        val ax = q[0] / na; val ay = q[1] / na; val az = q[2] / na; val aw = q[3] / na
        val bx = -q0[0] / nb; val by = -q0[1] / nb; val bz = -q0[2] / nb; val bw = q0[3] / nb
        val dz = aw * bz + ax * by - ay * bx + az * bw
        val dw = aw * bw - ax * bx - ay * by - az * bz
        if (abs(dz) < 1e-12 && abs(dw) < 1e-12) return null
        return (2.0 * atan2(dz, dw)).mod(TAU)
    }

    // ---- local metric plane around a fix
    private fun k(lat0: Double) = max(1e-6, abs(cos(Math.toRadians(lat0))))

    fun toPlane(lat0: Double, lon0: Double, lat: Double, lon: Double): Cx = Cx((lon - lon0) * M_DEG * k(lat0), (lat - lat0) * M_DEG)

    /** (lat, lon) of the plane point (x, y) around (lat0, lon0). */
    fun fromPlane(lat0: Double, lon0: Double, x: Double, y: Double): DoubleArray = doubleArrayOf(lat0 + y / M_DEG, lon0 + x / (M_DEG * k(lat0)))

    fun distM(lat0: Double, lon0: Double, lat1: Double, lon1: Double): Double = toPlane(lat0, lon0, lat1, lon1).abs

    /** [lat, lon, acc] with sane numbers. */
    fun validFix(f: DoubleArray?): Boolean {
        if (f == null || f.size < 2 || f.size > 3 || !f.all { it.isFinite() }) return false
        return f[0] in -90.0..90.0 && f[1] in -180.0..180.0 && (f.size < 3 || f[2] in 0.0..100000.0)
    }

    // ---- the fit
    /** p_0 .. p_n: the cumulative sum of the unit steps (cos h, sin h). */
    fun unitPath(headings: DoubleArray): Array<Cx> {
        val p = ArrayList<Cx>(headings.size + 1)
        p.add(Cx.ZERO)
        for (h in headings) p.add(p.last() + Cx(cos(h), sin(h)))
        return p.toTypedArray()
    }

    /** The learned z of an item, [metres, degrees], as a complex number; null when it is not usable. */
    fun zFromWire(z: DoubleArray?): Cx? {
        if (z == null || z.size != 2 || !z.all { it.isFinite() }) return null
        if (z[0] < STEP_MIN_M || z[0] > STEP_MAX_M) return null
        val r = Math.toRadians(z[1])
        return Cx(z[0] * cos(r), z[0] * sin(r))
    }

    /** [metres to 3 decimals, degrees in [0, 360) to 1 decimal] from a length and an angle in radians. */
    fun zToWire(length: Double, ang: Double): DoubleArray {
        var deg = rnd(Math.toDegrees(ang.mod(TAU)) * 10.0) / 10.0
        if (deg >= 360.0) deg -= 360.0
        return doubleArrayOf(rnd(length * 1000.0) / 1000.0, deg)
    }

    class FitLocal(val f: Int, val pts: List<Cx>, val z: Cx?, val state: String, val chord: Double)

    /**
     * The core, in the local plane. headings: radians, one per step. b: the closing fix (metres from the opening fix) or
     * null. learned: the learned z or null. f = 1 fitted (rotation and scale that put the path end on b); f = 2 learned z,
     * with the misclosure spread along the path when b is known (Bowditch); f = 0 unfitted: the straight line to b, or no
     * points at all when b is not known.
     */
    fun fitLocal(headings: DoubleArray, b: Cx? = null, learned: Cx? = null): FitLocal {
        val n = headings.size
        val p = unitPath(headings)
        val chord = p[n].abs
        if (b == null) {
            if (learned == null || n == 0) return FitLocal(0, emptyList(), null, "none", chord)
            return FitLocal(2, p.map { learned * it }, learned, "open", chord)
        }
        if (n >= FIT_MIN_STEPS && chord > 0.0 && chord / n >= CLOSE_RATIO) {
            val z = b / p[n]
            if (z.abs >= STEP_MIN_M && z.abs <= STEP_MAX_M) return FitLocal(1, p.map { z * it }, z, "closed", chord)
        }
        if (learned != null && n > 0) {
            val q = p.map { learned * it }
            val miss = b - q[n]
            return FitLocal(2, List(n + 1) { q[it] + miss * (it.toDouble() / n) }, learned, "closed", chord)
        }
        if (n == 0) return FitLocal(0, listOf(Cx.ZERO), null, "unfitted", chord)
        return FitLocal(0, List(n + 1) { b * (it.toDouble() / n) }, null, "unfitted", chord)
    }

    /** A segment of the wire: a / b = [lat, lon, acc], h / s the step texts, z the learned z when it was recorded. */
    class Seg(val a: DoubleArray, val b: DoubleArray?, val n: Int, val h: String?, val s: String?, val z: DoubleArray?,
              val t: Long, val d: Long)

    /** The headings (radians) and the step bytes of a segment, or null when it is not usable. */
    fun checkSegment(seg: Seg?, nMax: Int = SEG_MAX_STEPS * CHUNKS_MAX): Pair<DoubleArray, Pair<IntArray, IntArray>>? {
        if (seg == null || !validFix(seg.a)) return null
        if (seg.b != null && !validFix(seg.b)) return null
        val dec = decodeSteps(seg.h, seg.s, seg.n, nMax) ?: return null
        return DoubleArray(dec.first.size) { byteToHeading(dec.first[it]) } to dec
    }

    class Fit(val f: Int, val pts: List<DoubleArray>, val z: DoubleArray?, val state: String, val n: Int, val chord: Double)

    /** fit_local on a segment, in latitude and longitude; null when the segment is not valid. */
    fun fitSegment(seg: Seg?): Fit? {
        val chk = checkSegment(seg) ?: return null
        seg!!
        val heads = chk.first
        val a = seg.a
        var b: Cx? = null
        if (seg.b != null) b = toPlane(a[0], a[1], seg.b[0], seg.b[1])
        val out = fitLocal(heads, b, zFromWire(seg.z))
        val pts = out.pts.map { fromPlane(a[0], a[1], it.re, it.im) }
        val z = out.z?.let { doubleArrayOf(it.abs, Math.toDegrees(atan2(it.im, it.re)).mod(360.0)) }
        return Fit(out.f, pts, z, out.state, heads.size, out.chord)
    }

    /** Absolute time (ms) of each of the n steps: the segment start (t - d) plus the cumulative step intervals, each held to
     *  at most t. A saturated interval counts as 5100 ms. */
    fun stepTimes(seg: Seg?): LongArray? {
        val chk = checkSegment(seg) ?: return null
        seg!!
        var acc = seg.t - seg.d
        val s = chk.second.second
        return LongArray(s.size) { acc += byteToDt(s[it]); min(acc, seg.t) }
    }

    // ---- the learner
    /**
     * Learns |z| (the step length) as a running average over fitted segments, and carries arg z (the heading offset) from one
     * segment to the next while the sensor reference persists. A carry change or a sensor restart calls resetAngle(): the
     * angle is unknown again, the length is kept.
     */
    class Learner {
        var length: Double? = null
        var ang: Double? = null
        var segs = 0

        val learned: Boolean get() = segs >= LEARN_MIN_SEGS && length != null

        fun update(z: Cx) {
            val len = z.abs
            val an = z.arg
            val l0 = length
            length = if (l0 == null) len else l0 + LEARN_ALPHA * (len - l0)
            val a0 = ang
            ang = if (a0 == null) an else {
                val d = (an - a0 + Math.PI).mod(TAU) - Math.PI
                (a0 + LEARN_ALPHA_ANG * d).mod(TAU)
            }
            segs++
        }

        fun resetAngle() { ang = null }

        /** The learned z as a complex number, or null unless it is learned and its angle is known. */
        fun z(): Cx? {
            val l = length
            val a = ang
            if (!learned || l == null || a == null) return null
            return Cx(l * cos(a), l * sin(a))
        }

        /** The z of an item: [metres, degrees], or null. */
        fun wire(): DoubleArray? {
            if (z() == null) return null
            return zToWire(length!!, ang!!)
        }

        /** A kept step length (a later shift of the same phone): the angle is not kept. Values out of range are ignored. */
        fun restore(len: Double, count: Int) {
            if (!len.isFinite() || len < STEP_MIN_M || len > STEP_MAX_M || count < LEARN_MIN_SEGS) return
            length = len
            segs = count.coerceAtMost(MAX_KEPT_SEGS)
            ang = null
        }

        fun copyLength(): Learner = Learner().also { it.length = length; it.segs = segs; it.ang = null }

        companion object { const val MAX_KEPT_SEGS = 100_000 }
    }

    // ---- how far to trust a point
    /**
     * The honest radius in metres of a point that many steps after the last fix, or null when the constants are not
     * calibrated (learned is false) or an input is not usable.
     * open (stepsToNext null): hypot(acc, R_OPEN * since); closed: hypot(acc, R_CLOSED * min(since, to)).
     */
    fun radius(sinceFix: Double, toNextFix: Double?, learned: Boolean, accM: Double = 0.0): Double? {
        if (!learned || !sinceFix.isFinite() || !accM.isFinite() || sinceFix < 0 || accM < 0) return null
        val kk: Double
        val n: Double
        if (toNextFix == null) {
            kk = R_OPEN; n = sinceFix
        } else {
            if (!toNextFix.isFinite() || toNextFix < 0) return null
            kk = R_CLOSED; n = min(sinceFix, toNextFix)
        }
        return hypot(accM, kk * n)
    }

    class Point(val lat: Double, val lon: Double, val r: Double?, val state: String, val since: Int, val to: Int?, val n: Int)

    /** The point after n steps of a fitted segment; null when there is nothing to say. r is null unless the segment carries z. */
    fun pointFromFit(seg: Seg, fit: Fit?, n: Int): Point? {
        if (fit == null || fit.pts.isEmpty()) return null
        val total = fit.n
        val kk = max(0, min(total, n))
        val p = fit.pts[kk]
        val closed = fit.state == "closed" || fit.state == "unfitted"
        val since = kk
        val to = if (closed) total - kk else null
        val acc = if (seg.a.size > 2) seg.a[2] else 0.0
        val r = radius(since.toDouble(), to?.toDouble(), seg.z != null, acc)
        return Point(p[0], p[1], r, fit.state, since, to, kk)
    }

    fun pointAt(seg: Seg, n: Int): Point? = pointFromFit(seg, fitSegment(seg), n)

    /** The same, for a moment: the number of steps taken by then (from the step intervals) picks the point. */
    fun pointAtTime(seg: Seg, tMs: Long): Point? {
        val times = stepTimes(seg) ?: return null
        var kk = 0
        for (v in times) { if (v <= tMs) kk++ else break }
        return pointAt(seg, kk)
    }
}
