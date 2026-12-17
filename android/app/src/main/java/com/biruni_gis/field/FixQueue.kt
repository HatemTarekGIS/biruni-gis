package com.biruni_gis.field

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONObject

/** What the native sender needs from the queue (a plain interface so the sender is tested without a database). */
interface RowStore {
    fun drain(rt: String, after: Long, max: Int): List<FixQueue.Row>
    fun ack(rt: String, upto: Long): Int
    fun count(rt: String): Long
}

/**
 * The shift's items, kept on the phone until the page has relayed them and the office has them (ack).
 * Each body is sealed with a Keystore key. Old rows go after 10 days, and the oldest beyond 100,000 rows.
 */
class FixQueue(ctx: Context, private val sealer: Sealer = KeystoreSealer()) :
    SQLiteOpenHelper(ctx, "queue.db", null, 1), RowStore {

    data class Row(val i: Long, val k: Int, val t: Long, val sh: String, val body: JSONObject)

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE q(i INTEGER PRIMARY KEY AUTOINCREMENT, rt TEXT NOT NULL, sh TEXT NOT NULL, " +
            "k INTEGER NOT NULL, t INTEGER NOT NULL, body BLOB NOT NULL)")
        db.execSQL("CREATE INDEX q_rt ON q(rt, i)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {}

    @Synchronized
    fun add(rt: String, sh: String, item: JSONObject): Long {
        val cv = ContentValues().apply {
            put("rt", rt); put("sh", sh); put("k", Items.kind(item)); put("t", item.optLong("t"))
            put("body", sealer.seal(item.toString().toByteArray(Charsets.UTF_8)))
        }
        val id = writableDatabase.insert("q", null, cv)
        if (id % 500 == 0L) prune(System.currentTimeMillis())
        return id
    }

    /** Up to `max` items of this room after id `after`, oldest first (a row that cannot be opened is dropped). */
    @Synchronized
    override fun drain(rt: String, after: Long, max: Int): List<Row> {
        val out = ArrayList<Row>()
        val bad = ArrayList<Long>()
        readableDatabase.rawQuery("SELECT i, k, t, sh, body FROM q WHERE rt = ? AND i > ? ORDER BY i LIMIT ?",
            arrayOf(rt, after.toString(), max.coerceIn(1, 500).toString())).use { c ->
            while (c.moveToNext()) {
                val plain = sealer.open(c.getBlob(4))
                val body = try { plain?.let { JSONObject(String(it, Charsets.UTF_8)) } } catch (e: Exception) { null }
                if (body == null) bad.add(c.getLong(0))
                else out.add(Row(c.getLong(0), c.getInt(1), c.getLong(2), c.getString(3), body))
            }
        }
        for (b in bad) writableDatabase.delete("q", "i = ?", arrayOf(b.toString()))
        return out
    }

    /** The office has everything up to `upto`: delete it. */
    @Synchronized
    override fun ack(rt: String, upto: Long): Int = writableDatabase.delete("q", "rt = ? AND i <= ?", arrayOf(rt, upto.toString()))

    @Synchronized
    override fun count(rt: String): Long =
        readableDatabase.rawQuery("SELECT COUNT(*) FROM q WHERE rt = ?", arrayOf(rt)).use { c ->
            if (c.moveToFirst()) c.getLong(0) else 0L
        }

    @Synchronized
    fun prune(nowMs: Long) {
        val db = writableDatabase
        db.delete("q", "t < ?", arrayOf((nowMs - KEEP_MS).toString()))
        db.execSQL("DELETE FROM q WHERE i <= (SELECT MAX(i) FROM q) - $MAX_ROWS")
    }

    companion object {
        const val KEEP_MS = 10 * 86_400_000L
        const val MAX_ROWS = 100_000
    }
}
