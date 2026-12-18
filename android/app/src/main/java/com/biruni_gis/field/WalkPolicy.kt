package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.acos
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * The Kotlin copy of app/plugins/biruni/gps/walkpolicy.py: when the GPS runs during a walk, what is recorded between fixes
 * and what is queued for sending. Tested against tests/vectors/walkpolicy.json (WalkPolicyTest); a change here needs the
 * Python file, new vectors and a new app.
 *
 * A walking surveyor's phone keeps only the steps (one heading byte, one interval byte each) and asks the GPS for a fix when
 * the error budget of the path since the last fix says it is time. Each stretch between two fixes is a segment, sent in
 * chunks; the office adjusts the chain of segments of one run onto all its fixes. Standing is GPS off with beats and check
 * fixes. No fix is rejected for being far from the steps: it is accepted and, when farther than the counted steps explain,
 * counted in [warned]. Only a movement without steps (a ride) is held back, and is accepted only on the second agreeing fix,
 * judged by the fix's own speed. Nothing is learned from earlier stretches: the phone keeps the anchors of the current run
 * (the last WIN_MAX of them) for its live estimate, and drops them whenever the heading reference can change or a segment
 * closes with a reason.
 * States: q = acquire, w = walking, h = here (standing), r = riding.
 */
class WalkPolicy(t: Long, val hasSensor: Boolean = true, battery: Double = 1.0, charging: Boolean = false) {
    /** One step: its time and its heading byte. */
    class Step(val t: Long, val h: Int)

    class Fx(val t: Long, val lat: Double, val lon: Double, val acc: Double, val speed: Double?, val why: String = "")

    /** An item to seal and send: k = "p" (a fix), "seg" (a chunk of a segment) or "beat" (a standing sign of life). */
    class Item(
        val k: String, val t: Long,
        val lat: Double = 0.0, val lon: Double = 0.0, val acc: Double = 0.0, val st: String = "", val sp: Double? = null,
        val d: Long = 0, val i: Int = 0, val c: Int = 0, val e: Int = 0, val n: Int = 0, val h: String = "", val s: String = "",
        val f: Int = 0, val lost: Int = 0, val a: DoubleArray? = null, val b: DoubleArray? = null,
        val why: String? = null,
        val sc: Long = 0, val bat: Int = 0, val chg: Boolean = false,
    ) {
        fun toJson(): JSONObject {
            val o = JSONObject().put("k", k).put("t", t)
            when (k) {
                "p" -> {
                    o.put("lat", lat).put("lon", lon).put("acc", acc).put("st", st)
                    if (sp != null) o.put("sp", sp)
                }
                "seg" -> {
                    o.put("d", d).put("i", i).put("c", c).put("e", e).put("n", n).put("h", h).put("s", s).put("f", f).put("lost", lost)
                    if (a != null) o.put("a", arr(a))
                    if (b != null) o.put("b", arr(b))
                    if (why != null) o.put("why", why)
                }
                else -> o.put("sc", sc).put("bat", bat).put("chg", chg)
            }
            return o
        }

        private fun arr(v: DoubleArray) = JSONArray().also { j -> v.forEach { j.put(it) } }
    }

    private class Seg(val i: Int, val a: DoubleArray, val aAcc: Double, val t0: Long, var start: Long, val ctr0: Long?, val det0: Int) {
        val st = ArrayList<Step>()
        var sent = 0
        var c = 0
        var turn = 0.0
        val blk = ArrayList<Double>()
        var bk: Double? = null
    }

    var state = ACQUIRE
        private set
    private var now = t
    var errors = 0
        private set
    var battery = battery
        private set
    var charging = charging
        private set
    var watched = false
    /** Fixes held back as a ride (never as "too far"): the count over the policy's life. */
    var rej = 0
        private set
    /** What THIS call dropped: [t, why] with why = "fast" (a vehicle's speed with almost no steps). */
    var rejected: List<Pair<Long, String>> = emptyList()
        private set
    /** Accepted fixes farther from the last one than the counted steps explain (a warning only, nothing was rejected). */
    var warned = 0
        private set

    /**
     * The anchors of the current run of segments (see runStart). n: anchors in the run; win: the last WIN_MAX of them; p: the
     * nominal-path point now; steps: steps in the run; pc: the path covariance since the last anchor (cxx, cxy, cyy); org: the
     * run's first fix, the origin of its local plane.
     */
    private class Anch(val p: Cx, val x: Double, val y: Double, val sigma: Double, val node: Int)
    private class Run {
        var n = 0
        val win = ArrayList<Anch>()
        var p = Cx.ZERO
        var steps = 0
        val pc = doubleArrayOf(0.0, 0.0, 0.0)
        var orgLat = 0.0
        var orgLon = 0.0
    }
    private var run = Run()
    /** The number of anchors in the run (0 when there is none). */
    val runN: Int get() = run.n

    private var anchor: Fx? = null
    private var refT = t
    private var actT = t
    private var seg: Seg? = null
    private var nextI = 0
    private var sinceN = 0
    private var detTotal = 0
    private var ctrLast: Long? = null
    private var ctrFirst: Long? = null
    private var want: Long? = null
    private var best: Fx? = null
    private var attT: Long? = null
    private var cands = ArrayList<Fx>()
    private var candKind: String? = null
    private var pendingClose = false
    private var retryMs = P_POOR_RETRY_MS
    private var retryAt: Long? = null
    private var beatT = t
    private var checkT = t
    private var resume = ArrayList<Step>()
    private var fastT = t
    private var queue = ArrayList<Item>()
    private var queueT = 0L
    private var flushT = t
    private var wantWhy = ""

    init { attempt(t, "start") }

    // ---- what the phone should have switched on now
    /** The interval to ask the location provider for; null = GPS off. */
    val gpsMs: Long? get() = if (want != null) P_GPS_FAST_MS else if (state == RIDING) P_RIDE_GPS_MS else null

    /** The motion trigger is armed: standing, on a phone that has one. */
    val sensor: Boolean get() = hasSensor && state == HERE

    /** The next time the phone must wake by itself, or null. */
    val due: Long?
        get() {
            val c = ArrayList<Long>()
            want?.let { c.add(limit()) }
            retryAt?.let { c.add(it) }
            when (state) {
                WALKING -> { c.add(now + P_WALK_WAKE_MS); c.add(actT + P_STILL_AFTER_MS); c.add(refT + P_FIX_MAX_GAP_MS) }
                HERE -> { c.add(beatT + P_STILL_BEAT_MS); c.add(checkT + every()) }
                RIDING -> c.add(fastT + P_STILL_AFTER_MS)
            }
            if (queue.isNotEmpty()) c.add(if (watched) flushT + P_FLUSH_WATCHED_MS else queueT + P_FLUSH_MS)
            return if (c.isEmpty()) null else max(now, c.min())
        }

    // ---- read-only views for the shift service (the photo estimate and the notification)
    /** The last accepted fix, or null. */
    val lastFix: Fx? get() = anchor
    /** The open segment's index, its opening fix [lat, lon, acc] and the heading bytes of its steps so far; null when none is open. */
    val openIndex: Int? get() = seg?.i
    val openStart: DoubleArray? get() = seg?.a
    fun openHeadings(): IntArray = seg?.st?.let { s -> IntArray(s.size) { s[it].h } } ?: IntArray(0)
    /** The steps in the open segment so far (0 when none is open). */
    val openSteps: Int get() = seg?.st?.size ?: 0

    /** The window fit of the run's last anchors, or null. */
    fun liveFit(): WalkFit.Sim? =
        WalkFit.windowFit(run.win.map { WalkFit.Anchor(it.p, Cx(it.x, it.y), it.sigma, it.node) })

    /** The live estimate and where it is on the earth. */
    class Located(val lat: Double, val lon: Double, val live: WalkFit.Live)

    /** The live estimate of the walker now: WalkFit.liveEstimate over the run, with its latitude and longitude (null when the run
     *  has no anchor). k is the number of anchors behind it, at most WIN_MAX. */
    fun live(): Located? {
        val r = run
        if (r.n == 0) return null
        val last = r.win.last()
        val out = WalkFit.liveEstimate(liveFit(), r.win.size, r.p, r.pc.copyOf(), Cx(last.x, last.y)) ?: return null
        val ll = WalkFit.fromPlane(r.orgLat, r.orgLon, out.x, out.y)
        return Located(ll[0], ll[1], out)
    }

    // ---- inputs
    private inline fun safe(block: () -> List<List<Item>>): List<List<Item>> = try {
        block()
    } catch (e: Exception) {
        errors++
        emptyList()
    }

    private fun begin(t: Long): Long {
        now = max(now, t)
        rejected = emptyList()
        return now
    }

    /** A GPS fix; speed is the fix's own speed in m/s (null when it has none). Used only while the policy asked for one. */
    fun onFix(t: Long, lat: Double, lon: Double, acc: Double = 0.0, speed: Double? = null): List<List<Item>> = safe {
        val tt = begin(t)
        if (!lat.isFinite() || !lon.isFinite() || !acc.isFinite()) return@safe emptyList()
        if (!WalkFit.validFix(doubleArrayOf(lat, lon, acc))) return@safe emptyList()
        val sp = if (speed != null && speed.isFinite() && speed >= 0.0 && speed <= 200.0) speed else null
        val fix = Fx(tt, lat, lon, acc, sp)
        if (state == RIDING) return@safe rideFix(tt, fix)
        if (want == null || acc > P_ACC_OK_M) return@safe tick0(tt)
        if (anchor != null && fastWithoutSteps(fix)) {
            jump(tt, Fx(fix.t, fix.lat, fix.lon, fix.acc, fix.speed, "fast"))
            return@safe tick0(tt)
        }
        dropCands()
        if (acc <= P_ACC_GOOD_M) accept(tt, fix)
        else if (best == null || acc < best!!.acc) best = fix
        tick0(tt)
    }

    /**
     * steps: (time ms, heading byte) in time order since the last call; counter: the step counter's reading at the end of the
     * batch (null when there is none). Every step up to the time of a fix comes before that fix.
     */
    fun onSteps(t: Long, steps: List<Step>, counter: Long? = null): List<List<Item>> = safe {
        val tt = begin(t)
        val clean = steps.take(2000).filter { it.h in 0..255 }.sortedBy { it.t }
        detTotal += clean.size
        if (counter != null && counter >= 0) {
            val last = ctrLast
            if (last != null && counter < last) ctrFirst = counter - detTotal
            if (ctrFirst == null) ctrFirst = counter - detTotal
            ctrLast = counter
        }
        if (clean.isNotEmpty()) steps0(tt, clean)
        tick0(tt)
    }

    /** The phone was carried differently (pocket / hand), or the rotation sensor restarted: the heading reference is new, so
     *  the segment breaks and the run of anchors starts again. */
    fun onCarry(t: Long): List<List<Item>> = safe {
        val tt = begin(t)
        runClear()
        resume = ArrayList()
        if (seg != null) {
            closeSeg(tt, null, "carry")
            pendingClose = false
        }
        if (state == WALKING && want == null) attempt(tt, "carry")
        tick0(tt)
    }

    /** The phone's motion trigger fired (a standing phone only): look with one fix. */
    fun onMotion(t: Long): List<List<Item>> = safe {
        val tt = begin(t)
        val a = attT
        if (state == HERE && want == null && !pendingClose && (a == null || tt - a >= P_FIX_MIN_GAP_MS)) attempt(tt, "motion")
        tick0(tt)
    }

    fun onBattery(t: Long, level: Double, charging: Boolean): List<List<Item>> = safe {
        val tt = begin(t)
        if (level.isFinite()) battery = max(0.0, min(1.0, level))
        this.charging = charging
        tick0(tt)
    }

    fun tick(t: Long): List<List<Item>> = safe { tick0(begin(t)) }

    /** End of the shift: the open segment is closed without a closing fix and everything waiting goes out. */
    fun stop(t: Long): List<List<Item>> = safe {
        val tt = begin(t)
        for (c in cands) reject(c.t, c.why.ifEmpty { "fast" })
        cands = ArrayList(); candKind = null; want = null; best = null
        if (seg != null) closeSeg(tt, null, "end")
        runClear()
        flush(tt)
    }

    // ---- the clock
    private fun every() = if (hasSensor) P_STILL_CHECK_MS else P_CHECK_NOSENSOR_MS

    private fun limit(): Long {
        var lim = want!! + P_FIX_TIMEOUT_MS
        if (cands.isNotEmpty()) lim = max(lim, cands.last().t + P_RIDE_FIX_MS)
        return lim
    }

    private fun blocked(t: Long): Boolean = retryAt.let { it != null && t < it }

    private fun attempt(t: Long, why: String) {
        want = t; wantWhy = why; best = null; attT = t
    }

    private fun tick0(t: Long): List<List<Item>> {
        timeout(t)
        stand(t)
        ask(t)
        if (state == HERE && t - beatT >= P_STILL_BEAT_MS) {
            beatT = t
            enqueue(Item("beat", t, sc = sc(), bat = WalkFit.rnd(battery * 100).toInt(), chg = charging))
        }
        return flushDue(t)
    }

    private fun timeout(t: Long) {
        if (want == null || t < limit()) return
        for (c in cands) reject(c.t, c.why.ifEmpty { "fast" })
        cands = ArrayList(); candKind = null
        val b = best
        if (b != null) {
            best = null
            accept(t, b)
            return
        }
        want = null; best = null
        retryAt = t + retryMs
        retryMs = min(P_POOR_RETRY_MAX_MS, retryMs * 2)
        if (pendingClose) {
            pendingClose = false
            closeSeg(t, null, "pause")
        }
    }

    private fun stand(t: Long) {
        if (state == WALKING && t - actT >= P_STILL_AFTER_MS) {
            state = HERE; beatT = t; checkT = t; resume = ArrayList()
            val sg = seg
            if (sg != null) {
                if (want != null) pendingClose = true
                else if (sg.st.size >= WalkFit.FIT_MIN_STEPS && !blocked(t)) {
                    attempt(t, "pause")
                    pendingClose = true
                } else closeSeg(t, null, "pause")
            }
        } else if (state == RIDING && t - fastT >= P_STILL_AFTER_MS) {
            state = HERE; beatT = t; checkT = t; resume = ArrayList()
            sinceN = 0
        }
    }

    /** Start a fix attempt when the rules say so. */
    private fun ask(t: Long) {
        if (want != null || state == RIDING || blocked(t)) return
        if (state == ACQUIRE) {
            attempt(t, "start")
        } else if (state == WALKING) {
            val gap = t - refT
            if (seg == null) attempt(t, "lost")
            else if (gap >= P_FIX_MAX_GAP_MS) attempt(t, "gap")
            else if (gap >= P_FIX_MIN_GAP_MS && budget() >= P_BOUND_M) attempt(t, "budget")
        } else if (state == HERE && !pendingClose && t - checkT >= every()) {
            checkT = t
            attempt(t, "check")
        }
    }

    /** The error budget in metres of the path since the last fix: L * sqrt(s^2 + sin^2(theta)), L = STEP_DEF_M. The step scale
     *  counts as known (the smaller s) once the run has WIN_CAL anchors. */
    private fun budget(): Double {
        val s = if (run.n >= WalkFit.WIN_CAL) P_BUDGET_S_LEARNED else P_BUDGET_S_NEW
        val turn = seg?.turn ?: 0.0
        val th = min(P_BUDGET_THETA_MAX_DEG, P_BUDGET_THETA0_DEG + P_BUDGET_THETA_K * turn)
        val sn = sin(Math.toRadians(th))
        return (sinceN + lostNow()) * WalkFit.STEP_DEF_M * sqrt(s * s + sn * sn)
    }

    // ---- the run of anchors
    private fun runClear() { run = Run() }

    private fun runStart(fix: Fx) {
        run = Run()
        run.orgLat = fix.lat
        run.orgLon = fix.lon
        runAnchor(fix)
    }

    /** The fix is an anchor at the current end of the run's path. */
    private fun runAnchor(fix: Fx) {
        val r = run
        val xy = WalkFit.toPlane(r.orgLat, r.orgLon, fix.lat, fix.lon)
        r.win.add(Anch(r.p, xy.re, xy.im, WalkFit.anchorSigma(fix.acc), r.steps))
        while (r.win.size > WalkFit.WIN_MAX) r.win.removeAt(0)
        r.n += 1
        r.pc[0] = 0.0; r.pc[1] = 0.0; r.pc[2] = 0.0
    }

    /** A step of heading h (radians) joins the run's path (sign 1) or leaves it (sign -1: a step after a fix that was counted
     *  before the fix was known to come first). */
    private fun runStep(h: Double, sign: Int) {
        val r = run
        if (r.n == 0) return
        r.p = r.p + Cx(cos(h), sin(h)) * (sign * WalkFit.STEP_DEF_M)
        r.steps += sign
        val c = WalkFit.pathCov(doubleArrayOf(h), 0, 1)
        for (k in 0 until 3) r.pc[k] += sign * c[k]
    }

    // ---- fixes
    /** The fix's own speed is a vehicle's while the steps since the last fix are far slower (or none). */
    private fun fastWithoutSteps(fix: Fx): Boolean {
        val sp = fix.speed
        if (sp == null || sp < P_RIDE_MS) return false
        val dt = (fix.t - refT) / 1000.0
        val stepSpeed = if (dt > 0) (sinceN + lostNow()) * WalkFit.STEP_DEF_M / dt else 0.0
        return stepSpeed < P_RIDE_MS / 2.0
    }

    private fun reject(t: Long, why: String) {
        rej++
        rejected = rejected + Pair(t, why)
    }

    private fun dropCands() {
        for (c in cands) reject(c.t, c.why.ifEmpty { "fast" })
        cands = ArrayList(); candKind = null
    }

    /** How two fixes that both jumped agree: "ride" (both fast, and their distance is what the speed says), "stay" (both at
     *  the same new place); null when they do not. */
    private fun agree(a: Fx, b: Fx): String? {
        val dt = (b.t - a.t) / 1000.0
        val d = WalkFit.distM(a.lat, a.lon, b.lat, b.lon)
        val sa = a.speed
        val sb = b.speed
        if (sa != null && sb != null && sa >= P_RIDE_MS && sb >= P_RIDE_MS && dt > 0) {
            val v = (sa + sb) / 2.0
            if (abs(d - v * dt) <= WalkFit.JUMP_SLACK_M + 0.5 * v * dt) return "ride"
        }
        if (d <= WalkFit.JUMP_SLACK_M + a.acc + b.acc) return "stay"
        return null
    }

    private fun jump(t: Long, fix: Fx) {
        val ch = cands
        var kind: String? = null
        if (ch.isNotEmpty() && t - ch.last().t <= P_RIDE_FIX_MS) kind = agree(ch.last(), fix)
        if (kind == null || (candKind != null && kind != candKind)) {
            dropCands()
            cands = arrayListOf(fix)
            return
        }
        ch.add(fix)
        candKind = kind
        if (ch.size >= max(2, P_RIDE_FIXES)) confirm(t)
    }

    private fun confirm(@Suppress("UNUSED_PARAMETER") t: Long) {
        val ch = cands
        val kind = candKind
        cands = ArrayList(); candKind = null
        want = null; best = null; pendingClose = false
        retryMs = P_POOR_RETRY_MS; retryAt = null
        if (seg != null) closeSeg(ch[0].t, null, if (kind == "ride") "ride" else "lost")
        runClear()
        val last = ch.last()
        anchor = last; refT = last.t; sinceN = 0; resume = ArrayList()
        if (kind == "ride") { state = RIDING; fastT = last.t }
        for (c in ch) queueFix(c)
        if (state == WALKING) {
            actT = last.t
            openSeg(last.t, last)
        }
    }

    /** A fix that passed: it closes the open segment and, unless standing, opens the next one. */
    private fun accept(@Suppress("UNUSED_PARAMETER") t: Long, fix: Fx) {
        val tf = fix.t
        val pend = pendingClose
        val was = state
        var late: List<Step> = emptyList()
        val sg0 = seg
        if (sg0 != null) {
            val cut = max(sg0.sent + 1, sg0.st.count { it.t <= tf })
            if (cut < sg0.st.size) {
                late = ArrayList(sg0.st.subList(cut, sg0.st.size))
                while (sg0.st.size > cut) sg0.st.removeAt(sg0.st.size - 1)
            }
            for (s in late) runStep(WalkFit.byteToHeading(s.h), -1)   // they come after the fix: they leave this run's path and are added again below
        }
        want = null; best = null; pendingClose = false
        retryMs = P_POOR_RETRY_MS; retryAt = null
        if (was == HERE && !pend) return                 // a check or a look: the person is still here, nothing to send
        val an = anchor
        if (an != null && WalkFit.boundExceeded(WalkFit.distM(an.lat, an.lon, fix.lat, fix.lon), (sinceN - late.size).toDouble(),
                lostNow().toDouble(), an.acc, fix.acc)) warned++     // accepted all the same: the bound only warns
        if (was == ACQUIRE) { state = WALKING; actT = tf }
        if (seg != null) {
            closeSeg(tf, fix, if (pend) "pause" else null)
            if (run.n > 0 && state == WALKING) runAnchor(fix)         // the run goes on: this fix is the next anchor
        }
        anchor = fix; refT = tf; sinceN = late.size
        queueFix(fix)
        if (state == WALKING) {
            openSeg(tf, fix)
            for (s in late) addStep(s)
            if (late.isNotEmpty()) actT = max(actT, late.last().t)
        }
    }

    private fun rideFix(t: Long, fix: Fx): List<List<Item>> {
        if (fix.acc <= P_ACC_OK_M) {
            anchor = fix; refT = t
            val sp = fix.speed
            if (sp != null && sp >= P_RIDE_MS) fastT = t
            queueFix(fix)
        }
        return tick0(t)
    }

    private fun queueFix(f: Fx) {
        enqueue(Item("p", f.t, lat = r7(f.lat), lon = r7(f.lon), acc = r1(f.acc), st = state, sp = f.speed?.let { r1(it) }))
    }

    // ---- steps and segments
    private fun lostNow(): Long {
        val s = seg ?: return 0
        val c0 = s.ctr0
        val cl = ctrLast
        if (c0 == null || cl == null) return 0
        return max(0L, (cl - c0) - (detTotal - s.det0))
    }

    /** The steps counted in the shift (the step counter's own difference when it reported, else the detector's count). */
    fun stepCount(): Long = sc()

    private fun sc(): Long {
        val cl = ctrLast
        val cf = ctrFirst
        val n = if (cl != null && cf != null) cl - cf else detTotal.toLong()
        return max(0L, min(P_BAT_STEPS_MAX, n))
    }

    private fun openSeg(t0: Long, a: Fx) {
        seg = Seg(nextI, doubleArrayOf(r7(a.lat), r7(a.lon), r1(a.acc)), a.acc, t0, t0, ctrLast, detTotal)
        nextI = (nextI + 1) and 0xFFFF
        if (run.n == 0) runStart(a)         // no run goes on from before: this segment's opening fix starts one
    }

    private fun steps0(t: Long, clean: List<Step>) {
        when (state) {
            WALKING -> {
                if (seg == null) sinceN += clean.size
                if (seg != null) {
                    for (s in clean) {
                        if (seg == null) break
                        addStep(s)
                        sinceN++
                    }
                    actT = max(actT, clean.last().t)
                    lostCheck(t)
                } else {
                    actT = max(actT, clean.last().t)
                }
            }
            HERE, RIDING -> {
                if (state == HERE && seg != null) {          // a stand waiting for its closing fix: the walk goes on
                    state = WALKING; pendingClose = false
                    steps0(t, clean)
                    return
                }
                val an = anchor
                if (state == RIDING && an != null && an.speed != null && an.speed >= P_RIDE_MS) return   // a moving vehicle's shaking
                val lo = clean.last().t - P_RESUME_WIN_MS
                val merged = ArrayList<Step>()
                for (s in resume) if (s.t >= lo) merged.add(s)
                for (s in clean) if (s.t >= lo) merged.add(s)
                resume = merged
                if (resume.size >= P_RESUME_STEPS) resumeWalk()
            }
        }
    }

    private fun resumeWalk() {
        val steps = resume
        resume = ArrayList()
        val came = state
        state = WALKING; actT = steps[0].t; refT = steps[0].t; sinceN = 0
        runClear()                      // after a stand the heading reference may have moved: a new run
        openSeg(steps[0].t, anchor!!)
        for (s in steps) {
            addStep(s)
            sinceN++
        }
        actT = steps.last().t
        if (came == RIDING && want == null) attempt(steps.last().t, "resume")
    }

    private fun addStep(s: Step) {
        val sg = seg!!
        if (sg.st.size - sg.sent >= WalkFit.SEG_MAX_STEPS) {
            if (sg.c >= WalkFit.CHUNKS_MAX - 1) {
                closeSeg(s.t, null, "cap")
                return
            }
            emit(sg, sg.st.subList(sg.sent, sg.sent + WalkFit.SEG_MAX_STEPS).toList(), false, sg.st.last().t, null, null, 0, 0)
        }
        sg.st.add(s)
        runStep(WalkFit.byteToHeading(s.h), 1)
        sg.blk.add(WalkFit.byteToHeading(s.h))
        if (sg.blk.size >= WalkFit.TURN_BLOCK) {                  // the turn is counted between block means, not step to step
            var sx = 0.0
            var sy = 0.0
            for (h in sg.blk) { sx += cos(h); sy += sin(h) }
            val m = atan2(sy, sx)
            val bk = sg.bk
            if (bk != null) sg.turn += abs(Math.toDegrees((m - bk + Math.PI).mod(WalkFit.TAU) - Math.PI))
            sg.bk = m
            sg.blk.clear()
        }
    }

    private fun lostCheck(t: Long) {
        val sg = seg ?: return
        val lost = lostNow()
        val n = sg.st.size
        if (n + lost >= WalkFit.FIT_MIN_STEPS && lost.toDouble() / (n + lost) > P_LOST_MAX) {
            closeSeg(t, null, "lost")
            pendingClose = false
        }
    }

    /** Queue one chunk made of steps. */
    private fun emit(sg: Seg, steps: List<Step>, final: Boolean, tEnd0: Long, b: DoubleArray?, why: String?, f: Int, lost: Long) {
        var prev = sg.start
        val sb = IntArray(steps.size)
        for ((k, s) in steps.withIndex()) {
            sb[k] = WalkFit.dtToByte(s.t - prev)
            prev = max(prev, s.t)
        }
        val tEnd = max(tEnd0, prev)
        val enc = WalkFit.encodeSteps(IntArray(steps.size) { steps[it].h }, sb) ?: throw IllegalStateException("chunk")
        enqueue(Item("seg", tEnd, d = max(1L, min(7_200_000L, tEnd - sg.start)), i = sg.i, c = sg.c, e = if (final) 1 else 0,
            n = steps.size, h = enc.first, s = enc.second, f = if (final) f else 0, lost = if (final) min(600L, lost).toInt() else 0,
            a = if (sg.c == 0) sg.a else null, b = if (final) b else null,
            why = if (final) (if (why.isNullOrEmpty()) null else why) else "cap"))
        sg.start = prev
        sg.c += 1
        sg.sent += steps.size
    }

    /** Close the open segment: queue its last chunk (nothing when no step is waiting). A closing reason, or no chunk to send,
     *  ends the run: the office would not chain across it either. */
    private fun closeSeg(tEnd: Long, b: Fx?, why: String?) {
        val lost = lostNow()
        val sg = seg
        seg = null
        if (!why.isNullOrEmpty() || sg == null || sg.st.size <= sg.sent) runClear()
        if (sg == null || sg.st.size <= sg.sent) return
        val n = sg.st.size
        val hb = IntArray(n)
        val sb = IntArray(n)
        var prev = sg.t0
        for ((k, s) in sg.st.withIndex()) {
            hb[k] = s.h
            sb[k] = WalkFit.dtToByte(s.t - prev)
            prev = max(prev, s.t)
        }
        val bw = if (b == null) null else doubleArrayOf(r7(b.lat), r7(b.lon), r1(b.acc))
        var fit: WalkFit.Fit? = null
        if (n <= WalkFit.SEG_MAX_STEPS * WalkFit.CHUNKS_MAX) {
            val whole = WalkFit.Seg(sg.a, bw, n, WalkFit.b64uEncode(ByteArray(n) { hb[it].toByte() }),
                WalkFit.b64uEncode(ByteArray(n) { sb[it].toByte() }), tEnd, max(1L, tEnd - sg.t0))
            fit = WalkFit.fitSegment(whole)
        }
        val f = fit?.f ?: 0
        emit(sg, sg.st.subList(sg.sent, n).toList(), true, tEnd, bw, why, f, lost)
    }

    // ---- sending
    private fun enqueue(item: Item) {
        if (queue.isEmpty()) queueT = now
        queue.add(item)
    }

    private fun flush(t: Long): List<List<Item>> {
        if (queue.isEmpty()) return emptyList()
        val out = queue
        queue = ArrayList()
        flushT = t
        return listOf(out)
    }

    private fun flushDue(t: Long): List<List<Item>> {
        if (queue.isEmpty()) return emptyList()
        if (watched) return if (t - flushT >= P_FLUSH_WATCHED_MS) flush(t) else emptyList()
        if (t - queueT >= P_FLUSH_MS || queue.size >= P_FLUSH_ITEMS) return flush(t)
        return emptyList()
    }

    private fun r7(x: Double) = WalkFit.rnd(x * 1e7) / 1e7
    private fun r1(x: Double) = WalkFit.rnd(x * 10.0) / 10.0

    /** Tells when the phone has been taken from the pocket into the hand, or the other way: the direction of 'up' in the
     *  phone's own frame stays more than CARRY_DEG away from the reference for CARRY_FOR_MS. feed() returns true once per change. */
    class CarryWatch {
        private var ref: DoubleArray? = null
        private var since: Long? = null

        fun feed(t: Long, q: DoubleArray?): Boolean {
            val u = up(q) ?: return false
            val r = ref
            if (r == null) { ref = u; return false }
            val c = max(-1.0, min(1.0, u[0] * r[0] + u[1] * r[1] + u[2] * r[2]))
            if (Math.toDegrees(acos(c)) <= P_CARRY_DEG) { since = null; return false }
            val s = since
            if (s == null) { since = t; return false }
            if (t - s >= P_CARRY_FOR_MS) { ref = u; since = null; return true }
            return false
        }

        companion object {
            fun up(q: DoubleArray?): DoubleArray? {
                if (q == null || q.size != 4 || !q.all { it.isFinite() }) return null
                val n = sqrt(q.sumOf { it * it })
                if (n < 1e-9) return null
                val x = q[0] / n; val y = q[1] / n; val z = q[2] / n; val w = q[3] / n
                return doubleArrayOf(2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y))
            }
        }
    }

    companion object {
        const val ACQUIRE = "q"
        const val WALKING = "w"
        const val HERE = "h"
        const val RIDING = "r"

        // fix timing
        const val P_FIX_MIN_GAP_MS = 20_000L
        const val P_FIX_MAX_GAP_MS = 120_000L
        const val P_FIX_TIMEOUT_MS = 30_000L
        const val P_ACC_GOOD_M = 15.0
        const val P_ACC_OK_M = 50.0
        const val P_POOR_RETRY_MS = 60_000L
        const val P_POOR_RETRY_MAX_MS = 300_000L
        const val P_GPS_FAST_MS = 1_000L
        const val P_WALK_WAKE_MS = 15_000L
        // the error budget (the step scale counts as known once the run has WIN_CAL anchors)
        const val P_BOUND_M = 8.0
        const val P_BUDGET_S_LEARNED = 0.05
        const val P_BUDGET_S_NEW = 0.20
        const val P_BUDGET_THETA0_DEG = 5.0
        const val P_BUDGET_THETA_K = 0.05
        const val P_BUDGET_THETA_MAX_DEG = 30.0
        // standing
        const val P_STILL_AFTER_MS = 45_000L
        const val P_STILL_BEAT_MS = 300_000L
        const val P_STILL_CHECK_MS = 900_000L
        const val P_CHECK_NOSENSOR_MS = 60_000L
        const val P_RESUME_STEPS = 4
        const val P_RESUME_WIN_MS = 10_000L
        // rides (the jump bound, JUMP_K and JUMP_SLACK_M, is in WalkFit: it only raises a warning)
        const val P_RIDE_MS = 3.0
        const val P_RIDE_FIXES = 2
        const val P_RIDE_FIX_MS = 60_000L
        const val P_RIDE_GPS_MS = 20_000L
        // carry change
        const val P_CARRY_DEG = 35.0
        const val P_CARRY_FOR_MS = 2_000L
        // segments and sending
        const val P_LOST_MAX = 0.10
        const val P_FLUSH_MS = 120_000L
        const val P_FLUSH_WATCHED_MS = 5_000L
        const val P_FLUSH_ITEMS = 40
        const val P_BAT_STEPS_MAX = 200_000L

        /** The same table as walkpolicy.P (all of walkfit's, the plan's table and the extras); WalkPolicyTest compares it with the vectors. */
        val PARAMS: Map<String, Double> = WalkFit.PARAMS + mapOf(
            "FIX_MIN_GAP_MS" to P_FIX_MIN_GAP_MS.toDouble(), "FIX_MAX_GAP_MS" to P_FIX_MAX_GAP_MS.toDouble(),
            "FIX_TIMEOUT_MS" to P_FIX_TIMEOUT_MS.toDouble(), "ACC_GOOD_M" to P_ACC_GOOD_M, "ACC_OK_M" to P_ACC_OK_M,
            "POOR_RETRY_MS" to P_POOR_RETRY_MS.toDouble(), "POOR_RETRY_MAX_MS" to P_POOR_RETRY_MAX_MS.toDouble(),
            "GPS_FAST_MS" to P_GPS_FAST_MS.toDouble(), "WALK_WAKE_MS" to P_WALK_WAKE_MS.toDouble(),
            "BOUND_M" to P_BOUND_M, "BUDGET_S_LEARNED" to P_BUDGET_S_LEARNED, "BUDGET_S_NEW" to P_BUDGET_S_NEW,
            "BUDGET_THETA0_DEG" to P_BUDGET_THETA0_DEG, "BUDGET_THETA_K" to P_BUDGET_THETA_K,
            "BUDGET_THETA_MAX_DEG" to P_BUDGET_THETA_MAX_DEG,
            "STILL_AFTER_MS" to P_STILL_AFTER_MS.toDouble(), "STILL_BEAT_MS" to P_STILL_BEAT_MS.toDouble(),
            "STILL_CHECK_MS" to P_STILL_CHECK_MS.toDouble(), "CHECK_NOSENSOR_MS" to P_CHECK_NOSENSOR_MS.toDouble(),
            "RESUME_STEPS" to P_RESUME_STEPS.toDouble(), "RESUME_WIN_MS" to P_RESUME_WIN_MS.toDouble(),
            "RIDE_MS" to P_RIDE_MS, "RIDE_FIXES" to P_RIDE_FIXES.toDouble(),
            "RIDE_FIX_MS" to P_RIDE_FIX_MS.toDouble(), "RIDE_GPS_MS" to P_RIDE_GPS_MS.toDouble(),
            "CARRY_DEG" to P_CARRY_DEG, "CARRY_FOR_MS" to P_CARRY_FOR_MS.toDouble(),
            "LOST_MAX" to P_LOST_MAX, "FLUSH_MS" to P_FLUSH_MS.toDouble(), "FLUSH_WATCHED_MS" to P_FLUSH_WATCHED_MS.toDouble(),
            "FLUSH_ITEMS" to P_FLUSH_ITEMS.toDouble(), "BAT_STEPS_MAX" to P_BAT_STEPS_MAX.toDouble(),
        )
    }
}
