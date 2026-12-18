package com.biruni_gis.field

import android.content.Context

/** What the app remembers of the running shift (no room key, no secret: rt is a hash of the room). `send`: native sending
 *  was accepted for this shift (the settings themselves are in the KeyVault, sealed, and gone when the shift ends).
 *  `walk`: this is a walk shift (WalkGate: the mode is still "1"; the fix timing and the step data come from WalkCore); it is
 *  cleared when the sensors fall silent and the shift goes back to timed fixes. `saver`: the saving mode is on (local, for
 *  this shift only: the next shift starts without it). */
data class ShiftState(
    val on: Boolean = false,
    val rt: String = "",
    val sh: String = "",
    val mode: String = "live",
    val hours: String = "[]",
    val tz: Int = 0,
    val since: Long = 0,
    val maxMs: Long = 12 * 3_600_000L,
    val lastFix: Long = 0,
    val paused: Boolean = false,
    val title: String = "",
    val text: String = "",
    val pauseTxt: String = "",
    val stopTxt: String = "",
    val kind: String = "person",
    val send: Boolean = false,
    val walk: Boolean = false,
    val saver: Boolean = false,
) {
    val vehicle get() = kind == "vehicle"

    /** The mode the shift runs in now: the saving mode slows a person's shift down (a vehicle's own policy is not touched). */
    val effMode: String get() = if (saver && !vehicle) WalkGate.savedMode(mode) else mode

    /** The walk is in force: a walk shift, effective mode "1" (the saving mode and a page's mode change end it). */
    val walkOn: Boolean get() = walk && !vehicle && effMode == "1"

    /** The key of the battery log's mode column and of the forecast. */
    val modeKey: String get() = WalkGate.modeKey(vehicle, walkOn, effMode)

    fun save(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putBoolean("on", on).putString("rt", rt).putString("sh", sh).putString("mode", mode)
            .putString("hours", hours).putInt("tz", tz).putLong("since", since).putLong("maxMs", maxMs)
            .putLong("lastFix", lastFix).putBoolean("paused", paused).putString("title", title)
            .putString("text", text).putString("pauseTxt", pauseTxt).putString("stopTxt", stopTxt)
            .putString("kind", kind).putBoolean("send", send).putBoolean("walk", walk).putBoolean("saver", saver)
            .apply()
    }

    companion object {
        private const val PREFS = "shift"
        val MODES = setOf("live", "1", "5", "15")
        val KINDS = setOf("person", "vehicle")
        private val ID_RE = Regex("^[A-Za-z0-9_-]{6,16}$")
        private val RT_RE = Regex("^[0-9a-f]{32}$")

        fun validShift(sh: String?) = sh != null && ID_RE.matches(sh)
        fun validRoom(rt: String?) = rt != null && RT_RE.matches(rt)

        fun load(ctx: Context): ShiftState {
            val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            return ShiftState(
                on = p.getBoolean("on", false), rt = p.getString("rt", "") ?: "", sh = p.getString("sh", "") ?: "",
                mode = p.getString("mode", "live") ?: "live", hours = p.getString("hours", "[]") ?: "[]",
                tz = p.getInt("tz", 0), since = p.getLong("since", 0), maxMs = p.getLong("maxMs", 12 * 3_600_000L),
                lastFix = p.getLong("lastFix", 0), paused = p.getBoolean("paused", false),
                title = p.getString("title", "") ?: "", text = p.getString("text", "") ?: "",
                pauseTxt = p.getString("pauseTxt", "") ?: "", stopTxt = p.getString("stopTxt", "") ?: "",
                kind = p.getString("kind", "person")?.takeIf { it in KINDS } ?: "person", send = p.getBoolean("send", false),
                walk = p.getBoolean("walk", false), saver = p.getBoolean("saver", false),
            )
        }

        /** How often the app takes a position in each tracking mode. */
        fun intervalMs(mode: String) = when (mode) {
            "1" -> 60_000L
            "5" -> 300_000L
            "15" -> 900_000L
            else -> 5_000L
        }

        /** No fix for longer than this is a gap (the page uses 60 s in live mode). */
        fun gapAfterMs(mode: String) = if (mode == "live") 60_000L else intervalMs(mode) + 60_000L
    }
}
