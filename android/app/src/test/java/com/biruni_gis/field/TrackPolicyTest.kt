package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * The Kotlin copy of trackpolicy.py against the shared vectors (tests/vectors/trackpolicy.json, read in place from the
 * repository: Gradle passes the repository folder as the system property biruni.repo).
 */
class TrackPolicyTest {
    private val vec: JSONObject by lazy {
        val root = System.getProperty("biruni.repo") ?: error("biruni.repo not set")
        JSONObject(File(root, "tests/vectors/trackpolicy.json").readText(Charsets.UTF_8))
    }

    /** Numbers within 1e-6, everything else exactly; the path says where a difference is. */
    private fun same(exp: Any?, got: Any?, path: String) {
        val eNull = exp == null || exp == JSONObject.NULL
        val gNull = got == null || got == JSONObject.NULL
        if (eNull || gNull) { assertTrue("$path: expected $exp, got $got", eNull && gNull); return }
        when (exp) {
            is JSONObject -> {
                assertTrue("$path: not an object ($got)", got is JSONObject)
                val g = got as JSONObject
                assertEquals("$path keys", exp.keys().asSequence().toSet(), g.keys().asSequence().toSet())
                for (k in exp.keys()) same(exp.get(k), g.get(k), "$path.$k")
            }
            is JSONArray -> {
                assertTrue("$path: not an array ($got)", got is JSONArray)
                val g = got as JSONArray
                assertEquals("$path length", exp.length(), g.length())
                for (i in 0 until exp.length()) same(exp.get(i), g.get(i), "$path[$i]")
            }
            is Number -> {
                assertTrue("$path: not a number ($got)", got is Number)
                assertEquals(path, exp.toDouble(), (got as Number).toDouble(), 1e-6)
            }
            else -> assertEquals(path, exp, got)
        }
    }

    private fun batches(b: List<List<TrackPolicy.TItem>>): JSONArray {
        val out = JSONArray()
        for (batch in b) out.put(JSONArray().also { a -> for (i in batch) a.put(i.toJson()) })
        return out
    }

    @Test fun everyNumberMatchesThePythonTwin() {
        val p = vec.getJSONObject("params")
        assertEquals(p.length(), TrackPolicy.PARAMS.size)
        for (k in p.keys()) {
            val mine = TrackPolicy.PARAMS[k]
            assertNotNull("missing parameter $k", mine)
            assertEquals(k, p.getDouble(k), mine!!, 0.0)
        }
    }

    @Test fun sharedVectorsGiveTheSameStatesAlarmsAndItems() {
        val cases = vec.getJSONArray("cases")
        assertTrue(cases.length() >= 6)
        var steps = 0
        for (c in 0 until cases.length()) {
            val case = cases.getJSONObject(c)
            val name = case.getString("name")
            val ev = case.getJSONArray("events")
            val out = case.getJSONArray("out")
            assertEquals(ev.length(), out.length())
            val pol = TrackPolicy(0, hasSensor = case.getBoolean("has_sensor"))
            for (i in 0 until ev.length()) {
                val e = ev.getJSONArray(i)
                val kind = e.getString(0)
                val t = e.getLong(1)
                fun num(j: Int): Double? = if (e.isNull(j)) null else e.getDouble(j)
                val sent: List<List<TrackPolicy.TItem>> = when (kind) {
                    "fix" -> pol.onFix(t, e.getDouble(2), e.getDouble(3), e.getDouble(4), num(5), num(6))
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
                same(exp.get(1), pol.gpsMs, "$at gps")
                assertEquals("$at sensor", exp.getBoolean(2), pol.sensor(t))
                same(exp.get(3), pol.nextAlarm(t), "$at alarm")
                same(exp.get(4), batches(sent), "$at sent")
                steps++
            }
        }
        assertTrue(steps >= 259)
    }

    @Test fun dueMomentsCoverTheDeadlinesTheAlarmMustWakeFor() {
        val p = TrackPolicy(0)
        assertEquals(120_000L, p.nextDue(0))                       // no fix at all: the nofix gap
        p.onFix(1000, 24.7, 46.7, 5.0, 0.0, null)                  // first fix: stopped, batch sent
        assertEquals(306_000L, p.nextDue(1000))                    // GPS runs and nothing waits: only the search without sky ends
        // a parked vehicle sleeps until its beat or check
        var t = 1000L
        while (p.state != TrackPolicy.PARKED) { t += 5000; p.onFix(t, 24.7, 46.7, 5.0, 0.0, null) }
        val due = p.nextDue(t)
        assertNotNull(due)
        assertEquals(p.nextAlarm(t), due)
        p.onMotion(t + 10)                                         // verify window of 45 s
        assertEquals(t + 10 + 45_000, p.nextDue(t + 10))
    }

    @Test fun aPausedOrStoppedPolicyFlushesWhatWaits() {
        val p = TrackPolicy(0)
        p.onFix(5000, 24.7, 46.7, 5.0, 0.0, null)
        p.onFix(10_000, 24.7, 46.7, 5.0, 0.0, null)
        // a fix inside the bound waits for the batch; stop() hands out whatever is queued
        val s = p.stop(11_000)
        assertTrue(s.isEmpty() || s[0].isNotEmpty())
        assertTrue(p.stop(12_000).isEmpty())
    }
}
