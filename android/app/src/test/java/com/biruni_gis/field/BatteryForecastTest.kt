package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The Kotlin copy of batforecast.py against the shared vectors (tests/vectors/batforecast.json). The forecast numbers that the
 * Python side rounds (rate and hours to 0.01 / 0.1, the level at the end to 0.1) are compared within that rounding step; the
 * moment the battery runs out, the counts and the flags exactly.
 */
class BatteryForecastTest {
    private val vec: JSONObject by lazy { WalkVectors.load("batforecast.json") }

    @Test fun everyNumberMatchesThePythonTwin() {
        val p = vec.getJSONObject("params")
        assertEquals(p.length(), BatteryForecast.PARAMS.size)
        for (k in p.keys()) {
            val mine = BatteryForecast.PARAMS[k]
            assertNotNull("missing parameter $k", mine)
            assertEquals(k, p.getDouble(k), mine!!, 0.0)
        }
    }

    @Test fun sharedVectorsGiveTheSameForecastOrSilence() {
        val cases = vec.getJSONArray("cases")
        assertTrue(cases.length() >= 21)
        var spoke = 0
        for (c in 0 until cases.length()) {
            val case = cases.getJSONObject(c)
            val name = case.getString("name")
            val kw = case.getJSONObject("kw")
            val prev = kw.optJSONObject("prev")?.let {
                BatteryForecast.Prev(it.getLong("t"), it.getLong("empty_ms"), if (it.isNull("enough")) null else it.getBoolean("enough"))
            }
            val got = BatteryForecast.forecast(case.getString("log"), case.getLong("now"),
                if (case.isNull("end")) null else case.getLong("end"),
                if (kw.has("mode")) kw.getString("mode") else null,
                if (kw.has("level")) kw.getDouble("level") else null, prev)
            if (case.isNull("out")) { assertNull(name, got); continue }
            val e = case.getJSONObject("out")
            assertNotNull(name, got)
            got!!
            spoke++
            assertEquals("$name mode", e.getString("mode"), got.mode)
            assertEquals("$name src", e.getString("src"), got.src)
            assertEquals("$name rate", e.getDouble("rate"), got.rate, 0.0100001)
            assertEquals("$name pairs", e.getInt("pairs"), got.pairs)
            assertEquals("$name hours", e.getDouble("hours"), got.hours, 0.1000001)
            assertEquals("$name level", e.getDouble("level"), got.level, 1e-9)
            assertEquals("$name empty", e.getLong("empty_ms"), got.emptyMs)
            if (e.isNull("end_ms")) assertNull("$name end", got.endMs) else assertEquals("$name end", e.getLong("end_ms"), got.endMs)
            if (e.isNull("level_at_end")) assertNull("$name level at end", got.levelAtEnd)
            else assertEquals("$name level at end", e.getDouble("level_at_end"), got.levelAtEnd!!, 0.1000001)
            if (e.isNull("enough")) assertNull("$name enough", got.enough) else assertEquals("$name enough", e.getBoolean("enough"), got.enough)
            assertEquals("$name say", e.getBoolean("say"), got.say)
        }
        assertTrue("spoke in $spoke cases", spoke >= 9)
    }

    @Test fun hostileInputSaysNothingAndNeverRaises() {
        assertTrue(BatteryForecast.parseLog(null).isEmpty())
        assertNull(BatteryForecast.forecast(null, 1_766_000_000_000L))
        assertNull(BatteryForecast.forecast("", 1_766_000_000_000L))
        assertTrue(BatteryForecast.parseLog("nan,1,2,50,0,x\ninf,1,2,50,0\n1_000,1,2,50,0\n1e3,5,6,50,1,w").size == 1)    // only the last line is a number line
        assertTrue(BatteryForecast.parseLog("1,2,3,101,0\n1,2,3,-1,0\n-1,2,3,50,0").isEmpty())                          // level out of 0..100, negative time
        assertTrue(BatteryForecast.parseLog("x".repeat(500_000)).isEmpty())
        val one = BatteryForecast.parseLog("1766000000000,1000,3000000,70,0,w,1,1,1,1,tick,1,0,0,0,0,0,0")
        assertEquals(1, one.size)
        assertEquals("1", one[0].mode)
        assertFalse(one[0].chg)
        assertEquals("", BatteryForecast.parseLog("1766000000000,1000,3000000,70,0,w,1,1,1,1,tick")[0].mode)       // the old form
    }
}
