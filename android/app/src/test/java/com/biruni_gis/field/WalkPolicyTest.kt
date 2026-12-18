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
 * letter, the GPS interval, the motion trigger, the next wake-up, what was sent and what was rejected must be the same.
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
            path.endsWith(".z[0]") -> 1e-3 + 1e-9
            path.endsWith(".z[1]") -> 0.1 + 1e-9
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
                val kind = e.getString(0)
                val t = e.getLong(1)
                fun num(j: Int): Double? = if (e.isNull(j)) null else e.getDouble(j)
                val sent: List<List<WalkPolicy.Item>> = when (kind) {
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
                val exp = out.getJSONArray(i)
                val at = "$name#$i($kind@$t)"
                assertEquals("$at state", exp.getString(0), pol.state)
                WalkVectors.same(exp.get(1), pol.gpsMs, "$at gps")
                assertEquals("$at sensor", exp.getBoolean(2), pol.sensor)
                WalkVectors.same(exp.get(3), pol.due, "$at due")
                WalkVectors.same(exp.get(4), batches(sent), "$at sent", ::tol)
                WalkVectors.same(exp.get(5), rejected(pol), "$at rejected")
                steps++
                items += sent.sumOf { it.size }
                assertEquals("$at errors", 0, pol.errors)
            }
        }
        assertTrue("$steps events", steps >= 700)
        assertTrue("$items items", items >= 30)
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
    }
}
