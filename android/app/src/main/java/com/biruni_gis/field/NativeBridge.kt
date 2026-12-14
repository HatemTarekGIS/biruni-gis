package com.biruni_gis.field

import android.annotation.SuppressLint
import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.webkit.WebView
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import org.json.JSONArray
import org.json.JSONObject

/**
 * The page's only way to the app: window.BiruniNative.postMessage(JSON) from https://photos.biruni-gis.com,
 * main frame only. Requests are {v:1, id, op, ...}; replies {id, ok, ...}; the app also sends {ev:"tick", queued}.
 *
 *   hello                        -> {api, app, shift, caps:["gnss1","share1","work1"]}   (api stays 1; new things are caps)
 *   shiftStart {rt, sh, mode, hours, tz, maxMs, texts{title,text,pause,stop}}
 *   shiftStop {why} · shiftPolicy {mode, hours, tz}
 *   drain {rt, after, max}       -> {items:[{i, k, sh, b}]}     ack {rt, upto}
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
 */
// Built only after MainActivity checked WebViewFeature.WEB_MESSAGE_LISTENER, so postMessage is always supported here.
@SuppressLint("RequiresFeature")
class NativeBridge(private val act: MainActivity) : WebViewCompat.WebMessageListener {
    private val main = Handler(Looper.getMainLooper())
    private val queue by lazy { FixQueue(act) }
    private var proxy: JavaScriptReplyProxy? = null
    // a request waiting for a permission dialog: the request itself carries its op (shiftStart or gnssStart)
    private var pendingStart: Pair<String, JSONObject>? = null
    private val gnss by lazy { GnssMonitor(act, { act.keepScreen(it) }, { postEvent(it) }) }
    private var lastTick = 0L
    /** What the page last said about the work it still has (memory only). missed counts ticks since it spoke. */
    var work = WorkPolicy.Work()
    private val ticker = object : Runnable {
        override fun run() {
            tickPage()
            work = work.copy(missed = work.missed + 1)
            WorkService.live?.evaluate(work)
            main.postDelayed(this, TICK_MS)
        }
    }

    override fun onPostMessage(view: WebView, message: WebMessageCompat, sourceOrigin: Uri, isMainFrame: Boolean,
                               replyProxy: JavaScriptReplyProxy) {
        if (!isMainFrame || sourceOrigin.toString().trimEnd('/') != Origins.ORIGIN) return
        val raw = message.data ?: return
        if (raw.length > 64_000) return
        val m = try { JSONObject(raw) } catch (e: Exception) { return }
        if (m.optInt("v") != 1) return
        val id = m.optString("id").take(40)
        proxy = replyProxy
        try {
            handle(id, m)
        } catch (e: Exception) {
            reply(id, JSONObject().put("ok", false).put("err", "error"))
        }
    }

    private fun handle(id: String, m: JSONObject) {
        when (m.optString("op")) {
            "hello" -> {
                reply(id, JSONObject().put("ok", true).put("api", API).put("app", BuildConfig.VERSION_NAME)
                    .put("shift", shiftJson()).put("caps", JSONArray(CAPS)))
                main.removeCallbacks(ticker)
                main.postDelayed(ticker, TICK_MS)
                act.flushDrive()     // a Drive answer that came back while this page was loading
            }
            "state" -> reply(id, JSONObject().put("ok", true).put("shift", shiftJson()))
            "shiftStart" -> shiftStart(id, m)
            "shiftStop" -> {
                val why = m.optString("why").takeIf { it in Items.EVENT_WHY } ?: "user"
                if (ShiftState.load(act).on) ShiftService.send(act, ShiftService.ACT_STOP) { it.putExtra("why", why) }
                reply(id, JSONObject().put("ok", true))
            }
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
            "openSettings" -> {
                openSettings(m.optString("what"))
                reply(id, JSONObject().put("ok", true))
            }
            "driveLink" -> {
                val ok = act.driveStart(DriveAuth.KIND_LINK, "", "", 0, "")
                reply(id, if (ok) JSONObject().put("ok", true) else JSONObject().put("ok", false).put("err", "browser"))
            }
            "drivePick" -> {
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
            "gnssStart" -> gnssStart(id, m)
            "gnssStop" -> {
                gnss.stop(m.optBoolean("keep", false))
                reply(id, JSONObject().put("ok", true))
            }
            "gnssReport" -> reply(id, JSONObject().put("ok", true).put("report", gnss.lastReport() ?: JSONObject.NULL))
            "shareText" -> {
                val text = m.optString("text")
                if (text.isBlank() || text.length > MAX_SHARE) return reply(id, JSONObject().put("ok", false).put("err", "args"))
                val ok = act.shareText(m.optString("title").take(80), text)
                reply(id, if (ok) JSONObject().put("ok", true) else JSONObject().put("ok", false).put("err", "none"))
            }
            else -> reply(id, JSONObject().put("ok", false).put("err", "op"))
        }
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
        if (!ShiftState.validRoom(rt) || !ShiftState.validShift(sh) || mode !in ShiftState.MODES) {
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
        doStart(id, m)
    }

    private fun doStart(id: String, m: JSONObject) {
        val texts = m.optJSONObject("texts") ?: JSONObject()
        val now = System.currentTimeMillis()
        val old = ShiftState.load(act)
        val resume = old.on && old.sh == m.optString("sh") && old.rt == m.optString("rt")
        val s = ShiftState(
            on = true, rt = m.optString("rt"), sh = m.optString("sh"), mode = m.optString("mode"),
            hours = hoursOf(m), tz = m.optInt("tz", 0).coerceIn(-840, 840),
            since = if (resume) old.since else now,
            maxMs = m.optLong("maxMs", 12 * 3_600_000L).coerceIn(60_000L, 12 * 3_600_000L),
            lastFix = if (resume) old.lastFix else 0,
            title = texts.optString("title").take(80), text = texts.optString("text").take(160),
            pauseTxt = texts.optString("pause").take(30), stopTxt = texts.optString("stop").take(30),
        )
        s.save(act)
        val q = queue
        if (resume) {
            if (old.lastFix > 0 && now > old.lastFix) Items.gap(now, now - old.lastFix, "killed")?.let { q.add(s.rt, s.sh, it) }
            Items.event(now, "resume", "killed")?.let { q.add(s.rt, s.sh, it) }
        } else {
            Items.event(now, "start", "user")?.let { q.add(s.rt, s.sh, it) }
        }
        ShiftService.send(act, ShiftService.ACT_START)
        reply(id, JSONObject().put("ok", true).put("shift", shiftJson()).put("battery", batteryFree()))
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

    private fun shiftJson(): JSONObject {
        val s = ShiftState.load(act)
        val o = JSONObject().put("on", s.on).put("paused", s.paused).put("running", ShiftService.running)
        if (s.on) o.put("rt", s.rt).put("sh", s.sh).put("since", s.since).put("lastFix", s.lastFix).put("mode", s.mode)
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
            p.postMessage(JSONObject().put("ev", "tick").put("queued", n).put("shift", shiftJson())
                .put("work", WorkService.running).toString())
        }
        catch (e: Exception) {}
    }

    fun onVisible() { lastTick = 0; tickPage() }

    /** A new page started loading: the old reply channel is gone until the new page says hello. */
    fun onPageStarted() {
        gnss.stop()      // the old page's request: no event goes to a page that did not ask
        proxy = null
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
        proxy = null
    }

    private fun reply(id: String, o: JSONObject) {
        val p = proxy ?: return
        try { p.postMessage(o.put("id", id).toString()) } catch (e: Exception) {}
    }

    companion object {
        const val API = 1
        /** What this app can do beyond api 1; an older page ignores it, an older app does not send it. */
        val CAPS = listOf("gnss1", "share1", "work1")
        private const val MAX_SHARE = 20_000
        private const val TICK_MS = 15_000L
    }
}
