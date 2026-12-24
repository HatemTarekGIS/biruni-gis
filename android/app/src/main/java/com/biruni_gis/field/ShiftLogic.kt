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
    private var over = false          // the `end` was handed out: nothing may stand behind it

    val paused get() = pausedBy != null

    /** The location provider was switched off: the next gap is "gpsoff", not "nofix". */
    fun providerOff() { silentWhy = "gpsoff" }

    /** The hours or the cap no longer allow recording at `t`, whether or not a tick has said so yet. */
    private fun closedAt(t: Long) = t - since >= maxMs || !hours.inHours(t)

    fun onFix(t: Long, pos: JSONObject?): Step {
        if (over || paused || pos == null || closedAt(t)) return Step(emptyList())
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
        if (over) return Step(emptyList())
        if (now - since >= maxMs) return stop(now, "cap")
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

    /** When the clock alone changes something next (wall ms, never null: at the latest the cap): the end of the hours, their
     *  next start while they hold the shift paused, or the cap. The phone sets its alarm for it, because a sleeping phone gets no
     *  tick. A pause by the worker is not ended by the hours, so only the cap is left then. */
    fun nextChange(now: Long): Long {
        val cap = since + maxMs
        val h = if (pausedBy == "user") null else hours.nextChange(now)
        return if (h == null) cap else minOf(h, cap)
    }

    fun userPause(now: Long): Step {
        if (over || pausedBy == "user") return Step(emptyList())
        pausedBy = "user"
        return Step(listOfNotNull(Items.event(now, "pause", "user")), Action.PAUSE)
    }

    fun userResume(now: Long): Step {
        if (over || pausedBy != "user") return Step(emptyList())
        pausedBy = null
        lastFix = now
        val back = tick(now)      // outside the hours it pauses again at once
        return Step(listOfNotNull(Items.event(now, "resume", "user")) + back.items,
            if (back.action == Action.NONE) Action.RESUME else back.action)
    }

    fun stop(now: Long, why: String): Step {
        if (over) return Step(emptyList())
        over = true
        return Step(listOfNotNull(Items.event(now, "end", why)), Action.STOP)
    }

    companion object {
        /** The end of a shift whose service was killed (nothing runs that could say it): what the office still has to be told, from
         *  the saved state. Empty when no shift is open. */
        fun lateEnd(s: ShiftState, now: Long, why: String): List<JSONObject> =
            if (!s.on || !ShiftState.validRoom(s.rt) || !ShiftState.validShift(s.sh)) emptyList()
            else listOfNotNull(Items.event(now, "end", why))
    }
}
