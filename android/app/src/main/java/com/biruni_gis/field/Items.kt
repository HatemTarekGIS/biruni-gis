package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject

/**
 * What the app records during a shift, in the page's own item shapes (page_shift.py). The page adds who sent it
 * (id, name, surveyor key) when it relays an item, so none of that is stored here.
 *   position  {lat, lon, acc, alt, speed, cog, t}
 *   gap       {g:1, t: end of the gap, dur, why}
 *   event     {g:2, t, ev, why}
 * A vehicle shift (TrackPolicy) adds to a position: st (m|s|p), pe (bound, m), vm (highest speed since the last item,
 * m/s), gt (GNSS time of the fix, ms), and one more marker:
 *   beat      {g:3, t, st:"p", bat:0..1, chg}      a parked vehicle's sign of life, no coordinates
 * A walk shift (WalkPolicy; the contract's table of items) adds, besides a position with st q|w|h|r:
 *   segment   {g:4, t (end), d (1..7,200,000 ms), i (0..65535), c (0..63), e (1 = last chunk), a:[lat,lon,acc] (chunk 0 only),
 *              b:[lat,lon,acc] (only when a fix closes it), n (1..600 steps), h, s (base64url, exactly n bytes each),
 *              z:[0.30..1.20 m, 0..360 deg]?, f (0 unfitted, 1 fitted, 2 learned + Bowditch), lost (0..600), why?}
 *   still     {g:5, t, sc (0..200,000 steps in the shift), bat (percent), chg}     standing: a sign of life, no coordinates
 *   saver     {g:2, t, ev:"saver"|"saveroff", why:"battery"|"user"}                  the saving mode was switched
 */
object Items {
    const val POS = 0
    const val GAP = 1
    const val EVENT = 2
    const val BEAT = 3
    const val SEG = 4
    const val STILL = 5
    val GAP_WHY = setOf("hidden", "nofix", "denied", "gpsoff", "killed", "silent")
    val EVENTS = setOf("start", "end", "pause", "resume")
    val VEH_ST = setOf("m", "s", "p")
    val EVENT_WHY = setOf("user", "hours", "cap", "consent", "perm", "killed")
    val WALK_ST = setOf("q", "w", "h", "r")
    val SEG_WHY = setOf("carry", "ride", "pause", "end", "cap", "lost")
    val SAVER_EVENTS = setOf("saver", "saveroff")
    val SAVER_WHY = setOf("battery", "user")
    const val SEG_MAX_D_MS = 7_200_000L
    const val STEPS_MAX = 200_000L

    fun pos(lat: Double, lon: Double, acc: Float?, alt: Double?, speed: Float?, cog: Float?, t: Long): JSONObject? {
        if (!lat.isFinite() || !lon.isFinite() || lat !in -90.0..90.0 || lon !in -180.0..180.0 || t <= 0) return null
        val o = JSONObject().put("lat", round(lat, 7)).put("lon", round(lon, 7)).put("t", t)
        if (acc != null && acc.isFinite() && acc >= 0) o.put("acc", round(acc.toDouble(), 1))
        if (alt != null && alt.isFinite()) o.put("alt", round(alt, 1))
        if (speed != null && speed.isFinite() && speed >= 0) o.put("speed", round(speed.toDouble(), 2))
        if (cog != null && cog.isFinite()) o.put("cog", round(cog.toDouble(), 1))
        return o
    }

    /** A position of a vehicle shift: the policy's own speed and course, its bound and the fastest speed since the last item. */
    fun vpos(lat: Double, lon: Double, acc: Double, alt: Double?, speed: Double, cog: Double?, t: Long,
             st: String, pe: Double, vm: Double, gt: Long?): JSONObject? {
        if (st !in VEH_ST || !pe.isFinite() || !vm.isFinite() || !acc.isFinite()) return null
        val o = pos(lat, lon, if (acc > 0) acc.toFloat() else null, alt, if (speed.isFinite()) speed.toFloat() else null,
            cog?.toFloat(), t) ?: return null
        o.put("st", st).put("pe", round(pe.coerceIn(0.0, 1000.0), 1)).put("vm", round(vm.coerceIn(0.0, 200.0), 1))
        if (gt != null && gt > 0) o.put("gt", gt)
        return o
    }

    /** A parked vehicle's beat (marker g:3). */
    fun beat(t: Long, bat: Double, chg: Boolean): JSONObject? {
        if (t <= 0 || !bat.isFinite()) return null
        return JSONObject().put("g", 3).put("t", t).put("st", "p").put("bat", round(bat.coerceIn(0.0, 1.0), 2)).put("chg", chg)
    }

    fun gap(endMs: Long, durMs: Long, why: String): JSONObject? {
        if (endMs <= 0 || durMs <= 0 || durMs > 13 * 3_600_000L || why !in GAP_WHY) return null
        return JSONObject().put("g", 1).put("t", endMs).put("dur", durMs).put("why", why)
    }

    fun event(t: Long, ev: String, why: String): JSONObject? {
        if (t <= 0 || ev !in EVENTS || why !in EVENT_WHY) return null
        return JSONObject().put("g", 2).put("t", t).put("ev", ev).put("why", why)
    }

    /** A position of a walk shift: the policy's fix with its state letter (q|w|h|r) and the fix's own speed. */
    fun wpos(lat: Double, lon: Double, acc: Double, alt: Double?, speed: Double?, t: Long, st: String): JSONObject? {
        if (st !in WALK_ST || !acc.isFinite()) return null
        val o = pos(lat, lon, if (acc > 0) acc.toFloat() else null, alt, if (speed != null && speed.isFinite()) speed.toFloat() else null,
            null, t) ?: return null
        o.put("st", st)
        return o
    }

    private fun fix3(v: DoubleArray?): JSONArray? {
        if (v == null || v.size != 3 || !v.all { it.isFinite() }) return null
        if (v[0] !in -90.0..90.0 || v[1] !in -180.0..180.0 || v[2] !in 0.0..100_000.0) return null
        return JSONArray().put(round(v[0], 7)).put(round(v[1], 7)).put(round(v[2], 1))
    }

    /**
     * One chunk of a walk segment (g:4). Null when anything is outside the contract's caps: the office drops such an item,
     * so the phone never queues one. h and s must be canonical base64url of exactly n bytes; chunk 0 carries a, only the last
     * chunk (e = 1) may carry b, why or a fit state, and an earlier chunk has f 0, lost 0 and why "cap".
     */
    fun wseg(t: Long, d: Long, i: Int, c: Int, e: Int, a: DoubleArray?, b: DoubleArray?, n: Int, h: String, s: String,
             z: DoubleArray?, f: Int, lost: Int, why: String?): JSONObject? {
        if (t <= 0 || d !in 1..SEG_MAX_D_MS || i !in 0..65535 || c !in 0..WalkFit.CHUNKS_MAX - 1 || e !in 0..1) return null
        if (n !in 1..WalkFit.SEG_MAX_STEPS || f !in 0..2 || lost !in 0..600 || (why != null && why !in SEG_WHY)) return null
        if (WalkFit.b64uDecode(h, 2 * WalkFit.SEG_MAX_STEPS)?.size != n || WalkFit.b64uDecode(s, 2 * WalkFit.SEG_MAX_STEPS)?.size != n) return null
        if (e == 0 && (b != null || f != 0 || lost != 0 || why != "cap")) return null
        if (e == 1 && why == "cap" && b != null) return null
        val o = JSONObject().put("g", 4).put("t", t).put("d", d).put("i", i).put("c", c).put("e", e).put("n", n).put("h", h).put("s", s)
            .put("f", f).put("lost", lost)
        if (c == 0) o.put("a", fix3(a) ?: return null) else if (a != null) return null
        if (b != null) o.put("b", fix3(b) ?: return null)
        if (z != null) {
            if (z.size != 2 || !z.all { it.isFinite() } || z[0] < WalkFit.STEP_MIN_M || z[0] > WalkFit.STEP_MAX_M || z[1] < 0 || z[1] >= 360.0) return null
            o.put("z", JSONArray().put(round(z[0], 3)).put(round(z[1], 1)))
        }
        if (why != null) o.put("why", why)
        return o
    }

    /** A standing walker's sign of life (g:5): the steps counted in the shift, the battery in percent, charging. */
    fun wbeat(t: Long, sc: Long, bat: Int, chg: Boolean): JSONObject? {
        if (t <= 0 || sc !in 0..STEPS_MAX || bat !in 0..100) return null
        return JSONObject().put("g", 5).put("t", t).put("sc", sc).put("bat", bat).put("chg", chg)
    }

    /** The saving mode was switched on or off (an event, g:2). why: "battery" (the forecast's offer was taken) or "user". */
    fun saver(t: Long, on: Boolean, why: String): JSONObject? {
        if (t <= 0 || why !in SAVER_WHY) return null
        return JSONObject().put("g", 2).put("t", t).put("ev", if (on) "saver" else "saveroff").put("why", why)
    }

    fun kind(o: JSONObject) = when (o.optInt("g", 0)) { 1 -> GAP; 2 -> EVENT; 3 -> BEAT; 4 -> SEG; 5 -> STILL; else -> POS }

    private fun round(v: Double, d: Int): Double {
        val m = Math.pow(10.0, d.toDouble())
        return Math.round(v * m) / m
    }
}
