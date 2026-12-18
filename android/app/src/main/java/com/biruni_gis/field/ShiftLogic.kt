package com.biruni_gis.field

import org.json.JSONObject

/**
 * The shift's rules, without Android (tested on the JVM): which items a fix or a clock tick produces, and when
 * the service must pause, resume or stop. The same rules as the page: a gap after a silence, pause outside the
 * work hours (and resume inside them), the end after maxMs.
 * A vehicle shift (kind "vehicle") keeps the same pause, resume, hours and cap; its positions and gaps come from
 * TrackPolicy (VehicleCore), not from here: onFix only keeps the time of the last position.
 * The same holds while a walk is in force (`walk`: WalkPolicy via WalkCore decides what is kept); when the walk ends (a
 * fallback to timed fixes, the saving mode) the service clears the flag and the timed rules apply again.
 */
class ShiftLogic(
    var mode: String,
    var hours: HoursPolicy,
    val since: Long,
    val maxMs: Long,
    var lastFix: Long,
    var pausedBy: String? = null,     // null, "hours" or "user"
    val vehicle: Boolean = false,
    var walk: Boolean = false,
) {
    enum class Action { NONE, PAUSE, RESUME, STOP }

    data class Step(val items: List<JSONObject>, val action: Action = Action.NONE)

    private var silentWhy: String? = null

    val paused get() = pausedBy != null

    /** The location provider was switched off: the next gap is "gpsoff", not "nofix". */
    fun providerOff() { silentWhy = "gpsoff" }

    fun onFix(t: Long, pos: JSONObject?): Step {
        if (paused || pos == null) return Step(emptyList())
        if (vehicle || walk) { lastFix = t; silentWhy = null; return Step(emptyList()) }
        val out = ArrayList<JSONObject>()
        if (lastFix > 0 && t - lastFix > ShiftState.gapAfterMs(mode)) {
            Items.gap(t, t - lastFix, silentWhy ?: "nofix")?.let { out.add(it) }
        }
        silentWhy = null
        lastFix = t
        out.add(pos)
        return Step(out)
    }

    /** A vehicle shift handed out something (a position, a beat): the shift is alive as of now. */
    fun touch(t: Long) { if (t > lastFix) lastFix = t }

    fun tick(now: Long): Step {
        if (now - since >= maxMs) return Step(listOfNotNull(Items.event(now, "end", "cap")), Action.STOP)
        val inside = hours.inHours(now)
        if (!inside && pausedBy == null) {
            pausedBy = "hours"
            return Step(listOfNotNull(Items.event(now, "pause", "hours")), Action.PAUSE)
        }
        if (inside && pausedBy == "hours") {
            pausedBy = null
            lastFix = now      // the paused time is not a gap
            return Step(listOfNotNull(Items.event(now, "resume", "hours")), Action.RESUME)
        }
        return Step(emptyList())
    }

    fun userPause(now: Long): Step {
        if (pausedBy == "user") return Step(emptyList())
        pausedBy = "user"
        return Step(listOfNotNull(Items.event(now, "pause", "user")), Action.PAUSE)
    }

    fun userResume(now: Long): Step {
        if (pausedBy != "user") return Step(emptyList())
        pausedBy = null
        lastFix = now
        val back = tick(now)      // outside the hours it pauses again at once
        return Step(listOfNotNull(Items.event(now, "resume", "user")) + back.items,
            if (back.action == Action.NONE) Action.RESUME else back.action)
    }

    fun stop(now: Long, why: String): Step = Step(listOfNotNull(Items.event(now, "end", why)), Action.STOP)
}
