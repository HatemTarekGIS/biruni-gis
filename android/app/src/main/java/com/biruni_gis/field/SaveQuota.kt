package com.biruni_gis.field

/**
 * How much the app may keep in the phone's Downloads/Biruni folder (the copy of a file the page sent), without Android
 * in it so it runs in plain unit tests. A page cannot fill the phone: per UTC day at most MAX_DAY_FILES files and
 * MAX_DAY_BYTES saved, and at most MAX_TOTAL_BYTES in the folder in all. A file over the quota is still whole and
 * shareable; only the kept copy is not made (fileEnd answers saved:false, why:"quota"). The app never deletes a
 * finished copy by itself.
 */
object SaveQuota {
    const val MAX_DAY_FILES = 32
    const val MAX_DAY_BYTES = 2L * 1024 * 1024 * 1024
    const val MAX_TOTAL_BYTES = 6L * 1024 * 1024 * 1024
    const val PENDING_MAX_AGE_MS = 3_600_000L     // an unfinished row of ours older than this is deleted at start
    private const val DAY_MS = 86_400_000L

    /** What was saved on one UTC day (day = epoch ms / 86 400 000). */
    data class Day(val day: Long, val files: Int, val bytes: Long)

    fun dayOf(now: Long): Long = Math.floorDiv(now, DAY_MS)

    /** The counters as they stand today: a counter from another day starts again from zero. */
    fun today(d: Day, now: Long): Day = if (d.day == dayOf(now)) d else Day(dayOf(now), 0, 0)

    /** totalBytes: what the folder holds now. A size below 1 is never kept. */
    fun allows(d: Day, now: Long, size: Long, totalBytes: Long): Boolean {
        if (size < 1) return false
        val t = today(d, now)
        return t.files < MAX_DAY_FILES && t.bytes + size <= MAX_DAY_BYTES && totalBytes.coerceAtLeast(0) + size <= MAX_TOTAL_BYTES
    }

    fun add(d: Day, now: Long, size: Long): Day {
        val t = today(d, now)
        return Day(t.day, t.files + 1, t.bytes + size.coerceAtLeast(0))
    }

    /** Free space needed for the kept copy at the end of a transfer (the cache copy already exists). */
    fun needAtEnd(size: Long): Long = size + 8L * 1024 * 1024

    /** A row of ours stuck as pending (a copy that never finished) and older than an hour. */
    fun stalePending(addedMs: Long, now: Long): Boolean = now - addedMs > PENDING_MAX_AGE_MS

    /** name, else name-2.ext, name-3.ext ... : the first that does not exist (a kept copy never replaces another). */
    fun freeName(name: String, exists: (String) -> Boolean): String {
        if (!exists(name)) return name
        val dot = name.lastIndexOf('.')
        val stem = if (dot > 0) name.substring(0, dot) else name
        val ext = if (dot > 0) name.substring(dot) else ""
        var n = 2
        while (n < 10_000) {
            val c = "$stem-$n$ext"
            if (!exists(c)) return c
            n++
        }
        return "$stem-${System.nanoTime()}$ext"
    }
}
