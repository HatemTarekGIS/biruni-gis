package com.biruni_gis.field

import android.hardware.Sensor
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WalkSensorsTest {
    private class Fake(override val name: String, override val vendor: String = "Acme", override val wakeUp: Boolean = false,
                       override val fifoReserved: Int = 0, override val fifoMax: Int = 0, override val powerMa: Float = 0.1f) : RawSensor

    /** A phone: (type, wakeUp) -> sensor. */
    private class FakePhone(private val m: Map<Pair<Int, Boolean>, RawSensor>) : SensorSource {
        override fun find(type: Int, wakeUp: Boolean) = m[type to wakeUp]
    }

    private val full = FakePhone(mapOf(
        (Sensor.TYPE_STEP_DETECTOR to false) to Fake("Step Detector", "Bosch", false, 0, 300, 0.15f),
        (Sensor.TYPE_STEP_DETECTOR to true) to Fake("Step Detector Wakeup", "Bosch", true, 0, 100, 0.15f),
        (Sensor.TYPE_STEP_COUNTER to false) to Fake("Step Counter", "Bosch", false, 0, 585, 0.15f),
        (Sensor.TYPE_GAME_ROTATION_VECTOR to false) to Fake("Game Rotation Vector", "Google LLC", false, 0, 0, 0.5f),
        (Sensor.TYPE_SIGNIFICANT_MOTION to true) to Fake("Significant Motion", "Bosch", true, 0, 0, 0.1f),
    ))

    @Test fun theProbeReportsEachSensorAndItsWakeUpVariant() {
        val p = WalkSensors.probe(full)
        val byKind = p.associateBy { it.kind }
        assertEquals(setOf("step_detector", "step_detector_wake", "step_counter", "game_rotation", "significant_motion_wake"), byKind.keys.filter { byKind[it]!!.present }.toSet())
        val d = byKind["step_detector"]!!
        assertEquals("Step Detector", d.name)
        assertEquals("Bosch", d.vendor)
        assertFalse(d.wakeUp)
        assertEquals(300, d.fifoMax)
        assertEquals(0, d.fifoReserved)
        assertEquals(0.15f, d.powerMa, 0.0001f)
        assertTrue(byKind["step_detector_wake"]!!.wakeUp)
        // significant motion exists only as a wake-up sensor: the default entry is absent and the wake one present
        assertFalse(byKind["significant_motion"]!!.present)
        assertTrue(byKind["significant_motion_wake"]!!.present)
    }

    @Test fun aWakeUpVariantThatIsTheDefaultIsNotListedTwice() {
        val s = Fake("Step Counter", "Bosch", false, 0, 585)
        val p = WalkSensors.probe(FakePhone(mapOf((Sensor.TYPE_STEP_COUNTER to false) to s, (Sensor.TYPE_STEP_COUNTER to true) to s)))
        assertEquals(1, p.count { it.kind.startsWith("step_counter") && it.present })
    }

    @Test fun missingSensorsAreReportedNeverACrash() {
        val p = WalkSensors.probe(FakePhone(emptyMap()))
        assertEquals(listOf("step_detector", "step_counter", "game_rotation", "significant_motion"), p.map { it.kind })
        assertTrue(p.none { it.present })
        assertFalse(WalkSensors.hasAll(p))
        val inv = WalkSensors.inventory(p)
        assertEquals("#sensors step_detector|none;step_counter|none;game_rotation|none;significant_motion|none", inv)
        // a source that throws is the same as having none
        val boom = object : SensorSource { override fun find(type: Int, wakeUp: Boolean): RawSensor? = throw IllegalStateException("x") }
        assertTrue(WalkSensors.probe(boom).none { it.present })
        // a sensor whose properties throw is reported as absent
        val bad = object : RawSensor {
            override val name: String get() = throw RuntimeException("n")
            override val vendor = "v"; override val wakeUp = false; override val fifoReserved = 0; override val fifoMax = 0; override val powerMa = 0f
        }
        assertTrue(WalkSensors.probe(FakePhone(mapOf((Sensor.TYPE_STEP_DETECTOR to false) to bad))).none { it.present })
    }

    @Test fun hasAllNeedsTheThreeWalkSensors() {
        assertTrue(WalkSensors.hasAll(WalkSensors.probe(full)))
        val noRot = FakePhone(mapOf(
            (Sensor.TYPE_STEP_DETECTOR to false) to Fake("a"), (Sensor.TYPE_STEP_COUNTER to false) to Fake("b")))
        assertFalse(WalkSensors.hasAll(WalkSensors.probe(noRot)))
        // a phone with the wake-up variant only still counts
        val wakeOnly = FakePhone(mapOf(
            (Sensor.TYPE_STEP_DETECTOR to true) to Fake("a", wakeUp = true), (Sensor.TYPE_STEP_COUNTER to true) to Fake("b", wakeUp = true),
            (Sensor.TYPE_GAME_ROTATION_VECTOR to true) to Fake("c", wakeUp = true)))
        assertTrue(WalkSensors.hasAll(WalkSensors.probe(wakeOnly)))
        // motion is not needed
        val noMotion = FakePhone(mapOf(
            (Sensor.TYPE_STEP_DETECTOR to false) to Fake("a"), (Sensor.TYPE_STEP_COUNTER to false) to Fake("b"), (Sensor.TYPE_GAME_ROTATION_VECTOR to false) to Fake("c")))
        assertTrue(WalkSensors.hasAll(WalkSensors.probe(noMotion)))
    }

    @Test fun theInventoryLineFormat() {
        val inv = WalkSensors.inventory(WalkSensors.probe(full))
        assertTrue(inv, inv.startsWith("#sensors step_detector|Step_Detector|Bosch|0|0|300|0.150;step_detector_wake|Step_Detector_Wakeup|Bosch|1|0|100|0.150;"))
        assertTrue(inv.contains(";step_counter|Step_Counter|Bosch|0|0|585|0.150;"))
        assertTrue(inv.contains(";game_rotation|Game_Rotation_Vector|Google_LLC|0|0|0|0.500;"))
        assertTrue(inv.contains(";significant_motion|none;"))
        assertTrue(inv.endsWith(";significant_motion_wake|Significant_Motion|Bosch|1|0|0|0.100"))
        assertFalse(inv.contains('\n'))
        // every entry of one kind has 7 fields, or 2 when absent
        for (e in inv.removePrefix("#sensors ").split(';')) assertTrue(e, e.split('|').size.let { it == 7 || (it == 2 && e.endsWith("|none")) })
    }

    @Test fun aHostileNameCannotBreakTheLineOrTheFields() {
        val s = Fake("St,ep;De|tect\nor #1 \u0645\u0631\u062d\u0628\u0627", "Ven\r\ndor", false, -4, -9, Float.NaN)
        val inv = WalkSensors.inventory(WalkSensors.probe(FakePhone(mapOf((Sensor.TYPE_STEP_DETECTOR to false) to s))))
        assertFalse(inv.contains('\n'))
        assertFalse(inv.contains('\r'))
        val first = inv.removePrefix("#sensors ").split(';')[0].split('|')
        assertEquals(7, first.size)
        assertEquals("St_ep_De_tect_or__1______", first[1].take(25))
        assertEquals("0", first[4])                  // a negative FIFO size is written as 0
        assertEquals("0", first[5])
        assertEquals("", first[6])                   // an unknown power is empty, not NaN
        assertTrue(WalkSensors.clean("x".repeat(500)).length == 48)
    }

    @Test fun theProbeAsJsonCarriesNoPosition() {
        val a = WalkSensors.toJson(WalkSensors.probe(full))
        assertEquals(WalkSensors.probe(full).size, a.length())
        val d = a.getJSONObject(0)
        assertEquals("step_detector", d.getString("k"))
        assertEquals(300, d.getInt("fm"))
        assertEquals(0.15, d.getDouble("mA"), 0.0001)
        assertFalse(a.toString().contains("lat"))
        val none = WalkSensors.toJson(WalkSensors.probe(FakePhone(emptyMap()))).getJSONObject(0)
        assertFalse(none.getBoolean("present"))
        assertFalse(none.has("name"))
    }

    // ---- the settings
    @Test fun theRotationPeriodForTheRecorderAndTheWalkMode() {
        assertEquals(100_000, WalkSensors.periodUs(10.0))
        assertEquals(200_000, WalkSensors.periodUs(5.0))
        assertEquals(1_000_000, WalkSensors.periodUs(0.0))        // a silly rate is clamped to 1..50 Hz
        assertEquals(20_000, WalkSensors.periodUs(1e9))
        assertEquals(200_000, WalkSensors.periodUs(Double.NaN))
        assertEquals(10.0, WalkSensors.RECORDER.rotationHz, 0.0)
        assertEquals(5.0, WalkSensors.WALK.rotationHz, 0.0)
        assertTrue(WalkSensors.RECORDER.motion)
        assertFalse(WalkSensors.WALK.motion)
    }

    @Test fun batchingOnlyWhereTheHardwareHasAFifo() {
        assertEquals(0, WalkSensors.latencyUs(0, 5_000))                 // no FIFO: no batching
        assertEquals(0, WalkSensors.latencyUs(-1, 5_000))
        assertEquals(5_000_000, WalkSensors.latencyUs(300, 5_000))
        assertEquals(0, WalkSensors.latencyUs(300, 0))
        assertEquals(60_000_000, WalkSensors.latencyUs(585, 60_000))
        assertTrue(WalkSensors.latencyUs(300, Long.MAX_VALUE) > 0)       // never overflows into a negative
    }

    // ---- events to plain values
    private class Rec : WalkSensorListener {
        val got = ArrayList<String>()
        override fun onStep(ns: Long) { got.add("S$ns") }
        override fun onStepCount(ns: Long, count: Long) { got.add("C$ns:$count") }
        override fun onRotation(ns: Long, x: Float, y: Float, z: Float, w: Float) { got.add("R$ns:$x,$y,$z,$w") }
        override fun onMotion(ns: Long) { got.add("M$ns") }
    }

    @Test fun eventsReachTheListenerAsPlainValues() {
        val r = Rec()
        WalkSensors.dispatch(Sensor.TYPE_STEP_DETECTOR, 10, floatArrayOf(1f), r)
        WalkSensors.dispatch(Sensor.TYPE_STEP_COUNTER, 20, floatArrayOf(5000f), r)
        WalkSensors.dispatch(Sensor.TYPE_GAME_ROTATION_VECTOR, 30, floatArrayOf(0.1f, 0.2f, 0.3f, 0.9f, 0f), r)
        WalkSensors.dispatch(Sensor.TYPE_SIGNIFICANT_MOTION, 40, null, r)
        assertEquals(listOf("S10", "C20:5000", "R30:0.1,0.2,0.3,0.9", "M40"), r.got)
    }

    @Test fun aRotationWithoutAFourthValueGetsItsW() {
        val r = Rec()
        WalkSensors.dispatch(Sensor.TYPE_GAME_ROTATION_VECTOR, 1, floatArrayOf(0.6f, 0f, 0f), r)
        assertEquals("R1:0.6,0.0,0.0,0.8", r.got[0])
        assertEquals(0f, WalkSensors.quatW(floatArrayOf(1f, 1f, 1f)), 0f)           // never the root of a negative number
    }

    @Test fun badEventsAreDroppedAndACallbackThatThrowsIsHarmless() {
        val r = Rec()
        WalkSensors.dispatch(Sensor.TYPE_STEP_COUNTER, 1, floatArrayOf(Float.NaN), r)
        WalkSensors.dispatch(Sensor.TYPE_STEP_COUNTER, 1, floatArrayOf(-3f), r)
        WalkSensors.dispatch(Sensor.TYPE_STEP_COUNTER, 1, floatArrayOf(), r)
        WalkSensors.dispatch(Sensor.TYPE_STEP_COUNTER, 1, null, r)
        WalkSensors.dispatch(Sensor.TYPE_GAME_ROTATION_VECTOR, 1, floatArrayOf(0f, 0f), r)
        WalkSensors.dispatch(Sensor.TYPE_GAME_ROTATION_VECTOR, 1, floatArrayOf(Float.NaN, 0f, 0f, 1f), r)
        WalkSensors.dispatch(999, 1, floatArrayOf(1f), r)
        assertTrue(r.got.isEmpty())
        val angry = object : WalkSensorListener {
            override fun onStep(ns: Long) = throw RuntimeException("boom")
            override fun onStepCount(ns: Long, count: Long) {}
            override fun onRotation(ns: Long, x: Float, y: Float, z: Float, w: Float) {}
            override fun onMotion(ns: Long) {}
        }
        WalkSensors.dispatch(Sensor.TYPE_STEP_DETECTOR, 1, floatArrayOf(1f), angry)       // no exception
    }
}
