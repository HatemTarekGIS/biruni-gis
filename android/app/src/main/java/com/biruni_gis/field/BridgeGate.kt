package com.biruni_gis.field

/**
 * Which bridge operations need the app in front of the user, without Android in it so it runs in plain unit tests.
 * Anything that starts something visible to the phone's owner (a recording, the location or satellite monitor, a
 * browser sign-in, a settings screen, a share sheet) is refused with {ok:false, err:"hidden"} while the app is behind
 * another one, so a page that runs in the background cannot start them. The check is made when the page's request
 * first arrives; the steps that continue after a permission dialog are not checked again (the dialog needed the
 * app in front already). `shiftSaver` (the saving mode) is one of them: it changes how the phone tracks, so only from the
 * front; `walkFix` (the step-placed position for a photo) is not: a photo taken just now asks it and nothing starts.
 */
object BridgeGate {
    /** Ops that need the app in front. */
    val FRONT_ONLY = setOf("shiftStart", "gnssStart", "driveLink", "drivePick", "openSettings", "shareText", "batteryLog", "walkRec", "shiftSaver")

    /** resumingSameShift: shiftStart for the shift that is already running (the page picks it up again after being
     *  killed or reloaded behind another app: recording must not stop for that). */
    fun hidden(op: String, appInFront: Boolean, resumingSameShift: Boolean = false): Boolean {
        if (op !in FRONT_ONLY || appInFront) return false
        return !(op == "shiftStart" && resumingSameShift)
    }
}
