package com.biruni_gis.field

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper

/**
 * Records the shift with the screen locked: a foreground service of type "location" with a notification the
 * worker always sees (Pause / End). Positions come from the phone's own GPS (LocationManager, no Google services).
 * Everything goes to the sealed queue; the page relays it to the office when it runs.
 * It is started only by a tap in the app (never at boot, never from the background).
 */
class ShiftService : Service(), LocationListener {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var queue: FixQueue
    private var state = ShiftState()
    private var logic: ShiftLogic? = null
    private var listening = false
    private val ticker = object : Runnable {
        override fun run() {
            tick()
            main.postDelayed(this, TICK_MS)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        queue = FixQueue(this)
        channel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACT_START -> start()
            ACT_PAUSE, ACT_RESUME -> {
                val l = logic
                if (l == null) { stopSelf(); return START_NOT_STICKY }    // a stale notification button
                apply(if (intent.action == ACT_PAUSE) l.userPause(now()) else l.userResume(now()))
            }
            ACT_STOP -> apply(logic?.stop(now(), intent.getStringExtra("why") ?: "user") ?: ShiftLogic.Step(emptyList(), ShiftLogic.Action.STOP))
            ACT_POLICY -> policy()
            else -> {
                // restarted by the system without our intent: a location service may not start from the background,
                // so the shift waits for the worker (the page shows "interrupted, resume?")
                stopSelf()
                return START_NOT_STICKY
            }
        }
        return START_NOT_STICKY
    }

    private fun start() {
        state = ShiftState.load(this)
        if (!state.on || !ShiftState.validRoom(state.rt) || !ShiftState.validShift(state.sh)) {
            stopSelf()
            return
        }
        val type = if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTE_ID, note(), type) else startForeground(NOTE_ID, note())
        } catch (e: Exception) {
            // Android refused (no location permission, or the app was not visible): the page is told on its next drain
            ShiftState.load(this).copy(on = false).save(this)
            stopSelf()
            return
        }
        running = true
        val l = ShiftLogic(state.mode, HoursPolicy.parse(state.hours, state.tz), state.since, state.maxMs,
            if (state.lastFix > 0) state.lastFix else now())
        logic = l
        main.removeCallbacks(ticker)
        main.post(ticker)
        if (!l.paused) listen(true)
    }

    private fun policy() {
        state = ShiftState.load(this)
        val l = logic ?: return
        l.mode = state.mode
        l.hours = HoursPolicy.parse(state.hours, state.tz)
        if (listening) { listen(false); listen(true) }     // a new interval
        tick()
    }

    private fun tick() {
        val l = logic ?: return
        apply(l.tick(now()))
    }

    private fun apply(step: ShiftLogic.Step?) {
        step ?: return
        for (it in step.items) queue.add(state.rt, state.sh, it)
        when (step.action) {
            ShiftLogic.Action.PAUSE -> { listen(false); save(); notifyNow() }
            ShiftLogic.Action.RESUME -> { listen(true); save(); notifyNow() }
            ShiftLogic.Action.STOP -> finish()
            ShiftLogic.Action.NONE -> {}
        }
    }

    private fun finish() {
        listen(false)
        main.removeCallbacks(ticker)
        state = ShiftState.load(this).copy(on = false, paused = false)
        state.save(this)
        if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_REMOVE) else @Suppress("DEPRECATION") stopForeground(true)
        stopSelf()
    }

    @SuppressLint("MissingPermission")
    private fun listen(on: Boolean) {
        val lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        if (!on) {
            if (listening) lm.removeUpdates(this)
            listening = false
            return
        }
        if (listening) return
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            apply(logic?.stop(now(), "perm"))
            return
        }
        val every = ShiftState.intervalMs(state.mode)
        val minDist = if (state.mode == "live") 5f else 0f
        try {
            lm.requestLocationUpdates(LocationManager.GPS_PROVIDER, every, minDist, this, Looper.getMainLooper())
            listening = true
        } catch (e: Exception) {
            logic?.providerOff()
        }
    }

    override fun onLocationChanged(loc: Location) {
        val l = logic ?: return
        val t = now()      // the phone's clock, like the page's fixes; the PC corrects drift on arrival
        val pos = Items.pos(loc.latitude, loc.longitude, if (loc.hasAccuracy()) loc.accuracy else null,
            if (loc.hasAltitude()) loc.altitude else null, if (loc.hasSpeed()) loc.speed else null,
            if (loc.hasBearing()) loc.bearing else null, t)
        apply(l.onFix(t, pos))
        if (pos != null) {
            state = state.copy(lastFix = t)
            if (t - lastSaved > 30_000L) save()
        }
    }

    private var lastSaved = 0L

    private fun save() {
        val l = logic ?: return
        state = ShiftState.load(this).copy(lastFix = l.lastFix, paused = l.paused)
        state.save(this)
        lastSaved = now()
    }

    override fun onProviderDisabled(provider: String) { logic?.providerOff() }
    override fun onProviderEnabled(provider: String) {}
    @Deprecated("old API") override fun onStatusChanged(provider: String?, status: Int, extras: android.os.Bundle?) {}

    override fun onDestroy() {
        running = false
        listen(false)
        main.removeCallbacks(ticker)
        if (logic != null) save()
        super.onDestroy()
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        // the worker swiped the app away: the shift goes on (the notification stays); the page resumes relaying later
        super.onTaskRemoved(rootIntent)
    }

    private fun now() = System.currentTimeMillis()

    private fun channel() {
        if (Build.VERSION.SDK_INT < 26) return
        val nm = getSystemService(NotificationManager::class.java)
        val ch = NotificationChannel(CHANNEL, getString(R.string.channel_shift), NotificationManager.IMPORTANCE_LOW)
        ch.setShowBadge(false)
        nm.createNotificationChannel(ch)
    }

    private fun notifyNow() {
        getSystemService(NotificationManager::class.java).notify(NOTE_ID, note())
    }

    private fun note(): Notification {
        val s = ShiftState.load(this)
        val paused = logic?.paused ?: s.paused
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
        fun act(a: String, code: Int) = PendingIntent.getService(this, code,
            Intent(this, ShiftService::class.java).setAction(a), PendingIntent.FLAG_IMMUTABLE)
        val title = s.title.ifBlank { getString(R.string.shift_title) }
        val text = if (paused) getString(R.string.shift_paused) else s.text.ifBlank { getString(R.string.shift_text) }
        val b = (if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL)
                 else @Suppress("DEPRECATION") Notification.Builder(this))
            .setSmallIcon(R.drawable.ic_shift)
            .setContentTitle(title)
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(open)
            .setCategory(Notification.CATEGORY_SERVICE)
        val pauseTxt = if (paused) getString(R.string.shift_resume) else s.pauseTxt.ifBlank { getString(R.string.shift_pause) }
        b.addAction(Notification.Action.Builder(null, pauseTxt, act(if (paused) ACT_RESUME else ACT_PAUSE, 1)).build())
        b.addAction(Notification.Action.Builder(null, s.stopTxt.ifBlank { getString(R.string.shift_stop) }, act(ACT_STOP, 2)).build())
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        return b.build()
    }

    companion object {
        const val ACT_START = "start"
        const val ACT_PAUSE = "pause"
        const val ACT_RESUME = "resume"
        const val ACT_STOP = "stop"
        const val ACT_POLICY = "policy"
        private const val CHANNEL = "shift"
        private const val NOTE_ID = 7
        private const val TICK_MS = 60_000L

        /** Whether the service runs in this process now (a shift saved as on but not running was killed). */
        @Volatile var running = false

        fun send(ctx: Context, action: String, extra: (Intent) -> Unit = {}) {
            val i = Intent(ctx, ShiftService::class.java).setAction(action).also(extra)
            if (action == ACT_START && Build.VERSION.SDK_INT >= 26) ctx.startForegroundService(i) else ctx.startService(i)
        }
    }
}
