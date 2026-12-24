package com.biruni_gis.field

import android.annotation.SuppressLint
import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.os.SystemClock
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
 * The rules are QueueCore's; one queue for the whole app (of), because what waits in memory belongs to all who use it.
 */
class FixQueue private constructor(ctx: Context) : RowStore {
    data class Row(val i: Long, val k: Int, val t: Long, val sh: String, val body: JSONObject)

    private val core = QueueCore(Db(ctx), KeystoreSealer(), { SystemClock.elapsedRealtime() }, { System.currentTimeMillis() })

    /** Never throws: an item that cannot be stored now waits in memory. */
    fun add(rt: String, sh: String, item: JSONObject): Long = core.add(rt, sh, item)

    override fun drain(rt: String, after: Long, max: Int): List<Row> = core.drain(rt, after, max)

    override fun ack(rt: String, upto: Long): Int = core.ack(rt, upto)

    override fun count(rt: String): Long = core.count(rt)

    /** Rows kept on the phone that its key cannot open: they are not sent, and not counted as waiting. */
    fun held(rt: String): Long = core.held(rt)

    private class Db(ctx: Context) : SQLiteOpenHelper(ctx, "queue.db", null, 1), QueueTable {
        override fun onCreate(db: SQLiteDatabase) {
            db.execSQL("CREATE TABLE q(i INTEGER PRIMARY KEY AUTOINCREMENT, rt TEXT NOT NULL, sh TEXT NOT NULL, " +
                "k INTEGER NOT NULL, t INTEGER NOT NULL, body BLOB NOT NULL)")
            db.execSQL("CREATE INDEX q_rt ON q(rt, i)")
        }

        override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {}

        /** The held rows' ids are in a table of their own, made when the first row is held: an installed app's queue needs no new
         *  version for it, and opening the queue on a full phone writes nothing. */
        private var hasHeld = false
        private val notHeld get() = if (hasHeld) "i NOT IN (SELECT i FROM held)" else "1"
        private val isHeld get() = if (hasHeld) "i IN (SELECT i FROM held)" else "0"

        override fun onOpen(db: SQLiteDatabase) {
            hasHeld = db.rawQuery("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'held'", null).use { it.moveToFirst() }
        }

        /** Asked for before a statement is put together (it comes first in every call): opening it is what tells hasHeld. */
        private val db: SQLiteDatabase get() = writableDatabase

        override fun insert(rt: String, sh: String, k: Int, t: Long, body: ByteArray): Long =
            db.insert("q", null, ContentValues().apply { put("rt", rt); put("sh", sh); put("k", k); put("t", t); put("body", body) })

        private fun raws(c: Cursor): List<QueueTable.Raw> = c.use {
            val out = ArrayList<QueueTable.Raw>()
            while (it.moveToNext()) out.add(QueueTable.Raw(it.getLong(0), it.getString(1), it.getInt(2), it.getLong(3), it.getString(4), it.getBlob(5)))
            out
        }

        override fun rows(rt: String, after: Long, max: Int) = raws(db.rawQuery("SELECT i, rt, k, t, sh, body FROM q " +
            "WHERE rt = ? AND i > ? AND $notHeld ORDER BY i LIMIT ?", arrayOf(rt, after.toString(), max.toString())))

        override fun heldRows(max: Int) = raws(db.rawQuery("SELECT i, rt, k, t, sh, body FROM q " +
            "WHERE $isHeld ORDER BY i LIMIT ?", arrayOf(max.toString())))

        override fun hold(i: Long) {
            val d = db
            if (!hasHeld) { d.execSQL("CREATE TABLE IF NOT EXISTS held(i INTEGER PRIMARY KEY)"); hasHeld = true }
            d.execSQL("INSERT OR IGNORE INTO held(i) VALUES(?)", arrayOf<Any>(i))
        }

        override fun requeue(i: Long) {
            val d = db
            d.beginTransaction()
            try {
                d.execSQL("INSERT INTO q(rt, sh, k, t, body) SELECT rt, sh, k, t, body FROM q WHERE i = ?", arrayOf<Any>(i))
                d.execSQL("DELETE FROM q WHERE i = ?", arrayOf<Any>(i))
                d.execSQL("DELETE FROM held WHERE i = ?", arrayOf<Any>(i))
                d.setTransactionSuccessful()
            } finally {
                d.endTransaction()
            }
        }

        override fun ack(rt: String, upto: Long): Int =
            db.delete("q", "rt = ? AND i <= ? AND $notHeld", arrayOf(rt, upto.toString()))

        private fun number(d: SQLiteDatabase, sql: String, args: Array<String>): Long =
            d.rawQuery(sql, args).use { c -> if (c.moveToFirst()) c.getLong(0) else 0L }

        override fun count(rt: String) = number(db, "SELECT COUNT(*) FROM q WHERE rt = ? AND $notHeld", arrayOf(rt))

        override fun heldCount(rt: String) = number(db, "SELECT COUNT(*) FROM q WHERE rt = ? AND $isHeld", arrayOf(rt))

        override fun isEmpty() = number(db, "SELECT EXISTS(SELECT 1 FROM q)", emptyArray()) == 0L

        override fun prune(nowMs: Long) {
            val d = db
            d.delete("q", "t < ?", arrayOf((nowMs - KEEP_MS).toString()))
            d.execSQL("DELETE FROM q WHERE i <= (SELECT MAX(i) FROM q) - $MAX_ROWS")
            if (hasHeld) d.execSQL("DELETE FROM held WHERE i NOT IN (SELECT i FROM q)")
        }
    }

    companion object {
        const val KEEP_MS = 10 * 86_400_000L
        const val MAX_ROWS = 100_000

        @SuppressLint("StaticFieldLeak")          // the application's context: it lives as long as the process
        @Volatile private var one: FixQueue? = null

        fun of(ctx: Context): FixQueue = one ?: synchronized(this) {
            one ?: FixQueue(ctx.applicationContext).also { one = it }
        }
    }
}
