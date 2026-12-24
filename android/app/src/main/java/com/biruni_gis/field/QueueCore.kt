package com.biruni_gis.field

import org.json.JSONObject

/** The queue's table: only what QueueCore needs of the database (a plain interface, so the rules are tested on the JVM). */
interface QueueTable {
    class Raw(val i: Long, val rt: String, val k: Int, val t: Long, val sh: String, val body: ByteArray)

    /** The new row's id, or -1 when the database refused it (a full disk). */
    fun insert(rt: String, sh: String, k: Int, t: Long, body: ByteArray): Long
    /** Rows of the room after id `after`, oldest first, without the held ones. */
    fun rows(rt: String, after: Long, max: Int): List<Raw>
    fun heldRows(max: Int): List<Raw>
    /** The row stays, but it is neither handed out nor removed by an acknowledgement. */
    fun hold(i: Long)
    /** A held row goes to the end of the queue under a new id: the office takes an id it has passed for one it already has. */
    fun requeue(i: Long)
    /** Removes the room's rows up to `upto`, except the held ones. */
    fun ack(rt: String, upto: Long): Int
    fun count(rt: String): Long
    fun heldCount(rt: String): Long
    fun isEmpty(): Boolean
    fun prune(nowMs: Long)
}

/**
 * The rules of the shift's queue. Nothing that was recorded is dropped because the phone's Keystore failed:
 *  - an item that cannot be sealed or stored now waits in memory, in its order, and is stored at the next chance
 *  - when the key cannot be used now, handing out stops at that row; everything stays and is tried again
 *  - a row this key did not seal (or a damaged one) is held: kept, not sent, not counted as waiting, not removed by an
 *    acknowledgement of later rows, looked at again at the next start of the app, and it goes with the 10-day rule like any row
 *  - a new key is made only when no row needs the old one, or when it has been gone for ten minutes
 */
class QueueCore(private val table: QueueTable, private val sealer: Sealer, private val mono: () -> Long, private val wall: () -> Long) {
    private class Item(val rt: String, val sh: String, val k: Int, val t: Long, val text: String)

    private val unsaved = ArrayDeque<Item>()
    private var missingAt = -1L
    private var heldTried = false

    /** The stored row's id, or -1 while the item waits in memory. */
    @Synchronized
    fun add(rt: String, sh: String, item: JSONObject): Long {
        unsaved.addLast(Item(rt, sh, Items.kind(item), item.optLong("t"), item.toString()))
        while (unsaved.size > MAX_UNSAVED) unsaved.removeFirst()
        return store()
    }

    private fun store(): Long {
        var id = -1L
        while (true) {
            val x = unsaved.firstOrNull() ?: return id
            id = try { table.insert(x.rt, x.sh, x.k, x.t, seal(x.text)) } catch (e: Exception) { -1L }
            if (id < 0) return -1L
            unsaved.removeFirst()
            if (id % 500 == 0L) table.prune(wall())
        }
    }

    private fun seal(text: String): ByteArray {
        val b = text.toByteArray(Charsets.UTF_8)
        val s = try {
            sealer.seal(b, false)
        } catch (e: KeyMissing) {
            val now = mono()
            if (missingAt < 0) missingAt = now
            if (!table.isEmpty() && now - missingAt < KEY_GONE_MS) throw e
            sealer.seal(b, true)
        }
        missingAt = -1
        return s
    }

    /** The key itself works now: a row that failed all the same is the row's own trouble. */
    private fun keyWorks(): Boolean = try {
        sealer.open(sealer.seal(byteArrayOf(1), false)) != null
    } catch (e: Exception) {
        false
    }

    private fun read(r: QueueTable.Raw): JSONObject? {
        val plain = try {
            sealer.open(r.body)
        } catch (e: KeyUnavailable) {
            if (!keyWorks()) throw e
            null
        } ?: return null
        return try { JSONObject(String(plain, Charsets.UTF_8)) } catch (e: Exception) { null }
    }

    /** Up to `max` items of this room after id `after`, oldest first. */
    @Synchronized
    fun drain(rt: String, after: Long, max: Int): List<FixQueue.Row> {
        store()
        val out = ArrayList<FixQueue.Row>()
        try {
            retryHeld()
            var rounds = 0
            while (out.isEmpty() && rounds++ < 3) {         // a page of held rows only: look behind it
                val rows = table.rows(rt, after, max.coerceIn(1, 500))
                if (rows.isEmpty()) break
                for (r in rows) {
                    val body = read(r)
                    if (body == null) table.hold(r.i) else out.add(FixQueue.Row(r.i, r.k, r.t, r.sh, body))
                }
            }
        } catch (e: Exception) {
            // not now (the key, or the database): what was read before it is handed out, the rest stays as it is
        }
        return out
    }

    /** Once in the life of the process: a row that can be opened after all is sent like a new one. */
    private fun retryHeld() {
        if (heldTried) return
        for (r in table.heldRows(500)) if (read(r) != null) table.requeue(r.i)
        heldTried = true
    }

    /** The office has everything that was handed out up to `upto`: delete it. */
    @Synchronized
    fun ack(rt: String, upto: Long): Int = table.ack(rt, upto)

    /** What still has to be sent (the held rows are not in it: see held). */
    @Synchronized
    fun count(rt: String): Long = table.count(rt) + unsaved.count { it.rt == rt }

    @Synchronized
    fun held(rt: String): Long = table.heldCount(rt)

    companion object {
        /** More than the positions of the longest shift (12 hours at one in 5 seconds). */
        const val MAX_UNSAVED = 10_000
        const val KEY_GONE_MS = 10 * 60_000L
    }
}
