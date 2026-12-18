package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The walk items (g:4 segment chunk, g:5 still beat, g:2 saver event, a position with a state letter) and their caps. */
class ItemsTest {
    private val t = 1_800_000_000_000L
    private val a = doubleArrayOf(24.7, 46.7, 5.0)
    private val b = doubleArrayOf(24.7003, 46.7001, 6.0)

    private fun enc(n: Int): Pair<String, String> = WalkFit.encodeSteps(IntArray(n) { it % 256 }, IntArray(n) { 27 })!!

    private fun seg(n: Int = 10, c: Int = 0, e: Int = 1, a0: DoubleArray? = a, b0: DoubleArray? = b, f: Int = 1, lost: Int = 0,
                    why: String? = null, z: DoubleArray? = null, d: Long = 60_000L, i: Int = 3) =
        enc(n).let { (h, s) -> Items.wseg(t, d, i, c, e, a0, b0, n, h, s, z, f, lost, why) }

    // ---- a position with a state letter
    @Test fun aWalkPositionIsAPlainPositionWithAStateLetter() {
        for (st in listOf("q", "w", "h", "r")) {
            val p = Items.wpos(24.7, 46.7, 8.0, 600.0, 1.2, t, st)
            assertNotNull(st, p)
            assertEquals(st, p!!.getString("st"))
            assertEquals(Items.POS, Items.kind(p))
            assertFalse(p.has("g"))
        }
        assertNull(Items.wpos(24.7, 46.7, 8.0, null, null, t, "x"))
        assertNull(Items.wpos(24.7, 46.7, 8.0, null, null, t, ""))
        assertNull(Items.wpos(24.7, 46.7, Double.NaN, null, null, t, "w"))
        assertNull(Items.wpos(95.0, 46.7, 8.0, null, null, t, "w"))
        assertNull(Items.wpos(24.7, 46.7, 8.0, null, null, 0L, "w"))
    }

    // ---- the segment chunk
    @Test fun aClosedSegmentCarriesBothFixesAndItsBytes() {
        val g = seg(z = doubleArrayOf(0.7, 3.04))!!
        assertEquals(4, g.getInt("g"))
        assertEquals(Items.SEG, Items.kind(g))
        assertEquals(10, g.getInt("n"))
        assertEquals(3, g.getJSONArray("a").length())
        assertEquals(3, g.getJSONArray("b").length())
        assertEquals(0.7, g.getJSONArray("z").getDouble(0), 1e-9)
        assertEquals(3.0, g.getJSONArray("z").getDouble(1), 1e-9)       // the angle goes out to a tenth of a degree
        assertEquals(10, WalkFit.b64uDecode(g.getString("h"))!!.size)
        assertEquals(10, WalkFit.b64uDecode(g.getString("s"))!!.size)
        assertFalse(g.has("why"))
    }

    @Test fun theCapsOfASegmentAreEnforcedBeforeItIsQueued() {
        assertNotNull(seg(n = WalkFit.SEG_MAX_STEPS))
        assertNull("no steps", Items.wseg(t, 1000, 0, 0, 1, a, b, 1, "", "", null, 1, 0, null))
        assertNull("t", Items.wseg(0, 60_000, 0, 0, 1, a, b, 1, enc(1).first, enc(1).second, null, 1, 0, null))
        assertNull("duration zero", seg(d = 0))
        assertNull("duration over two hours", seg(d = Items.SEG_MAX_D_MS + 1))
        assertNotNull(seg(d = Items.SEG_MAX_D_MS))
        assertNull("index", seg(i = 65536))
        assertNull("index", seg(i = -1))
        assertNull("chunk", seg(c = WalkFit.CHUNKS_MAX, a0 = null))
        assertNotNull(seg(c = WalkFit.CHUNKS_MAX - 1, a0 = null))
        assertNull("last-chunk flag", seg(e = 2))
        assertNull("fit state", seg(f = 3))
        assertNull("lost", seg(lost = 601))
        assertNull("why", seg(why = "whatever"))
        for (w in Items.SEG_WHY) assertNotNull(w, seg(b0 = null, f = 0, why = w))
    }

    @Test fun theBytesMustBeCanonicalBase64OfExactlyNBytes() {
        val (h, s) = enc(10)
        assertNull("n differs", Items.wseg(t, 60_000, 0, 0, 1, a, b, 9, h, s, null, 1, 0, null))
        assertNull("h with padding", Items.wseg(t, 60_000, 0, 0, 1, a, b, 10, h + "=", s, null, 1, 0, null))
        assertNull("h not base64url", Items.wseg(t, 60_000, 0, 0, 1, a, b, 10, "!!!!" + h.drop(4), s, null, 1, 0, null))
        assertNull("s empty", Items.wseg(t, 60_000, 0, 0, 1, a, b, 10, h, "", null, 1, 0, null))
        assertNull("h and s differ", Items.wseg(t, 60_000, 0, 0, 1, a, b, 10, h, enc(11).second, null, 1, 0, null))
    }

    @Test fun onlyChunkZeroHasAnOpeningFixAndOnlyTheLastHasTheClosingOne() {
        assertNull("chunk 1 with a", seg(c = 1, a0 = a))
        assertNull("chunk 0 without a", seg(a0 = null))
        assertNull("a missing coordinate", seg(a0 = doubleArrayOf(24.7, 46.7)))
        assertNull("a non-finite coordinate", seg(a0 = doubleArrayOf(24.7, Double.NaN, 5.0)))
        assertNull("a latitude out of range", seg(b0 = doubleArrayOf(91.0, 46.7, 5.0)))
        // a chunk that is not the last: no closing fix, no fit, nothing lost, and it says why it was cut
        assertNotNull(seg(n = 600, e = 0, b0 = null, f = 0, why = "cap"))
        assertNull(seg(e = 0, b0 = b, f = 0, why = "cap"))
        assertNull(seg(e = 0, b0 = null, f = 1, why = "cap"))
        assertNull(seg(e = 0, b0 = null, f = 0, lost = 5, why = "cap"))
        assertNull(seg(e = 0, b0 = null, f = 0, why = null))
        assertNull(seg(e = 0, b0 = null, f = 0, why = "end"))
        // the last chunk after a cut must not claim a closing fix together with the cap reason
        assertNull(seg(c = 1, a0 = null, e = 1, b0 = b, why = "cap"))
        assertNotNull(seg(c = 1, a0 = null, e = 1, b0 = null, f = 0, why = "end"))
    }

    @Test fun theLearnedAngleIsRangeCheckedLikeTheOffice() {
        assertNotNull(seg(z = doubleArrayOf(WalkFit.STEP_MIN_M, 0.0)))
        assertNull(seg(z = doubleArrayOf(WalkFit.STEP_MIN_M - 0.01, 0.0)))
        assertNull(seg(z = doubleArrayOf(WalkFit.STEP_MAX_M + 0.01, 0.0)))
        assertNull(seg(z = doubleArrayOf(0.7, 360.0)))
        assertNull(seg(z = doubleArrayOf(0.7, -0.1)))
        assertNull(seg(z = doubleArrayOf(0.7, Double.NaN)))
        assertNull(seg(z = doubleArrayOf(0.7)))
    }

    // ---- the still beat and the saver event
    @Test fun theStillBeatIsSmallAndCapped() {
        val g = Items.wbeat(t, 1234, 80, true)!!
        assertEquals(5, g.getInt("g"))
        assertEquals(Items.STILL, Items.kind(g))
        assertEquals(1234L, g.getLong("sc"))
        assertEquals(80, g.getInt("bat"))
        assertTrue(g.getBoolean("chg"))
        assertNotNull(Items.wbeat(t, 0, 0, false))
        assertNotNull(Items.wbeat(t, Items.STEPS_MAX, 100, false))
        assertNull(Items.wbeat(t, Items.STEPS_MAX + 1, 50, false))
        assertNull(Items.wbeat(t, -1, 50, false))
        assertNull(Items.wbeat(t, 10, 101, false))
        assertNull(Items.wbeat(t, 10, -1, false))
        assertNull(Items.wbeat(0, 10, 50, false))
    }

    @Test fun theSaverEventSaysWhatChangedAndWhy() {
        val on = Items.saver(t, true, "battery")!!
        assertEquals(2, on.getInt("g"))
        assertEquals(Items.EVENT, Items.kind(on))
        assertEquals("saver", on.getString("ev"))
        assertEquals("battery", on.getString("why"))
        val off = Items.saver(t, false, "user")!!
        assertEquals("saveroff", off.getString("ev"))
        assertEquals("user", off.getString("why"))
        assertNull(Items.saver(t, true, "other"))
        assertNull(Items.saver(0, true, "user"))
        for (e in Items.SAVER_EVENTS) assertTrue(e in setOf("saver", "saveroff"))
    }

    @Test fun kindKnowsEveryItemAndTreatsUnknownAsAPosition() {
        assertEquals(Items.GAP, Items.kind(org.json.JSONObject().put("g", 1)))
        assertEquals(Items.BEAT, Items.kind(org.json.JSONObject().put("g", 3)))
        assertEquals(Items.POS, Items.kind(org.json.JSONObject().put("g", 9)))
        assertEquals(Items.POS, Items.kind(org.json.JSONObject()))
    }
}
