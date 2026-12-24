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

    /**
     * When the working-hours block that holds `nowMs` ends (ms), or null when there are no hours (always in hours) or `nowMs`
     * is outside them. Blocks that touch (one ends at the minute the next starts, or the day's last minute meets the next day's
     * midnight) count as one block. Looks at most a week ahead, so a table that covers every minute of the week gives null too.
     */
    fun endAfter(nowMs: Long): Long? {
        if (rows.isEmpty() || !inHours(nowMs)) return null
        val shifted = nowMs + tzMin * 60_000L
        val days = Math.floorDiv(shifted, 86_400_000L)
        var day = (Math.floorMod(days + 4, 7L)).toInt()
        var minute = (Math.floorMod(shifted, 86_400_000L) / 60_000L).toInt()
        var elapsed = 0L                                  // minutes from now to the end found so far
        var guard = 0
        while (guard++ < 20) {
            val row = rows.filter { it[0] == day && minute >= it[1] && minute < it[2] }.maxByOrNull { it[2] } ?: break
            elapsed += row[2] - minute
            minute = row[2]
            if (minute >= 1440) { minute = 0; day = (day + 1) % 7 }
            val next = rows.any { it[0] == day && minute >= it[1] && minute < it[2] }
            if (!next) {
                val msIntoMinute = Math.floorMod(shifted, 60_000L)
                return nowMs - msIntoMinute + elapsed * 60_000L
            }
            if (elapsed > 7 * 1440) return null
        }
        return null
    }

    /** When the next working-hours block starts (ms), or null when there are no hours or `nowMs` is inside them. */
    fun startAfter(nowMs: Long): Long? {
        if (rows.isEmpty() || inHours(nowMs)) return null
        val shifted = nowMs + tzMin * 60_000L
        val day = (Math.floorMod(Math.floorDiv(shifted, 86_400_000L) + 4, 7L)).toInt()
        val intoDay = Math.floorMod(shifted, 86_400_000L)
        return rows.filter { it[1] < it[2] }.minOfOrNull {
            val d = Math.floorMod(it[0] - day, 7) * 86_400_000L + it[1] * 60_000L - intoDay
            nowMs + if (d > 0) d else d + 7 * 86_400_000L
        }
    }

    /** The next moment `inHours` changes (ms), or null when it never does. */
    fun nextChange(nowMs: Long): Long? = if (inHours(nowMs)) endAfter(nowMs) else startAfter(nowMs)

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
