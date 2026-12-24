package com.biruni_gis.field

import android.annotation.SuppressLint
import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.webkit.WebView
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.OutputStream
import java.security.SecureRandom
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ExecutorService
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * The page's only way to the app: window.BiruniNative.postMessage(JSON) from https://photos.biruni-gis.com,
 * main frame only. Requests are {v:1, id, op, ...}; replies {id, ok, ...}; the app also sends {ev:"tick", queued}.
 *
 *   hello                        -> {api, app, shift, caps:["gnss1","share1","work1","file1","xlsx1","gal1","link1"]}   (api stays 1; new things are caps)
 *     the page may send caps:[...] in its hello; "link1" = it takes {ev:"link", url} itself (see LinkGuard)
 *   Operations that start something the owner should see (BridgeGate.FRONT_ONLY) answer {ok:false, err:"hidden"} while the app is behind.
 *   While the file queue is full a file request answers {ok:false, err:"busy"} (stop and wait, then send again).
 *   shiftStart {rt, sh, mode, hours, tz, maxMs, texts{title,text,pause,stop}, kind?, send?}   (caps "send1", "veh1")
 *     kind: "person" (default) | "vehicle" (TrackPolicy: GPS off while parked, motion sensor, batches)
 *     send: {key, pin, to[1..8], dev, who, sk, tun, own}: the room key and the office's keys, for native sending (KeyVault,
 *       wiped when the shift ends). A bad one is refused whole: the reply has sendOk:false and the shift starts without it.
 *     reply: {ok, shift, battery, send: true|false, sendOk?: false}
 *     walk: 1 (cap "walk1"): the office allows a walk shift (wk:1) and the signed policy says walk:1. The app then also needs the
 *       three step sensors (with a FIFO) and the physical-activity permission (asked after location and notifications); with all
 *       of them the shift is a walk shift (still mode "1": WalkGate, WalkCore), else exactly today's mode "1".
 *       The reply gains walk: true|false and, when a walk was asked for and could not be, walkWhy: "perm" | "sensor".
 *   shiftStop {why} · shiftPolicy {mode, hours, tz}
 *   walkFix {}                   -> {ok, est:{lat,lon,r,sh,i,n,age,k,el}|null}     (cap "walk1"; k and el with cap "walk2")
 *     the step-placed position now, for a photo taken under a poor sky: the weighted similarity fit of the run's last anchors
 *     carried on by the steps since the last one. k = the anchors behind it (0..6); r = the printed radius in metres, null when
 *     k < 3 (one anchor: the last fix; two: a position without a radius); el = [major, minor, bearing] of the same ellipse in
 *     metres and degrees (0.1), present exactly when r is; sh = the shift, i = the open segment's index and n = the steps in it
 *     (i null when none is open), age = seconds since the last fix. null when the shift is not a walk shift or nothing is known
 *     yet. The status object of a shift (shiftJson) also carries wn: the warned stretches of the shift, an integer 0..999.
 *   shiftSaver {on}              -> {ok, saver, shift} | {ok:false, err:"args"|"none"|"vehicle"|"hidden"}   (cap "fc1"; app in front only)
 *     the saving mode: a person's mode is slowed one step (live / 1 / walk -> 5, 5 -> 15) for this shift only; the office is told by
 *     an event (g:2, ev saver | saveroff). A vehicle shift only gets the forecast message.
 *   sendTo {rt, tun?, to?, pin}  -> {ok} | {ok:false, err:"none"|"args"|"pin"}   a running shift learns a new tunnel name or recipients
 *   drain {rt, after, max}       -> {items:[{i, k, sh, b}]}     ack {rt, upto}
 *     while native sending is healthy (a verified acknowledgement in the last 10 minutes, or nothing waits) the answer is
 *     {ok:true, items:[], native:true}: the app sends the queue itself. Otherwise it answers as always.
 *   batteryLog {}                -> {ok, text}      our own battery measurement as CSV (app in front only; BatteryLog)
 *     the CSV has 18 columns since 0.6.0 (the last seven are mode,steps,sens_s,wl_s,gps_on,rej,screen; -1 = not measured);
 *     a file with the older 11-column header is moved aside, never mixed
 *   walkRec {cmd}                -> {ok, on, el, fixes, steps, bytes, why, have, size, sensors:[...]} | {ok:false, err}   (cap "wrec1")
 *     cmd: "state" | "start" | "stop" | "share" | "delete"; the app must be in front (BridgeGate), like batteryLog.
 *     The trial recorder (WalkRecorder): 1 Hz GPS and the step / rotation events to a private file, 16 MB or 60 minutes at most.
 *     start {wake?: true|false} (default true): true = a complete recording, the app holds a partial wake lock for its
 *       length only; false = the processor may sleep (to measure battery behaviour; sensor events may be lost). state says which.
 *     start asks for location, notifications and physical activity in that order; err: "location" | "notify" | "steps"
 *       (refused: it does not start) | "sensors" | "shift" (a shift runs) | "gps" | "busy" | "fgs"
 *     share opens the share sheet with the file ({ok:false, err:"none"} when there is none or it is still being written);
 *     delete answers err "busy" while recording. No position is ever sent to the page: state has counts only.
 *   the shift object (hello, state, tick) also has: kind, native (bool), st (a|m|s|p|v for a vehicle, q|w|h|r for a walk shift),
 *     wait (rows waiting), held (only when not 0: rows kept on the phone that its key cannot open, not in wait and not sent), okAt (ms, 0 = never), walk (bool: a walk shift is in force) and fc:{end, sh, say, sav}: the battery
 *     forecast last announced (end = when the battery runs out, sh = when the shift ends, both ms, null when not known or the
 *     history is too thin to say; say = it may not last to the shift's end) and whether the saving mode is on (sav).
 *   openSettings {what: "battery" | "app" | "location" | "notify"}
 *   driveLink {}                 -> {ok} | {ok:false, err:"browser"}       Google sign-in in the browser (DriveAuth)
 *   drivePick {name, token, exp, lang} -> {ok} | {ok:false, err:"args"|"browser"}   the office folder, in the browser
 * Events: {ev:"driveToken", token, exp} | {ev:"driveToken", err}  ·  {ev:"driveFolder", id, name} | {..., err}
 *   err: denied | scope | lost | expired | cancel (folder choice) | other
 *
 * Background sending (cap "work1"; WorkPolicy, WorkService): the app keeps itself alive while it is hidden and the
 * phone still has something to send.
 *   work {on, n, s, ask?}        -> {ok, notify: true|false|null, keep}
 *     on: the page is working · n: items not yet safe (refused ones excluded) · s: items this phone must still send
 *     ask: only from a real tap of Start; asks for the notification permission (notify null = the dialog is showing)
 *     keep: the app would keep the page alive if it were hidden now
 *   Events: {ev:"work", notify} after that dialog · {ev:"tick", queued, shift, work} where work = the service runs
 *   The page says it again at least every tick (15 s); after 12 ticks of silence the service ends.
 *
 * GNSS quality (cap "gnss1"; GnssMonitor, GnssQuality, Probe):
 *   gnssInfo                     -> {ok, sdk, maker, model, soc, hw, year, meas, nav, adr, sig, ft, cls, probed}
 *   gnssStart {mode:"live"|"probe", full, ms<=600000}
 *                                -> {ok, full} | {ok:false, err:"location"|"off"|"unsupported"|"busy"|"args"}
 *   gnssStop {keep?}             -> {ok}  (keep: a running check ends now and its partial report is sent as gnssProbe)
 *   gnssReport                   -> {ok, report|null}  (the last probe, kept on the phone)
 *   shareText {title, text<=20000} -> {ok} | {ok:false, err:"args"|"none"}      (cap "share1"; text only)
 * Events once a second while it runs: {ev:"gnss", t, su, sv, l5, cn, cn4, hd, pd, ft, adr, slip, disc, hz, cons, fix|null}
 *   {ev:"gnssProbe", report} when a probe ends · {ev:"gnssStop", why:"time"|"user"|"pause"|"page"|"destroy"} when it stopped
 *
 * The worker's own copy of every photo in Pictures/Biruni (cap "gal1"; PhotoCopy): the app saves it when the camera returns.
 *   photoName {name}  -> {ok, saved, why}   the last photo's copy takes the name the office uses; why when it was not
 *                        saved: "off" | "space" | "perm" | "io" | "none" (no photo since the last call)
 *   photoCopy {on?}   -> {ok, on}           reads the switch, or sets it
 *
 * Saving and sending a backup file (cap "file1"; FileXfer, FileStore): the page hands over a sealed backup (.bfx) or a
 * rescued photo (.jpg), or the photo log as Excel (.xlsx, cap "xlsx1"), in numbered chunks, one transfer at a time, one answer per chunk (stop and wait). The app keeps
 * a copy on the phone (Downloads/Biruni, or its own folder before Android 10) and opens one share sheet for all files.
 *   fileBegin {name, size<=256 MiB, bin?} -> {ok, x, bin, chunk} | {ok:false, err:"args"|"big"|"space"|"busy"|"io"}
 *     x: the transfer's number · bin: chunks go as binary frames (else base64) · chunk: the most raw bytes per chunk
 *   fileChunk {x, seq, b}      -> {ok, got} | {ok:false, err:"seq"|"size"|"args"|"gone"|"io"}     b: base64url, no padding
 *   binary frame "BFC1" + x (u32 BE) + seq (u32 BE) + bytes -> {id:"f<x>-<seq>", ok, got} | {..., ok:false, err}
 *   fileEnd {x, sum}           -> {ok, saved, where:"downloads"|"app"|"", why?:"quota"} | {ok:false, err:"size"|"sum"|"gone"|"io"}
 *     sum: hex of the hash chain over the chunks (FileXfer). saved:false = whole, but no kept copy was made (why:"quota":
 *     today's or the folder's limit, SaveQuota; the file can still be shared)
 *   fileShare {xs:[x...<=16], title} -> {ok} | {ok:false, err:"args"|"gone"|"none"|"hidden"}   hidden: the app is not in front
 *   fileAbort {x}              -> {ok}     (an open transfer or a finished one: its files are deleted)
 * Only the page's own messages reach here; the app never opens, reads or lists any other file for the page.
 */
// Built only after MainActivity checked WebViewFeature.WEB_MESSAGE_LISTENER, so postMessage is always supported here.
@SuppressLint("RequiresFeature")
class NativeBridge(private val act: MainActivity) : WebViewCompat.WebMessageListener {
    private val main = Handler(Looper.getMainLooper())
    private val queue by lazy { FixQueue.of(act) }
    private var proxy: JavaScriptReplyProxy? = null
    // a request waiting for a permission dialog: the request itself carries its op (shiftStart or gnssStart)
    private var pendingStart: Pair<String, JSONObject>? = null
    private val gnss by lazy { GnssMonitor(act, { act.keepScreen(it) }, { postEvent(it) }) }
    private var lastTick = 0L
    // file transfer (cap file1): all the file work runs on one thread, in order; replies go back on the main thread
    private val binaryOk by lazy { WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_ARRAY_BUFFER) }
    private var ioRef: ExecutorService? = null
    // one thread, a short queue: a page that sends faster than the phone writes gets "busy", not an ever longer queue
    private val io: ExecutorService
        get() = ioRef ?: ThreadPoolExecutor(1, 1, 0L, TimeUnit.MILLISECONDS, ArrayBlockingQueue<Runnable>(IO_QUEUE)) { r ->
            Thread(r, "biruni-file").apply { isDaemon = true }
        }.also { ioRef = it }
    private val abortOpen = AtomicBoolean(false)      // an abort that found the queue full: the next io task does it first
    private var xfer: Xfer? = null                       // touched on the io thread only
    private val done = LinkedHashMap<Int, Done>()        // finished transfers still on the phone, io thread only
    private val rnd = SecureRandom()

    private class Xfer(val x: Int, val name: String, val bin: Boolean, val slot: FileStore.Slot,
                       val out: OutputStream, val asm: FileXfer.Assembler, var lastAt: Long, val front: Boolean)

    private class Done(val file: File, val dir: File, val at: Long)

    /** What the page's hello said it can do (LinkGuard.parseCaps); null until a hello, and again for each new page. */
    @Volatile var pageCaps: Set<String>? = null
        private set

    /** What the page last said about the work it still has (memory only). missed counts ticks since it spoke. */
    var work = WorkPolicy.Work()
    private val ticker = object : Runnable {
        override fun run() {
            tickPage()
            work = work.copy(missed = work.missed + 1)
            WorkService.live?.evaluate(work)
            act.recheckRest()
            main.postDelayed(this, TICK_MS)
        }
    }

    override fun onPostMessage(view: WebView, message: WebMessageCompat, sourceOrigin: Uri, isMainFrame: Boolean,
                               replyProxy: JavaScriptReplyProxy) {
        try {
            if (!isMainFrame || sourceOrigin.toString().trimEnd('/') != Origins.ORIGIN) return
            // the type first: reading .data of a binary message (or .arrayBuffer of a text one) throws
            when (message.type) {
                WebMessageCompat.TYPE_ARRAY_BUFFER -> {    // a file chunk as a binary frame
                    if (!binaryOk) return
                    proxy = replyProxy
                    fileFrame(message.arrayBuffer)
                    return
                }
                WebMessageCompat.TYPE_STRING -> {}
                else -> return
            }
            val raw = message.data ?: return
            if (raw.length > FileXfer.MAX_B64_MSG) return
            val m = try { JSONObject(raw) } catch (e: Exception) { return }
            if (raw.length > 64_000 && m.optString("op") != "fileChunk") return    // only a file chunk may be big
            if (m.optInt("v") != 1) return
            val id = m.optString("id").take(40)
            proxy = replyProxy
            try {
                handle(id, m)
            } catch (e: Exception) {
                reply(id, JSONObject().put("ok", false).put("err", "error"))
            }
        } catch (e: Exception) {
            // a hostile or broken message never takes the app down
        }
    }

    /** Refuses (and answers "hidden") an operation that needs the app in front. */
    private fun gated(id: String, op: String, resumingSameShift: Boolean = false): Boolean {
        if (!BridgeGate.hidden(op, act.resumed, resumingSameShift)) return false
        reply(id, fail("hidden"))
        return true
    }

    /** Tells the page to open a link it was handed (cap "link1"); false = no page listens. The page asks the worker. */
    fun sendLink(url: String): Boolean {
        val p = proxy ?: return false
        return try { p.postMessage(JSONObject().put("ev", "link").put("url", url).toString()); true } catch (e: Exception) { false }
    }

    private fun handle(id: String, m: JSONObject) {
        when (m.optString("op")) {
            "hello" -> {
                pageCaps = LinkGuard.parseCaps(m.optJSONArray("caps"))
                reply(id, JSONObject().put("ok", true).put("api", API).put("app", BuildConfig.VERSION_NAME)
                    .put("shift", shiftJson()).put("caps", JSONArray(capsFor(WalkSensors.available(act)))))
                main.removeCallbacks(ticker)
                main.postDelayed(ticker, TICK_MS)
                act.flushDrive()     // a Drive answer that came back while this page was loading
            }
            "state" -> reply(id, JSONObject().put("ok", true).put("shift", shiftJson()))
            "shiftStart" -> {
                val old = ShiftState.load(act)
                val same = old.on && old.sh == m.optString("sh") && old.rt == m.optString("rt")
                if (!gated(id, "shiftStart", same)) shiftStart(id, m)
            }
            "shiftStop" -> {
                val why = m.optString("why").takeIf { it in Items.EVENT_WHY } ?: "user"
                if (ShiftState.load(act).on) ShiftService.send(act, ShiftService.ACT_STOP) { it.putExtra("why", why) }
                reply(id, JSONObject().put("ok", true))
            }
            "walkFix" -> walkFix(id)
            "shiftSaver" -> if (!gated(id, "shiftSaver")) shiftSaver(id, m)
            "shiftPolicy" -> {
                val s = ShiftState.load(act)
                val mode = m.optString("mode")
                if (s.on && mode in ShiftState.MODES) {
                    s.copy(mode = mode, hours = hoursOf(m), tz = m.optInt("tz", s.tz)).save(act)
                    ShiftService.send(act, ShiftService.ACT_POLICY)
                }
                reply(id, JSONObject().put("ok", true))
            }
            "drain" -> {
                val rt = m.optString("rt")
                if (!ShiftState.validRoom(rt)) return reply(id, JSONObject().put("ok", false).put("err", "rt"))
                val s = ShiftState.load(act)
                if (s.on && s.rt == rt && ShiftLive.healthy(SystemClock.elapsedRealtime(), queue.count(rt))) {
                    // the app sends the queue itself and the office confirms it: the page has nothing to relay
                    return reply(id, JSONObject().put("ok", true).put("items", JSONArray()).put("native", true))
                }
                val rows = queue.drain(rt, m.optLong("after", 0), m.optInt("max", 200))
                val items = JSONArray()
                for (r in rows) items.put(JSONObject().put("i", r.i).put("k", r.k).put("sh", r.sh).put("b", r.body))
                reply(id, JSONObject().put("ok", true).put("items", items))
            }
            "ack" -> {
                val rt = m.optString("rt")
                if (!ShiftState.validRoom(rt)) return reply(id, JSONObject().put("ok", false).put("err", "rt"))
                val n = queue.ack(rt, m.optLong("upto", 0))
                reply(id, JSONObject().put("ok", true).put("n", n))
            }
            "sendTo" -> sendTo(id, m)
            "batteryLog" -> {
                if (gated(id, "batteryLog")) return
                fileOp(id) { JSONObject().put("ok", true).put("text", BatteryLog(File(act.filesDir, "battery.log")).text()) }
            }
            "walkRec" -> {
                if (gated(id, "walkRec")) return
                walkRec(id, WalkRecOps.parse(m.optString("cmd")), WalkRecOps.wakeOf(m))
            }
            "openSettings" -> {
                if (gated(id, "openSettings")) return
                openSettings(m.optString("what"))
                reply(id, JSONObject().put("ok", true))
            }
            "driveLink" -> {
                if (gated(id, "driveLink")) return
                val ok = act.driveStart(DriveAuth.KIND_LINK, "", "", 0, "")
                reply(id, if (ok) JSONObject().put("ok", true) else JSONObject().put("ok", false).put("err", "browser"))
            }
            "drivePick" -> {
                if (gated(id, "drivePick")) return
                val name = m.optString("name")
                val token = m.optString("token")
                val exp = m.optLong("exp", 0)
                if (!DriveAuth.validFolderName(name) || !DriveAuth.validToken(token) || exp <= System.currentTimeMillis()) {
                    return reply(id, JSONObject().put("ok", false).put("err", "args"))
                }
                val ok = act.driveStart(DriveAuth.KIND_PICK, name, token, exp, m.optString("lang").take(8))
                reply(id, if (ok) JSONObject().put("ok", true) else JSONObject().put("ok", false).put("err", "browser"))
            }
            "work" -> {
                work = WorkPolicy.parse(m, work, System.currentTimeMillis())
                if (m.optBoolean("ask", false) && Build.VERSION.SDK_INT >= 33 && !act.has(Manifest.permission.POST_NOTIFICATIONS)) {
                    act.askWorkNotifications()
                    reply(id, JSONObject().put("ok", true).put("notify", JSONObject.NULL).put("keep", false))
                } else {
                    val notify = act.notificationsOn()
                    reply(id, JSONObject().put("ok", true).put("notify", notify)
                        .put("keep", WorkPolicy.start(work, ShiftService.running, notify)))
                }
            }
            "gnssInfo" -> reply(id, gnss.info())
            "gnssStart" -> if (!gated(id, "gnssStart")) gnssStart(id, m)
            "gnssStop" -> {
                gnss.stop(m.optBoolean("keep", false))
                reply(id, JSONObject().put("ok", true))
            }
            "gnssReport" -> reply(id, JSONObject().put("ok", true).put("report", gnss.lastReport() ?: JSONObject.NULL))
            "shareText" -> {
                if (gated(id, "shareText")) return
                val text = m.optString("text")
                if (text.isBlank() || text.length > MAX_SHARE) return reply(id, JSONObject().put("ok", false).put("err", "args"))
                val ok = act.shareText(m.optString("title").take(80), text)
                reply(id, if (ok) JSONObject().put("ok", true) else JSONObject().put("ok", false).put("err", "none"))
            }
            "photoName" -> act.nameCopy(m.optString("name")) { c ->
                reply(id, JSONObject().put("ok", true).put("saved", c?.saved == true).put("why", if (c == null) "none" else c.why))
            }
            "photoCopy" -> {
                if (m.has("on")) PhotoCopy.set(act, m.optBoolean("on", true))
                reply(id, JSONObject().put("ok", true).put("on", PhotoCopy.on(act)))
            }
            "fileBegin" -> {
                val front = act.resumed      // the kept copy is made only when the app was in front as the transfer began
                fileOp(id) { fileBegin(m, front) }
            }
            "fileChunk" -> {
                val x = m.optInt("x", -1)
                val seq = m.optInt("seq", -1)
                val bytes = FileXfer.decode(m.optString("b"))
                if (x <= 0 || seq < 0 || bytes == null) return reply(id, fail("args"))
                fileOp(id) { fileChunk(x, seq, bytes, 0, bytes.size, false) }
            }
            "fileEnd" -> fileOp(id) { fileEnd(m.optInt("x", -1), m.optString("sum").take(64)) }
            "fileShare" -> fileShare(id, m)
            "fileAbort" -> fileOp(id) {
                fileAbortNow(m.optInt("x", -1))
                JSONObject().put("ok", true)
            }
            else -> reply(id, JSONObject().put("ok", false).put("err", "op"))
        }
    }

    // ---- file transfer (cap file1) ----------------------------------------------------------------------------

    private fun fail(err: String) = JSONObject().put("ok", false).put("err", err)

    /** Runs a file step on the io thread and answers on the main thread. A full queue answers "busy" (the page waits
     *  for each answer, so a polite page never gets there). */
    private fun fileOp(id: String, work: () -> JSONObject) {
        val ex = io
        try {
            ex.execute {
                if (abortOpen.compareAndSet(true, false)) xfer?.let { fileAbortNow(it.x) }
                val r = try { work() } catch (e: Exception) { fail("io") }
                main.post { reply(id, r) }
            }
        } catch (e: RejectedExecutionException) {
            if (!ex.isShutdown) reply(id, fail("busy"))      // closed: nobody listens
        }
    }

    /** A chunk as a binary frame; its answer carries the id f<x>-<seq>. A frame that is not one is dropped. */
    private fun fileFrame(bytes: ByteArray) {
        val f = FileXfer.parseFrame(bytes) ?: return
        fileOp("f${f.x}-${f.seq}") { fileChunk(f.x, f.seq, bytes, f.off, bytes.size - f.off, true) }
    }

    private fun fileBegin(m: JSONObject, front: Boolean): JSONObject {
        val now = System.currentTimeMillis()
        FileStore.purge(act, now)
        for (k in done.filterValues { now - it.at > FileXfer.KEEP_MS }.keys) fileAbortNow(k)
        val cur = xfer
        if (cur != null) {
            if (!FileXfer.stale(cur.lastAt, now)) return fail("busy")
            fileAbortNow(cur.x)       // the page went away in the middle: its half file is replaced
        }
        val name = FileXfer.cleanName(m.optString("name")) ?: return fail("args")
        val size = m.optLong("size", -1)
        if (size < 1) return fail("args")
        if (size > FileXfer.MAX_FILE) return fail("big")
        if (act.cacheDir.usableSpace < FileXfer.need(size)) return fail("space")
        while (done.size >= FileXfer.MAX_FILES * 2) fileAbortNow(done.keys.first())
        var x: Int
        do { x = rnd.nextInt() and 0x7fffffff } while (x == 0 || done.containsKey(x))
        val slot = FileStore.open(act, x, name)
        val out = FileOutputStream(slot.part)
        val bin = binaryOk && m.optBoolean("bin", true)
        xfer = Xfer(x, name, bin, slot, out, FileXfer.Assembler(size, out), now, front)
        return JSONObject().put("ok", true).put("x", x).put("bin", bin).put("chunk", FileXfer.chunkFor(bin))
    }

    private fun fileChunk(x: Int, seq: Int, bytes: ByteArray, off: Int, len: Int, frame: Boolean): JSONObject {
        val t = xfer?.takeIf { it.x == x } ?: return fail("gone")
        if (t.bin != frame) return fail("args")           // a transfer uses the way it was opened with
        if (len > FileXfer.chunkFor(t.bin)) return fail("size")
        val err = t.asm.add(seq, bytes, off, len)
        if (err == "io") fileAbortNow(x)                  // a half written file is no use
        if (err != null) return fail(err)
        t.lastAt = System.currentTimeMillis()
        return JSONObject().put("ok", true).put("got", t.asm.got)
    }

    private fun fileEnd(x: Int, sum: String): JSONObject {
        val t = xfer?.takeIf { it.x == x } ?: return fail("gone")
        xfer = null
        var err = try { t.asm.finish(sum) } catch (e: Exception) { "io" }
        try { t.out.close() } catch (e: Exception) { if (err == null) err = "io" }
        if (err != null || !t.slot.part.renameTo(t.slot.file)) {
            t.slot.dir.deleteRecursively()
            return fail(err ?: "io")
        }
        val now = System.currentTimeMillis()
        val kept = FileStore.keep(act, t.slot.file, t.name, t.front, now)
        done[x] = Done(t.slot.file, t.slot.dir, now)
        if (kept.notice) main.post { act.toastRescue() }
        val o = JSONObject().put("ok", true).put("saved", kept.where.isNotEmpty()).put("where", kept.where)
        if (kept.why.isNotEmpty()) o.put("why", kept.why)
        return o
    }

    /** One share sheet for all the files; only while the app is in front (a hidden app may not open it). */
    private fun fileShare(id: String, m: JSONObject) {
        val a = m.optJSONArray("xs")
        if (a == null || a.length() < 1 || a.length() > FileXfer.MAX_FILES) return reply(id, fail("args"))
        val xs = ArrayList<Int>()
        for (i in 0 until a.length()) {
            val x = a.optInt(i, -1)
            if (x <= 0 || x in xs) return reply(id, fail("args"))
            xs.add(x)
        }
        val title = m.optString("title").take(80)
        val ex = io
        try {
            ex.execute {
                val files = xs.map { done[it]?.file?.takeIf { f -> f.isFile } }
                main.post {
                    when {
                        files.any { it == null } -> reply(id, fail("gone"))
                        !act.resumed -> reply(id, fail("hidden"))
                        act.shareFiles(title, files.filterNotNull()) -> reply(id, JSONObject().put("ok", true))
                        else -> reply(id, fail("none"))
                    }
                }
            }
        } catch (e: RejectedExecutionException) {
            if (!ex.isShutdown) reply(id, fail("busy"))
        }
    }

    /** x: an open transfer or a finished one; its files are deleted. Every other x is nothing. */
    private fun fileAbortNow(x: Int) {
        val t = xfer
        if (t != null && t.x == x) {
            try { t.out.close() } catch (e: Exception) {}
            t.slot.dir.deleteRecursively()
            xfer = null
        }
        done.remove(x)?.dir?.deleteRecursively()
    }

    /** The page went away or the app closes: no half transfer stays on the phone. */
    private fun fileAbortOpen() {
        val ex = ioRef ?: return
        abortOpen.set(true)       // done by the next io task if the queue is full right now
        try { ex.execute { if (abortOpen.compareAndSet(true, false)) xfer?.let { fileAbortNow(it.x) } } } catch (e: Exception) {}
    }

    private fun gnssStart(id: String, m: JSONObject) {
        val mode = m.optString("mode")
        if (mode != "live" && mode != "probe") return reply(id, JSONObject().put("ok", false).put("err", "args"))
        if (!act.has(Manifest.permission.ACCESS_FINE_LOCATION)) {
            pendingStart = id to m
            act.askLocation()
            return
        }
        val err = gnss.start(mode, m.optBoolean("full", false), m.optLong("ms", GnssTuning.LIVE_MAX_MS))
        if (err != null) return reply(id, JSONObject().put("ok", false).put("err", err))
        reply(id, JSONObject().put("ok", true).put("full", gnss.fullTracking))
    }

    /** An event for the page (the monitor's, once a second). */
    private fun postEvent(o: JSONObject) {
        val p = proxy ?: return
        try { p.postMessage(o.toString()) } catch (e: Exception) {}
    }

    /** The app leaves the screen or the page goes away: the satellite monitor never keeps running behind it. */
    fun stopGnss(why: String) { gnss.stopBecause(why) }

    private fun hoursOf(m: JSONObject): String {
        val a = m.optJSONArray("hours") ?: return "[]"
        return a.toString().take(8000)     // HoursPolicy.parse keeps only valid rows when it is read
    }

    private fun shiftStart(id: String, m: JSONObject) {
        val rt = m.optString("rt")
        val sh = m.optString("sh")
        val mode = m.optString("mode")
        if (!ShiftState.validRoom(rt) || !ShiftState.validShift(sh) || mode !in ShiftState.MODES || kindOf(m) == null) {
            return reply(id, JSONObject().put("ok", false).put("err", "args"))
        }
        if (!act.has(Manifest.permission.ACCESS_FINE_LOCATION)) {
            pendingStart = id to m
            act.askLocation()
            return
        }
        // Hatem's decision: no notification, no shift (the worker must always see that it records)
        if (Build.VERSION.SDK_INT >= 33 && !act.has(Manifest.permission.POST_NOTIFICATIONS)) {
            pendingStart = id to m
            act.askNotifications()
            return
        }
        // the walk needs the physical-activity permission as well, asked last; refused = an ordinary one-minute shift ("perm")
        if (needsActivity(m)) {
            pendingStart = id to m
            act.askActivity()
            return
        }
        doStart(id, m)
    }

    /** The page asks for a walk shift (or the trial switch says so), the phone could run one, and only the permission is missing. */
    private fun needsActivity(m: JSONObject): Boolean =
        walkAsked(m) && kindOf(m) == "person" && m.optString("mode") == "1" && Build.VERSION.SDK_INT >= 29 &&
            !act.has(Manifest.permission.ACTIVITY_RECOGNITION) && WalkGate.usable(WalkSensors(act).probe())

    /** walk:1 from the page (the office's wk:1 and the policy's walk:1 both held), or this trial build's own switch. */
    private fun walkAsked(m: JSONObject): Boolean = m.optInt("walk", 0) == 1 || WalkAsWalkPref.active(act)

    fun onActivityPermission(granted: Boolean) {
        val (id, m) = pendingStart ?: return
        pendingStart = null
        doStart(id, m)          // granted or not: the shift starts, as a walk shift only with the permission
    }

    /** The trial recorder (cap wrec1). The app is in front here (BridgeGate); nothing but counts goes back to the page. */
    private fun walkRec(id: String, cmd: String?, wake: Boolean = true) {
        when (cmd) {
            "state" -> reply(id, walkState())
            "start" -> act.walkRecStart(wake) { r -> reply(id, if (r == "ok") walkState() else fail(r)) }
            "stop" -> { WalkRecorder.stop(act); reply(id, walkState()) }
            "share" -> {
                val ok = WalkRecFiles.current(act) != null && !WalkRecState.on && act.walkRecShare(act.getString(R.string.walk_share_title))
                reply(id, if (ok) JSONObject().put("ok", true) else fail("none"))
            }
            "delete" -> reply(id, if (WalkRecFiles.delete(act)) walkState() else fail("busy"))
            else -> reply(id, fail("args"))
        }
    }

    private fun walkState(): JSONObject {
        val f = if (WalkRecState.on) null else WalkRecFiles.current(act)
        return JSONObject().put("ok", true).put("on", WalkRecState.on)
            .put("el", WalkRecState.elapsedMs(SystemClock.elapsedRealtime()))
            .put("fixes", WalkRecState.fixes.get()).put("steps", WalkRecState.steps.get())
            .put("bytes", if (WalkRecState.on) WalkRecState.bytes else f?.length() ?: 0L)
            .put("wake", WalkRecState.wake).put("why", WalkRecState.why).put("have", f != null).put("size", f?.length() ?: 0L)
            .put("sensors", WalkSensors.toJson(WalkSensors(act).probe()))
    }

    private fun doStart(id: String, m: JSONObject) {
        WalkRecorder.stop(act)         // a recording never runs alongside a shift
        val texts = m.optJSONObject("texts") ?: JSONObject()
        val now = System.currentTimeMillis()
        val old = ShiftState.load(act)
        val resume = old.on && old.sh == m.optString("sh") && old.rt == m.optString("rt")
        // native sending: only a whole, valid `send` is kept (sealed in the KeyVault); anything else leaves none behind
        val asked = walkAsked(m)
        val kind = kindOf(m) ?: "person"
        val walkGate = if (!asked) WalkGate.Decision(false, "") else WalkGate.decide(true, true, kind == "person", m.optString("mode"),
            WalkGate.usable(WalkSensors(act).probe()), Build.VERSION.SDK_INT < 29 || act.has(Manifest.permission.ACTIVITY_RECOGNITION))
        val given = m.has("send") && !m.isNull("send")
        val cfg = if (given) SendConfig.parse(m.optJSONObject("send")) else null
        val vault = KeyVault(act)
        val sendOk = if (cfg != null) vault.save(cfg) else { vault.wipe(); false }
        val s = ShiftState(
            on = true, rt = m.optString("rt"), sh = m.optString("sh"), mode = m.optString("mode"),
            hours = hoursOf(m), tz = m.optInt("tz", 0).coerceIn(-840, 840),
            since = if (resume) old.since else now,
            maxMs = m.optLong("maxMs", 12 * 3_600_000L).coerceIn(60_000L, 12 * 3_600_000L),
            lastFix = if (resume) old.lastFix else 0,
            title = texts.optString("title").take(80), text = texts.optString("text").take(160),
            pauseTxt = texts.optString("pause").take(30), stopTxt = texts.optString("stop").take(30),
            kind = kind, send = sendOk, walk = walkGate.walk, saver = resume && old.saver,
        )
        s.save(act)
        val q = queue
        // another shift was still open when its service was killed: the office is told that it is over
        if (!resume && !ShiftService.running) for (e in ShiftLogic.lateEnd(old, now, "killed")) q.add(old.rt, old.sh, e)
        if (resume) {
            if (old.lastFix > 0 && now > old.lastFix) Items.gap(now, now - old.lastFix, "killed")?.let { q.add(s.rt, s.sh, it) }
            Items.event(now, "resume", "killed")?.let { q.add(s.rt, s.sh, it) }
        } else {
            Items.event(now, "start", "user")?.let { q.add(s.rt, s.sh, it) }
        }
        ShiftService.send(act, ShiftService.ACT_START)
        val r = JSONObject().put("ok", true).put("shift", shiftJson()).put("battery", batteryFree()).put("send", sendOk)
            .put("walk", s.walkOn)
        if (walkGate.why.isNotEmpty()) r.put("walkWhy", walkGate.why)
        if (given && !sendOk) r.put("sendOk", false)
        reply(id, r)
    }

    /** The step-placed position now (cap "walk1"), after the sensors handed over what they hold. null = none to give. */
    private fun walkFix(id: String) {
        val s = ShiftState.load(act)
        val svc = ShiftService.live
        if (!s.on || !s.walkOn || svc == null) return reply(id, JSONObject().put("ok", true).put("est", JSONObject.NULL))
        svc.walkEstimate { e ->
            val est: Any = if (e == null) JSONObject.NULL else walkEstJson(e, s.sh)
            reply(id, JSONObject().put("ok", true).put("est", est))
        }
    }

    /** The saving mode, from the page's button (the app is in front, BridgeGate). A vehicle has its own tiers: only the message. */
    private fun shiftSaver(id: String, m: JSONObject) {
        val on = m.opt("on") as? Boolean ?: return reply(id, fail("args"))
        val s = ShiftState.load(act)
        val svc = ShiftService.live
        if (!s.on || svc == null) return reply(id, fail("none"))
        if (s.vehicle) return reply(id, fail("vehicle"))
        if (!svc.onSaver(on)) return reply(id, fail("none"))
        reply(id, JSONObject().put("ok", true).put("saver", on).put("shift", shiftJson()))
    }

    /** "person" or "vehicle" (absent = person); null for anything else. */
    private fun kindOf(m: JSONObject): String? {
        val k = m.opt("kind")
        if (k == null || k == JSONObject.NULL) return "person"
        return (k as? String)?.takeIf { it in ShiftState.KINDS }
    }

    /** The page tells a running shift about a new tunnel name or recipients. The pin must be the one it started with. */
    private fun sendTo(id: String, m: JSONObject) {
        val s = ShiftState.load(act)
        val svc = ShiftService.live
        if (!s.on || !s.send || s.rt != m.optString("rt") || svc == null || !ShiftLive.native) return reply(id, fail("none"))
        val cur = KeyVault(act).load() ?: return reply(id, fail("none"))
        val pin = SendConfig.validPin(m.opt("pin") as? String) ?: return reply(id, fail("args"))
        if (!SendConfig.samePin(pin, cur.pin)) return reply(id, fail("pin"))
        var tun: String? = null
        if (m.has("tun") && !m.isNull("tun")) {
            tun = (m.opt("tun") as? String)?.takeIf { it == "" || SendConfig.validTun(it) } ?: return reply(id, fail("args"))
        }
        var to: List<String>? = null
        if (m.has("to") && !m.isNull("to")) to = SendConfig.validTo(m.optJSONArray("to")) ?: return reply(id, fail("args"))
        reply(id, if (svc.onSendTo(tun, to)) JSONObject().put("ok", true) else fail("none"))
    }

    /** The page may rest behind another app: native sending is healthy and the page has nothing of its own waiting. */
    fun nativeRest(): Boolean {
        if (!ShiftLive.native || pageCaps == null) return false
        val s = ShiftState.load(act)
        if (!s.on || !s.send) return false
        return ShiftLive.pageMayRest(SystemClock.elapsedRealtime(), queue.count(s.rt), work.s)
    }

    fun onNotifyPermission(granted: Boolean) {
        val (id, m) = pendingStart ?: return
        pendingStart = null
        if (granted) doStart(id, m) else reply(id, JSONObject().put("ok", false).put("err", "notify"))
    }

    /** The notification dialog the page's Start tap asked for was answered. */
    fun onWorkNotify(granted: Boolean) {
        postEvent(JSONObject().put("ev", "work").put("notify", granted))
    }

    fun onShiftLocationPermission(granted: Boolean) {
        val (id, m) = pendingStart ?: return
        pendingStart = null
        if (!granted) return reply(id, JSONObject().put("ok", false).put("err", "location"))
        if (m.optString("op") == "gnssStart") gnssStart(id, m) else shiftStart(id, m)
    }

    private fun batteryFree(): Boolean {
        val pm = act.getSystemService(PowerManager::class.java)
        return pm.isIgnoringBatteryOptimizations(act.packageName)
    }

    private fun openSettings(what: String) {
        val i = when (what) {
            "battery" -> Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)
            "location" -> Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS)
            "notify" -> Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, act.packageName)
            else -> Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + act.packageName))
        }
        try { act.startActivity(i) } catch (e: Exception) {
            try { act.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + act.packageName))) }
            catch (e2: Exception) {}
        }
    }

    private fun shiftJson(waiting: Long? = null): JSONObject {
        val s = ShiftState.load(act)
        val o = JSONObject().put("on", s.on).put("paused", s.paused).put("running", ShiftService.running)
        if (s.on) {
            o.put("rt", s.rt).put("sh", s.sh).put("since", s.since).put("lastFix", s.lastFix).put("mode", s.mode)
            o.put("walk", s.walkOn && ShiftService.running)
                .put("fc", JSONObject().put("end", if (ShiftLive.fcEnd > 0) ShiftLive.fcEnd else JSONObject.NULL)
                    .put("sh", if (ShiftLive.fcEnd > 0 && ShiftLive.fcSh > 0) ShiftLive.fcSh else JSONObject.NULL)
                    .put("say", ShiftLive.fcEnd > 0 && ShiftLive.fcSay).put("sav", s.saver))
            o.put("kind", s.kind).put("native", ShiftLive.native && s.send).put("st", ShiftLive.st)
                .put("wn", wnOf(ShiftService.live?.warnedCount() ?: 0))
                .put("wait", waiting ?: if (ShiftState.validRoom(s.rt)) queue.count(s.rt) else 0L)
                .put("okAt", ShiftLive.okAt)
            val held = if (ShiftState.validRoom(s.rt)) queue.held(s.rt) else 0L
            if (held > 0) o.put("held", held)
        }
        return o
    }

    /** Tell the page how much waits, at most every 5 s, so it relays even while the app is behind another one. */
    private fun tickPage() {
        val p = proxy ?: return
        val s = ShiftState.load(act)
        if (!s.on && !WorkService.running && lastTick > 0) return
        val now = System.currentTimeMillis()
        if (now - lastTick < 5_000) return
        lastTick = now
        val n = if (ShiftState.validRoom(s.rt)) queue.count(s.rt) else 0
        try {
            p.postMessage(JSONObject().put("ev", "tick").put("queued", n).put("shift", shiftJson(n))
                .put("work", WorkService.running).toString())
        }
        catch (e: Exception) {}
    }

    fun onVisible() { lastTick = 0; tickPage() }

    /** A new page started loading: the old reply channel is gone until the new page says hello. */
    fun onPageStarted() {
        gnss.stop()      // the old page's request: no event goes to a page that did not ask
        fileAbortOpen()
        proxy = null
        pageCaps = null               // the new page tells what it can do in its hello
        work = WorkPolicy.Work()      // what the old page said does not hold for the new one
    }

    /** A Drive answer to the page. false = no page listens yet (MainActivity keeps it for the next hello). */
    fun postDrive(json: String): Boolean {
        val p = proxy ?: return false
        return try { p.postMessage(json); true } catch (e: Exception) { false }
    }

    fun close() {
        gnss.stop()
        main.removeCallbacks(ticker)
        fileAbortOpen()
        ioRef?.shutdown()      // what is queued still runs; the cache copies of finished files go with the 15-minute purge
        proxy = null
    }

    private fun reply(id: String, o: JSONObject) {
        val p = proxy ?: return
        try { p.postMessage(o.put("id", id).toString()) } catch (e: Exception) {}
    }

    companion object {
        const val API = 1
        /** What this app can do beyond api 1; an older page ignores it, an older app does not send it. */
        val CAPS = listOf("gnss1", "share1", "work1", "file1", "xlsx1", "gal1", "send1", "veh1", LinkGuard.CAP)

        /** The caps this phone advertises: "wrec1" (the walk recorder), "walk1" (walk shifts and walkFix) and "fc1" (the battery
         *  forecast and the saving mode) only when it has the three sensors a walk needs. Whether a given shift can be a walk shift
         *  is asked again at its start (a FIFO, the permission): the reply says walk:false and why. */
        fun capsFor(walkSensors: Boolean): List<String> = if (walkSensors) CAPS + listOf("wrec1", "walk1", "walk2", "fc1") else CAPS

        /** The warned stretches of the shift as the status object carries them (`wn`): an integer 0..999. */
        fun wnOf(n: Int): Int = n.coerceIn(0, 999)

        /**
         * The `est` of a walkFix reply: lat, lon, r (null when k < 3), sh, i, n, age (seconds to 0.1), k (0..6) and el
         * [major, minor, bearing] (0.1 m, 0.1 degree), which is there exactly when r is. The bounds are the office's: a pair that
         * cannot be put inside them is sent as no radius at all.
         */
        fun walkEstJson(e: WalkCore.Estimate, sh: String): JSONObject {
            val k = e.k.coerceIn(0, WalkFit.WIN_MAX)
            val el = if (k >= 3) WalkCore.boundEllipse(e.el) else null
            val o = JSONObject().put("lat", Math.round(e.lat * 1e7) / 1e7).put("lon", Math.round(e.lon * 1e7) / 1e7)
                .put("r", el?.get(0) ?: JSONObject.NULL).put("sh", sh)
                .put("i", e.i ?: JSONObject.NULL).put("n", e.n).put("age", Math.round(e.ageMs / 100.0) / 10.0).put("k", k)
            o.put("el", if (el == null) JSONObject.NULL else org.json.JSONArray().put(el[0]).put(el[1]).put(el[2]))
            return o
        }
        private const val MAX_SHARE = 20_000
        private const val TICK_MS = 15_000L
        private const val IO_QUEUE = 4
    }
}
