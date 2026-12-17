package com.biruni_gis.field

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
 */
object Items {
    const val POS = 0
    const val GAP = 1
    const val EVENT = 2
    const val BEAT = 3
    val GAP_WHY = setOf("hidden", "nofix", "denied", "gpsoff", "killed", "silent")
    val EVENTS = setOf("start", "end", "pause", "resume")
    val VEH_ST = setOf("m", "s", "p")
    val EVENT_WHY = setOf("user", "hours", "cap", "consent", "perm", "killed")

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

    fun kind(o: JSONObject) = when (o.optInt("g", 0)) { 1 -> GAP; 2 -> EVENT; 3 -> BEAT; else -> POS }

    private fun round(v: Double, d: Int): Double {
        val m = Math.pow(10.0, d.toDouble())
        return Math.round(v * m) / m
    }
}
