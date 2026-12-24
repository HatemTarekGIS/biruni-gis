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
import android.os.PowerManager
import android.os.SystemClock
import org.json.JSONObject
import java.io.File
import java.text.DateFormat
import java.util.Date
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Records the shift with the screen locked: a foreground service of type "location" with a notification the
 * worker always sees (Pause / End). Positions come from the phone's own GPS (LocationManager, no Google services).
 * Everything goes to the sealed queue. Two kinds of shift:
 *  - person: the interval modes live/1/5/15, as before; the page relays the queue, and the app may also send it itself
 *  - vehicle: TrackPolicy decides when the GPS runs (off while parked, woken by the motion sensor), what is kept and when
 *    it goes out; the app sends it itself (NativeSender) so the page can rest behind another app
 *  - walk (a person's shift in mode "1" with WalkGate's three gates open): WalkPolicy via WalkCore decides when the GPS runs
 *    (off while standing), the steps and headings come from the step detector and the game rotation vector (batched in the
 *    sensors' FIFO, flushed before each fix is used), and the items are fixes, segments and still beats. Sensors that stay
 *    silent send the shift back to timed fixes (mode "1") so the track is never lost. Photos and points keep full GPS.
 * The battery forecast (BatteryForecast) is looked at every five minutes and shown in the notification; its third button
 * switches the saving mode (a person's mode is slowed one step, announced by an event, and reverts at the next shift).
 * Native sending exists only when the page handed over settings the app accepted (KeyVault); they are wiped when the shift ends.
 * It is started only by a tap in the app (never at boot, never from the background).
 */
class ShiftService : Service(), LocationListener, MotionGate.Callback {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var queue: FixQueue
    private lateinit var blog: BatteryLog
    private var state = ShiftState()
    private var logic: ShiftLogic? = null
    private var veh: VehicleCore? = null
    private var walk: WalkCore? = null
    private var warnBase = 0
    private var sensors: WalkSensors? = null
    private var sensOnAt = 0L
    private var sensClosedMs = 0L
    private var flushing = false
    private var flushedOnce = false
    private val pumpPosted = AtomicBoolean(false)
    private val pendingFixes = ArrayList<PFix>()
    private val fixWaiters = ArrayList<(WalkCore.Estimate?) -> Unit>()
    private var fcAt = 0L
    private var fcBusy = false
    private var fcPrev: BatteryForecast.Prev? = null
    private var fcText = ""
    private var gate: MotionGate? = null
    private var sender: NativeSender? = null
    private val tunnels = HashMap<String, TunnelCarrier>()
    private var listening = false
    private var gpsEvery = 0L
    private var gpsOnAt = 0L
    private var gen = 0                       // a new start() makes an older shift's late callbacks harmless
    private var ending = false
    @Volatile private var waitRows = 0L
    private var lastSt = ""
    private var lastLogAt = 0L
    private var watchAt = 0L
    private var noteSt = ""
    private var noteWait = -1L
    private var noteAt = 0L
    private val flushTimeout = Runnable { flushed(true) }
    private val ticker = object : Runnable {
        override fun run() {
            tick()
            main.postDelayed(this, TICK_MS)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        queue = FixQueue.of(this)
        blog = BatteryLog(File(filesDir, "battery.log"))
        channel()
        dropOldLearned()
        live = this
    }

    /** Nothing is kept between shifts any more: the step length an older version learned and kept in the private preferences
     *  file `walk-learn` is deleted, once (it is looked for, so a phone that has none is not touched). */
    private fun dropOldLearned() {
        try {
            if (File(applicationInfo.dataDir, "shared_prefs/walk-learn.xml").exists()) deleteSharedPreferences("walk-learn")
        } catch (e: Exception) { /* a locked file only stays one more start */ }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // the last positions are going out: a second End, or a Pause, would put a second row behind the `end` the office gets
        if (ending && intent?.action in ON_RUNNING) return START_NOT_STICKY
        when (intent?.action) {
            ACT_START -> start()
            ACT_PAUSE, ACT_RESUME -> {
                val l = logic
                if (l == null) { stopSelf(); return START_NOT_STICKY }    // a stale notification button
                apply(if (intent.action == ACT_PAUSE) l.userPause(now()) else l.userResume(now()))
            }
            ACT_STOP -> {
                val why = intent.getStringExtra("why") ?: "user"
                val l = logic
                if (l != null) apply(l.stop(now(), why)) else endKilled(why)
            }
            ACT_POLICY -> policy()
            ACT_SAVER_ON, ACT_SAVER_OFF -> {
                if (logic == null) { stopSelf(); return START_NOT_STICKY }       // a stale notification button
                setSaver(intent.action == ACT_SAVER_ON, intent.getStringExtra("why")?.takeIf { it in Items.SAVER_WHY } ?: "user")
            }
            else -> {
                // restarted by the system without our intent: a location service may not start from the background,
                // so the shift waits for the worker (the page shows "interrupted, resume?")
                stopSelf()
                return START_NOT_STICKY
            }
        }
        return START_NOT_STICKY
    }

    /** End was pressed for a shift whose service was killed: the office is told from the saved state; the page sends the row. */
    private fun endKilled(why: String) {
        state = ShiftState.load(this)
        for (it in ShiftLogic.lateEnd(state, now(), why)) queue.add(state.rt, state.sh, it)
        finish()
    }

    /** A start inside a service that still holds a walk (the start command came twice): the heading reference is about to be
     *  renewed, so the open segment closes with a reason into the old shift's queue first (state still names that shift). */
    private fun closeOldWalk() {
        val c = walk ?: return
        try { store(c.stop(el(), now())) } catch (e: Exception) { /* the new shift starts all the same */ }
    }

    private fun start() {
        closeOldWalk()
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
            KeyVault(this).wipe()
            stopSelf()
            return
        }
        running = true
        gen++
        ending = false
        teardown()
        warnBase = 0                          // a new shift counts its own warnings
        val wall = now()
        val l = ShiftLogic(state.effMode, HoursPolicy.parse(state.hours, state.tz), state.since, state.maxMs,
            if (state.lastFix > 0) state.lastFix else wall, vehicle = state.vehicle)
        logic = l
        TrackStats.reset()
        ShiftLive.reset()
        ShiftLive.kind = state.kind
        val g = MotionGate(this, this)
        gate = g
        if (state.vehicle) {
            val (level, chg) = g.battery()
            veh = VehicleCore(el(), wall, g.hasSensor, level, chg)
        }
        if (state.send) KeyVault(this).load()?.let { buildSender(it) }
        fcAt = el()
        fcPrev = null
        fcText = ""
        sensClosedMs = 0
        sensOnAt = 0
        flushing = false
        syncWalk()
        lastSt = ""
        lastLogAt = 0
        watchAt = 0
        waitRows = queue.count(state.rt)
        main.removeCallbacks(ticker)
        main.post(ticker)
        log("start")
        if (!l.paused) listen(true)
        afterStep()
    }

    private fun buildSender(cfg: SendConfig) {
        val topic = cfg.topic
        val quota = RelayQuota(SendMemo.quota(this))
        val holder = arrayOfNulls<SenderCore>(1)
        val core = SenderCore(queue, state.rt, cfg, SendMemo.epoch(this, state.rt),
            tunnel = { name -> tunnels.getOrPut(name) { TunnelCarrier(topic, name) } },
            relay = { RelayCarrier(topic) },
            clock = { SystemClock.elapsedRealtime() }, wall = { System.currentTimeMillis() },
            quota = quota,
            onTunnelName = { holder[0]?.let { c -> KeyVault(this).save(c.cfg) } },       // the office says a newer tunnel name
            onQuota = { SendMemo.saveQuota(this, it) })
        holder[0] = core
        sender = NativeSender(this, core) { main.post { onSenderProgress() } }
        ShiftLive.native = true
    }

    /** Stops what a shift owns (sensor, alarm, receiver, sender); the queue and the settings stay. */
    private fun teardown() {
        endWalkObjects()
        sender?.close()
        sender = null
        gate?.close()
        gate = null
        veh = null
        tunnels.clear()
        ShiftLive.native = false
    }

    private fun policy() {
        state = ShiftState.load(this)
        val l = logic ?: return
        l.mode = state.effMode
        l.hours = HoursPolicy.parse(state.hours, state.tz)
        syncWalk()                                                            // a mode other than "1" ends the walk, "1" again may begin it
        if (listening && !state.vehicle) { listen(false); listen(true) }     // a new interval
        tick()
    }

    // ---- the walk (WalkCore, the sensors)
    private class PFix(val el: Long, val wall: Long, val lat: Double, val lon: Double, val acc: Double, val alt: Double?, val speed: Double?)

    /** The walk exists exactly while the shift is a walk shift in force (and not ending); the sensors run while it is not paused. */
    private fun syncWalk() {
        val l = logic ?: return
        val want = state.walkOn && !ending
        if (want && walk == null) beginWalk(l)
        else if (!want && walk != null) endWalk()
        l.walk = walk != null
    }

    private fun beginWalk(l: ShiftLogic) {
        val g = gate ?: return
        val (level, chg) = g.battery()
        val c = WalkCore(el(), now(), g.hasSensor, level, chg)
        walk = c
        flushedOnce = false
        l.walk = true
        if (!l.paused) startSensors()
        log("walk-start")
    }

    /** The walk ends but may come back (the mode changed, or the saving mode was switched): what waits goes out first. */
    private fun endWalk() {
        val c = walk ?: return
        pendingFixes.clear()
        store(c.stop(el(), now()))
        endWalkObjects()
        logic?.walk = false
        ShiftLive.st = ""
        log("walk-end")
    }

    /** The sensors were silent or would not start: back to timed fixes for the rest of the shift (remembered). */
    private fun walkFallback(why: String) {
        val c = walk ?: return
        pendingFixes.clear()
        store(c.stop(el(), now()))
        endWalkObjects()
        logic?.walk = false
        ShiftLive.st = ""
        state = ShiftState.load(this).copy(walk = false)
        state.save(this)
        log("walk-fallback-$why")
        afterStep()
    }

    /** The warned stretches of this shift (accepted fixes farther from the last one than the counted steps explain); the page
     *  shows the count. The walk may end and come back inside one shift, so what an ended walk counted is kept in warnBase. */
    fun warnedCount(): Int = warnBase + (walk?.warned ?: 0)

    private fun endWalkObjects() {
        stopSensors()
        walk?.let { warnBase += it.warned }
        walk = null
        pendingFixes.clear()
        answerWaiters()
    }

    private fun startSensors() {
        val c = walk ?: return
        if (sensors != null) return
        val s = WalkSensors(this)
        val myGen = gen
        val r = s.start(WalkSensors.WALK, object : WalkSensorListener {
            override fun onStep(ns: Long) { c.feedStep(ns / 1_000_000L); posted(myGen) }
            override fun onStepCount(ns: Long, count: Long) { c.feedCount(ns / 1_000_000L, count) }
            override fun onRotation(ns: Long, x: Float, y: Float, z: Float, w: Float) { c.feedRotation(ns / 1_000_000L, x, y, z, w); posted(myGen) }
            override fun onMotion(ns: Long) {}
            override fun onFlushed() { main.post { if (gen == myGen && walk === c) flushed(false) } }
        })
        if (!r.ok) {
            s.stop()
            walkFallback(if (r.stepsDenied) "perm" else "sensors")
            return
        }
        sensors = s
        sensOnAt = el()
        c.sensorsStarted(el())
    }

    private fun stopSensors() {
        sensors?.stop()
        sensors = null
        if (sensOnAt != 0L) { sensClosedMs += el() - sensOnAt; sensOnAt = 0 }
        flushing = false
        main.removeCallbacks(flushTimeout)
    }

    /** A batch came from the sensors: one pump a moment later (many events make one). */
    private fun posted(myGen: Int) {
        if (pumpPosted.compareAndSet(false, true)) main.postDelayed({
            pumpPosted.set(false)
            if (gen == myGen) pumpWalk()
        }, PUMP_MS)
    }

    private fun pumpWalk() {
        val c = walk ?: return
        if (ending || !onDuty()) return
        syncWatch()
        store(c.tick(el(), now()))
        afterStep()
    }

    /** Asks the sensors for everything they hold. true = the answer comes later (flushed). */
    private fun startFlush(): Boolean {
        val s = sensors ?: return false
        if (flushing) return true
        if (!s.flush()) return false
        flushing = true
        main.postDelayed(flushTimeout, FLUSH_WAIT_MS)
        return true
    }

    /** The sensors handed over what they held (or the wait ran out): the fixes that waited are used now, the steps before them first. */
    private fun flushed(timedOut: Boolean) {
        if (timedOut) { if (!flushing) return } else main.removeCallbacks(flushTimeout)
        flushing = false
        flushedOnce = true
        val c = walk ?: return
        if (ending) return
        if (c.checkSilence(el(), true)) { walkFallback("silent"); return }
        if (logic?.paused != true) {
            if (pendingFixes.isEmpty()) { syncWatch(); store(c.tick(el(), now())) } else processPending()
        }
        answerWaiters()
        afterStep()
    }

    private fun processPending() {
        val c = walk
        val l = logic
        if (c == null || l == null) { pendingFixes.clear(); return }
        val list = ArrayList(pendingFixes)
        pendingFixes.clear()
        syncWatch()
        for (f in list) {
            store(c.onFix(f.el, f.wall, f.lat, f.lon, f.acc, f.alt, f.speed))
            l.touch(f.wall)
            state = state.copy(lastFix = f.wall)
        }
        if (list.isNotEmpty() && now() - lastSaved > 30_000L) save()
    }

    private fun answerWaiters() {
        if (fixWaiters.isEmpty()) return
        val c = walk
        val w = ArrayList(fixWaiters)
        fixWaiters.clear()
        val est = try { if (c != null && logic?.paused != true) { store(c.tick(el(), now())); c.estimate(el()) } else null } catch (e: Exception) { null }
        for (f in w) try { f(est) } catch (e: Exception) {}
    }

    /** The page's `walkFix`: the step-placed position now (null when none), after the sensors handed over what they hold. */
    fun walkEstimate(done: (WalkCore.Estimate?) -> Unit) {
        val c = walk
        if (c == null || ending || logic?.paused == true) { done(null); return }
        fixWaiters.add(done)
        while (fixWaiters.size > 8) fixWaiters.removeAt(0).invoke(null)
        if (!startFlush()) answerWaiters()
    }

    // ---- the saving mode
    /** The page's button (op shiftSaver, main thread). false = no shift to change. */
    fun onSaver(on: Boolean): Boolean {
        if (logic == null || ending) return false
        setSaver(on, "user")
        return true
    }

    /** On: a person's mode is slowed one step (live/1/walk → 5, 5 → 15), the office is told by an event, the next shift starts without it. */
    private fun setSaver(on: Boolean, why: String) {
        val l = logic ?: return
        if (ending) return
        state = ShiftState.load(this)
        if (state.vehicle || state.saver == on) return                       // a vehicle has its own tiers: it only gets the message
        state = state.copy(saver = on)
        state.save(this)
        l.mode = state.effMode
        Items.saver(now(), on, why)?.let { addRow(it) }
        sender?.kick()
        syncWalk()
        if (listening) { listen(false); listen(true) }
        ShiftLive.fcEnd = 0; ShiftLive.fcSh = 0; ShiftLive.fcSay = false     // the old figure was for the old mode
        fcPrev = null
        fcText = ""
        fcAt = el()
        log(if (on) "saver" else "saveroff")
        notifyNow()
        afterStep()
    }

    // ---- the battery forecast
    private fun shiftEnd(wall: Long): Long? {
        val cap = state.since + state.maxMs
        val end = logic?.hours?.endAfter(wall)?.let { minOf(it, cap) } ?: cap
        return if (end > wall) end else null
    }

    /** At most every five minutes: read the log off the main thread, and only say something when BatteryForecast says it may. */
    private fun maybeForecast() {
        if (fcBusy || ending || el() - fcAt < FC_MS) return
        val g = gate ?: return
        fcAt = el()
        val (level, chg) = g.battery()
        if (chg) return
        fcBusy = true
        val wall = now()
        val key = state.modeKey
        val end = shiftEnd(wall)
        val prev = fcPrev
        val myGen = gen
        val pct = Math.round(level * 100).toDouble()
        Thread({
            val r = try { BatteryForecast.forecast(blog.text(), wall, end, key, pct, prev) } catch (e: Exception) { null }
            main.post { fcBusy = false; if (gen == myGen && !ending) applyForecast(r, wall) }
        }, "biruni-forecast").apply { isDaemon = true }.start()
    }

    private fun applyForecast(r: BatteryForecast.Result?, wall: Long) {
        if (r == null) {
            if (ShiftLive.fcEnd != 0L) {       // nothing honest can be said any more: the old figure goes
                ShiftLive.fcEnd = 0; ShiftLive.fcSh = 0; ShiftLive.fcSay = false
                fcPrev = null
                fcText = ""
                notifyNow()
            }
            return
        }
        if (!r.say) return
        fcPrev = BatteryForecast.Prev(wall, r.emptyMs, r.enough)
        ShiftLive.fcEnd = r.emptyMs
        ShiftLive.fcSh = r.endMs ?: 0L
        ShiftLive.fcSay = r.enough == false
        val at = DateFormat.getTimeInstance(DateFormat.SHORT).format(Date(r.emptyMs))
        fcText = when (r.enough) {
            false -> getString(R.string.shift_fc_short, at)
            true -> getString(R.string.shift_fc_ok, at)
            null -> getString(R.string.shift_fc_open, at)
        }
        notifyNow()
    }

    /** The hours and the cap, asked at every event that wakes the phone and not only by the ticker (its clock stands still while
     *  the phone sleeps). false = the shift is paused, or this ended it: nothing is recorded. */
    private fun onDuty(): Boolean {
        val l = logic ?: return false
        if (ending) return false
        val s = l.tick(now())
        if (s.action != ShiftLogic.Action.NONE) apply(s)
        return !ending && !l.paused
    }

    private fun tick() {
        val l = logic ?: return
        if (ending) return
        apply(l.tick(now()))
        val v = veh
        if (v != null && !l.paused && !ending) {
            syncWatch()
            store(v.tick(el(), now()))
        }
        val c = walk
        if (c != null && !l.paused && !ending) {
            syncWatch()
            store(c.tick(el(), now()))
            if (c.checkSilence(el(), flushedOnce)) walkFallback("silent") else startFlush()
        }
        // the settings could not be opened when the shift began (a busy Keystore): asked for again
        if (!ending && sender == null && state.send) KeyVault(this).load()?.let { buildSender(it) }
        if (waitRows > 0) sender?.kick()
        maybeForecast()
        if (el() - lastLogAt >= LOG_MS) log("tick")
        afterStep()
    }

    private fun apply(step: ShiftLogic.Step?) {
        step ?: return
        if (ending) return
        val v = veh
        if (v != null && step.action == ShiftLogic.Action.PAUSE) store(v.pause(el(), now()))
        if (step.action == ShiftLogic.Action.PAUSE) walk?.let { pendingFixes.clear(); store(it.pause(el(), now())); stopSensors() }
        for (it in step.items) addRow(it)
        when (step.action) {
            ShiftLogic.Action.PAUSE -> { listen(false); save(); notifyNow(); log("pause") }
            ShiftLogic.Action.RESUME -> {
                v?.resume(el(), now())
                walk?.let { it.resume(el(), now()); startSensors() }
                listen(true); save(); notifyNow(); log("resume")
            }
            ShiftLogic.Action.STOP -> finish()
            ShiftLogic.Action.NONE -> {}
        }
        if (step.items.isNotEmpty()) sender?.kick()
        if (step.action != ShiftLogic.Action.STOP) afterStep()
    }

    private fun addRow(item: JSONObject) {
        queue.add(state.rt, state.sh, item)
        waitRows++
        logic?.touch(item.optLong("t"))
    }

    /** What TrackPolicy handed out: into the queue, then the sender is told. */
    private fun store(batches: List<List<JSONObject>>) {
        var n = 0
        for (b in batches) for (item in b) { addRow(item); n++ }
        if (n > 0) sender?.kick()
    }

    private fun syncWatch() {
        val w = sender?.core?.watched(el()) == true
        veh?.watched = w
        walk?.watched = w
    }

    private fun finish() {
        if (ending) return
        ending = true
        val myGen = gen
        listen(false)
        main.removeCallbacks(ticker)
        veh?.let { store(it.stop(el(), now())) }
        walk?.let { store(it.stop(el(), now())) }
        endWalkObjects()
        state = ShiftState.load(this).copy(on = false, paused = false)
        state.save(this)
        log("end")
        ShiftLive.st = ""
        val s = sender
        if (s != null && queue.count(state.rt) > 0) {
            // the last flush: at most 2 minutes, with the notification still up; then the settings are wiped
            gate?.arm(false)
            gate?.wakeAt(null)
            notifyNow()                       // "sending the last positions", without buttons
            s.finalFlush(FINAL_MS) { main.post { if (gen == myGen) close() } }
        } else {
            close()
        }
    }

    /** The end of the shift, after any last flush: settings wiped, notification gone, service stopped. */
    private fun close() {
        teardown()
        if (!ShiftState.load(this).on) KeyVault(this).wipe()      // a newer shift may already have saved its own settings
        if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_REMOVE) else @Suppress("DEPRECATION") stopForeground(true)
        stopSelf()
    }

    // ---- GPS
    /** Makes the GPS what the shift wants now: off, or running at the right interval. */
    private fun listen(on: Boolean) {
        if (!on) { stopGps(); return }
        syncGps()
    }

    private fun syncGps() {
        val l = logic ?: return
        val want: Long? = when {
            l.paused || ending -> null
            state.vehicle -> veh?.gpsMs
            walk != null -> walk?.gpsMs
            else -> ShiftState.intervalMs(state.effMode)
        }
        if (want == null) { stopGps(); return }
        if (listening && want == gpsEvery) return
        stopGps()
        startGps(want)
    }

    @SuppressLint("MissingPermission")
    private fun startGps(every: Long) {
        val lm = getSystemService(Context.LOCATION_SERVICE) as LocationManager
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            apply(logic?.stop(now(), "perm"))
            return
        }
        // a vehicle wants every fix the policy asks for (the policy decides what is kept); a person's live mode keeps its 5 m filter
        val minDist = if (state.vehicle || walk != null) 0f else if (state.effMode == "live") 5f else 0f
        try {
            lm.requestLocationUpdates(LocationManager.GPS_PROVIDER, every, minDist, this, Looper.getMainLooper())
            listening = true
            gpsEvery = every
            gpsOnAt = el()
        } catch (e: Exception) {
            logic?.providerOff()
        }
    }

    private fun stopGps() {
        if (!listening) return
        try { (getSystemService(Context.LOCATION_SERVICE) as LocationManager).removeUpdates(this) } catch (e: Exception) {}
        listening = false
        TrackStats.gpsMs.addAndGet(el() - gpsOnAt)
    }

    private fun gpsMsTotal() = TrackStats.gpsMs.get() + if (listening) el() - gpsOnAt else 0L

    override fun onLocationChanged(loc: Location) {
        val l = logic ?: return
        if (ending) return
        val t = now()      // the phone's clock, like the page's fixes; the PC corrects drift on arrival
        TrackStats.fixes.incrementAndGet()
        if (!onDuty()) return      // the hours ended while the phone slept: this fix is not recorded, and the GPS is off now
        val v = veh
        if (v != null) {
            if (!loc.latitude.isFinite() || !loc.longitude.isFinite()) return
            syncWatch()
            store(v.onFix(el(), t, loc.latitude, loc.longitude, if (loc.hasAccuracy()) loc.accuracy.toDouble() else 0.0,
                if (loc.hasAltitude()) loc.altitude else null, if (loc.hasSpeed()) loc.speed.toDouble() else null,
                if (loc.hasBearing()) loc.bearing.toDouble() else null, if (loc.time > 0) loc.time else null))
            l.touch(t)
            state = state.copy(lastFix = t)
            if (t - lastSaved > 30_000L) save()
            afterStep()
            return
        }
        val c = walk
        if (c != null) {
            if (!loc.latitude.isFinite() || !loc.longitude.isFinite()) return
            // a fix that states no accuracy counts as just acceptable, never as good (the evaluator does the same)
            pendingFixes.add(PFix(el(), t, loc.latitude, loc.longitude, if (loc.hasAccuracy()) loc.accuracy.toDouble() else WalkPolicy.P_ACC_OK_M,
                if (loc.hasAltitude()) loc.altitude else null, if (loc.hasSpeed()) loc.speed.toDouble() else null))
            while (pendingFixes.size > 8) pendingFixes.removeAt(0)
            if (!startFlush()) { processPending(); afterStep() }      // the steps the sensors still hold come before the fix
            return
        }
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

    // ---- the motion sensor, the charger, the alarm (MotionGate)
    override fun onMotion() {
        if (!onDuty()) return
        syncWatch()
        veh?.let { store(it.onMotion(el(), now())) }
        walk?.let { store(it.onMotion(el(), now())) }
        if (veh != null || walk != null) afterStep()
    }

    override fun onBattery(level: Double, charging: Boolean) {
        onDuty()                   // the charger or a battery step woke the phone: the hours are looked at for nothing
        if (ending) return
        syncWatch()
        veh?.let { store(it.onBattery(el(), now(), level, charging)) }
        walk?.let { store(it.onBattery(el(), now(), level, charging)) }
        if (veh != null || walk != null) afterStep()
    }

    override fun onWake() { tick() }

    // ---- the sender's news, the page's news
    private fun onSenderProgress() {
        val s = sender ?: return
        ShiftLive.okAt = s.core.okWall
        ShiftLive.okMono = s.core.okAt
        waitRows = queue.count(state.rt)
        afterStep()
    }

    /** The page knows a newer tunnel name or other recipients (op sendTo, already validated and pin-checked). */
    fun onSendTo(tun: String?, to: List<String>?): Boolean {
        val s = sender ?: return false
        s.core.update(tun, to)
        KeyVault(this).save(s.core.cfg)
        s.kick()
        return true
    }

    /** After every step: GPS, sensor, alarm, live facts, battery log, notification. */
    private fun afterStep() {
        val l = logic ?: return
        if (ending) return
        try {
            syncGps()
            val v = veh
            val c = walk
            val g = gate
            if (g != null) {
                g.arm(v?.sensorArmed(el()) == true || c?.sensorArmed(el()) == true)
                g.wakeAt(nextWake(l, v, c))
            }
            val st = v?.state ?: c?.state ?: ""
            ShiftLive.st = st
            if (st != lastSt) { lastSt = st; if (v != null || c != null) log("state-$st") }
            refreshNote()
        } catch (e: Exception) {
            // the shift goes on whatever one of its helpers did; nothing of it is written anywhere
        }
    }

    /** The next moment the phone must wake by itself (elapsed ms): the hours' next start or end, the cap, the policy's beat or
     *  check, a retry, or the watchdog. The hours cost one alarm per change, whatever the kind of shift. */
    private fun nextWake(l: ShiftLogic, v: VehicleCore?, c: WalkCore?): Long? {
        val e = el()
        val due = ArrayList<Long>()
        val wall = now()
        due.add(e + maxOf(0L, l.nextChange(wall) - wall) + AFTER_CHANGE_MS)
        v?.dueElapsed(e)?.let { due.add(it) }
        c?.dueElapsed(e)?.let { due.add(it) }
        val s = sender
        if (s != null && waitRows > 0) s.core.nextAttemptAt(s.core.now())?.let { due.add(it) }
        if (v != null || c != null) {                  // a clock that was set, or an alarm the phone dropped: looked at this often
            if (watchAt <= e) watchAt = e + WATCHDOG_MS
            due.add(watchAt)
        }
        return due.minOrNull()
    }

    private fun log(why: String) {
        lastLogAt = el()
        val g = gate
        val (level, chg) = g?.battery() ?: (1.0 to false)
        val c = walk
        val sens = if (state.vehicle) -1L else (sensClosedMs + if (sensOnAt != 0L) el() - sensOnAt else 0L) / 1000
        val screen = try { if (getSystemService(PowerManager::class.java).isInteractive) 1 else 0 } catch (e: Exception) { -1 }
        blog.append(BatteryLog.line(now(), el(), g?.chargeUah() ?: -1, Math.round(level * 100).toInt(), chg,
            veh?.state ?: c?.state ?: state.effMode, gpsMsTotal(), TrackStats.fixes.get(), TrackStats.flushes.get(),
            TrackStats.wakeups.get(), why,
            mode = state.modeKey, steps = c?.stepsTotal ?: -1L, sensS = sens, wlS = TrackStats.wlMs.get() / 1000,
            gpsOn = if (listening) 1 else 0, rej = c?.rejected?.toLong() ?: -1L, screen = screen))
    }

    override fun onDestroy() {
        running = false
        listen(false)
        main.removeCallbacks(ticker)
        if (logic != null) save()
        teardown()
        KeyVault(this).wipe()
        ShiftLive.reset()
        live = null
        super.onDestroy()
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        // the worker swiped the app away: the shift goes on (the notification stays); the page resumes relaying later
        super.onTaskRemoved(rootIntent)
    }

    private fun now() = System.currentTimeMillis()
    private fun el() = SystemClock.elapsedRealtime()

    private fun channel() {
        if (Build.VERSION.SDK_INT < 26) return
        val nm = getSystemService(NotificationManager::class.java)
        val ch = NotificationChannel(CHANNEL, getString(R.string.channel_shift), NotificationManager.IMPORTANCE_LOW)
        ch.setShowBadge(false)
        nm.createNotificationChannel(ch)
    }

    private fun notifyNow() {
        noteAt = el()
        noteSt = veh?.state ?: walk?.state ?: ""
        noteWait = waitRows
        getSystemService(NotificationManager::class.java).notify(NOTE_ID, note())
    }

    /** The notification shows the vehicle's (or the walker's) state and the number waiting: redrawn on a change, at most every 20 s. */
    private fun refreshNote() {
        if (!state.vehicle && walk == null) return
        val st = veh?.state ?: walk?.state ?: ""
        if (st == noteSt && waitRows == noteWait) return
        if (st == noteSt && el() - noteAt < 20_000L) return
        notifyNow()
    }

    private fun stateText(st: String) = getString(when (st) {
        TrackPolicy.MOVING -> R.string.shift_state_moving
        TrackPolicy.STOPPED, TrackPolicy.PARKED, TrackPolicy.VERIFY -> R.string.shift_state_parked
        WalkPolicy.ACQUIRE -> R.string.shift_walk_q
        WalkPolicy.WALKING -> R.string.shift_walk_w
        WalkPolicy.HERE -> R.string.shift_walk_h
        WalkPolicy.RIDING -> R.string.shift_walk_r
        else -> R.string.shift_state_start
    })

    private fun note(): Notification {
        val s = ShiftState.load(this)
        val paused = !ending && (logic?.paused ?: s.paused)
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
        fun act(a: String, code: Int) = PendingIntent.getService(this, code,
            Intent(this, ShiftService::class.java).setAction(a), PendingIntent.FLAG_IMMUTABLE)
        val title = if (ending) getString(R.string.shift_ended) else s.title.ifBlank { getString(R.string.shift_title) }
        val text = when {
            ending -> getString(R.string.shift_ending)
            paused -> getString(R.string.shift_paused)
            s.vehicle -> stateText(veh?.state ?: "").let { st ->
                if (waitRows > 0) st + " · " + getString(R.string.shift_waiting, waitRows) else st
            }
            walk != null -> stateText(walk?.state ?: "").let { st ->
                if (waitRows > 0) st + " · " + getString(R.string.shift_waiting, waitRows) else st
            }
            else -> s.text.ifBlank { getString(R.string.shift_text) }
        }
        val b = (if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL)
                 else @Suppress("DEPRECATION") Notification.Builder(this))
            .setSmallIcon(R.drawable.ic_shift)
            .setContentTitle(title)
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(open)
            .setCategory(Notification.CATEGORY_SERVICE)
        if (ending) return b.build()          // nothing left to press: the shift is over
        val pauseTxt = if (paused) getString(R.string.shift_resume) else s.pauseTxt.ifBlank { getString(R.string.shift_pause) }
        b.addAction(Notification.Action.Builder(null, pauseTxt, act(if (paused) ACT_RESUME else ACT_PAUSE, 1)).build())
        b.addAction(Notification.Action.Builder(null, s.stopTxt.ifBlank { getString(R.string.shift_stop) }, act(ACT_STOP, 2)).build())
        // the forecast: a longer text, and (for a person) a third button for the saving mode
        val big = listOf(fcText, if (s.saver && !s.vehicle) getString(R.string.shift_saver_is_on) else "").filter { it.isNotBlank() }
        if (!paused && big.isNotEmpty()) b.setStyle(Notification.BigTextStyle().bigText(text + "\n" + big.joinToString("\n")))
        if (!paused && !s.vehicle) {
            if (s.saver) {
                b.addAction(Notification.Action.Builder(null, getString(R.string.shift_saver_off),
                    PendingIntent.getService(this, 4, Intent(this, ShiftService::class.java).setAction(ACT_SAVER_OFF)
                        .putExtra("why", "user"), PendingIntent.FLAG_IMMUTABLE)).build())
            } else if (ShiftLive.fcSay) {
                b.addAction(Notification.Action.Builder(null, getString(R.string.shift_saver_on),
                    PendingIntent.getService(this, 3, Intent(this, ShiftService::class.java).setAction(ACT_SAVER_ON)
                        .putExtra("why", "battery"), PendingIntent.FLAG_IMMUTABLE)).build())
            }
        }
        if (Build.VERSION.SDK_INT >= 31) b.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        return b.build()
    }

    companion object {
        const val ACT_START = "start"
        const val ACT_PAUSE = "pause"
        const val ACT_RESUME = "resume"
        const val ACT_STOP = "stop"
        const val ACT_POLICY = "policy"
        const val ACT_SAVER_ON = "saver_on"
        const val ACT_SAVER_OFF = "saver_off"
        /** What only a running shift can take; a start is not here: a new shift may begin during the old one's last sending. */
        private val ON_RUNNING = setOf(ACT_PAUSE, ACT_RESUME, ACT_STOP, ACT_POLICY, ACT_SAVER_ON, ACT_SAVER_OFF)
        private const val AFTER_CHANGE_MS = 1_000L          // the alarm comes just after the change, never just before it
        private const val CHANNEL = "shift"
        private const val NOTE_ID = 7
        private const val TICK_MS = 60_000L
        private const val WATCHDOG_MS = 15 * 60_000L
        private const val LOG_MS = 10 * 60_000L
        private const val FINAL_MS = 120_000L
        private const val FC_MS = 5 * 60_000L
        private const val PUMP_MS = 1_500L
        private const val FLUSH_WAIT_MS = 3_000L

        /** Whether the service runs in this process now (a shift saved as on but not running was killed). */
        @Volatile var running = false

        /** The running service, for the bridge's `sendTo` (main thread only). */
        @Volatile var live: ShiftService? = null

        fun send(ctx: Context, action: String, extra: (Intent) -> Unit = {}) {
            val i = Intent(ctx, ShiftService::class.java).setAction(action).also(extra)
            if (action == ACT_START && Build.VERSION.SDK_INT >= 26) ctx.startForegroundService(i) else ctx.startService(i)
        }
    }
}
