package com.biruni_gis.field

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager

/**
 * Keeps the app's process (and the page in its WebView) alive while the app is behind another one and the phone still
 * has work to send: a foreground service of type "dataSync". It sends nothing itself and holds no data: the page does
 * the sending, this only stops the phone from freezing it. The notification shows counts only, never a room, a name
 * or a file. MainActivity starts it when it goes behind (WorkPolicy.start) and stops it when it is back in front.
 * It is not a location service: a hidden WebView gets no position fixes (ShiftService does that).
 */
class WorkService : Service() {
    private var lock: PowerManager.WakeLock? = null
    private var ended = false
    private var startId = 0
    private var cur = WorkPolicy.Work()
    private var shownKind: WorkPolicy.Kind? = null
    private var shownCount = -1

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        channel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        this.startId = startId
        cur = seed
        // a service started with startForegroundService must show its notification at once, whatever happens next
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTE_ID, note(), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            else startForeground(NOTE_ID, note())
        } catch (e: Exception) {
            // Android refused (the app was not allowed to start it just then): the page simply works as before
            end()
            return START_NOT_STICKY
        }
        ended = false
        live = this
        running = true
        if (intent == null || !wanted) end()
        else {
            shownKind = WorkPolicy.kind(cur)
            shownCount = if (shownKind == WorkPolicy.Kind.SENDING) cur.s else 0
        }
        return START_NOT_STICKY
    }

    /** Called by the bridge's ticker (main thread) with what the page last said. */
    fun evaluate(w: WorkPolicy.Work) {
        if (ended) return
        cur = w
        val now = System.currentTimeMillis()
        if (!WorkPolicy.keep(w, startedAt, now)) {
            end()
            return
        }
        holdLock(WorkPolicy.wake(w, now, startedAt))
        val kind = WorkPolicy.kind(w)
        val count = if (kind == WorkPolicy.Kind.SENDING) w.s else 0
        if (kind != shownKind || count != shownCount) {
            shownKind = kind
            shownCount = count
            getSystemService(NotificationManager::class.java).notify(NOTE_ID, note())
        }
    }

    private fun holdLock(on: Boolean) {
        if (!on) {
            lock?.let { if (it.isHeld) it.release() }
            return
        }
        val l = lock ?: getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "biruni:work")
            .also { it.setReferenceCounted(false); lock = it }
        l.acquire(WorkPolicy.PROGRESS_MS)     // timed: it can never be left held
    }

    /** Android 15+: a dataSync service may run 6 hours a day; the system tells us when it is up. */
    override fun onTimeout(startId: Int, fgsType: Int) {
        end()
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        super.onTaskRemoved(rootIntent)
        end()
    }

    private fun end() {
        if (ended) return
        ended = true
        lock?.let { if (it.isHeld) it.release() }
        lock = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf(startId)       // a newer start already queued keeps the service (its onStartCommand begins again)
        running = false
        if (live === this) live = null
        onEnd?.invoke()
    }

    override fun onDestroy() {
        lock?.let { if (it.isHeld) it.release() }
        lock = null
        if (live === this) { live = null; running = false }
        super.onDestroy()
    }

    private fun channel() {
        val ch = NotificationChannel(CHANNEL, getString(R.string.channel_work), NotificationManager.IMPORTANCE_LOW)
        ch.setShowBadge(false)
        getSystemService(NotificationManager::class.java).createNotificationChannel(ch)
    }

    private fun note(): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
        val w = cur
        val (title, text) = when (WorkPolicy.kind(w)) {
            WorkPolicy.Kind.SENDING -> getString(R.string.work_title) to
                resources.getQuantityString(R.plurals.work_left, w.s, w.s)
            WorkPolicy.Kind.WAITING -> getString(R.string.work_wait_title) to null
            WorkPolicy.Kind.READY -> getString(R.string.work_ready) to getString(R.string.work_ready_text)
        }
        val b = Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_work)
            .setColor(getColor(R.color.brand))
            .setContentTitle(title)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setCategory(Notification.CATEGORY_PROGRESS)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setContentIntent(open)      // a tap opens the app, which stops this service
        if (text != null) b.setContentText(text)
        // a short trip to the camera shows nothing: the notification appears only if the service lasts a few seconds
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_DEFERRED)
        return b.build()
    }

    companion object {
        private const val CHANNEL = "work"
        private const val NOTE_ID = 8

        /** Whether the service runs in this process now. */
        @Volatile var running = false
        @Volatile var live: WorkService? = null
        /** The activity wants the service (set by start, cleared by stop): a start that arrives late is ended at once. */
        @Volatile var wanted = false
        @Volatile var startedAt = 0L
        /** What the page last said when the service was asked for: its first notification. */
        @Volatile private var seed = WorkPolicy.Work()
        /** Called when the service ends by itself (idle, timeout, task removed) so the activity can pause its page. */
        @Volatile var onEnd: (() -> Unit)? = null

        /** false = Android refused (never mind: the page works as before). */
        fun start(ctx: Context, w: WorkPolicy.Work = WorkPolicy.Work()): Boolean {
            wanted = true
            seed = w
            startedAt = System.currentTimeMillis()
            return try {
                ctx.startForegroundService(Intent(ctx, WorkService::class.java))
                true
            } catch (e: Exception) {
                wanted = false
                false
            }
        }

        /** Never stopService(): stopping before startForeground ran would crash. The service ends itself. */
        fun stop() {
            wanted = false
            live?.end()
        }
    }
}
