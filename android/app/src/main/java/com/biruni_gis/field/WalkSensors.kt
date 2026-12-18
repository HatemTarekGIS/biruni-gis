package com.biruni_gis.field

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener2
import android.hardware.SensorManager
import android.hardware.TriggerEvent
import android.hardware.TriggerEventListener
import android.os.Handler
import android.os.HandlerThread
import java.util.Locale

/** What one sensor says about itself, as plain values (so the formatting runs in unit tests without a phone). */
data class SensorInfo(
    val kind: String,
    val present: Boolean,
    val name: String = "",
    val vendor: String = "",
    val wakeUp: Boolean = false,
    val fifoReserved: Int = 0,
    val fifoMax: Int = 0,
    val powerMa: Float = Float.NaN,
) {
    /** Same sensor as another reading (a wake-up variant that is the default one is not listed twice). */
    fun sameAs(o: SensorInfo) = present == o.present && name == o.name && vendor == o.vendor && wakeUp == o.wakeUp
}

/** A sensor as the probe reads it. The phone's adapter wraps android.hardware.Sensor; the tests use fakes. */
interface RawSensor {
    val name: String
    val vendor: String
    val wakeUp: Boolean
    val fifoReserved: Int
    val fifoMax: Int
    val powerMa: Float
}

interface SensorSource {
    /** The default sensor of a type, its wake-up variant when wakeUp is true; null when the phone has none. */
    fun find(type: Int, wakeUp: Boolean): RawSensor?
}

/** The recorder's callbacks. Plain values, no Android types: the logic that uses them stays testable. ns = the event's own
 *  timestamp (SystemClock.elapsedRealtimeNanos base). They run on the sensors' own thread. */
interface WalkSensorListener {
    fun onStep(ns: Long)
    fun onStepCount(ns: Long, count: Long)
    fun onRotation(ns: Long, x: Float, y: Float, z: Float, w: Float)
    fun onMotion(ns: Long)
    fun onFlushed() {}
}

object WalkSensorKinds {
    class Kind(val name: String, val type: Int)

    val STEP_DETECTOR = Kind("step_detector", Sensor.TYPE_STEP_DETECTOR)
    val STEP_COUNTER = Kind("step_counter", Sensor.TYPE_STEP_COUNTER)
    val ROTATION = Kind("game_rotation", Sensor.TYPE_GAME_ROTATION_VECTOR)
    val MOTION = Kind("significant_motion", Sensor.TYPE_SIGNIFICANT_MOTION)

    /** The three a walk needs; the recorder and the cap `wrec1` need all of them. */
    val REQUIRED = listOf(STEP_DETECTOR, STEP_COUNTER, ROTATION)
    val ALL = REQUIRED + MOTION
}

/**
 * The step detector, the step counter and the game rotation vector (and, for the trial recorder only, the significant-motion
 * trigger). Plain callbacks, batching where the hardware has a FIFO, a flush on demand, and a probe that says what each
 * sensor is. A sensor the phone does not have is reported, never a crash.
 */
class WalkSensors(ctx: Context) {
    /** hz: the rotation vector's rate. batchMs: the longest the hardware may hold events back (only where it has a FIFO). */
    data class Config(val rotationHz: Double, val batchMs: Long, val wake: Boolean = false, val motion: Boolean = false)

    /** failed: "kind:missing" (no such sensor), "kind:perm" (the phone refused for the permission), "kind:refused". */
    class Started(val failed: List<String>) {
        val ok get() = failed.isEmpty()
        val stepsDenied get() = failed.any { it.endsWith(":perm") }
    }

    private val sm = ctx.getSystemService(SensorManager::class.java)
    private var thread: HandlerThread? = null
    private var listener: WalkSensorListener? = null
    private var registered = ArrayList<Sensor>()
    private var pendingFlush = 0
    private var motionSensor: Sensor? = null
    private var motionArmed = false
    @Volatile private var closed = true

    private val events = object : SensorEventListener2 {
        override fun onSensorChanged(e: SensorEvent) {
            val l = listener ?: return
            dispatch(e.sensor.type, e.timestamp, e.values, l)
        }

        override fun onAccuracyChanged(s: Sensor?, accuracy: Int) {}

        override fun onFlushCompleted(s: Sensor?) {
            val l = listener ?: return
            synchronized(this@WalkSensors) {
                if (pendingFlush > 0) pendingFlush--
                if (pendingFlush > 0) return
            }
            l.onFlushed()
        }
    }

    private val trigger = object : TriggerEventListener() {
        override fun onTrigger(event: TriggerEvent?) {
            motionArmed = false                    // one-shot: the system disarmed it
            val l = listener ?: return
            if (closed) return
            l.onMotion(event?.timestamp ?: 0L)
            armMotion()
        }
    }

    fun probe(): List<SensorInfo> = probe(AndroidSensorSource(sm))

    /** Registers the three sensors (and the motion trigger when asked). Anything that fails is named in the answer. */
    @Synchronized
    fun start(cfg: Config, l: WalkSensorListener): Started {
        stop()
        val m = sm ?: return Started(WalkSensorKinds.REQUIRED.map { it.name + ":missing" })
        val t = HandlerThread("biruni-walk-sensors").also { it.start() }
        thread = t
        val h = Handler(t.looper)
        listener = l
        closed = false
        val failed = ArrayList<String>()
        for (k in WalkSensorKinds.REQUIRED) {
            val s = pick(m, k.type, cfg.wake)
            if (s == null) { failed.add(k.name + ":missing"); continue }
            val period = if (k === WalkSensorKinds.ROTATION) periodUs(cfg.rotationHz) else SensorManager.SENSOR_DELAY_NORMAL
            val ok = try {
                m.registerListener(events, s, period, latencyUs(s.fifoMaxEventCount, cfg.batchMs), h)
            } catch (e: SecurityException) {
                failed.add(k.name + ":perm"); continue
            } catch (e: Exception) {
                false
            }
            if (ok) registered.add(s) else failed.add(k.name + ":refused")
        }
        if (cfg.motion) {
            motionSensor = m.getDefaultSensor(Sensor.TYPE_SIGNIFICANT_MOTION, true) ?: m.getDefaultSensor(Sensor.TYPE_SIGNIFICANT_MOTION)
            armMotion()
        }
        return Started(failed)
    }

    private fun armMotion() {
        val m = sm ?: return
        val s = motionSensor ?: return
        if (!closed && !motionArmed) motionArmed = try { m.requestTriggerSensor(trigger, s) } catch (e: Exception) { false }
    }

    /** Asks the hardware to hand over everything it holds. onFlushed() comes when every sensor has answered. false = nothing to flush. */
    @Synchronized
    fun flush(): Boolean {
        val m = sm ?: return false
        if (registered.isEmpty()) return false
        val ok = try { m.flush(events) } catch (e: Exception) { false }      // one call flushes every sensor of this listener
        pendingFlush = if (ok) registered.size else 0
        return ok
    }

    @Synchronized
    fun stop() {
        closed = true
        val m = sm
        if (m != null) {
            try { m.unregisterListener(events) } catch (e: Exception) {}
            motionSensor?.let { try { m.cancelTriggerSensor(trigger, it) } catch (e: Exception) {} }
        }
        registered = ArrayList()
        motionSensor = null
        motionArmed = false
        pendingFlush = 0
        listener = null
        thread?.quitSafely()
        thread = null
    }

    companion object {
        /** The trial recorder: 10 Hz rotation, the hardware may hold events 5 s, plus the motion trigger. */
        val RECORDER = Config(rotationHz = 10.0, batchMs = 5_000L, motion = true)
        /** The later walk mode: 5 Hz rotation, events may wait a minute (used by the second half of package B). */
        val WALK = Config(rotationHz = 5.0, batchMs = 60_000L)

        /** The sampling period in microseconds for a rate; a silly rate falls back to 1..50 Hz. */
        fun periodUs(hz: Double): Int {
            val h = if (hz.isFinite()) hz.coerceIn(1.0, 50.0) else 5.0
            return Math.round(1_000_000.0 / h).toInt()
        }

        /** A longer wait only where the hardware has a FIFO to hold the events; 0 otherwise (no batching). */
        fun latencyUs(fifoMax: Int, batchMs: Long): Int {
            if (fifoMax <= 0 || batchMs <= 0) return 0
            return (batchMs.coerceAtMost(Int.MAX_VALUE / 1000L) * 1000L).toInt()
        }

        /** The w of a rotation vector's quaternion: the event's own fourth value when it has one, else rebuilt from x, y, z. */
        fun quatW(v: FloatArray): Float {
            if (v.size >= 4 && v[3].isFinite()) return v[3]
            val s = v[0] * v[0] + v[1] * v[1] + v[2] * v[2]
            return Math.sqrt(Math.max(0.0, 1.0 - s)).toFloat()
        }

        /** One sensor event to the listener. A value that is not a number is dropped. Never throws. */
        fun dispatch(type: Int, ns: Long, v: FloatArray?, l: WalkSensorListener) {
            try {
                when (type) {
                    Sensor.TYPE_STEP_DETECTOR -> l.onStep(ns)
                    Sensor.TYPE_STEP_COUNTER -> if (v != null && v.isNotEmpty() && v[0].isFinite() && v[0] >= 0f) l.onStepCount(ns, v[0].toLong())
                    Sensor.TYPE_GAME_ROTATION_VECTOR -> if (v != null && v.size >= 3 && v[0].isFinite() && v[1].isFinite() && v[2].isFinite()) {
                        l.onRotation(ns, v[0], v[1], v[2], quatW(v))
                    }
                    Sensor.TYPE_SIGNIFICANT_MOTION -> l.onMotion(ns)
                }
            } catch (e: Exception) {
                // a callback's own fault never reaches the sensor thread
            }
        }

        private fun pick(m: SensorManager, type: Int, wake: Boolean): Sensor? = try {
            m.getDefaultSensor(type, wake) ?: m.getDefaultSensor(type, !wake)
        } catch (e: Exception) { null }

        /**
         * For each kind: the default sensor, and its wake-up variant when that is a different sensor. A kind the phone does
         * not have is listed as absent. The list is never empty and never throws.
         */
        fun probe(src: SensorSource): List<SensorInfo> {
            val out = ArrayList<SensorInfo>()
            for (k in WalkSensorKinds.ALL) {
                val d = info(k.name, try { src.find(k.type, false) } catch (e: Exception) { null })
                val w = info(k.name + "_wake", try { src.find(k.type, true) } catch (e: Exception) { null })
                out.add(d)
                if (w.present && !w.sameAs(d)) out.add(w)
            }
            return out
        }

        private fun info(kind: String, s: RawSensor?): SensorInfo {
            if (s == null) return SensorInfo(kind, false)
            return try {
                SensorInfo(kind, true, s.name, s.vendor, s.wakeUp, s.fifoReserved, s.fifoMax, s.powerMa)
            } catch (e: Exception) {
                SensorInfo(kind, false)
            }
        }

        /** The phone has all three sensors a walk needs (in either variant): the bridge's cap `wrec1`. */
        fun hasAll(list: List<SensorInfo>): Boolean = WalkSensorKinds.REQUIRED.all { k ->
            list.any { it.present && (it.kind == k.name || it.kind == k.name + "_wake") }
        }

        fun available(ctx: Context): Boolean = hasAll(WalkSensors(ctx).probe())

        /** A text safe for one field of the recorder file: letters, digits and a few signs; at most 48 characters. */
        fun clean(s: String): String {
            val t = s.map { c -> if (c.code in 33..126 && c != ',' && c != ';' && c != '|' && c != '#') c else '_' }
            return t.joinToString("").take(48)
        }

        private fun mA(v: Float) = if (v.isFinite() && v >= 0f) String.format(Locale.ROOT, "%.3f", v) else ""

        /**
         * The inventory line of the recorder file: `#sensors ` then entries separated by `;`. An entry is
         * `kind|name|vendor|wake|fifoReserved|fifoMax|mA` (wake 1/0, mA empty when unknown), or `kind|none` for a sensor the
         * phone does not have. The kinds are step_detector, step_counter, game_rotation, significant_motion, each followed
         * by `<kind>_wake` when a different wake-up variant exists.
         */
        fun inventory(list: List<SensorInfo>): String {
            val parts = list.map { i ->
                if (!i.present) i.kind + "|none"
                else listOf(i.kind, clean(i.name), clean(i.vendor), if (i.wakeUp) "1" else "0",
                    i.fifoReserved.coerceAtLeast(0).toString(), i.fifoMax.coerceAtLeast(0).toString(), mA(i.powerMa)).joinToString("|")
            }
            return "#sensors " + parts.joinToString(";")
        }

        /** The probe as plain facts for the page (no coordinates): one object per entry. */
        fun toJson(list: List<SensorInfo>): org.json.JSONArray {
            val a = org.json.JSONArray()
            for (i in list) {
                val o = org.json.JSONObject().put("k", i.kind).put("present", i.present)
                if (i.present) {
                    o.put("name", clean(i.name)).put("vendor", clean(i.vendor)).put("wake", i.wakeUp)
                        .put("fr", i.fifoReserved.coerceAtLeast(0)).put("fm", i.fifoMax.coerceAtLeast(0))
                    if (i.powerMa.isFinite() && i.powerMa >= 0f) o.put("mA", i.powerMa.toDouble())
                }
                a.put(o)
            }
            return a
        }
    }
}

/** Reads the real sensors. */
class AndroidSensorSource(private val sm: SensorManager?) : SensorSource {
    private class Raw(val s: Sensor) : RawSensor {
        override val name: String get() = s.name ?: ""
        override val vendor: String get() = s.vendor ?: ""
        override val wakeUp: Boolean get() = s.isWakeUpSensor
        override val fifoReserved: Int get() = s.fifoReservedEventCount
        override val fifoMax: Int get() = s.fifoMaxEventCount
        override val powerMa: Float get() = s.power
    }

    override fun find(type: Int, wakeUp: Boolean): RawSensor? =
        try { sm?.getDefaultSensor(type, wakeUp)?.let { Raw(it) } } catch (e: Exception) { null }
}
