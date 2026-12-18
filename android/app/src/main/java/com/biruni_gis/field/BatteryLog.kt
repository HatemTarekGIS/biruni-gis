package com.biruni_gis.field

import java.io.File
import java.io.RandomAccessFile

/**
 * Our own battery measurement: one CSV line at each state change and every 10 minutes while the phone is awake (every
 * 2 minutes while the walk recorder runs, why = "rec"). A capped private file (2 MB; the older half goes when it is
 * full). No coordinates, no names: only charge, level, charging, the policy's state and the counters. The page asks for
 * it with the bridge op `batteryLog` (app in front only).
 *
 * Columns: the first eleven are the original ones; `mode,steps,sens_s,wl_s,gps_on,rej,screen` were added in 0.6.0
 * (-1 = not measured, never a guess). A file with the old header is never mixed with new lines: at the first append it is
 * renamed to `<name>.v1` (then `.v2`, `.v3`; the oldest rotated copy is replaced when all three exist) and a new file
 * with the new header is started. A rotated file is kept under the same cap. Reading accepts both widths ([parse]).
 */
class BatteryLog(private val file: File, private val cap: Long = CAP) {
    @Volatile private var ready = false

    @Synchronized
    fun append(line: String) {
        try {
            val l = line.replace('\n', ' ').replace('\r', ' ')
            if (!ready && !prepare()) return
            if (!file.exists() || file.length() == 0L) file.writeText(HEADER + "\n", Charsets.UTF_8)
            if (file.length() + l.length + 1 > cap) trimFile(file, cap)
            file.appendText(l + "\n", Charsets.UTF_8)
        } catch (e: Exception) {
            // a full or unwritable disk must not stop the shift
        }
    }

    /** Makes sure the file we append to has the current header: a missing or empty file gets one, an old one is rotated away. */
    private fun prepare(): Boolean {
        if (!file.exists() || file.length() == 0L) {
            file.writeText(HEADER + "\n", Charsets.UTF_8)
            ready = true
            return true
        }
        if (firstLine(file) == HEADER) {
            ready = true
            return true
        }
        if (!rotate()) return false              // never mix: if the old file cannot be moved, nothing is appended
        file.writeText(HEADER + "\n", Charsets.UTF_8)
        ready = true
        return true
    }

    /** Renames the file to the first free `.vN` (N = 1..3; all taken: .v1 is replaced), under the same cap. */
    private fun rotate(): Boolean {
        var to: File? = null
        for (n in 1..ROTATED) {
            val c = File(file.path + ".v" + n)
            if (!c.exists()) { to = c; break }
        }
        if (to == null) {
            to = File(file.path + ".v1")
            to.delete()
        }
        var moved = file.renameTo(to)
        if (!moved) {
            moved = try { file.copyTo(to, overwrite = true); file.delete() } catch (e: Exception) { false }
        }
        if (moved) try { if (to.length() > cap) trimFile(to, cap) } catch (e: Exception) {}
        return moved
    }

    /** The whole current log as text ("" when there is none). A file that still has the old header is returned as it is. */
    @Synchronized
    fun text(): String = try { if (file.exists()) file.readText(Charsets.UTF_8) else "" } catch (e: Exception) { "" }

    /** The rotated (old-header) files, oldest name first; for whoever wants to read them. */
    @Synchronized
    fun rotated(): List<File> = (1..ROTATED).map { File(file.path + ".v" + it) }.filter { it.isFile }

    @Synchronized
    fun clear() {
        try { file.delete() } catch (e: Exception) {}
        ready = false
    }

    companion object {
        const val CAP = 2L * 1024 * 1024
        const val ROTATED = 3
        const val HEADER_OLD = "wall_ms,elapsed_ms,charge_uah,level_pct,charging,state,gps_s,fixes,flushes,wakeups,why"
        const val HEADER = HEADER_OLD + ",mode,steps,sens_s,wl_s,gps_on,rej,screen"
        const val COLS_OLD = 11
        const val COLS = 18

        /**
         * why: a short word (state, tick, start, end, rec ...). charge: BatteryManager's charge counter in microampere-hours,
         * -1 = unknown. The last seven arguments are the walk columns; -1 (or "" for mode) = not measured.
         * gpsOn: 1/0, -1 unknown. screen: 1 on, 0 off, -1 unknown.
         */
        fun line(wall: Long, elapsed: Long, chargeUah: Long, levelPct: Int, charging: Boolean, state: String,
                 gpsMs: Long, fixes: Long, flushes: Long, wakeups: Long, why: String,
                 mode: String = "", steps: Long = -1, sensS: Long = -1, wlS: Long = -1, gpsOn: Int = -1, rej: Long = -1,
                 screen: Int = -1): String =
            "$wall,$elapsed,$chargeUah,$levelPct,${if (charging) 1 else 0},${word(state)}," +
                "${gpsMs / 1000},$fixes,$flushes,$wakeups,${why.filter { it.isLetterOrDigit() || it == '-' || it == '_' }.take(16)}," +
                "${word(mode).take(8)},$steps,$sensS,$wlS,$gpsOn,$rej,$screen"

        private fun word(s: String) = s.filter { it.isLetterOrDigit() }

        /** One parsed line. The walk columns of an old 11-column line are -1 / "". */
        data class Row(val wallMs: Long, val elapsedMs: Long, val chargeUah: Long, val levelPct: Int, val charging: Boolean,
                       val state: String, val gpsS: Long, val fixes: Long, val flushes: Long, val wakeups: Long, val why: String,
                       val mode: String = "", val steps: Long = -1, val sensS: Long = -1, val wlS: Long = -1,
                       val gpsOn: Int = -1, val rej: Long = -1, val screen: Int = -1)

        /** Reads a log of either width. Headers, blank, short, long or non-numeric lines are skipped, never an error. */
        fun parse(text: String): List<Row> {
            val out = ArrayList<Row>()
            for (raw in text.lineSequence()) {
                if (raw.isEmpty() || raw.startsWith("wall_ms")) continue
                val p = raw.split(',')
                if (p.size != COLS_OLD && p.size != COLS) continue
                val n = LongArray(11) { Long.MIN_VALUE }
                var ok = true
                for (i in intArrayOf(0, 1, 2, 3, 4, 6, 7, 8, 9)) {
                    n[i] = p[i].toLongOrNull() ?: run { ok = false; Long.MIN_VALUE }
                }
                if (!ok) continue
                val tail = LongArray(5) { -1 }
                if (p.size == COLS) {
                    for (i in 0 until 5) tail[i] = p[12 + i].toLongOrNull() ?: run { ok = false; -1L }
                    if (!ok) continue
                }
                val screen = if (p.size == COLS) p[17].toIntOrNull() ?: continue else -1
                out.add(Row(n[0], n[1], n[2], n[3].toInt(), n[4] == 1L, p[5], n[6], n[7], n[8], n[9], p[10],
                    if (p.size == COLS) p[11] else "", tail[0], tail[1], tail[2], tail[3].toInt(), tail[4], screen))
            }
            return out
        }

        private fun firstLine(f: File): String {
            return try {
                RandomAccessFile(f, "r").use { r ->
                    val b = ByteArray(minOf(512L, r.length()).toInt())
                    r.readFully(b)
                    val s = String(b, Charsets.UTF_8)
                    s.substringBefore('\n').trimEnd('\r')
                }
            } catch (e: Exception) { "" }
        }

        /** Drops the older half of a file that is full, keeping its own first (header) line and whole lines only. */
        private fun trimFile(f: File, cap: Long) {
            val b = f.readBytes()
            val nl = b.indexOf('\n'.code.toByte())
            val head = if (nl >= 0) b.copyOfRange(0, nl + 1) else ByteArray(0)
            var cut = b.size - (cap / 2).toInt()
            if (cut < head.size) cut = head.size
            while (cut < b.size && b[cut] != '\n'.code.toByte()) cut++
            cut++
            val keep = if (cut < b.size) b.copyOfRange(cut, b.size) else ByteArray(0)
            f.writeBytes(head + keep)
        }
    }
}
