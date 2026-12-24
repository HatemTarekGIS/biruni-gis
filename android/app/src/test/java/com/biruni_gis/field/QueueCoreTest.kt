package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class QueueCoreTest {
    private val rt = "0123456789abcdef0123456789abcdef"
    private val sh = "shiftABC1"
    private var mono = 1_000L

    /** The queue's table in memory, with the same rules as the SQL of FixQueue. */
    private class Table : QueueTable {
        val q = ArrayList<QueueTable.Raw>()
        val held = HashSet<Long>()
        var next = 1L
        var full = false
        override fun insert(rt: String, sh: String, k: Int, t: Long, body: ByteArray): Long {
            if (full) return -1
            q.add(QueueTable.Raw(next, rt, k, t, sh, body))
            return next++
        }
        override fun rows(rt: String, after: Long, max: Int) = q.filter { it.rt == rt && it.i > after && it.i !in held }.take(max)
        override fun heldRows(max: Int) = q.filter { it.i in held }.take(max)
        override fun hold(i: Long) { held.add(i) }
        override fun requeue(i: Long) {
            val r = q.first { it.i == i }
            q.remove(r); held.remove(i)
            q.add(QueueTable.Raw(next++, r.rt, r.k, r.t, r.sh, r.body))
        }
        override fun ack(rt: String, upto: Long): Int {
            val n = q.size
            q.removeAll { it.rt == rt && it.i <= upto && it.i !in held }
            return n - q.size
        }
        override fun count(rt: String) = q.count { it.rt == rt && it.i !in held }.toLong()
        override fun heldCount(rt: String) = q.count { it.rt == rt && it.i in held }.toLong()
        override fun isEmpty() = q.isEmpty()
        override fun prune(nowMs: Long) {}
    }

    /** A Keystore that can be busy, and can lose its key. The key's number is the blob's first byte. */
    private class Store : Sealer {
        var key: Int? = null
        var busy = false
        var made = 0
        override fun seal(plain: ByteArray, create: Boolean): ByteArray {
            if (busy) throw KeyUnavailable()
            val k = key ?: if (create) (++made).also { key = it } else throw KeyMissing()
            return byteArrayOf(k.toByte()) + plain
        }
        override fun open(blob: ByteArray): ByteArray? {
            if (busy) throw KeyUnavailable()
            val k = key ?: throw KeyMissing()
            return if (blob[0].toInt() == k) blob.copyOfRange(1, blob.size) else null
        }
    }

    private val table = Table()
    private val store = Store()
    private var q = QueueCore(table, store, { mono }, { 0L })
    private fun restart() { q = QueueCore(table, store, { mono }, { 0L }) }

    private fun pos(t: Long): JSONObject = Items.pos(30.0, 31.0, 5f, null, null, null, t)!!
    private fun times(l: List<FixQueue.Row>) = l.map { it.body.getLong("t") }

    @Test fun aBusyKeystoreDeletesNothing() {
        for (t in 1L..5L) q.add(rt, sh, pos(t))
        store.busy = true
        assertTrue(q.drain(rt, 0, 200).isEmpty())
        assertEquals(5L, q.count(rt))                 // still waiting, and it says so
        assertEquals(0L, q.held(rt))
        store.busy = false
        assertEquals(listOf(1L, 2L, 3L, 4L, 5L), times(q.drain(rt, 0, 200)))
    }

    @Test fun aKeyThatIsNotFoundForAMomentDeletesNothingAndIsNotReplaced() {
        for (t in 1L..3L) q.add(rt, sh, pos(t))
        val k = store.key
        store.key = null
        assertTrue(q.drain(rt, 0, 200).isEmpty())
        q.add(rt, sh, pos(4))
        assertEquals("no new key while rows need the old one", 1, store.made)
        assertEquals(4L, q.count(rt))
        store.key = k
        assertEquals(listOf(1L, 2L, 3L, 4L), times(q.drain(rt, 0, 200)))
    }

    @Test fun whatIsRecordedWhileTheKeystoreIsBusyIsKeptInItsOrder() {
        q.add(rt, sh, pos(1))
        store.busy = true
        assertEquals(-1L, q.add(rt, sh, pos(2)))      // and it does not throw into the shift's service
        q.add(rt, sh, pos(3))
        assertEquals(3L, q.count(rt))
        store.busy = false
        q.add(rt, sh, pos(4))
        assertEquals(listOf(1L, 2L, 3L, 4L), times(q.drain(rt, 0, 200)))
        assertEquals(4, table.q.size)
    }

    @Test fun aFullPhoneKeepsTheItemsUntilThereIsRoom() {
        table.full = true
        q.add(rt, sh, pos(1)); q.add(rt, sh, pos(2))
        assertEquals(2L, q.count(rt))
        table.full = false
        assertEquals(listOf(1L, 2L), times(q.drain(rt, 0, 200)))
    }

    @Test fun aRowOfAnotherKeyIsHeldAndSurvivesTheAcknowledgementOfLaterRows() {
        q.add(rt, sh, pos(1))
        val old = store.key
        store.key = 99
        q.add(rt, sh, pos(2)); q.add(rt, sh, pos(3))
        val rows = q.drain(rt, 0, 200)
        assertEquals(listOf(2L, 3L), times(rows))     // it does not stand in the way of the others
        assertEquals(2L, q.count(rt))
        assertEquals(1L, q.held(rt))
        assertEquals(2, q.ack(rt, rows.last().i))
        assertEquals(0L, q.count(rt))
        assertEquals("not read, not acknowledged: still there", 1L, q.held(rt))
        // the right key is back at the next start: it goes out like a new row, above every id the office has passed
        store.key = old
        restart()
        val again = q.drain(rt, 0, 200)
        assertEquals(listOf(1L), times(again))
        assertTrue(again[0].i > rows.last().i)
        assertEquals(0L, q.held(rt))
    }

    @Test fun aPageOfHeldRowsDoesNotHideTheRowsBehindIt() {
        for (t in 1L..60L) q.add(rt, sh, pos(t))
        store.key = 99
        q.add(rt, sh, pos(61))
        assertEquals(listOf(61L), times(q.drain(rt, 0, 60)))
        assertEquals(60L, q.held(rt))
    }

    @Test fun aKeyGoneForGoodIsReplacedAfterTenMinutesAndRecordingGoesOn() {
        q.add(rt, sh, pos(1))
        store.key = null
        store.made = 5                                // the next key is another one
        q.add(rt, sh, pos(2))
        mono += QueueCore.KEY_GONE_MS - 1
        q.add(rt, sh, pos(3))
        assertEquals(5, store.made)
        mono += 1
        q.add(rt, sh, pos(4))
        assertEquals(6, store.made)
        assertEquals(listOf(2L, 3L, 4L), times(q.drain(rt, 0, 200)))
        assertEquals(1L, q.held(rt))
    }

    @Test fun anEmptyQueueMakesItsFirstKeyAtOnce() {
        assertEquals(1L, q.add(rt, sh, pos(1)))
        assertEquals(1, store.made)
    }

    @Test fun roomsAreApart() {
        val other = "f".repeat(32)
        q.add(rt, sh, pos(1)); q.add(other, sh, pos(2))
        assertEquals(1, q.ack(rt, 100))
        assertEquals(0L, q.count(rt))
        assertEquals(1L, q.count(other))
    }

    @Test fun theMemoryIsBounded() {
        store.busy = true
        for (t in 1L..QueueCore.MAX_UNSAVED + 10L) q.add(rt, sh, pos(t))
        assertEquals(QueueCore.MAX_UNSAVED.toLong(), q.count(rt))
        assertFalse(q.count(rt) == 0L)
    }
}
