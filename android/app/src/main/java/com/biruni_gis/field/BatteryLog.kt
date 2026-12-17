package com.biruni_gis.field

import java.io.File

/**
 * Our own battery measurement: one CSV line at each state change and every 10 minutes while the phone is awake. A capped
 * private file (2 MB; the older half goes when it is full). No coordinates, no names: only charge, level, charging, the
 * policy's state and the counters. The page asks for it with the bridge op `batteryLog` (app in front only).
 */
class BatteryLog(private val file: File, private val cap: Long = CAP) {
    @Synchronized
    fun append(line: String) {
        try {
            val l = line.replace('\n', ' ').replace('\r', ' ')
            if (!file.exists() || file.length() == 0L) file.writeText(HEADER + "\n", Charsets.UTF_8)
            if (file.length() + l.length + 1 > cap) trim()
            file.appendText(l + "\n", Charsets.UTF_8)
        } catch (e: Exception) {
            // a full or unwritable disk must not stop the shift
        }
    }

    private fun trim() {
        val b = file.readBytes()
        var cut = b.size - (cap / 2).toInt()
        if (cut < 0) cut = 0
        while (cut < b.size && b[cut] != '\n'.code.toByte()) cut++
        cut++
        val keep = if (cut < b.size) b.copyOfRange(cut, b.size) else ByteArray(0)
        file.writeBytes((HEADER + "\n").toByteArray(Charsets.UTF_8) + keep)
    }

    /** The whole log as text ("" when there is none). */
    @Synchronized
    fun text(): String = try { if (file.exists()) file.readText(Charsets.UTF_8) else "" } catch (e: Exception) { "" }

    @Synchronized
    fun clear() { try { file.delete() } catch (e: Exception) {} }

    companion object {
        const val CAP = 2L * 1024 * 1024
        const val HEADER = "wall_ms,elapsed_ms,charge_uah,level_pct,charging,state,gps_s,fixes,flushes,wakeups,why"

        /** why: a short word (state, tick, start, end ...). charge: BatteryManager's charge counter in microampere-hours, -1 = unknown. */
        fun line(wall: Long, elapsed: Long, chargeUah: Long, levelPct: Int, charging: Boolean, state: String,
                 gpsMs: Long, fixes: Long, flushes: Long, wakeups: Long, why: String): String =
            "$wall,$elapsed,$chargeUah,$levelPct,${if (charging) 1 else 0},${state.filter { it.isLetterOrDigit() }}," +
                "${gpsMs / 1000},$fixes,$flushes,$wakeups,${why.filter { it.isLetterOrDigit() || it == '-' || it == '_' }.take(16)}"
    }
}
