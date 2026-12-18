package com.biruni_gis.field

import kotlin.math.abs
import kotlin.math.max

/**
 * The Kotlin copy of app/plugins/biruni/gps/batforecast.py: when will the battery run out, said only when the phone's own
 * log can say it. Tested against tests/vectors/batforecast.json (BatteryForecastTest).
 *
 * Input: the text of BatteryLog (the old 11 columns, or the new 18 that append mode,steps,sens_s,wl_s,gps_on,rej,screen).
 * The level in percent is the base; the charge counter is not used (it means different things on different makers' phones).
 * It takes pairs of log lines (4 to 30 minutes apart, the same boot, neither charging, the same mode, the last 21 days) and
 * divides the percent dropped by the hours passed. It speaks only when that mode has at least 3 hours, 12 pairs and 2 UTC
 * days behind it; otherwise it answers null, and never fills a gap with an invented figure. After 45 minutes of the present
 * run the run's own rate replaces the history. The result is an estimate and is shown as one.
 */
object BatteryForecast {
    const val PAIR_MIN_MS = 240_000L
    const val PAIR_MAX_MS = 1_800_000L
    const val WINDOW_DAYS = 21L
    const val MIN_HOURS = 3.0
    const val MIN_PAIRS = 12
    const val MIN_DAYS = 2
    const val TODAY_MIN_MS = 2_700_000L
    const val TODAY_MIN_DROP_PCT = 2.0
    const val RUN_BREAK_MS = 10_800_000L
    const val BOOT_SKEW_MS = 60_000L
    const val LAST_MAX_AGE_MS = 3_600_000L
    const val REPEAT_MOVE_MS = 1_200_000L
    const val REPEAT_GAP_MS = 1_800_000L
    const val MAX_CHARS = 4_000_000
    const val MAX_LINES = 100_000
    private const val DAY_MS = 86_400_000L
    private const val HOUR_MS = 3_600_000.0

    val PARAMS: Map<String, Double> = mapOf(
        "PAIR_MIN_MS" to PAIR_MIN_MS.toDouble(), "PAIR_MAX_MS" to PAIR_MAX_MS.toDouble(), "WINDOW_DAYS" to WINDOW_DAYS.toDouble(),
        "MIN_HOURS" to MIN_HOURS, "MIN_PAIRS" to MIN_PAIRS.toDouble(), "MIN_DAYS" to MIN_DAYS.toDouble(),
        "TODAY_MIN_MS" to TODAY_MIN_MS.toDouble(), "TODAY_MIN_DROP_PCT" to TODAY_MIN_DROP_PCT, "RUN_BREAK_MS" to RUN_BREAK_MS.toDouble(),
        "BOOT_SKEW_MS" to BOOT_SKEW_MS.toDouble(), "LAST_MAX_AGE_MS" to LAST_MAX_AGE_MS.toDouble(),
        "REPEAT_MOVE_MS" to REPEAT_MOVE_MS.toDouble(), "REPEAT_GAP_MS" to REPEAT_GAP_MS.toDouble(),
        "MAX_CHARS" to MAX_CHARS.toDouble(), "MAX_LINES" to MAX_LINES.toDouble(),
    )

    /** One readable line of the log. mode is "" for the old form. */
    class Row(val wall: Long, val el: Long, val uah: Long, val lvl: Double, val chg: Boolean, val mode: String)

    class LogPair(val w0: Long, val w1: Long, val dt: Long, val drop: Double, val i: Int, val j: Int)

    class Result(
        val mode: String, val src: String, val rate: Double, val pairs: Int, val hours: Double, val level: Double,
        val emptyMs: Long, val endMs: Long?, val levelAtEnd: Double?, val enough: Boolean?, val say: Boolean,
    )

    /** What the last announcement said: when, when the battery was to run out, and whether it lasted to the shift end. */
    class Prev(val t: Long, val emptyMs: Long, val enough: Boolean?)

    private val NUM = Regex("^[+-]?(\\d+\\.?\\d*|\\.\\d+)([eE][+-]?\\d+)?$")

    /** Python's float() for a plain decimal, null for anything else (nan, inf and words are not numbers here). */
    private fun num(s: String): Double? {
        val t = s.trim()
        if (t.isEmpty() || t.length > 40 || !NUM.matches(t)) return null
        val v = t.toDoubleOrNull() ?: return null
        return if (v.isFinite()) v else null
    }

    /** The readable lines of a BatteryLog, in file order. A line needs at least 5 numeric columns; the mode is "" for the old form. */
    fun parseLog(text: String?): List<Row> {
        if (text == null) return emptyList()
        val rows = ArrayList<Row>()
        var n = 0
        for (line in text.take(MAX_CHARS).split('\n')) {
            if (n++ >= MAX_LINES) break
            if (line.length > 400) continue                 // a real line is under 150 characters: junk is skipped before it is split
            val c = line.trim().split(',')
            if (c.size < 5) continue
            val wall = num(c[0]); val el = num(c[1]); val uah = num(c[2]); val lvl = num(c[3]); val chg = num(c[4])
            if (wall == null || el == null || lvl == null || chg == null || lvl < 0 || lvl > 100 || wall < 0 || el < 0) continue
            val mode = if (c.size > 11) c[11].filter { it.isLetterOrDigit() || it == '-' || it == '_' }.take(12) else ""
            rows.add(Row(wall.toLong(), el.toLong(), uah?.toLong() ?: -1L, lvl, chg != 0.0, mode))
        }
        return rows
    }

    private fun sameBoot(a: Row, b: Row): Boolean {
        val d = b.el - a.el
        return d > 0 && abs((b.wall - a.wall) - d) <= BOOT_SKEW_MS
    }

    /**
     * Non-overlapping pairs (i, j) for one mode: line j is the first line at least 4 minutes after line i, at most 30 minutes
     * after it, and every line from i to j is the same boot, not charging and in that mode. Pairs where the level rose are left out.
     */
    fun pairs(rows: List<Row>, mode: String, sinceWall: Long? = null): List<LogPair> {
        val out = ArrayList<LogPair>()
        var i = 0
        val n = rows.size
        while (i < n - 1) {
            val a = rows[i]
            var ok = !a.chg && a.mode == mode
            var j = i + 1
            var dt = 0L
            while (ok && j < n) {
                val b = rows[j]
                if (b.chg || b.mode != mode || !sameBoot(rows[j - 1], b)) { ok = false; break }
                dt = b.wall - a.wall
                if (dt >= PAIR_MIN_MS) break
                j++
            }
            if (ok && j < n && dt >= PAIR_MIN_MS && dt <= PAIR_MAX_MS) {
                val drop = a.lvl - rows[j].lvl
                if (drop >= 0 && (sinceWall == null || rows[j].wall >= sinceWall)) out.add(LogPair(a.wall, rows[j].wall, dt, drop, i, j))
                i = j
            } else {
                i++
            }
        }
        return out
    }

    /** The wall time at which the present run began: going back while it is the same mode and boot, not charging, with no gap over three hours. */
    private fun runStart(rows: List<Row>, mode: String): Long? {
        var k = rows.size - 1
        if (k < 0 || rows[k].chg || rows[k].mode != mode) return null
        while (k > 0) {
            val a = rows[k - 1]
            val b = rows[k]
            if (a.chg || a.mode != mode || !sameBoot(a, b) || b.wall - a.wall > RUN_BREAK_MS) break
            k--
        }
        return rows[k].wall
    }

    private fun round(v: Double, d: Int): Double {
        val m = Math.pow(10.0, d.toDouble())
        return Math.round(v * m) / m
    }

    /**
     * null when nothing honest can be said; otherwise the forecast. mode and level default to the last line's. prev = the last
     * announcement, or null (then `say` is true).
     */
    fun forecast(text: String?, nowMs: Long, shiftEndMs: Long? = null, mode0: String? = null, level0: Double? = null, prev: Prev? = null): Result? {
        val rows = parseLog(text)
        if (rows.isEmpty()) return null
        val last = rows.last()
        val mode = mode0 ?: last.mode
        if (mode.isEmpty() || last.chg || last.mode != mode) return null
        if (nowMs - last.wall > LAST_MAX_AGE_MS || last.wall - nowMs > LAST_MAX_AGE_MS) return null
        val lvl = level0 ?: last.lvl
        if (!lvl.isFinite() || lvl < 0 || lvl > 100) return null
        val hist = pairs(rows, mode, nowMs - WINDOW_DAYS * DAY_MS)
        val total = hist.sumOf { it.dt }
        val days = hist.map { Math.floorDiv(it.w1, DAY_MS) }.toSet().size
        if (total < MIN_HOURS * HOUR_MS || hist.size < MIN_PAIRS || days < MIN_DAYS) return null
        var rate = hist.sumOf { it.drop } / (total / HOUR_MS)
        var src = "history"
        val start = runStart(rows, mode)
        if (start != null) {
            val today = hist.filter { it.w0 >= start }
            val tMs = today.sumOf { it.dt }
            val tDrop = today.sumOf { it.drop }
            if (tMs >= TODAY_MIN_MS && tDrop >= TODAY_MIN_DROP_PCT) { rate = tDrop / (tMs / HOUR_MS); src = "today" }
        }
        if (rate <= 0) return null
        val empty = (nowMs + lvl / rate * HOUR_MS).toLong()
        var endMs: Long? = null
        var atEnd: Double? = null
        var enough: Boolean? = null
        if (shiftEndMs != null && shiftEndMs > nowMs) {
            endMs = shiftEndMs
            atEnd = round(max(0.0, lvl - rate * (shiftEndMs - nowMs) / HOUR_MS), 1)
            enough = empty >= shiftEndMs
        }
        var say = true
        if (prev != null) {
            say = nowMs - prev.t >= REPEAT_GAP_MS && (abs(empty - prev.emptyMs) >= REPEAT_MOVE_MS || enough != prev.enough)
        }
        return Result(mode, src, round(rate, 2), hist.size, round(total / HOUR_MS, 1), lvl, empty, endMs, atEnd, enough, say)
    }
}
