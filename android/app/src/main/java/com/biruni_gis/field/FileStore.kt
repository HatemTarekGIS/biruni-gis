package com.biruni_gis.field

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.annotation.RequiresApi
import androidx.core.content.FileProvider
import java.io.File

/**
 * Where a file the page sent lives (cap "file1"): a working copy in the app's cache (cacheDir/export/<x>/<name>, the
 * copy the share sheet reads) and a kept copy the worker can find again, within a quota (SaveQuota). Android 10+:
 * Downloads/Biruni through MediaStore, no permission. Android 8-9: the app's own private folder (filesDir/Biruni),
 * because the shared app folder there is readable by every app with storage access; those copies leave the phone only
 * through the share sheet. Nothing here is ever sent anywhere by the app itself.
 */
object FileStore {
    private const val DIR = "export"
    private const val FOLDER = "Biruni"

    /** One transfer's place: the file being written (part) and the name it takes when it is whole (file). */
    class Slot(val dir: File, val part: File, val file: File)

    private fun root(ctx: Context) = File(ctx.cacheDir, DIR)

    /** Makes the folder of transfer x. name must already be clean (FileXfer.cleanName). */
    fun open(ctx: Context, x: Int, name: String): Slot {
        val dir = File(root(ctx), x.toString())
        if (!dir.exists() && !dir.mkdirs()) throw java.io.IOException("mkdirs")
        return Slot(dir, File(dir, "$name.part"), File(dir, name))
    }

    /** Deletes what is older than 15 minutes (the newest touch of the folder or its files counts). */
    fun purge(ctx: Context, now: Long) {
        val dirs = root(ctx).listFiles() ?: return
        for (d in dirs) {
            val last = (d.listFiles()?.maxOfOrNull { it.lastModified() } ?: 0L).coerceAtLeast(d.lastModified())
            if (now - last > FileXfer.KEEP_MS) d.deleteRecursively()
        }
    }

    /** What the kept copy came to: where ("downloads" | "app" | ""), why not when it is "" and the reason is worth
     *  telling the page ("quota"), and notice: this was the first rescued photo copied to a place other apps can read
     *  (the app shows its one-time toast). */
    class Kept(val where: String, val why: String = "", val notice: Boolean = false)

    private const val PREFS = "biruni-files"

    /** Keeps a copy the worker can find, within the quota (SaveQuota). "downloads" (Downloads/Biruni, Android 10+) ·
     *  "app" (the app's own private folder, Android 8-9) · "" (not saved). front: the app was in front when the
     *  transfer began; a page that runs behind another app never makes a kept copy. */
    fun keep(ctx: Context, file: File, name: String, front: Boolean, now: Long): Kept {
        if (!front) return Kept("")
        val size = file.length()
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val day = SaveQuota.today(SaveQuota.Day(p.getLong("day", 0), p.getInt("files", 0), p.getLong("bytes", 0)), now)
        val total = try { keptBytes(ctx) } catch (e: Exception) { Long.MAX_VALUE / 4 }
        if (!SaveQuota.allows(day, now, size, total)) return Kept("", "quota")
        if (ctx.cacheDir.usableSpace < SaveQuota.needAtEnd(size)) return Kept("")      // re-checked: the room may have gone
        val where = try {
            if (Build.VERSION.SDK_INT >= 29) saveDownloads(ctx, file, name) else saveApp(ctx, file, name)
        } catch (e: Exception) {
            ""
        }
        if (where.isEmpty()) return Kept("")
        val d = SaveQuota.add(day, now, size)
        p.edit().putLong("day", d.day).putInt("files", d.files).putLong("bytes", d.bytes).apply()
        // Android 10+: a rescued photo in Downloads can be read by apps that hold media access; say so once
        val notice = where == "downloads" && name.endsWith(".jpg", ignoreCase = true) && !p.getBoolean("noticeJpg", false)
        if (notice) p.edit().putBoolean("noticeJpg", true).apply()
        return Kept(where, "", notice)
    }

    /** What the app already keeps: the rows it owns in Downloads/Biruni (Android 10+), or its private folder. */
    private fun keptBytes(ctx: Context): Long {
        if (Build.VERSION.SDK_INT < 29) return dirSize(File(ctx.filesDir, FOLDER))
        var sum = 0L
        ctx.contentResolver.query(MediaStore.Downloads.EXTERNAL_CONTENT_URI, arrayOf(MediaStore.MediaColumns.SIZE),
            MediaStore.MediaColumns.RELATIVE_PATH + " LIKE ?", arrayOf(Environment.DIRECTORY_DOWNLOADS + "/" + FOLDER + "%"),
            null)?.use { c -> while (c.moveToNext()) sum += c.getLong(0).coerceAtLeast(0) }
        return sum
    }

    private fun dirSize(d: File): Long = d.listFiles()?.sumOf { if (it.isFile) it.length() else 0L } ?: 0L

    /** At start: a row of ours in Downloads/Biruni that was never finished (a copy cut short) and is over an hour old
     *  goes. Finished copies are never deleted by the app. Only rows the app owns are visible to it. */
    @Suppress("DEPRECATION")
    fun cleanPending(ctx: Context, now: Long) {
        if (Build.VERSION.SDK_INT < 29) return
        try {
            val res = ctx.contentResolver
            val base = MediaStore.Downloads.EXTERNAL_CONTENT_URI
            val sel = MediaStore.MediaColumns.IS_PENDING + " = 1 AND " + MediaStore.MediaColumns.RELATIVE_PATH + " LIKE ?"
            val args = arrayOf(Environment.DIRECTORY_DOWNLOADS + "/" + FOLDER + "%")
            val proj = arrayOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.DATE_ADDED)
            val c = if (Build.VERSION.SDK_INT >= 30) {
                val q = android.os.Bundle().apply {
                    putString(android.content.ContentResolver.QUERY_ARG_SQL_SELECTION, sel)
                    putStringArray(android.content.ContentResolver.QUERY_ARG_SQL_SELECTION_ARGS, args)
                    putInt(MediaStore.QUERY_ARG_MATCH_PENDING, MediaStore.MATCH_INCLUDE)
                }
                res.query(base, proj, q, null)
            } else {
                res.query(MediaStore.setIncludePending(base), proj, sel, args, null)
            }
            val old = ArrayList<Long>()
            c?.use { while (it.moveToNext()) if (SaveQuota.stalePending(it.getLong(1) * 1000, now)) old.add(it.getLong(0)) }
            for (id in old) {
                try { res.delete(android.content.ContentUris.withAppendedId(base, id), null, null) } catch (e: Exception) {}
            }
        } catch (e: Exception) {
            // nothing to clean, or the phone refuses the question
        }
    }

    @RequiresApi(29)
    private fun saveDownloads(ctx: Context, file: File, name: String): String {
        val res = ctx.contentResolver
        val v = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, FileXfer.mimeOf(name))
            put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/" + FOLDER)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = res.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v) ?: return ""
        try {
            val out = res.openOutputStream(uri) ?: throw java.io.IOException("open")
            out.use { o -> file.inputStream().use { it.copyTo(o) } }
            res.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
            return "downloads"
        } catch (e: Exception) {
            try { res.delete(uri, null, null) } catch (e2: Exception) {}     // no half file is left in Downloads
            return ""
        }
    }

    /** Android 8-9: the app's own private folder (no other app can read it); a name already there is never replaced. */
    private fun saveApp(ctx: Context, file: File, name: String): String {
        val dir = File(ctx.filesDir, FOLDER)
        if (!dir.exists() && !dir.mkdirs()) return ""
        val to = File(dir, SaveQuota.freeName(name) { File(dir, it).exists() })
        return try {
            file.copyTo(to, overwrite = false)
            "app"
        } catch (e: Exception) {
            to.delete()
            ""
        }
    }

    /** The address the share sheet reads (FileProvider, read-only grant); the file must lie under cacheDir/export/. */
    fun uri(ctx: Context, file: File): Uri = FileProvider.getUriForFile(ctx, ctx.packageName + ".files", file)
}
