package com.biruni_gis.field

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.annotation.RequiresApi
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** The rules of the worker's own copy of a photo, without Android in them so they run in plain unit tests. */
object PhotoRules {
    const val KEEP_FREE = 300L * 1024 * 1024      // the copy never takes the phone's last space: sending needs it

    fun room(free: Long, size: Long): Boolean = size > 0 && free - size >= KEEP_FREE

    /** The name until the page gives the one the office uses. */
    fun firstName(now: Long): String = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date(now)) + ".jpg"

    /** Only a plain .jpg name of the page is taken; null = keep the first name. */
    fun pageName(raw: String): String? = FileXfer.cleanName(raw)?.takeIf { it.endsWith(".jpg") }
}

/**
 * The worker's own plain copy of every photo (cap "gal1"): the camera's original file, saved in Pictures/Biruni as soon
 * as the camera returns, before the page sees it. It is the worker's: the app never reads, sends or deletes it again.
 * On by default; the page's switch turns it off (kept in the app).
 */
object PhotoCopy {
    private const val PREFS = "biruni-files"
    private const val KEY = "photoCopy"
    private const val ALBUM = "Biruni"

    /** uri: Android 10+ · file: Android 8-9 · why: "" | "off" | "space" | "perm" | "io" (nothing was saved). */
    class Copy(val uri: Uri? = null, val file: File? = null, val why: String = "") {
        val saved get() = uri != null || file != null
    }

    fun on(ctx: Context): Boolean = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(KEY, true)

    fun set(ctx: Context, on: Boolean) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(KEY, on).apply()

    /** Runs on a worker thread. */
    fun save(ctx: Context, shot: File, now: Long, mayWrite: Boolean): Copy {
        if (!on(ctx)) return Copy(why = "off")
        if (!PhotoRules.room(ctx.cacheDir.usableSpace, shot.length())) return Copy(why = "space")
        return try {
            if (Build.VERSION.SDK_INT >= 29) saveMedia(ctx, shot, PhotoRules.firstName(now))
            else if (!mayWrite) Copy(why = "perm")
            else savePublic(ctx, shot, PhotoRules.firstName(now))
        } catch (e: Exception) {
            Copy(why = "io")
        }
    }

    @RequiresApi(29)
    private fun saveMedia(ctx: Context, shot: File, name: String): Copy {
        val res = ctx.contentResolver
        val v = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "image/jpeg")
            put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/" + ALBUM)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = res.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v) ?: return Copy(why = "io")
        return try {
            val out = res.openOutputStream(uri) ?: throw java.io.IOException("open")
            out.use { o -> shot.inputStream().use { it.copyTo(o) } }
            res.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
            Copy(uri = uri)
        } catch (e: Exception) {
            try { res.delete(uri, null, null) } catch (e2: Exception) {}      // no half photo is left in the gallery
            Copy(why = "io")
        }
    }

    /** Android 8-9, with the storage permission. */
    @Suppress("DEPRECATION")
    private fun savePublic(ctx: Context, shot: File, name: String): Copy {
        val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES), ALBUM)
        if (!dir.exists() && !dir.mkdirs()) return Copy(why = "io")
        val to = File(dir, SaveQuota.freeName(name) { File(dir, it).exists() })
        return try {
            shot.copyTo(to, overwrite = false)
            MediaScannerConnection.scanFile(ctx, arrayOf(to.path), arrayOf("image/jpeg"), null)
            Copy(file = to)
        } catch (e: Exception) {
            to.delete()
            Copy(why = "io")
        }
    }

    /** Gives the copy the name the office uses for the photo. A copy that keeps its first name is still a good copy. */
    fun rename(ctx: Context, c: Copy, raw: String) {
        val name = PhotoRules.pageName(raw) ?: return
        try {
            if (c.uri != null) {
                ctx.contentResolver.update(c.uri, ContentValues().apply { put(MediaStore.MediaColumns.DISPLAY_NAME, name) }, null, null)
            } else if (c.file != null) {
                val to = File(c.file.parentFile, SaveQuota.freeName(name) { File(c.file.parentFile, it).exists() })
                if (c.file.renameTo(to)) MediaScannerConnection.scanFile(ctx, arrayOf(c.file.path, to.path), null, null)
            }
        } catch (e: Exception) {
            // the first name stays
        }
    }
}
