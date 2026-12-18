package com.biruni_gis.field

import android.app.Activity
import android.app.AlertDialog
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.format.Formatter
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import java.text.NumberFormat

/**
 * The walk trial screen (only a build made with -PwalkTrial can open it, from the launcher shortcut "Walk trial"): start the
 * recorder, stop it, share the file, delete it, and one live row (time, positions, steps, file size). Everything it shows
 * comes from WalkRecState; the recording itself lives in the foreground service, so closing this screen never stops it.
 * Built in code (no layout files); colours come from the walk_* resources, which have a dark variant.
 */
class WalkTrialActivity : Activity() {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var timer: TextView
    private lateinit var status: TextView
    private lateinit var statFixes: TextView
    private lateinit var statSteps: TextView
    private lateinit var statSize: TextView
    private lateinit var primary: Button
    private lateinit var share: Button
    private lateinit var delete: Button
    private lateinit var wakeSwitch: Switch
    private val wakePref by lazy { WalkWakePref.of(this) }
    private val asWalkPref by lazy { WalkAsWalkPref.of(this) }
    private var msg = ""                    // a reason from this screen's own last action, shown until a recording starts
    private val starter = WalkStarter(this, REQ_WALK) { r -> onStarted(r) }
    private val tick = object : Runnable {
        override fun run() {
            refresh()
            main.postDelayed(this, 1000L)
        }
    }

    private fun dp(v: Int) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()
    private fun color(id: Int) = getColor(id)
    private val night get() = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        title = getString(R.string.walk_trial)
        val ctl = WindowCompat.getInsetsController(window, window.decorView)
        ctl.isAppearanceLightNavigationBars = !night
        if (Build.VERSION.SDK_INT >= 33) setRecentsScreenshotEnabled(false)      // no recents thumbnail of a screen about positions
        setContentView(build())
        refresh()
    }

    private fun build(): View {
        val root = FrameLayout(this)
        root.setBackgroundColor(color(R.color.walk_bg))
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val scroll = ScrollView(this).apply { isFillViewport = true; addView(col, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT) }
        root.addView(scroll, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))

        // the brand band: under the status bar, with the title
        val head = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(color(if (night) R.color.brand_dark else R.color.brand))
            setPadding(dp(20), dp(20), dp(20), dp(20))
        }
        head.addView(text(getString(R.string.walk_trial), 22f, Color.WHITE, bold = true))
        head.addView(text(getString(R.string.walk_trial_sub), 14f, 0xE6FFFFFF.toInt()).apply { setPadding(0, dp(4), 0, 0) })
        col.addView(head, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)

        val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(16), dp(16), dp(24)) }
        col.addView(body, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)

        // the live card: time, a one-line message, then the row of numbers
        val card = card()
        timer = text("00:00", 52f, color(R.color.walk_text), bold = true).apply {
            gravity = Gravity.CENTER
            textDirection = View.TEXT_DIRECTION_LTR
            typeface = Typeface.create("sans-serif-light", Typeface.NORMAL)
        }
        card.addView(timer, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        status = text("", 15f, color(R.color.walk_muted)).apply { gravity = Gravity.CENTER; setPadding(0, dp(4), 0, dp(14)) }
        card.addView(status, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        val stats = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        statFixes = stat(stats, R.string.walk_stat_fixes)
        statSteps = stat(stats, R.string.walk_stat_steps)
        statSize = stat(stats, R.string.walk_stat_size)
        card.addView(stats, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        body.addView(card, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)

        // the mode of the recording: complete (the processor kept awake) or free to sleep, remembered
        val mode = card().apply { setPadding(dp(16), dp(12), dp(16), dp(12)) }
        wakeSwitch = Switch(this).apply {
            setText(R.string.walk_wake)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
            setTextColor(color(R.color.walk_text))
            textAlignment = View.TEXT_ALIGNMENT_VIEW_START
            thumbTintList = ColorStateList(arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(color(R.color.walk_primary), color(R.color.walk_muted)))
            trackTintList = ColorStateList(arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(color(R.color.walk_ripple), color(R.color.walk_outline)))
            isChecked = wakePref.get()
            setOnCheckedChangeListener { _, on -> wakePref.set(on) }
        }
        mode.addView(wakeSwitch, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        mode.addView(text(getString(R.string.walk_wake_hint), 13f, color(R.color.walk_muted)).apply { setPadding(0, dp(6), 0, 0) })
        body.addView(mode, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(12) })

        // the trial's shift switch: this phone's one-minute shifts run as walk shifts (WalkGate), as if the office and policy asked
        val asWalk = card().apply { setPadding(dp(16), dp(12), dp(16), dp(12)) }
        val asWalkSwitch = Switch(this).apply {
            setText(R.string.walk_aswalk)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
            setTextColor(color(R.color.walk_text))
            textAlignment = View.TEXT_ALIGNMENT_VIEW_START
            thumbTintList = ColorStateList(arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(color(R.color.walk_primary), color(R.color.walk_muted)))
            trackTintList = ColorStateList(arrayOf(intArrayOf(android.R.attr.state_checked), intArrayOf()),
                intArrayOf(color(R.color.walk_ripple), color(R.color.walk_outline)))
            isChecked = asWalkPref.get()
            setOnCheckedChangeListener { _, on -> asWalkPref.set(on) }
        }
        asWalk.addView(asWalkSwitch, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        asWalk.addView(text(getString(R.string.walk_aswalk_hint), 13f, color(R.color.walk_muted)).apply { setPadding(0, dp(6), 0, 0) })
        body.addView(asWalk, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = dp(12) })

        primary = button(R.string.walk_start, filled = true).also { it.setOnClickListener { onPrimary() } }
        body.addView(primary, bar().apply { topMargin = dp(16) })
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        share = button(R.string.walk_share, filled = false).also { it.setOnClickListener { onShare() } }
        delete = button(R.string.walk_delete, filled = false, danger = true).also { it.setOnClickListener { onDelete() } }
        row.addView(share, LinearLayout.LayoutParams(0, dp(52), 1f).apply { marginEnd = dp(6) })
        row.addView(delete, LinearLayout.LayoutParams(0, dp(52), 1f).apply { marginStart = dp(6) })
        body.addView(row, bar().apply { topMargin = dp(10) })

        body.addView(text(getString(R.string.walk_hint), 13f, color(R.color.walk_muted)).apply { setPadding(dp(4), dp(18), dp(4), 0) })

        ViewCompat.setOnApplyWindowInsetsListener(root) { _, insets ->
            val b = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            head.setPadding(dp(20) + b.left, dp(20) + b.top, dp(20) + b.right, dp(20))
            body.setPadding(dp(16) + b.left, dp(16), dp(16) + b.right, dp(24) + b.bottom)
            WindowInsetsCompat.CONSUMED
        }
        return root
    }

    private object Color { const val WHITE = 0xFFFFFFFF.toInt() }

    private fun bar() = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(52))

    private fun text(s: String, sp: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
        text = s
        setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
        setTextColor(color)
        if (bold) typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        textAlignment = View.TEXT_ALIGNMENT_VIEW_START
    }

    private fun card() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(16), dp(22), dp(16), dp(18))
        background = GradientDrawable().apply {
            setColor(color(R.color.walk_card))
            cornerRadius = dp(18).toFloat()
            setStroke(dp(1), color(R.color.walk_outline))
        }
    }

    /** One column of the numbers row: the value, and under it what it is. */
    private fun stat(parent: LinearLayout, label: Int): TextView {
        val c = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL }
        val v = text("0", 22f, color(R.color.walk_text), bold = true).apply { gravity = Gravity.CENTER; textDirection = View.TEXT_DIRECTION_LTR }
        val l = text(getString(label), 13f, color(R.color.walk_muted)).apply { gravity = Gravity.CENTER }
        c.addView(v)
        c.addView(l)
        parent.addView(c, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        return v
    }

    private fun button(label: Int, filled: Boolean, danger: Boolean = false): Button = Button(this).apply {
        setText(label)
        isAllCaps = false
        stateListAnimator = null
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        val fg = if (filled) color(R.color.walk_on_primary) else color(if (danger) R.color.walk_danger else R.color.walk_primary)
        setTextColor(fg)
        val shape = GradientDrawable().apply {
            cornerRadius = dp(14).toFloat()
            if (filled) setColor(color(R.color.walk_primary)) else { setColor(color(R.color.walk_card)); setStroke(dp(1), color(R.color.walk_outline)) }
        }
        background = RippleDrawable(ColorStateList.valueOf(color(R.color.walk_ripple)), shape, null)
        minHeight = dp(52)
        minimumHeight = dp(52)
    }

    private fun paintPrimary(stop: Boolean) {
        primary.setText(if (stop) R.string.walk_stop else R.string.walk_start)
        val c = if (stop) color(R.color.walk_danger) else color(R.color.walk_primary)
        val shape = GradientDrawable().apply { cornerRadius = dp(14).toFloat(); setColor(c) }
        primary.background = RippleDrawable(ColorStateList.valueOf(color(R.color.walk_ripple)), shape, null)
        primary.setTextColor(if (stop && !night) Color.WHITE else color(R.color.walk_on_primary))
    }

    override fun onResume() {
        super.onResume()
        main.removeCallbacks(tick)
        main.post(tick)
    }

    override fun onPause() {
        main.removeCallbacks(tick)
        super.onPause()
    }

    // ---- the buttons
    private fun onPrimary() {
        if (WalkRecState.on) {
            WalkRecorder.stop(this)
            return
        }
        val have = WalkRecFiles.current(this)
        if (have == null) { begin(); return }
        AlertDialog.Builder(this)
            .setTitle(R.string.walk_new_title)
            .setMessage(R.string.walk_new_msg)
            .setNegativeButton(R.string.walk_cancel, null)
            .setPositiveButton(R.string.walk_yes_start) { _, _ -> begin() }
            .show()
    }

    private fun begin() {
        msg = ""
        primary.isEnabled = false          // until the service answers (the next tick turns it back on)
        starter.go(wakeSwitch.isChecked)
    }

    private fun onStarted(r: String) {
        if (r != "ok") { msg = reasonText(r); WalkRecState.why = r }
        primary.isEnabled = true
        refresh()
    }

    private fun onShare() {
        if (!WalkRecFiles.share(this, getString(R.string.walk_share_title))) {
            msg = getString(R.string.walk_err_share)
            refresh()
        }
    }

    private fun onDelete() {
        AlertDialog.Builder(this)
            .setTitle(R.string.walk_delete_title)
            .setMessage(R.string.walk_delete_msg)
            .setNegativeButton(R.string.walk_cancel, null)
            .setPositiveButton(R.string.walk_yes_delete) { _, _ -> WalkRecFiles.delete(this); msg = ""; WalkRecState.why = ""; refresh() }
            .show()
    }

    @Deprecated("Activity results")
    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        @Suppress("DEPRECATION")
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_WALK) starter.onResult()
    }

    // ---- the live row
    private fun reasonText(why: String): String = getString(when (why) {
        "location" -> R.string.walk_err_location
        "notify" -> R.string.walk_err_notify
        "steps" -> R.string.walk_err_steps
        "sensors" -> R.string.walk_err_sensors
        "shift" -> R.string.walk_err_shift
        "gps" -> R.string.walk_err_gps
        "busy" -> R.string.walk_err_busy
        "fgs" -> R.string.walk_err_fgs
        else -> R.string.walk_err_fgs
    })

    private fun endText(why: String): String? = when (why) {
        "user" -> getString(R.string.walk_state_user)
        "time" -> getString(R.string.walk_state_time)
        "size" -> getString(R.string.walk_state_size)
        "shift" -> getString(R.string.walk_state_shift)
        "io" -> getString(R.string.walk_state_io)
        else -> null
    }

    private fun refresh() {
        val on = WalkRecState.on
        val file = if (on) null else WalkRecFiles.current(this)
        val el = WalkRecState.elapsedMs(SystemClock.elapsedRealtime())
        timer.text = clock(el)
        val nf = NumberFormat.getIntegerInstance()
        statFixes.text = nf.format(WalkRecState.fixes.get())
        statSteps.text = nf.format(WalkRecState.steps.get())
        val size = if (on) WalkRecState.bytes else file?.length() ?: 0L
        statSize.text = Formatter.formatShortFileSize(this, size)
        val why = WalkRecState.why
        status.text = when {
            on -> if (WalkRecState.gpsOff) getString(R.string.walk_err_gps) else getString(R.string.walk_state_rec)
            msg.isNotEmpty() -> msg
            why.isNotEmpty() && endText(why) != null -> endText(why)!!
            why.isNotEmpty() -> reasonText(why)
            file != null -> getString(R.string.walk_state_have)
            else -> getString(R.string.walk_state_idle)
        }
        paintPrimary(on)
        wakeSwitch.isEnabled = !on                // the mode is chosen before a recording, not during it
        primary.isEnabled = true
        share.isEnabled = !on && file != null
        delete.isEnabled = !on && file != null
        share.alpha = if (share.isEnabled) 1f else 0.4f
        delete.alpha = if (delete.isEnabled) 1f else 0.4f
    }

    private fun clock(ms: Long): String {
        val s = ms / 1000
        val h = s / 3600
        val m = (s % 3600) / 60
        val sec = s % 60
        return if (h > 0) String.format(java.util.Locale.ROOT, "%d:%02d:%02d", h, m, sec) else String.format(java.util.Locale.ROOT, "%02d:%02d", m, sec)
    }

    companion object {
        private const val REQ_WALK = 31
    }
}
