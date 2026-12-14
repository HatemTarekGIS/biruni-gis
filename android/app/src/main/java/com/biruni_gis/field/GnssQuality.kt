package com.biruni_gis.field

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Satellite-status maths, without Android: which band a signal is on, how many satellites are really used and
 * visible (a satellite on two frequencies is listed twice by the phone), the C/N0 figures and the DOP.
 */
object GnssQuality {
    const val L1 = "L1"
    const val L5 = "L5"

    /** Nominal carrier frequencies (MHz) -> band name. L1 is also E1 and B1C; L5 is also E5a, B2a and NavIC L5. */
    private val BANDS = listOf(
        1575.42 to "L1", 1176.45 to "L5", 1227.60 to "L2", 1207.14 to "E5b", 1561.098 to "B1",
        1278.75 to "E6", 1191.795 to "E5", 2492.028 to "S",
    )

    /** The band of a carrier frequency in Hz; "" when it is unknown (0) or none of the known ones. */
    fun band(freqHz: Double): String {
        if (!(freqHz > 0.0)) return ""
        val mhz = freqHz / 1e6
        for ((nominal, name) in BANDS) if (abs(mhz - nominal) <= GnssTuning.BAND_TOL_MHZ) return name
        // GLONASS is FDMA: each satellite has its own channel around 1602 / 1246 / 1202 MHz
        if (mhz in 1597.0..1606.5) return "G1"
        if (mhz in 1242.0..1249.0) return "G2"
        return "X"
    }

    /** GnssStatus constellation number -> the letter used everywhere else (RINEX style). */
    fun consChar(type: Int): Char = when (type) {
        1 -> 'G'; 2 -> 'S'; 3 -> 'R'; 4 -> 'J'; 5 -> 'C'; 6 -> 'E'; 7 -> 'I'
        else -> 'U'
    }

    private fun median(v: List<Double>): Double {
        if (v.isEmpty()) return 0.0
        val s = v.sorted()
        val m = s.size / 2
        return if (s.size % 2 == 1) s[m] else (s[m - 1] + s[m]) / 2
    }

    data class Summary(
        val used: Int,
        val visible: Int,
        val l5: Int,
        val cnMed: Double,
        val cnTop4: Double,
        val strong: Int,                       // satellites with C/N0 >= GnssTuning.SKY_STRONG_CN0
        val cons: Map<Char, Int>,              // used satellites per constellation
    )

    private class Sat(val cons: Char, val svid: Int) {
        var used = false
        var best = 0.0
        var l5 = false
    }

    private fun group(sats: List<SatObs>): Collection<Sat> {
        val by = LinkedHashMap<String, Sat>()
        for (s in sats) {
            val k = "${s.cons}${s.svid}"
            val g = by.getOrPut(k) { Sat(s.cons, s.svid) }
            if (s.used) g.used = true
            if (s.cn0 > g.best) g.best = s.cn0.toDouble()
            if (s.cn0 > 0f && band(s.freqHz) == L5) g.l5 = true
        }
        return by.values
    }

    /** Used and visible satellites, de-duplicated by (constellation, svid). Visible = tracked (C/N0 > 0) or used. */
    fun summary(sats: List<SatObs>): Summary {
        val g = group(sats)
        val visible = g.filter { it.best > 0.0 || it.used }
        val used = visible.filter { it.used }
        val ref = (if (used.isNotEmpty()) used else visible).map { it.best }
        val top = visible.map { it.best }.sortedDescending().take(4)
        val cons = LinkedHashMap<Char, Int>()
        for (u in used) cons[u.cons] = (cons[u.cons] ?: 0) + 1
        return Summary(
            used = used.size, visible = visible.size, l5 = visible.count { it.l5 },
            cnMed = median(ref), cnTop4 = if (top.isEmpty()) 0.0 else top.sum() / top.size,
            strong = visible.count { it.best >= GnssTuning.SKY_STRONG_CN0 }, cons = cons,
        )
    }

    data class Dop(val h: Double, val p: Double, val v: Double)

    /**
     * HDOP, PDOP and VDOP from the azimuth and elevation of the satellites used in the fix (GnssStatus carries no
     * DOP). One clock unknown per constellation, as a multi-constellation receiver has (inter-system bias); with too
     * few satellites for that, one common clock. Null with fewer than 4 satellites or a degenerate geometry.
     */
    fun dop(sats: List<SatObs>): Dop? {
        val seen = HashSet<String>()
        val used = ArrayList<SatObs>()
        for (s in sats) if (s.used && seen.add("${s.cons}${s.svid}")) used.add(s)
        if (used.size < 4) return null
        val systems = used.map { it.cons }.distinct()
        val perSystem = used.size >= 3 + systems.size && systems.size > 1
        return solve(used, if (perSystem) systems else listOf(systems[0]), perSystem)
            ?: if (perSystem) solve(used, listOf(systems[0]), false) else null
    }

    private fun solve(used: List<SatObs>, systems: List<Char>, perSystem: Boolean): Dop? {
        val n = 3 + systems.size
        val g = Array(n) { DoubleArray(n) }
        for (s in used) {
            val el = Math.toRadians(s.elev.toDouble())
            val az = Math.toRadians(s.az.toDouble())
            val row = DoubleArray(n)
            row[0] = cos(el) * sin(az)      // east
            row[1] = cos(el) * cos(az)      // north
            row[2] = sin(el)                // up
            val ci = if (perSystem) systems.indexOf(s.cons) else 0
            row[3 + ci] = 1.0
            for (i in 0 until n) for (j in 0 until n) g[i][j] += row[i] * row[j]
        }
        val q = invert(g) ?: return null
        val h = q[0][0] + q[1][1]
        val v = q[2][2]
        if (h < 0 || v < 0 || h.isNaN() || v.isNaN()) return null
        return Dop(sqrt(h), sqrt(h + v), sqrt(v))
    }

    /** Gauss-Jordan inverse with partial pivoting; null when the matrix is (nearly) singular. */
    internal fun invert(m: Array<DoubleArray>): Array<DoubleArray>? {
        val n = m.size
        val a = Array(n) { i -> DoubleArray(2 * n) { j -> if (j < n) m[i][j] else if (j - n == i) 1.0 else 0.0 } }
        for (c in 0 until n) {
            var p = c
            for (r in c + 1 until n) if (abs(a[r][c]) > abs(a[p][c])) p = r
            if (abs(a[p][c]) < 1e-9) return null
            val t = a[c]; a[c] = a[p]; a[p] = t
            val d = a[c][c]
            for (j in 0 until 2 * n) a[c][j] /= d
            for (r in 0 until n) {
                if (r == c) continue
                val f = a[r][c]
                if (f == 0.0) continue
                for (j in 0 until 2 * n) a[r][j] -= f * a[c][j]
            }
        }
        return Array(n) { i -> DoubleArray(n) { j -> a[i][n + j] } }
    }
}
