package com.biruni_gis.field

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.GnssMeasurement
import android.location.GnssMeasurementRequest
import android.location.GnssMeasurementsEvent
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.core.location.GnssStatusCompat
import androidx.core.location.LocationManagerCompat
import java.util.concurrent.Executor
import org.json.JSONObject

/**
 * Satellite status, GNSS-only fixes and raw measurements for the page, once a second, while the page asks for it
 * ("live") or while it checks what this phone can do ("probe"). Everything is copied into plain data and handed to
 * GnssQuality / Probe (the logic, tested on the JVM); this class only talks to Android.
 *
 * Full tracking (no duty cycling of the receiver) is device-wide and costs battery, so a watchdog always
 * unregisters after GnssTuning.LIVE_MAX_MS and the screen is kept on while it runs (MainActivity.keepScreen).
 */
@SuppressLint("MissingPermission")     // start() checks ACCESS_FINE_LOCATION itself
class GnssMonitor(
    private val ctx: Context,
    private val keepScreen: (Boolean) -> Unit,
    private val emit: (JSONObject) -> Unit,
) {
    private val main = Handler(Looper.getMainLooper())
    private val exec = Executor { r -> main.post(r) }
    private val lm = ctx.getSystemService(Context.LOCATION_SERVICE) as LocationManager
    private val prefs = ctx.getSharedPreferences("gnss", Context.MODE_PRIVATE)

    var active = false
        private set
    var mode = ""
        private set
    private var probe: Probe? = null
    private var fullReq = false
    private var sats: List<SatObs> = emptyList()
    private var newFix: FixObs? = null
    private var measUnsupported = false
    private var statusCb: GnssStatusCompat.Callback? = null
    private var measCb: GnssMeasurementsEvent.Callback? = null
    private var locCb: LocationListener? = null
    private var endAt = 0L
    private var lastFullFlag: Boolean? = null

    private val ticker = object : Runnable {
        override fun run() {
            if (!active) return
            tick()
            main.postDelayed(this, GnssTuning.TICK_MS)
        }
    }
    private val watchdog = Runnable { finish("time") }

    // ---- what the phone says about itself ------------------------------------------------------------------

    fun caps(): DeviceCaps {
        var meas: Boolean? = null
        var nav: Boolean? = null
        var adr: String? = null
        var ant: Boolean? = null
        var sig: List<Triple<Char, Double, String>>? = null
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            try {
                val c = lm.gnssCapabilities
                ant = c.hasGnssAntennaInfo()
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) { meas = c.hasMeasurements(); nav = c.hasNavigationMessages() }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                    adr = when (c.hasAccumulatedDeltaRange()) {
                        1 -> "yes"; 2 -> "no"; else -> "unknown"
                    }
                    sig = c.gnssSignalTypes.map { Triple(GnssQuality.consChar(it.constellationType), it.carrierFrequencyHz / 1e6, it.codeType ?: "") }
                }
            } catch (e: Exception) { /* a capability a vendor build cannot answer stays null */ }
        }
        if (measUnsupported) meas = false
        var soc: String? = null
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val s = listOf(Build.SOC_MANUFACTURER, Build.SOC_MODEL).filter { it.isNotBlank() && it != Build.UNKNOWN }
            soc = if (s.isEmpty()) null else s.joinToString(" ")
        }
        var hw: String? = null
        var year = 0
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            hw = try { lm.gnssHardwareModelName?.takeIf { it.isNotBlank() } } catch (e: Exception) { null }
            year = try { lm.gnssYearOfHardware } catch (e: Exception) { 0 }
        }
        return DeviceCaps(Build.MANUFACTURER ?: "", Build.MODEL ?: "", soc, Build.VERSION.SDK_INT, Build.VERSION.RELEASE ?: "", hw, year,
            meas, nav, adr, ant, sig)
    }

    fun lastReport(): JSONObject? {
        val s = prefs.getString("report", null) ?: return null
        return try { JSONObject(s) } catch (e: Exception) { null }
    }

    fun info(): JSONObject {
        val c = caps()
        val last = lastReport()
        val o = JSONObject().put("ok", true).put("sdk", c.sdk).put("maker", c.maker).put("model", c.model)
            .put("soc", c.soc ?: JSONObject.NULL).put("hw", c.hw ?: JSONObject.NULL).put("year", c.year)
            .put("meas", c.meas ?: JSONObject.NULL).put("nav", c.nav ?: JSONObject.NULL)
            .put("adr", c.adr ?: JSONObject.NULL)
            .put("ft", Build.VERSION.SDK_INT >= Build.VERSION_CODES.S)
            .put("cls", last?.optString("cls") ?: "").put("probed", last?.optLong("t") ?: 0L)
        val sg = c.sig
        if (sg != null) {
            val a = org.json.JSONArray()
            for (t in sg.take(40)) a.put(org.json.JSONArray().put(t.first.toString()).put(Math.round(t.second * 1000) / 1000.0).put(t.third))
            o.put("sig", a)
        } else o.put("sig", JSONObject.NULL)
        return o
    }

    // ---- start / stop ---------------------------------------------------------------------------------------

    /** Returns null when it started, else the error the page is told: location, off, unsupported, busy. */
    fun start(mode: String, full: Boolean, ms: Long): String? {
        if (ctx.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) return "location"
        if (active && this.mode == "probe" && mode == "live") return "busy"      // a probe is never cut short by the live view
        if (active) release()                                                       // a new request replaces the running one
        if (!lm.isProviderEnabled(LocationManager.GPS_PROVIDER)) return "off"
        this.mode = mode
        fullReq = false
        measUnsupported = false
        probe = Probe(System.currentTimeMillis())
        sats = emptyList()
        newFix = null
        lastFullFlag = null
        val limit = ms.coerceIn(GnssTuning.LIVE_MIN_MS, GnssTuning.LIVE_MAX_MS)
        try {
            val sc = object : GnssStatusCompat.Callback() {
                override fun onSatelliteStatusChanged(status: GnssStatusCompat) { onStatus(status) }
            }
            if (!LocationManagerCompat.registerGnssStatusCallback(lm, exec, sc)) return failStart()
            statusCb = sc
            val ll = LocationListener { l -> onLocation(l) }
            lm.requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000L, 0f, ll, Looper.getMainLooper())
            locCb = ll
            registerMeasurements(full)
        } catch (e: Exception) {
            return failStart()
        }
        active = true
        endAt = System.currentTimeMillis() + limit
        keepScreen(true)
        main.removeCallbacks(ticker)
        main.postDelayed(ticker, GnssTuning.TICK_MS)
        main.removeCallbacks(watchdog)
        main.postDelayed(watchdog, limit)
        return null
    }

    /** true when full tracking is in force for this run. */
    val fullTracking get() = fullReq

    private fun failStart(): String { release(); return "unsupported" }

    @SuppressLint("NewApi")
    private fun registerMeasurements(full: Boolean) {
        val cb = object : GnssMeasurementsEvent.Callback() {
            override fun onGnssMeasurementsReceived(event: GnssMeasurementsEvent) { onEpoch(event) }
            @Deprecated("Deprecated in Java")
            override fun onStatusChanged(status: Int) {
                if (status == 0) measUnsupported = true       // STATUS_NOT_SUPPORTED
            }
        }
        val sdk = Build.VERSION.SDK_INT
        val ok = when {
            sdk >= Build.VERSION_CODES.S -> {
                val rq = GnssMeasurementRequest.Builder().setFullTracking(full).build()
                lm.registerGnssMeasurementsCallback(rq, exec, cb)
            }
            sdk == Build.VERSION_CODES.R -> LocationManagerCompat.registerGnssMeasurementsCallback(lm, exec, cb)   // R crashes on the platform call
            else -> LocationManagerCompat.registerGnssMeasurementsCallback(lm, cb, main)
        }
        if (ok) {
            measCb = cb
            fullReq = full && sdk >= Build.VERSION_CODES.S
        } else {
            measUnsupported = true
        }
    }

    /** The page asked to stop. With keep, a running check is ended there and then and what it measured so far is reported
     *  (and stored), so leaving a long check early loses nothing. */
    fun stop(keep: Boolean = false) {
        if (!active) return
        if (keep && mode == "probe" && probe != null) { finish("user"); return }
        release()
    }

    /** The app is going away from the screen (pause, destroy, new page): stop and tell the page why. A running check keeps
     *  what it measured: the partial report is stored, and sent to the page when it is still listening. */
    fun stopBecause(why: String) {
        if (!active) return
        if (mode == "probe" && probe != null) { finish(why); return }
        release()
        emit(JSONObject().put("ev", "gnssStop").put("why", why))
    }

    private fun finish(why: String) {
        val p = probe
        val m = mode
        val now = System.currentTimeMillis()
        if (m == "probe" && p != null) {
            val rep = p.report(caps(), BuildConfig.VERSION_NAME, now, fullReq)
            prefs.edit().putString("report", rep.toString()).apply()
            release()
            emit(JSONObject().put("ev", "gnssProbe").put("report", rep))
        } else {
            release()
        }
        emit(JSONObject().put("ev", "gnssStop").put("why", why))
    }

    private fun release() {
        main.removeCallbacks(ticker)
        main.removeCallbacks(watchdog)
        try { statusCb?.let { LocationManagerCompat.unregisterGnssStatusCallback(lm, it) } } catch (e: Exception) {}
        try { measCb?.let { lm.unregisterGnssMeasurementsCallback(it) } } catch (e: Exception) {}
        try { locCb?.let { lm.removeUpdates(it) } } catch (e: Exception) {}
        statusCb = null; measCb = null; locCb = null
        val was = active
        active = false
        if (was) keepScreen(false)
    }

    // ---- Android -> plain data ----------------------------------------------------------------------------

    private fun onStatus(st: GnssStatusCompat) {
        if (!active) return
        val list = ArrayList<SatObs>(st.satelliteCount)
        for (i in 0 until st.satelliteCount) {
            val f = if (st.hasCarrierFrequencyHz(i)) st.getCarrierFrequencyHz(i).toDouble() else 0.0
            val bb = if (st.hasBasebandCn0DbHz(i)) st.getBasebandCn0DbHz(i) else 0f
            list.add(SatObs(GnssQuality.consChar(st.getConstellationType(i)), st.getSvid(i), st.getCn0DbHz(i),
                st.getElevationDegrees(i), st.getAzimuthDegrees(i), st.usedInFix(i), f, bb))
        }
        sats = list
        probe?.onSky(GnssQuality.summary(list), GnssQuality.dop(list))
    }

    private fun onLocation(l: Location) {
        if (!active) return
        newFix = FixObs(l.latitude, l.longitude, if (l.hasAccuracy()) l.accuracy.toDouble() else null,
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && l.hasVerticalAccuracy()) l.verticalAccuracyMeters.toDouble() else null,
            if (l.hasAltitude()) l.altitude else null, if (l.hasSpeed()) l.speed.toDouble() else null, l.time)
    }

    @SuppressLint("NewApi")
    private fun onEpoch(e: GnssMeasurementsEvent) {
        val p = probe ?: return
        if (!active) return
        val sdk = Build.VERSION.SDK_INT
        val list = ArrayList<RawMeas>(e.measurements.size)
        for (m in e.measurements) list.add(rawOf(m, sdk))
        p.onEpoch(ClockObs(e.clock.timeNanos, e.clock.hardwareClockDiscontinuityCount), list)
        if (sdk >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE && e.hasIsFullTracking()) {
            lastFullFlag = e.isFullTracking
            if (e.isFullTracking) p.fullSeen = true
        }
        if (sdk >= Build.VERSION_CODES.TIRAMISU && e.gnssAutomaticGainControls.isNotEmpty()) p.agc = true
    }

    @SuppressLint("NewApi")
    private fun rawOf(m: GnssMeasurement, sdk: Int): RawMeas {
        val f = if (m.hasCarrierFrequencyHz()) m.carrierFrequencyHz.toDouble() else 0.0
        val code = if (sdk >= Build.VERSION_CODES.Q && m.hasCodeType()) (m.codeType ?: "") else ""
        return RawMeas(GnssQuality.consChar(m.constellationType), m.svid, m.cn0DbHz, f,
            if (code == "UNKNOWN") "" else code, m.state, m.accumulatedDeltaRangeState)
    }

    // ---- the page event, once a second ---------------------------------------------------------------------

    private fun tick() {
        val p = probe ?: return
        val s = GnssQuality.summary(sats)
        val d = GnssQuality.dop(sats)
        val lv = p.live()
        val fix = newFix
        newFix = null
        val cons = JSONObject()
        for (c in "GREC" + "JI") cons.put(c.toString(), s.cons[c] ?: 0)
        val o = JSONObject().put("ev", "gnss").put("t", System.currentTimeMillis())
            .put("su", s.used).put("sv", s.visible).put("l5", s.l5)
            .put("cn", Math.round(s.cnMed * 10) / 10.0).put("cn4", Math.round(s.cnTop4 * 10) / 10.0)
            .put("hd", if (d == null) JSONObject.NULL else Math.round(d.h * 100) / 100.0)
            .put("pd", if (d == null) JSONObject.NULL else Math.round(d.p * 100) / 100.0)
            .put("ft", lastFullFlag ?: fullReq)
            .put("adr", if (lv.adr < 0) JSONObject.NULL else Math.round(lv.adr * 100) / 100.0)
            .put("slip", lv.slip).put("disc", lv.disc).put("hz", Math.round(lv.hz * 10) / 10.0)
            .put("cons", cons).put("mode", mode)
            .put("left", Math.max(0L, endAt - System.currentTimeMillis()))
        if (fix == null) o.put("fix", JSONObject.NULL) else {
            val f = JSONObject().put("lat", fix.lat).put("lon", fix.lon).put("t", fix.t)
            f.put("acc", fix.acc ?: JSONObject.NULL).put("vacc", fix.vacc ?: JSONObject.NULL)
            f.put("alt", fix.alt ?: JSONObject.NULL).put("spd", fix.spd ?: JSONObject.NULL)
            o.put("fix", f)
        }
        emit(o)
    }
}
