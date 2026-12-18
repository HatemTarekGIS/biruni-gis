package com.biruni_gis.field

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import androidx.core.content.FileProvider
import java.io.BufferedOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.OutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.atomic.AtomicLong

/**
 * The recorder file, written exactly in the contract's text format (UTF-8, one row per line):
 *
 *   #biruni-walkrec 1
 *   #sensors <inventory>                      (WalkSensors.inventory)
 *   #wake 1|0                                 1 = the recorder held a partial wake lock (a complete recording), 0 = the processor was free to sleep
 *   #variant default|wake                     which sensor variants were registered (default = the non-wake-up ones)
 *   G,ns,wall,lat,lon,acc,speed,speedAcc,bearing,alt,gt   a GPS fix, 1 Hz
 *   S,ns                                      a step (step detector)
 *   C,ns,count                                the step counter's value (steps since boot)
 *   R,ns,x,y,z,w                              the game rotation vector's quaternion, 10 Hz
 *   B,ns,uah,level                            the battery: charge counter in microampere-hours (-1 unknown), level percent
 *   M,ns                                      the significant-motion trigger fired
 *
 * ns = the event's timestamp on the SystemClock.elapsedRealtimeNanos clock (for G: Location.getElapsedRealtimeNanos).
 * wall (G) = the phone's own clock in ms when the fix arrived; gt (G) = the fix's GPS time in ms (Location.getTime), empty when
 * absent. A value the phone does not give is an empty field. The formatters return null for a row that cannot be written
 * (a position that is not a number, a negative time): such a row is dropped, never an error.
 */
object WalkRecFormat {
    const val HEADER = "#biruni-walkrec 1"

    private fun f(v: Double, d: Int): String = String.format(Locale.ROOT, "%." + d + "f", v)
    private fun opt(v: Float?, d: Int): String = if (v == null || !v.isFinite()) "" else f(v.toDouble(), d)
    private fun optD(v: Double?, d: Int): String = if (v == null || !v.isFinite()) "" else f(v, d)

    fun g(ns: Long, wallMs: Long, lat: Double, lon: Double, acc: Float?, speed: Float?, speedAcc: Float?, bearing: Float?,
          alt: Double?, gpsTimeMs: Long): String? {
        if (ns < 0 || wallMs < 0) return null
        if (!lat.isFinite() || !lon.isFinite() || Math.abs(lat) > 90.0 || Math.abs(lon) > 180.0) return null
        return "G,$ns,$wallMs,${f(lat, 7)},${f(lon, 7)},${opt(acc, 1)},${opt(speed, 2)},${opt(speedAcc, 2)},${opt(bearing, 1)}," +
            "${optD(alt, 1)},${if (gpsTimeMs > 0) gpsTimeMs.toString() else ""}"
    }

    /** The third header line: how the recording was made. */
    fun wake(on: Boolean) = "#wake " + (if (on) "1" else "0")

    /** The fourth: `default` (the non-wake-up sensors) or `wake`. */
    fun variant(wake: Boolean) = "#variant " + (if (wake) "wake" else "default")

    fun s(ns: Long): String? = if (ns < 0) null else "S,$ns"

    fun c(ns: Long, count: Long): String? = if (ns < 0 || count < 0) null else "C,$ns,$count"

    fun r(ns: Long, x: Float, y: Float, z: Float, w: Float): String? {
        if (ns < 0 || !x.isFinite() || !y.isFinite() || !z.isFinite() || !w.isFinite()) return null
        return "R,$ns,${f(x.toDouble(), 5)},${f(y.toDouble(), 5)},${f(z.toDouble(), 5)},${f(w.toDouble(), 5)}"
    }

    /** uah: -1 when the phone does not say; level: percent 0..100, -1 unknown. */
    fun b(ns: Long, uah: Long, level: Int): String? {
        if (ns < 0) return null
        return "B,$ns,${if (uah > 0) uah else -1},${if (level in 0..100) level else -1}"
    }

    fun m(ns: Long): String? = if (ns < 0) null else "M,$ns"
}

/** The two limits of a recording, whichever comes first. */
object WalkRecCaps {
    const val MAX_BYTES = 16L * 1024 * 1024
    const val MAX_MS = 60L * 60_000L

    /** "time" | "size" | null. The clock is the monotonic one; a clock that went backwards counts as no time passed. */
    fun reason(bytes: Long, startedEl: Long, nowEl: Long, maxBytes: Long = MAX_BYTES, maxMs: Long = MAX_MS): String? = when {
        nowEl >= startedEl && nowEl - startedEl >= maxMs -> "time"
        bytes >= maxBytes -> "size"
        else -> null
    }
}

/** The file itself: header and inventory first, then rows; never past the byte cap; never a half row. */
class WalkRecWriter(private val file: File, private val maxBytes: Long = WalkRecCaps.MAX_BYTES) {
    private var out: OutputStream? = null
    var bytes = 0L
        private set
    var full = false
        private set
    var failed = false
        private set
    var dropped = 0L
        private set

    @Synchronized
    fun open(inventory: String, more: List<String> = emptyList()): Boolean {
        return try {
            file.parentFile?.mkdirs()
            out = BufferedOutputStream(FileOutputStream(file), 16 * 1024)
            put(WalkRecFormat.HEADER) && put(inventory.replace('\n', ' ').replace('\r', ' ')) &&
                more.all { put(it.replace('\n', ' ').replace('\r', ' ')) }
        } catch (e: Exception) {
            failed = true
            false
        }
    }

    private fun put(row: String): Boolean {
        val o = out ?: return false
        val b = (row + "\n").toByteArray(Charsets.UTF_8)
        if (bytes + b.size > maxBytes) { full = true; return false }
        return try {
            o.write(b)
            bytes += b.size
            true
        } catch (e: IOException) {
            failed = true
            false
        }
    }

    /** true = written, or dropped because it was malformed (null or with a line break). false = the file is full or broken. */
    @Synchronized
    fun write(row: String?): Boolean {
        if (out == null) return false
        if (row == null || row.indexOf('\n') >= 0 || row.indexOf('\r') >= 0) { dropped++; return !full && !failed }
        return put(row)
    }

    @Synchronized
    fun flush() {
        try { out?.flush() } catch (e: IOException) { failed = true }
    }

    @Synchronized
    fun close() {
        try { out?.flush(); out?.close() } catch (e: IOException) { failed = true }
        out = null
    }
}

/** The permissions a recording needs, in the order the app asks them (location, notifications, physical activity). */
object WalkPerms {
    class Need(val why: String, val perms: Array<String>)

    /** The next permission to ask, or null when all are held. why: "location" | "notify" | "steps". */
    fun next(sdk: Int, granted: (String) -> Boolean): Need? {
        if (!granted(Manifest.permission.ACCESS_FINE_LOCATION)) {
            return Need("location", arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
        }
        if (sdk >= 33 && !granted(Manifest.permission.POST_NOTIFICATIONS)) {
            return Need("notify", arrayOf(Manifest.permission.POST_NOTIFICATIONS))
        }
        if (sdk >= 29 && !granted(Manifest.permission.ACTIVITY_RECOGNITION)) {
            return Need("steps", arrayOf(Manifest.permission.ACTIVITY_RECOGNITION))
        }
        return null
    }
}

/** The bridge op `walkRec {cmd}`. */
object WalkRecOps {
    val CMDS = setOf("start", "stop", "state", "share", "delete")
    fun parse(cmd: String?): String? = cmd?.takeIf { it in CMDS }

    /** start's optional `wake`: only a real boolean counts; absent or anything else = true (a complete recording). */
    fun wakeOf(m: org.json.JSONObject): Boolean = (m.opt("wake") as? Boolean) ?: true
}

/** Where the "complete recording" choice is kept (a switch on the trial screen); tests use a fake. */
interface FlagStore {
    fun get(): Boolean?
    fun set(v: Boolean)
}

/** The choice the trial screen remembers: on (a complete recording) until the user switches it off. */
class WalkWakePref(private val store: FlagStore) {
    fun get(): Boolean = store.get() ?: true
    fun set(v: Boolean) = store.set(v)

    companion object {
        fun of(ctx: Context) = WalkWakePref(object : FlagStore {
            private val p = ctx.applicationContext.getSharedPreferences("walkrec-prefs", Context.MODE_PRIVATE)
            override fun get(): Boolean? = if (p.contains("wake")) p.getBoolean("wake", true) else null
            override fun set(v: Boolean) { p.edit().putBoolean("wake", v).apply() }
        })
    }
}

/** A lock the recorder can take and give back; the phone's is a PowerManager wake lock, the tests use a fake. */
interface HeldLock {
    fun acquire(timeoutMs: Long)
    fun release()
}

/**
 * Holds the lock for one recording only. take() is a no-op when the recording asked for none; drop() is safe to call any
 * number of times, from every way a recording can end (stop, caps, error, onDestroy).
 */
class WakeGuard(private val lock: HeldLock?) {
    @Volatile var held = false
        private set
    var takes = 0
        private set

    @Synchronized
    fun take(timeoutMs: Long = TIMEOUT_MS) {
        val l = lock ?: return
        if (held) return
        try { l.acquire(timeoutMs); held = true; takes++ } catch (e: Exception) { held = false }
    }

    @Synchronized
    fun drop() {
        if (!held) return
        held = false
        try { lock?.release() } catch (e: Exception) {}
    }

    companion object {
        /** A little above the 60-minute cap: the lock can never outlive a recording that was forgotten. */
        const val TIMEOUT_MS = WalkRecCaps.MAX_MS + 2 * 60_000L

        fun of(ctx: Context, wake: Boolean): WakeGuard {
            if (!wake) return WakeGuard(null)
            val l = ctx.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "biruni:walkrec")
            l.setReferenceCounted(false)
            return WakeGuard(object : HeldLock {
                override fun acquire(timeoutMs: Long) = l.acquire(timeoutMs)
                override fun release() { if (l.isHeld) l.release() }
            })
        }
    }
}

/** What the recording is doing now (memory only; the screen and the bridge read it). */
object WalkRecState {
    @Volatile var on = false
    @Volatile var startedEl = 0L
    @Volatile var endedEl = 0L
    @Volatile var bytes = 0L
    @Volatile var gpsOff = false
    /** The reason the last recording ended or did not start: "" | user | time | size | shift | io | location | steps | sensors | gps | fgs | notify. */
    @Volatile var why = ""
    val fixes = AtomicLong()
    val steps = AtomicLong()
    val counter = AtomicLong(-1)

    /** The mode the running (or last) recording was made in: true = it held a partial wake lock. */
    @Volatile var wake = true

    fun reset(nowEl: Long, wakeLock: Boolean = true) {
        wake = wakeLock
        on = true; startedEl = nowEl; endedEl = 0; bytes = 0; gpsOff = false; why = ""
        fixes.set(0); steps.set(0); counter.set(-1)
    }

    fun elapsedMs(nowEl: Long): Long = if (on) (nowEl - startedEl).coerceAtLeast(0) else (endedEl - startedEl).coerceAtLeast(0)
}

/** Where the file lives (the app's private files folder; one recording at a time) and how it is shared. */
object WalkRecFiles {
    private const val DIR = "walkrec"
    private val NAME = Regex("^walkrec-\\d{8}-\\d{6}\\.txt$")

    fun dir(ctx: Context) = File(ctx.filesDir, DIR)

    fun nameFor(wallMs: Long): String =
        "walkrec-" + SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(Date(wallMs)) + ".txt"

    fun validName(n: String) = NAME.matches(n)

    fun current(ctx: Context): File? =
        dir(ctx).listFiles()?.filter { it.isFile && validName(it.name) }?.maxByOrNull { it.lastModified() }

    /** Deletes the recording(s). Refused (false) while one is being written. */
    fun delete(ctx: Context): Boolean {
        if (WalkRecState.on) return false
        var ok = true
        dir(ctx).listFiles()?.forEach { if (!it.delete()) ok = false }
        return ok
    }

    /** The share sheet for the file: the existing FileProvider, a read-only grant. Only the user's own action calls it. */
    fun share(act: Activity, title: String): Boolean {
        if (WalkRecState.on) return false
        val f = current(act) ?: return false
        return try {
            val uri = FileProvider.getUriForFile(act, act.packageName + ".files", f)
            val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_STREAM, uri)
            if (title.isNotBlank()) send.putExtra(Intent.EXTRA_SUBJECT, title)
            send.clipData = ClipData.newRawUri(title, uri)
            send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            act.startActivity(Intent.createChooser(send, title.ifBlank { null }))
            true
        } catch (e: Exception) {
            false
        }
    }
}

/**
 * Asks, one after the other, what a recording needs (WalkPerms), then starts it. The activity that owns it forwards the
 * answers of its permission dialogs to [onResult]. done gets "ok" or the reason it did not start.
 */
class WalkStarter(private val act: Activity, private val code: Int, private val done: (String) -> Unit) {
    private var asked: WalkPerms.Need? = null

    private var wake = true

    /** wake: true = a complete recording (the recorder holds a partial wake lock for its length). */
    fun go(wake: Boolean = true) {
        this.wake = wake
        val why = WalkRecorder.refuse(act)
        if (why != null) return done(why)
        step()
    }

    private fun step() {
        val need = WalkPerms.next(Build.VERSION.SDK_INT) { act.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }
        if (need == null) {
            asked = null
            return done(WalkRecorder.start(act, wake))
        }
        asked = need
        act.requestPermissions(need.perms, code)
    }

    fun onResult() {
        val last = asked ?: return
        val need = WalkPerms.next(Build.VERSION.SDK_INT) { act.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }
        if (need != null && need.why == last.why) { asked = null; return done(last.why) }    // refused: it does not start
        step()
    }
}

/** The battery as the recorder reads it: charge counter (uAh, -1 unknown), level percent (-1 unknown), charging. */
object WalkBattery {
    class Reading(val uah: Long, val level: Int, val charging: Boolean)

    fun read(ctx: Context): Reading {
        val bm = ctx.getSystemService(BatteryManager::class.java)
        val v = try { bm?.getLongProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER) ?: -1L } catch (e: Exception) { -1L }
        val uah = if (v == Long.MIN_VALUE || v <= 0) -1L else v
        val i = try { ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) } catch (e: Exception) { null }
        val l = i?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val sc = i?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        val level = if (l < 0 || sc <= 0) -1 else Math.round(l * 100f / sc)
        return Reading(uah, level, (i?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0)
    }
}

/**
 * The trial recorder: its own foreground run of type "location" (started only by a tap while the app is in front, refused
 * while a shift runs). It saves 1 Hz GPS and the step / rotation / motion events to a private file, 16 MB or 60 minutes at
 * most, and stops by itself at either. Nothing is sent anywhere; the file leaves the phone only through the share sheet.
 */
class WalkRecorder : Service(), LocationListener, WalkSensorListener {
    private val main = Handler(Looper.getMainLooper())
    private var writer: WalkRecWriter? = null
    private var sensors: WalkSensors? = null
    private var blog: BatteryLog? = null
    private var gps = false
    private var guard = WakeGuard(null)
    private var wake = true
    @Volatile private var finishing = false
    private var closed = true
    private var lastBatEl = 0L
    private var lastLogEl = 0L
    private val tickRun = object : Runnable {
        override fun run() {
            tick()
            if (!finishing) main.postDelayed(this, 1000L)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        blog = BatteryLog(File(filesDir, "battery.log"))
        channel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACT_START -> start(intent?.getBooleanExtra(EXTRA_WAKE, true) ?: true)
            ACT_STOP -> if (WalkRecState.on) finish("user") else stopSelf()
            else -> stopSelf()        // restarted by the system without our intent: a location service may not start from the background
        }
        return START_NOT_STICKY
    }

    private fun start(wakeWanted: Boolean) {
        // a service started with startForegroundService must show its notification at once, whatever happens next
        try {
            val type = if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTE_ID, note(), type) else startForeground(NOTE_ID, note())
        } catch (e: Exception) {
            return fail("fgs")
        }
        if (WalkRecState.on) return                  // a second tap: it records already
        val why = check()
        if (why != null) return fail(why)
        val wall = System.currentTimeMillis()
        val dir = WalkRecFiles.dir(this)
        dir.mkdirs()
        dir.listFiles()?.forEach { it.delete() }     // a new recording replaces the old file
        val file = File(dir, WalkRecFiles.nameFor(wall))
        val s = WalkSensors(this)
        val w = WalkRecWriter(file)
        wake = wakeWanted
        if (!w.open(WalkSensors.inventory(s.probe()), listOf(WalkRecFormat.wake(wake), WalkRecFormat.variant(WalkSensors.RECORDER.wake)))) {
            w.close(); file.delete()
            return fail("io")
        }
        writer = w
        sensors = s
        finishing = false
        closed = false
        WalkRecState.reset(SystemClock.elapsedRealtime(), wake)
        guard.drop()
        guard = WakeGuard.of(this, wake)
        guard.take()                                  // for this recording only; every way out ends in leave() or onDestroy()
        val st = s.start(WalkSensors.RECORDER, this)
        if (!st.ok) {
            val why2 = if (st.stepsDenied) "steps" else "sensors"
            abort(why2)
            return
        }
        if (!startGps()) {
            abort("location")
            return
        }
        lastBatEl = 0
        lastLogEl = 0
        logBattery("rec-start-w" + (if (wake) "1" else "0"))
        writeBattery()
        main.removeCallbacks(tickRun)
        main.postDelayed(tickRun, 1000L)
    }

    /** null = fine; else why the recording must not start. */
    private fun check(): String? {
        if (ShiftService.running) return "shift"
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) return "location"
        if (Build.VERSION.SDK_INT >= 29 && checkSelfPermission(Manifest.permission.ACTIVITY_RECOGNITION) != PackageManager.PERMISSION_GRANTED) return "steps"
        return gpsProblem(this)
    }

    @SuppressLint("MissingPermission")
    private fun startGps(): Boolean {
        val lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        return try {
            lm.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000L, 0f, this, Looper.getMainLooper())
            gps = true
            true
        } catch (e: Exception) {
            false
        }
    }

    private fun stopGps() {
        if (!gps) return
        try { (getSystemService(Context.LOCATION_SERVICE) as LocationManager).removeUpdates(this) } catch (e: Exception) {}
        gps = false
    }

    /** The service never recorded anything: the reason goes to the state and the service ends. */
    private fun fail(why: String) {
        WalkRecState.why = why
        WalkRecState.on = false
        leave()
    }

    /** It had begun (a file exists) but a sensor or the GPS did not start: nothing of it is kept. */
    private fun abort(why: String) {
        stopGps()
        sensors?.stop()
        writer?.close()
        WalkRecFiles.current(this)?.delete()
        writer = null
        closed = true
        WalkRecState.on = false
        WalkRecState.why = why
        leave()
    }

    private fun leave() {
        guard.drop()
        main.removeCallbacks(tickRun)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    /** Stops by itself or by the user: the last events are asked for, then the file is closed. */
    private fun finish(why: String) {
        if (finishing || closed) return
        finishing = true
        WalkRecState.why = why
        main.removeCallbacks(tickRun)
        stopGps()
        sensors?.flush()
        main.postDelayed({ closeAll() }, 700L)
    }

    private fun closeAll() {
        if (closed) return
        sensors?.stop()
        sensors = null
        writeBattery()
        writer?.flush()
        WalkRecState.bytes = writer?.bytes ?: WalkRecState.bytes
        writer?.close()
        closed = true
        logBattery("rec-end")
        WalkRecState.endedEl = SystemClock.elapsedRealtime()
        WalkRecState.on = false
        leave()
    }

    private fun tick() {
        val w = writer ?: return
        val e = SystemClock.elapsedRealtime()
        w.flush()
        WalkRecState.bytes = w.bytes
        if (w.failed) return finish("io")
        if (w.full) return finish("size")
        WalkRecCaps.reason(w.bytes, WalkRecState.startedEl, e)?.let { return finish(it) }
        if (ShiftService.running) return finish("shift")
        if (e - lastBatEl >= BAT_MS) writeBattery()
        if (e - lastLogEl >= LOG_MS) logBattery("rec")
    }

    private fun write(row: String?) {
        if (closed) return
        val w = writer ?: return
        if (!w.write(row) && (w.full || w.failed) && !finishing) main.post { finish(if (w.failed) "io" else "size") }
    }

    private fun writeBattery() {
        lastBatEl = SystemClock.elapsedRealtime()
        val b = WalkBattery.read(this)
        write(WalkRecFormat.b(SystemClock.elapsedRealtimeNanos(), b.uah, b.level))
    }

    private fun logBattery(why: String) {
        lastLogEl = SystemClock.elapsedRealtime()
        val b = WalkBattery.read(this)
        val e = lastLogEl
        val screen = try { if (getSystemService(PowerManager::class.java).isInteractive) 1 else 0 } catch (x: Exception) { -1 }
        blog?.append(BatteryLog.line(System.currentTimeMillis(), e, b.uah, b.level, b.charging, "rec", e - WalkRecState.startedEl,
            WalkRecState.fixes.get(), 0, 0, why, mode = "rec", steps = WalkRecState.steps.get(), sensS = (e - WalkRecState.startedEl) / 1000,
            wlS = if (guard.held) (e - WalkRecState.startedEl) / 1000 else 0, gpsOn = if (gps) 1 else 0, rej = 0, screen = screen))
    }

    // ---- GPS
    override fun onLocationChanged(loc: Location) {
        if (closed || finishing) return
        WalkRecState.gpsOff = false
        val row = WalkRecFormat.g(loc.elapsedRealtimeNanos, System.currentTimeMillis(), loc.latitude, loc.longitude,
            if (loc.hasAccuracy()) loc.accuracy else null, if (loc.hasSpeed()) loc.speed else null,
            if (loc.hasSpeedAccuracy()) loc.speedAccuracyMetersPerSecond else null,
            if (loc.hasBearing()) loc.bearing else null, if (loc.hasAltitude()) loc.altitude else null, loc.time)
        if (row != null) WalkRecState.fixes.incrementAndGet()
        write(row)
    }

    override fun onProviderDisabled(provider: String) { WalkRecState.gpsOff = true }
    override fun onProviderEnabled(provider: String) { WalkRecState.gpsOff = false }
    @Deprecated("old API") override fun onStatusChanged(provider: String?, status: Int, extras: android.os.Bundle?) {}

    // ---- the sensors (on their own thread)
    override fun onStep(ns: Long) {
        WalkRecState.steps.incrementAndGet()
        write(WalkRecFormat.s(ns))
    }

    override fun onStepCount(ns: Long, count: Long) {
        WalkRecState.counter.set(count)
        write(WalkRecFormat.c(ns, count))
    }

    override fun onRotation(ns: Long, x: Float, y: Float, z: Float, w: Float) = write(WalkRecFormat.r(ns, x, y, z, w))

    override fun onMotion(ns: Long) = write(WalkRecFormat.m(ns))

    override fun onDestroy() {
        guard.drop()
        if (!closed) {
            stopGps()
            sensors?.stop()
            writer?.close()
            closed = true
            if (WalkRecState.on) { WalkRecState.on = false; if (WalkRecState.why.isEmpty()) WalkRecState.why = "io" }
        }
        main.removeCallbacks(tickRun)
        super.onDestroy()
    }

    // ---- the notification the worker always sees
    private fun channel() {
        val nm = getSystemService(NotificationManager::class.java)
        val ch = NotificationChannel(CHANNEL, getString(R.string.walk_channel), NotificationManager.IMPORTANCE_LOW)
        ch.setShowBadge(false)
        nm.createNotificationChannel(ch)
    }

    private fun note(): Notification {
        val target = if (BuildConfig.WALK_TRIAL) WalkTrialActivity::class.java else MainActivity::class.java
        val open = PendingIntent.getActivity(this, 0, Intent(this, target).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, WalkRecorder::class.java).setAction(ACT_STOP), PendingIntent.FLAG_IMMUTABLE)
        val b = Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_shift)
            .setContentTitle(getString(R.string.walk_note_title))
            .setContentText(getString(R.string.walk_note_text))
            .setOngoing(true)
            .setContentIntent(open)
            .setCategory(Notification.CATEGORY_SERVICE)
            .setUsesChronometer(true)
            .setWhen(System.currentTimeMillis())
        b.addAction(Notification.Action.Builder(null, getString(R.string.walk_note_stop), stop).build())
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        return b.build()
    }

    companion object {
        const val ACT_START = "start"
        const val ACT_STOP = "stop"
        const val EXTRA_WAKE = "wake"
        private const val CHANNEL = "walkrec"
        private const val NOTE_ID = 9
        private const val BAT_MS = 60_000L
        private const val LOG_MS = 120_000L

        /** Why GPS cannot be used (null = it can): "gps" when the phone has no GPS provider or it is switched off. */
        fun gpsProblem(ctx: Context): String? {
            val lm = ctx.getSystemService(Context.LOCATION_SERVICE) as? LocationManager ?: return "gps"
            return try {
                if (!lm.allProviders.contains(LocationManager.GPS_PROVIDER) || !lm.isProviderEnabled(LocationManager.GPS_PROVIDER)) "gps" else null
            } catch (e: Exception) { "gps" }
        }

        /** The checks that need no permission dialog: null = a recording may be started. */
        fun refuse(ctx: Context): String? {
            if (WalkRecState.on) return "busy"
            if (ShiftService.running) return "shift"
            if (!WalkSensors.available(ctx)) return "sensors"
            return gpsProblem(ctx)
        }

        /** Starts the foreground run. Only while the app is in front. "ok", or "fgs" when Android refused. */
        fun start(ctx: Context, wake: Boolean = true): String = try {
            val i = Intent(ctx, WalkRecorder::class.java).setAction(ACT_START).putExtra(EXTRA_WAKE, wake)
            ctx.startForegroundService(i)
            "ok"
        } catch (e: Exception) {
            WalkRecState.why = "fgs"
            "fgs"
        }

        /** Asks a running recording to end (the user's stop, or a shift that starts). */
        fun stop(ctx: Context) {
            if (!WalkRecState.on) return
            try { ctx.startService(Intent(ctx, WalkRecorder::class.java).setAction(ACT_STOP)) } catch (e: Exception) {}
        }
    }
}
