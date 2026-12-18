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
    operator fun div(k: Double) = Cx(re / k, im / k)
    val abs: Double get() = hypot(re, im)
    val arg: Double get() = atan2(im, re)
    /** The squared length, without the square root. */
    val abs2: Double get() = re * re + im * im
    fun conj() = Cx(re, -im)

    companion object { val ZERO = Cx(0.0, 0.0) }
}

/**
 * The Kotlin copy of app/plugins/biruni/gps/walkfit.py: the step codec, the heading from the game rotation vector, the fit of
 * a step path onto two fixes, the weighted similarity (Helmert) fit of a window of anchors with its 95% ellipse, the live
 * estimate, turning and the warning bound. The shared vectors (tests/vectors/walkfit.json and ref_stepfit.json, run by
 * WalkFitTest) keep the two alike; a change here needs the Python file, new vectors and a new app.
 *
 * Conventions: local plane x east / y north in metres around the opening fix; angles counter-clockwise seen from above;
 * heading byte b = b * 360 / 256 degrees; rounding is half up ([rnd]); a quaternion is (x, y, z, w); times are integer
 * milliseconds of one monotonic clock. All arithmetic is in Double. Nothing is learned from earlier stretches: every window is
 * fitted on its own, and the printed radius is the 95% ellipse times an inflation that depends on the number of anchors.
 */
object WalkFit {
    const val TAU = 2.0 * Math.PI
    const val M_DEG = 111320.0

    const val STEP_MIN_M = 0.30
    const val STEP_MAX_M = 1.20
    const val STEP_DEF_M = 0.70
    const val FIT_MIN_STEPS = 8
    const val CLOSE_RATIO = 0.25
    const val SEG_MAX_STEPS = 600
    const val CHUNKS_MAX = 64
    // the window fit and its ellipse
    const val WIN_MAX = 6
    const val WIN_CAL = 4
    const val GATE_CHI2 = 13.816
    const val CHI2_95 = 5.991
    const val INFL_3 = 1.60
    const val INFL_4 = 1.5225
    const val INFL_5 = 1.3103
    const val INFL_6 = 1.30
    const val INFL_UNDER = 1.61
    const val PATH_SIGMA_STEP = 0.05
    const val PATH_SIGMA_HEAD_DEG = 2.0
    const val TURN_LINE_DEG = 10.0
    const val TURN_BLOCK = 6
    const val SIGMA_MIN_M = 1.0
    const val SIGMA_MAX_M = 100.0
    // the bound that only raises a warning (a fix farther from the last one than the counted steps explain)
    const val JUMP_K = 2.0
    const val JUMP_SLACK_M = 10.0

    /** The same table as walkfit.P (WalkFitTest compares it with the vectors' params). */
    val PARAMS: Map<String, Double> = mapOf(
        "STEP_MIN_M" to STEP_MIN_M, "STEP_MAX_M" to STEP_MAX_M, "STEP_DEF_M" to STEP_DEF_M,
        "FIT_MIN_STEPS" to FIT_MIN_STEPS.toDouble(), "CLOSE_RATIO" to CLOSE_RATIO,
        "SEG_MAX_STEPS" to SEG_MAX_STEPS.toDouble(), "CHUNKS_MAX" to CHUNKS_MAX.toDouble(),
        "WIN_MAX" to WIN_MAX.toDouble(), "WIN_CAL" to WIN_CAL.toDouble(), "GATE_CHI2" to GATE_CHI2, "CHI2_95" to CHI2_95,
        "INFL_3" to INFL_3, "INFL_4" to INFL_4, "INFL_5" to INFL_5, "INFL_6" to INFL_6, "INFL_UNDER" to INFL_UNDER,
        "PATH_SIGMA_STEP" to PATH_SIGMA_STEP, "PATH_SIGMA_HEAD_DEG" to PATH_SIGMA_HEAD_DEG,
        "TURN_LINE_DEG" to TURN_LINE_DEG, "TURN_BLOCK" to TURN_BLOCK.toDouble(),
        "SIGMA_MIN_M" to SIGMA_MIN_M, "SIGMA_MAX_M" to SIGMA_MAX_M, "JUMP_K" to JUMP_K, "JUMP_SLACK_M" to JUMP_SLACK_M,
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

    class FitLocal(val f: Int, val pts: List<Cx>, val z: Cx?, val state: String, val chord: Double)

    /**
     * The core of the two-fix fit, in the local plane. headings: radians, one per step. b: the closing fix (metres from the
     * opening fix) or null. f = 1 fitted (the rotation and scale that put the path end on b); f = 0 unfitted: the straight
     * line to b, or no points at all when b is not known.
     */
    fun fitLocal(headings: DoubleArray, b: Cx? = null): FitLocal {
        val n = headings.size
        val p = unitPath(headings)
        val chord = p[n].abs
        if (b == null) return FitLocal(0, emptyList(), null, "none", chord)
        if (n >= FIT_MIN_STEPS && chord > 0.0 && chord / n >= CLOSE_RATIO) {
            val z = b / p[n]
            if (z.abs >= STEP_MIN_M && z.abs <= STEP_MAX_M) return FitLocal(1, p.map { z * it }, z, "closed", chord)
        }
        if (n == 0) return FitLocal(0, listOf(Cx.ZERO), null, "unfitted", chord)
        return FitLocal(0, List(n + 1) { b * (it.toDouble() / n) }, null, "unfitted", chord)
    }

    /** A segment of the wire: a / b = [lat, lon, acc], h / s the step texts. (A z from an older phone is not read.) */
    class Seg(val a: DoubleArray, val b: DoubleArray?, val n: Int, val h: String?, val s: String?, val t: Long, val d: Long)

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
        val out = fitLocal(heads, b)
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

    // ---- the weighted similarity (Helmert) fit of a run of anchors
    // A run is a chain of consecutive segments recorded in one heading reference. An anchor is a fix at a step index (a node) of
    // the run: (p, q, sigma) with p the nominal-path point, q the fix in the local plane (complex metres) and sigma its one-axis
    // standard deviation. The fit is complex least squares, q = z * p + t, so no matrix library is needed.

    /** p_0 .. p_n: the cumulative sum of steps of length `step` (default STEP_DEF_M) in the given headings (radians). */
    fun nominalPath(headings: DoubleArray, step: Double = STEP_DEF_M): Array<Cx> {
        val p = ArrayList<Cx>(headings.size + 1)
        p.add(Cx.ZERO)
        for (h in headings) p.add(p.last() + Cx(cos(h), sin(h)) * step)
        return p.toTypedArray()
    }

    /** The one-axis sigma of an anchor from the fix's declared accuracy: held to SIGMA_MIN_M..SIGMA_MAX_M, and the maximum when
     *  it is not a finite number. */
    fun anchorSigma(acc: Double): Double {
        if (!acc.isFinite()) return SIGMA_MAX_M
        return min(SIGMA_MAX_M, max(SIGMA_MIN_M, acc))
    }

    /** z the scale and rotation, t the translation, dof = 2n - 4, s0 the unit-weight standard deviation (null when dof <= 0),
     *  sumW the sum of weights, spread the weighted spread of p about its mean pbar, w the weights used. */
    class Sim(val z: Cx, val t: Cx, val n: Int, val dof: Int, val s0: Double?, val sumW: Double, val spread: Double,
              val pbar: Cx, val w: DoubleArray)

    /**
     * Weighted similarity fit of q on p (one sigma per point). w: weights, default 1 / sigma^2. Null with fewer than 2 points,
     * lists of unequal length, a weight that is not positive and finite, or all the p equal.
     */
    fun similarityFit(p: List<Cx>, q: List<Cx>, sigma: DoubleArray, w: DoubleArray? = null): Sim? {
        val n = p.size
        if (n < 2 || q.size != n || sigma.size != n || (w != null && w.size != n)) return null
        val ww = if (w == null) DoubleArray(n) { 1.0 / (sigma[it] * sigma[it]) } else w.copyOf()
        if (ww.any { !(it > 0.0) || it == Double.POSITIVE_INFINITY }) return null
        val bigW = ww.sum()
        var pb = Cx.ZERO
        var qb = Cx.ZERO
        for (i in 0 until n) { pb += p[i] * ww[i]; qb += q[i] * ww[i] }
        val pbar = pb / bigW
        val qbar = qb / bigW
        var sSp = 0.0
        for (i in 0 until n) sSp += ww[i] * (p[i] - pbar).abs2
        if (!(sSp > 1e-12)) return null
        var num = Cx.ZERO
        for (i in 0 until n) num += (p[i] - pbar).conj() * (q[i] - qbar) * ww[i]
        val z = num / sSp
        val t = qbar - z * pbar
        val dof = 2 * n - 4
        var s0: Double? = null
        if (dof > 0) {
            var ss = 0.0
            for (i in 0 until n) ss += ww[i] * (q[i] - z * p[i] - t).abs2
            s0 = sqrt(max(0.0, ss / dof))
        }
        return Sim(z, t, n, dof, s0, bigW, sSp, pbar, ww)
    }

    /**
     * (cxx, cxy, cyy): the covariance of the nominal-path displacement between nodes i0 and i1 (either order, the steps between
     * them), a sum over the steps of R(theta) diag(s^2, (L * rad(2 deg))^2) R(theta)^T with s = PATH_SIGMA_STEP metres along the
     * step and L the step length across it (a heading error of PATH_SIGMA_HEAD_DEG per step).
     */
    fun pathCov(headings: DoubleArray, i0: Int, i1: Int, step: Double = STEP_DEF_M): DoubleArray {
        val lo = max(0, min(i0, i1))
        val hi = min(headings.size, max(i0, i1))
        val va = PATH_SIGMA_STEP * PATH_SIGMA_STEP
        val vc = (step * Math.toRadians(PATH_SIGMA_HEAD_DEG)).let { it * it }
        var cxx = 0.0
        var cxy = 0.0
        var cyy = 0.0
        for (k in lo until hi) {
            val c = cos(headings[k])
            val s = sin(headings[k])
            cxx += va * c * c + vc * s * s
            cyy += va * s * s + vc * c * c
            cxy += (va - vc) * s * c
        }
        return doubleArrayOf(cxx, cxy, cyy)
    }

    /**
     * [major, minor, bearing]: the 95% error ellipse of the node whose nominal-path point is p, from the fit covariance
     * var_fit(p) I + |z|^2 R(arg z) C R(arg z)^T, C = pc = (cxx, cxy, cyy) the path covariance since the nearest anchor.
     * Semi-axes are sqrt(CHI2_95 * eigenvalue) in metres; bearing is the major axis clockwise from north in [0, 180), 0 when
     * the ellipse is a circle. Null when the fit has no s0 (two anchors) or pc is not usable. The 2x2 eigenvalues are
     * closed-form: (a + c) / 2 +- sqrt(((a - c) / 2)^2 + b^2).
     */
    fun ellipse95(fit: Sim?, p: Cx, pc: DoubleArray?): DoubleArray? {
        if (fit == null || pc == null || pc.size != 3 || !pc.all { it.isFinite() } || !p.re.isFinite() || !p.im.isFinite()) return null
        val s0 = fit.s0 ?: return null
        val mz = fit.z.abs
        if (mz <= 0.0) return null
        val c = fit.z.re / mz
        val s = fit.z.im / mz
        val cxx = pc[0]
        val cxy = pc[1]
        val cyy = pc[2]
        val rxx = c * c * cxx - 2 * c * s * cxy + s * s * cyy
        val rxy = c * s * (cxx - cyy) + (c * c - s * s) * cxy
        val ryy = s * s * cxx + 2 * c * s * cxy + c * c * cyy
        val varFit = s0 * s0 * (1.0 / fit.sumW + (p - fit.pbar).abs2 / fit.spread)
        val a = varFit + mz * mz * rxx
        val b = mz * mz * rxy
        val d = varFit + mz * mz * ryy
        val half = (a - d) / 2.0
        val rad = sqrt(half * half + b * b)
        val lamHi = (a + d) / 2.0 + rad
        val lamLo = (a + d) / 2.0 - rad
        val major = sqrt(max(0.0, CHI2_95 * lamHi))
        val minor = sqrt(max(0.0, CHI2_95 * lamLo))
        var bearing = 0.0
        if (rad > 1e-12) {
            val phi = 0.5 * atan2(2.0 * b, a - d)            // the major axis, counter-clockwise from east
            bearing = (90.0 - Math.toDegrees(phi)).mod(180.0)
        }
        return doubleArrayOf(major, minor, bearing)
    }

    /** An anchor of a run: p the nominal-path point, q the fix in the plane of the run, sigma its one-axis standard deviation,
     *  node the step index of the anchor in the run. */
    class Anchor(val p: Cx, val q: Cx, val sigma: Double, val node: Int)

    /**
     * The fit of the last WIN_MAX anchors of a run, in run order. Null unless there are at least 2 anchors, at least
     * FIT_MIN_STEPS steps across the window, a spread of p, and a step length |z| * STEP_DEF_M inside STEP_MIN_M..STEP_MAX_M.
     * With 4 or more anchors one Huber pass follows: a point whose squared normalised residual d2 is above GATE_CHI2 gets its
     * weight cut by GATE_CHI2 / d2, and the fit is made once more. Nothing is rejected.
     */
    fun windowFit(anchors: List<Anchor>): Sim? {
        val win = if (anchors.size > WIN_MAX) anchors.subList(anchors.size - WIN_MAX, anchors.size) else anchors
        if (win.size < 2 || win.last().node - win.first().node < FIT_MIN_STEPS) return null
        val p = win.map { it.p }
        val q = win.map { it.q }
        val sg = DoubleArray(win.size) { win[it].sigma }
        var fit = similarityFit(p, q, sg) ?: return null
        if (win.size >= 4) {
            val w = DoubleArray(win.size)
            var cut = false
            for (i in win.indices) {
                var wi = fit.w[i]
                val d2 = (q[i] - fit.z * p[i] - fit.t).abs2 / (sg[i] * sg[i])
                if (d2 > GATE_CHI2) { wi = wi * GATE_CHI2 / d2; cut = true }
                w[i] = wi
            }
            if (cut) similarityFit(p, q, sg, w)?.let { fit = it }
        }
        val len = fit.z.abs * STEP_DEF_M
        if (len < STEP_MIN_M || len > STEP_MAX_M) return null
        return fit
    }

    /** The factor on the printed radius: INFL_3 with 3 anchors, INFL_4, INFL_5, and INFL_6 with 6 or more (the variance is
     *  estimated with 2n - 4 degrees of freedom, so few anchors need a wider multiplier); null below 3 anchors. When the
     *  declared accuracies were found understated, at least INFL_UNDER. */
    fun inflation(nAnchors: Int, understated: Boolean = false): Double? {
        if (nAnchors < 3) return null
        val f = when (nAnchors) { 3 -> INFL_3; 4 -> INFL_4; 5 -> INFL_5; else -> INFL_6 }
        return if (understated) max(f, INFL_UNDER) else f
    }

    /** The position of the walker now in the plane of the anchors. r: the printed radius in metres to 0.1 m; el: [major, minor,
     *  bearing] of the inflated ellipse; k: the anchors behind it. r and el are both null, or both there. */
    class Live(val x: Double, val y: Double, val r: Double?, val el: DoubleArray?, val k: Int)

    /**
     * The position of the walker now, or null. fit: windowFit's result (or null), k: the number of anchors behind the estimate,
     * pNow: the nominal-path point now, pcSince: pathCov since the last anchor, last: the last anchor's position.
     *   k <= 0                     nothing;
     *   k = 1, or no valid fit     the last anchor, no radius (k reported as 1);
     *   k = 2                      the fitted position, no radius and no ellipse;
     *   k >= 3                     the fitted position, its 95% ellipse times inflation(k): r is the major semi-axis in metres
     *                              to 0.1 m, el = [major, minor, bearing].
     */
    fun liveEstimate(fit: Sim?, k: Int, pNow: Cx, pcSince: DoubleArray?, last: Cx?): Live? {
        if (k <= 0) return null
        if (k == 1 || fit == null) {
            if (last == null) return null
            return Live(last.re, last.im, null, null, 1)
        }
        val pos = fit.z * pNow + fit.t
        if (k == 2) return Live(pos.re, pos.im, null, null, 2)
        val ell = ellipse95(fit, pNow, pcSince) ?: return Live(pos.re, pos.im, null, null, k)
        val f = inflation(k)!!
        val major = ell[0] * f
        val minor = ell[1] * f
        return Live(pos.re, pos.im, rnd(major * 10.0) / 10.0, doubleArrayOf(major, minor, ell[2]), k)
    }

    /** How much a stretch turns, in degrees: the circular mean heading of each consecutive full block of TURN_BLOCK steps,
     *  unwrapped along the stretch, and the largest minus the smallest of those means. 0 with fewer than 2 blocks (a trailing
     *  incomplete block is ignored). */
    fun turningDeg(headings: DoubleArray): Double {
        val nb = TURN_BLOCK
        val means = ArrayList<Double>()
        var i = 0
        while (i + nb <= headings.size) {
            var sx = 0.0
            var sy = 0.0
            for (k in i until i + nb) { sx += cos(headings[k]); sy += sin(headings[k]) }
            means.add(atan2(sy, sx))
            i += nb
        }
        if (means.size < 2) return 0.0
        val un = ArrayList<Double>()
        un.add(means[0])
        for (j in 1 until means.size) un.add(un.last() + ((means[j] - un.last() + Math.PI).mod(TAU) - Math.PI))
        return Math.toDegrees(un.max() - un.min())
    }

    /** True when a fix is farther from the previous one than the counted steps explain:
     *  dist > JUMP_K * (steps + lost) * STEP_MAX_M + JUMP_SLACK_M + accA + accB. A warning only; nothing is rejected. */
    fun boundExceeded(distM: Double, steps: Double, lost: Double, accA: Double, accB: Double): Boolean {
        if (!finite(distM, steps, lost, accA, accB)) return false
        return distM > JUMP_K * (steps + lost) * STEP_MAX_M + JUMP_SLACK_M + accA + accB
    }

    // ---- points of a closed segment
    /** The point after n steps of a fitted segment. r is always null: the two-fix fit has no covariance. */
    class Point(val lat: Double, val lon: Double, val r: Double?, val state: String, val since: Int, val to: Int?, val n: Int)

    /** The point after n steps of a fitted segment; null when there is nothing to say. */
    fun pointFromFit(fit: Fit?, n: Int): Point? {
        if (fit == null || fit.pts.isEmpty()) return null
        val total = fit.n
        val kk = max(0, min(total, n))
        val p = fit.pts[kk]
        val closed = fit.state == "closed" || fit.state == "unfitted"
        return Point(p[0], p[1], null, fit.state, kk, if (closed) total - kk else null, kk)
    }

    fun pointAt(seg: Seg, n: Int): Point? = pointFromFit(fitSegment(seg), n)

    /** The same, for a moment: the number of steps taken by then (from the step intervals) picks the point. */
    fun pointAtTime(seg: Seg, tMs: Long): Point? {
        val times = stepTimes(seg) ?: return null
        var kk = 0
        for (v in times) { if (v <= tMs) kk++ else break }
        return pointAt(seg, kk)
    }
}
