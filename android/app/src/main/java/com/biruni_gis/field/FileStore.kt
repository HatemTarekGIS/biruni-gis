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
 * copy the share sheet reads) and a kept copy the worker can find again. Android 10+: Downloads/Biruni through
 * MediaStore, no permission. Android 8-9: the app's own Downloads folder, which only the app and the file manager see
 * (the page tells the worker so). Nothing here is ever sent anywhere by the app itself.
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

    /** Keeps a copy the worker can find. "downloads" (Downloads/Biruni) · "app" (the app's own folder) · "" (not saved). */
    fun save(ctx: Context, file: File, name: String): String {
        return try {
            if (Build.VERSION.SDK_INT >= 29) saveDownloads(ctx, file, name) else saveApp(ctx, file, name)
        } catch (e: Exception) {
            ""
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

    private fun saveApp(ctx: Context, file: File, name: String): String {
        val base = ctx.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: return ""
        val dir = File(base, FOLDER)
        if (!dir.exists() && !dir.mkdirs()) return ""
        val to = File(dir, name)
        return try {
            file.copyTo(to, overwrite = true)
            "app"
        } catch (e: Exception) {
            to.delete()
            ""
        }
    }

    /** The address the share sheet reads (FileProvider, read-only grant); the file must lie under cacheDir/export/. */
    fun uri(ctx: Context, file: File): Uri = FileProvider.getUriForFile(ctx, ctx.packageName + ".files", file)
}
