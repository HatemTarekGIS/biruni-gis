package com.biruni_gis.field

import org.json.JSONArray

/**
 * The office's work hours, exactly as the page (plInHours) and the PC (policy.in_hours) read them:
 * rows [day 0=Sunday..6, fromMin, toMin) in the office's time zone (tz minutes east of UTC); no rows = always.
 */
class HoursPolicy(private val rows: List<IntArray>, private val tzMin: Int) {
    fun inHours(nowMs: Long): Boolean {
        if (rows.isEmpty()) return true
        val shifted = nowMs + tzMin * 60_000L
        val days = Math.floorDiv(shifted, 86_400_000L)
        val day = (Math.floorMod(days + 4, 7L)).toInt()     // 1970-01-01 was a Thursday (4)
        val minute = (Math.floorMod(shifted, 86_400_000L) / 60_000L).toInt()
        return rows.any { it[0] == day && minute >= it[1] && minute < it[2] }
    }

    companion object {
        fun parse(hours: String?, tzMin: Int): HoursPolicy {
            val out = ArrayList<IntArray>()
            try {
                val a = JSONArray(hours ?: "[]")
                for (i in 0 until minOf(a.length(), 200)) {
                    val r = a.optJSONArray(i) ?: continue
                    if (r.length() != 3) continue
                    val d = r.optInt(0, -1); val f = r.optInt(1, -1); val t = r.optInt(2, -1)
                    if (d in 0..6 && f in 0..1440 && t in 0..1440) out.add(intArrayOf(d, f, t))
                }
            } catch (e: Exception) {
                // a broken list: no hours, like the page
            }
            return HoursPolicy(out, tzMin.coerceIn(-14 * 60, 14 * 60))
        }
    }
}
