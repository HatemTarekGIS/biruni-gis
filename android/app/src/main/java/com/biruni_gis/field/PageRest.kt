package com.biruni_gis.field

/**
 * Whether the page rests behind another app (its timers stopped). `WebView.pauseTimers()` stops the layout, parsing and
 * JavaScript timers of every WebView of the process, not only of the one it is called on, and the shift's service keeps the
 * process alive when the Activity is closed. So the stop outlives the Activity that asked for it: every new page, every return
 * to the front and every end of an Activity starts the timers again, whatever this Activity itself remembers.
 */
class PageRest(private val timers: Timers) {
    interface Timers {
        fun pauseAll()
        fun resumeAll()
    }

    var resting = false
        private set

    fun rest() { resting = true; timers.pauseAll() }

    /** A new page, the front, or the end of the Activity. Harmless when nothing was stopped. */
    fun wake() { resting = false; timers.resumeAll() }
}
