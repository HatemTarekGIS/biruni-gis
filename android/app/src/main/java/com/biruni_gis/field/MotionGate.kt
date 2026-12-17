package com.biruni_gis.field

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.Sensor
import android.hardware.SensorManager
import android.hardware.TriggerEvent
import android.hardware.TriggerEventListener
import android.os.BatteryManager
import android.os.SystemClock
import androidx.core.content.ContextCompat

/**
 * The three things that wake a parked vehicle's phone, all without a permission and without a wake lock:
 *  - the significant-motion sensor (a low-power, wake-up, one-shot trigger the system itself uses to leave Doze); it is
 *    re-armed by the service after each firing, and cancelled while the policy does not want it (not parked, or muted)
 *  - the battery: charger plugged in, level (the sticky ACTION_BATTERY_CHANGED, registered in code)
 *  - one alarm (AlarmManager.setAndAllowWhileIdle on the monotonic clock: no exact-alarm permission, so it may come a few
 *    minutes late in Doze) for the policy's beats and checks, a waiting batch, a retry, and the hours/12 h watchdog.
 * Callbacks run on the main thread.
 */
class MotionGate(private val ctx: Context, private val cb: Callback) {
    interface Callback {
        fun onMotion()
        fun onBattery(level: Double, charging: Boolean)
        fun onWake()
    }

    private val sm = ctx.getSystemService(SensorManager::class.java)
    private val am = ctx.getSystemService(AlarmManager::class.java)
    private val bm = ctx.getSystemService(BatteryManager::class.java)
    private val sensor: Sensor? = sm?.getDefaultSensor(Sensor.TYPE_SIGNIFICANT_MOTION, true)
    private var armed = false
    private var alarmAt = 0L
    private var closed = false
    private val pi = PendingIntent.getBroadcast(ctx, 91, Intent(ACTION).setPackage(ctx.packageName),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    val hasSensor get() = sensor != null

    private val trigger = object : TriggerEventListener() {
        override fun onTrigger(event: TriggerEvent?) {
            armed = false                      // one-shot: the system disarmed it
            if (closed) return
            TrackStats.wakeups.incrementAndGet()
            cb.onMotion()
        }
    }

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            if (closed) return
            when (i.action) {
                ACTION -> { alarmAt = 0; TrackStats.wakeups.incrementAndGet(); cb.onWake() }
                Intent.ACTION_BATTERY_CHANGED -> cb.onBattery(levelOf(i), chargingOf(i))
            }
        }
    }

    init {
        val f = IntentFilter(ACTION)
        f.addAction(Intent.ACTION_BATTERY_CHANGED)
        ContextCompat.registerReceiver(ctx, receiver, f, ContextCompat.RECEIVER_NOT_EXPORTED)
    }

    /** Arms (or cancels) the motion trigger. Safe to call at every step: it only acts on a change. */
    fun arm(on: Boolean) {
        val s = sensor ?: return
        val m = sm ?: return
        if (on && !armed) armed = m.requestTriggerSensor(trigger, s)
        else if (!on && armed) { m.cancelTriggerSensor(trigger, s); armed = false }
    }

    /** One wake-up at this reading of SystemClock.elapsedRealtime (null = none). Moves only when the time changed. */
    fun wakeAt(elapsed: Long?) {
        if (closed) return
        if (elapsed == null) {
            if (alarmAt != 0L) { am?.cancel(pi); alarmAt = 0 }
            return
        }
        val at = maxOf(elapsed, SystemClock.elapsedRealtime() + 1_000)
        if (alarmAt != 0L && Math.abs(at - alarmAt) < 2_000) return
        alarmAt = at
        try {
            am?.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, pi)
        } catch (e: Exception) {
            alarmAt = 0          // the alarm service refused: the next step tries again
        }
    }

    /** The battery now: (level 0..1, charging). */
    fun battery(): Pair<Double, Boolean> {
        val i = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        return if (i == null) 1.0 to false else levelOf(i) to chargingOf(i)
    }

    /** BatteryManager's charge counter in microampere-hours, -1 when the phone does not say. */
    fun chargeUah(): Long {
        val v = bm?.getLongProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER) ?: return -1
        return if (v == Long.MIN_VALUE || v <= 0) -1 else v
    }

    private fun levelOf(i: Intent): Double {
        val l = i.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val s = i.getIntExtra(BatteryManager.EXTRA_SCALE, -1)
        return if (l < 0 || s <= 0) 1.0 else (l.toDouble() / s).coerceIn(0.0, 1.0)
    }

    private fun chargingOf(i: Intent) = i.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0

    fun close() {
        if (closed) return
        arm(false)
        wakeAt(null)
        closed = true
        try { ctx.unregisterReceiver(receiver) } catch (e: Exception) {}
    }

    companion object {
        const val ACTION = "com.biruni_gis.field.WAKE"
    }
}
