package com.biruni_gis.field

import android.content.Context

/**
 * Whether a shift is a walk shift, and what the saving mode does to a shift's mode. Pure (tested on the JVM).
 *
 * A person shift is a walk shift only when all three gates hold: the office allows it (`wk:1`, which the page keeps per room),
 * the signed policy says `walk:1`, and this phone has the sensors and the permission. The page sends one `walk:1` in
 * `shiftStart` when the first two hold. Otherwise the shift is today's mode "1" exactly. Walk is never a mode name on the
 * wire: the shift's mode stays "1".
 */
object WalkGate {
    /** walk: it is a walk shift. why: when the page asked for one and it could not be: "perm" (the physical-activity permission
     *  was refused) or "sensor" (the phone lacks a sensor, or one of them has no FIFO to hold events); "" otherwise. */
    class Decision(val walk: Boolean, val why: String)

    fun decide(officeWk: Boolean, policyWalk: Boolean, person: Boolean, mode: String, hasSensors: Boolean, hasPermission: Boolean): Decision {
        if (!officeWk || !policyWalk || !person || mode != "1") return Decision(false, "")
        if (!hasSensors) return Decision(false, "sensor")
        if (!hasPermission) return Decision(false, "perm")
        return Decision(true, "")
    }

    /**
     * The phone can run a walk: all three sensors exist and the step detector and the rotation vector have a FIFO (without one
     * the events would keep the processor awake or be lost while it sleeps, and the walk would not save any battery).
     */
    fun usable(list: List<SensorInfo>): Boolean {
        if (!WalkSensors.hasAll(list)) return false
        fun fifo(kind: String) = list.any { it.present && (it.kind == kind || it.kind == kind + "_wake") && it.fifoMax > 0 }
        return fifo(WalkSensorKinds.STEP_DETECTOR.name) && fifo(WalkSensorKinds.ROTATION.name)
    }

    /** The mode the shift runs in while the saving mode is on: live / 1 → "5", 5 → "15", 15 stays. Only for a person's shift. */
    fun savedMode(mode: String): String = when (mode) {
        "live", "1" -> "5"
        "5", "15" -> "15"
        else -> mode
    }

    /** The key of the battery log's `mode` column and of the forecast: the shift's real way of working, a short word. */
    fun modeKey(vehicle: Boolean, walkOn: Boolean, effective: String): String = when {
        vehicle -> "veh"
        walkOn -> "walk"
        else -> effective
    }
}

/**
 * The trial switch (only in `-PwalkTrial` builds): treat this phone's shifts in the one-minute mode as walk shifts, as if the
 * office and the policy had said so. Off until the tester turns it on; remembered. In a normal build it does not exist:
 * [active] is always false.
 */
class WalkAsWalkPref(private val store: FlagStore) {
    fun get(): Boolean = store.get() ?: false
    fun set(v: Boolean) = store.set(v)

    companion object {
        fun of(ctx: Context) = WalkAsWalkPref(object : FlagStore {
            private val p = ctx.applicationContext.getSharedPreferences("walkrec-prefs", Context.MODE_PRIVATE)
            override fun get(): Boolean? = if (p.contains("aswalk")) p.getBoolean("aswalk", false) else null
            override fun set(v: Boolean) { p.edit().putBoolean("aswalk", v).apply() }
        })

        /** The build is a trial build and the switch is on. */
        fun active(ctx: Context): Boolean = BuildConfig.WALK_TRIAL && of(ctx).get()
    }
}
