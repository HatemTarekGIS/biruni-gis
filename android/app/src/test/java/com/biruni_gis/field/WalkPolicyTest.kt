package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The Kotlin copy of walkpolicy.py against the shared vectors (tests/vectors/walkpolicy.json): after every event the state
 * letter, the GPS interval, the motion trigger, the next wake-up, what was sent, what was rejected, the number of warned
 * fixes and the number of anchors in the run must be the same.
 */
class WalkPolicyTest {
    private val vec: JSONObject by lazy { WalkVectors.load("walkpolicy.json") }

    private fun tol(path: String): Double {
        val ll = vec.getJSONObject("tolerance").getDouble("latlon_deg")
        val acc = vec.getJSONObject("tolerance").getDouble("acc") + 1e-9
        return when {
            path.endsWith(".lat") || path.endsWith(".lon") || path.endsWith(".a[0]") || path.endsWith(".a[1]") ||
                path.endsWith(".b[0]") || path.endsWith(".b[1]") -> ll
            path.endsWith(".acc") || path.endsWith(".sp") || path.endsWith(".a[2]") || path.endsWith(".b[2]") -> acc
            else -> 1e-9                         // times, counts and bytes: exactly
        }
    }

    private fun batches(b: List<List<WalkPolicy.Item>>): JSONArray {
        val out = JSONArray()
        for (batch in b) out.put(JSONArray().also { a -> for (i in batch) a.put(i.toJson()) })
        return out
    }

    private fun rejected(p: WalkPolicy): JSONArray {
        val out = JSONArray()
        for ((t, why) in p.rejected) out.put(JSONArray().put(t).put(why))
        return out
    }

    /** One event of a vector case, handed to the policy. */
    private fun feed(pol: WalkPolicy, e: JSONArray): List<List<WalkPolicy.Item>> {
        val kind = e.getString(0)
        val t = e.getLong(1)
        fun num(j: Int): Double? = if (e.isNull(j)) null else e.getDouble(j)
        return when (kind) {
            "fix" -> pol.onFix(t, e.getDouble(2), e.getDouble(3), e.getDouble(4), num(5))
            "steps" -> {
                val a = e.getJSONArray(2)
                pol.onSteps(t, List(a.length()) { WalkPolicy.Step(a.getJSONArray(it).getLong(0), a.getJSONArray(it).getInt(1)) },
                    if (e.isNull(3)) null else e.getLong(3))
            }
            "carry" -> pol.onCarry(t)
            "motion" -> pol.onMotion(t)
            "battery" -> pol.onBattery(t, e.getDouble(2), e.getBoolean(3))
            "tick" -> pol.tick(t)
            "stop" -> pol.stop(t)
            "watch" -> { pol.watched = e.getBoolean(2); emptyList() }
            else -> error("unknown event $kind")
        }
    }

    private fun case(name: String): JSONObject {
        val cases = vec.getJSONArray("cases")
        return (0 until cases.length()).map { cases.getJSONObject(it) }.first { it.getString("name") == name }
    }

    @Test fun everyNumberMatchesThePythonTwin() {
        val p = vec.getJSONObject("params")
        assertEquals(p.length(), WalkPolicy.PARAMS.size)
        for (k in p.keys()) {
            val mine = WalkPolicy.PARAMS[k]
            assertNotNull("missing parameter $k", mine)
            assertEquals(k, p.getDouble(k), mine!!, 0.0)
        }
    }

    @Test fun sharedVectorsGiveTheSameStatesAlarmsAndItems() {
        val cases = vec.getJSONArray("cases")
        assertTrue(cases.length() >= 9)
        var steps = 0
        var items = 0
        for (c in 0 until cases.length()) {
            val case = cases.getJSONObject(c)
            val name = case.getString("name")
            val ev = case.getJSONArray("events")
            val out = case.getJSONArray("out")
            assertEquals(ev.length(), out.length())
            val pol = WalkPolicy(0, hasSensor = case.getBoolean("has_sensor"))
            for (i in 0 until ev.length()) {
                val e = ev.getJSONArray(i)
                val sent = feed(pol, e)
                val exp = out.getJSONArray(i)
                val at = "$name#$i(${e.getString(0)}@${e.getLong(1)})"
                assertEquals("$at state", exp.getString(0), pol.state)
                WalkVectors.same(exp.get(1), pol.gpsMs, "$at gps")
                assertEquals("$at sensor", exp.getBoolean(2), pol.sensor)
                WalkVectors.same(exp.get(3), pol.due, "$at due")
                WalkVectors.same(exp.get(4), batches(sent), "$at sent", ::tol)
                WalkVectors.same(exp.get(5), rejected(pol), "$at rejected")
                assertEquals("$at warned", exp.getInt(6), pol.warned)
                assertEquals("$at anchors in the run", exp.getInt(7), pol.runN)
                steps++
                items += sent.sumOf { it.size }
                assertEquals("$at errors", 0, pol.errors)
            }
        }
        assertTrue("$steps events", steps >= 700)
        assertTrue("$items items", items >= 30)
    }

    @Test fun aFixFarBeyondTheStepsIsAcceptedAndOnlyWarnedAbout() {
        val c = case("jump")
        val pol = WalkPolicy(0, hasSensor = c.getBoolean("has_sensor"))
        val ev = c.getJSONArray("events")
        var rejectedNow = 0
        var fixes = 0
        for (i in 0 until ev.length()) {
            val e = ev.getJSONArray(i)
            val sent = feed(pol, e)
            rejectedNow += pol.rejected.size
            fixes += sent.sumOf { b -> b.count { it.k == "p" } }
        }
        // items only leave the queue on a flush, so close the shift and count what it sends
        val lastT = ev.getJSONArray(ev.length() - 1).getLong(1) + 1
        fixes += pol.stop(lastT).sumOf { b -> b.count { it.k == "p" } }
        assertEquals("nothing is rejected for being far", 0, rejectedNow)
        assertEquals(0, pol.rej)
        assertEquals("the far fix is counted once", 1, pol.warned)
        assertEquals("the policy sends the same position items the Python twin sends (4)", 4, fixes)
        assertEquals(0, pol.errors)
    }

    /** The first events of a vector case up to the moment the run holds at least `anchors` anchors and the open segment at
     *  least `minSteps` steps. */
    private fun walkUntil(anchors: Int, minSteps: Int = 0): Triple<WalkPolicy, JSONArray, Int> {
        val c = case("walk")
        val pol = WalkPolicy(0, hasSensor = c.getBoolean("has_sensor"))
        val ev = c.getJSONArray("events")
        for (i in 0 until ev.length()) {
            feed(pol, ev.getJSONArray(i))
            if (pol.runN >= anchors && pol.openIndex != null && pol.openSteps >= minSteps) return Triple(pol, ev, i)
        }
        error("the walk never reached $anchors anchors and $minSteps open steps")
    }

    @Test fun aCarryChangeClearsTheRunAndClosesTheSegmentWithAReason() {
        val (pol, ev, at) = walkUntil(3, minSteps = 3)
        val t = ev.getJSONArray(at).getLong(1) + 100
        assertTrue(pol.runN >= 3)
        assertNotNull(pol.live())
        val out = pol.onCarry(t) + pol.tick(t + 200_000)               // the second call lets the queue go out
        assertEquals(0, pol.runN)
        assertNull(pol.openIndex)
        assertNull("no run, no live fit", pol.liveFit())
        assertNull("no run, no live estimate", pol.live())
        val last = out.flatten().last { it.k == "seg" }
        assertEquals("the segment that was open is closed by the carry change", "carry", last.why)
        assertNull("and has no closing fix", last.b)
        assertEquals(1, last.e)
    }

    @Test fun theEndOfTheShiftClearsTheRun() {
        val (pol, ev, at) = walkUntil(2, minSteps = 3)
        val out = pol.stop(ev.getJSONArray(at).getLong(1) + 100)
        assertEquals(0, pol.runN)
        assertNull(pol.live())
        assertEquals("end", out.flatten().last { it.k == "seg" }.why)
    }

    @Test fun aStandEndsTheRunAndWalkingStartsANewOne() {
        val c = case("standing")
        val pol = WalkPolicy(0, hasSensor = true)
        val ev = c.getJSONArray("events")
        var sawRun = false
        var sawClear = false
        var sawNewRun = false
        for (i in 0 until ev.length()) {
            feed(pol, ev.getJSONArray(i))
            if (pol.runN >= 1) { sawRun = true; if (sawClear) sawNewRun = true }
            if (sawRun && pol.runN == 0 && pol.state == WalkPolicy.HERE) sawClear = true
        }
        assertTrue(sawRun)
        assertTrue("standing empties the run", sawClear)
        assertTrue("walking again starts a new one", sawNewRun)
    }

    @Test fun theLiveEstimateStartsAtTheLastAnchorAndCarriesOnWithTheSteps() {
        val (pol, _, _) = walkUntil(1)
        val first = pol.live()!!
        assertEquals(1, first.live.k)
        assertNull(first.live.r)
        assertNull(first.live.el)
        val (pol2, _, _) = walkUntil(4)
        val lv = pol2.live()!!
        assertEquals(minOf(pol2.runN, WalkFit.WIN_MAX), lv.live.k)
        assertNotNull("with 3 or more anchors there is a radius", lv.live.r)
        assertNotNull(lv.live.el)
        assertNotNull(pol2.liveFit())
        assertTrue(lv.lat.isFinite() && lv.lon.isFinite())
    }

    @Test fun carryWatchFiresOnceWhenTheTiltStaysAway() {
        val w = WalkPolicy.CarryWatch()
        val up = doubleArrayOf(0.0, 0.0, 0.0, 1.0)                    // the phone flat: 'up' is the device z axis
        val tilted = doubleArrayOf(Math.sin(Math.toRadians(30.0)), 0.0, 0.0, Math.cos(Math.toRadians(30.0)))   // 60 degrees about x
        assertFalse(w.feed(0, up))
        assertFalse(w.feed(1000, up))
        assertFalse(w.feed(2000, tilted))                             // away, the clock starts
        assertFalse(w.feed(3000, tilted))                             // not yet two seconds
        assertTrue(w.feed(4000, tilted))                              // two seconds away: a carry change
        assertFalse(w.feed(5000, tilted))                             // the reference moved to the new carry: once only
        assertFalse(w.feed(6000, doubleArrayOf(Double.NaN, 0.0, 0.0, 1.0)))
        assertFalse(w.feed(7000, null))
        assertNull(WalkPolicy.CarryWatch.up(doubleArrayOf(0.0, 0.0, 0.0, 0.0)))
    }

    @Test fun hostileInputNeverRaisesAndIsCounted() {
        val p = WalkPolicy(0)
        assertTrue(p.onFix(1000, Double.NaN, 46.0, 5.0).isEmpty())
        assertTrue(p.onFix(2000, 95.0, 46.0, 5.0).isEmpty())
        assertTrue(p.onFix(3000, 24.0, 46.0, Double.POSITIVE_INFINITY).isEmpty())
        assertTrue(p.onSteps(4000, listOf(WalkPolicy.Step(3000, 300), WalkPolicy.Step(3500, -1))).isEmpty())
        assertTrue(p.onSteps(5000, List(5000) { WalkPolicy.Step(4000L + it, 1) }).isEmpty())          // capped at 2000, never a loop of 5000 chunks
        assertTrue(p.onBattery(6000, Double.NaN, false).isEmpty())
        assertEquals(0, p.errors)
        assertEquals("q", p.state)
        assertEquals(0, p.runN)
        assertEquals(0, p.warned)
    }
}
