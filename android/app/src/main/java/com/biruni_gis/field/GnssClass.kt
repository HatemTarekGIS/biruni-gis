package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject

/**
 * The capability probe: collects raw epochs (and the satellite-status figures around them) for a minute or more
 * and says what the phone's GNSS can do. Without Android (tested on the JVM).
 *
 *   A  dual frequency (L5 / E5a / B2a) and usable carrier phase (ADR), no clock jump
 *   B  dual frequency, no usable carrier phase
 *   C  raw measurements on one frequency
 *   N  no raw measurements
 *   "" inconclusive: not enough sky or too short to judge (A is never taken back: poor sky never downgrades)
 *
 * Every threshold is in GnssTuning and is uncalibrated.
 */
class Probe(val startMs: Long) {
    // GnssMeasurement.STATE_* and ADR_STATE_* bits (the values are part of the Android API)
    companion object {
        const val STATE_CODE_LOCK = 1
        const val STATE_TOW_DECODED = 8
        const val STATE_GLO_TOD_DECODED = 0x80
        const val STATE_TOW_KNOWN = 0x4000
        const val STATE_GLO_TOD_KNOWN = 0x8000
        const val ADR_VALID = 1
        const val ADR_RESET = 2
        const val ADR_CYCLE_SLIP = 4
        const val ADR_HALF_RESOLVED = 8

        fun median(v: List<Double>): Double {
            if (v.isEmpty()) return 0.0
            val s = v.sorted()
            val m = s.size / 2
            return if (s.size % 2 == 1) s[m] else (s[m - 1] + s[m]) / 2
        }

        private fun r1(v: Double) = Math.round(v * 10.0) / 10.0
        private fun r2(v: Double) = Math.round(v * 100.0) / 100.0
        private fun r3(v: Double) = Math.round(v * 1000.0) / 1000.0
    }

    private class Sig {
        var n = 0
        var usable = 0
        var run = 0
        var lastEpoch = -1
        val runs = ArrayList<Int>()
        fun closeRun() { if (run > 0) { runs.add(run); run = 0 } }
    }

    private class BandAcc { val sats = HashSet<String>(); var sum = 0.0; var n = 0 }

    private val sigs = LinkedHashMap<String, Sig>()
    private val bands = LinkedHashMap<String, BandAcc>()
    private val consSats = LinkedHashMap<Char, HashSet<String>>()
    private val consL5 = LinkedHashMap<Char, HashSet<String>>()
    private val l5Sats = HashSet<String>()
    private val codes = LinkedHashSet<String>()
    private val usablePerEpoch = ArrayList<Double>()
    private var epochs = 0
    private var measTotal = 0
    private var prOk = 0
    private var adrValid = 0
    private var adrUsable = 0
    private var slip = 0
    private var reset = 0
    private var half = 0
    private var firstNs = Long.MIN_VALUE
    private var lastNs = Long.MIN_VALUE
    private var lastDisc = 0
    private var jumps = 0
    private var lastEpochUsable = -1.0
    private var skyN = 0
    private val skyStrong = ArrayList<Double>()
    private val skyUsed = ArrayList<Double>()
    private val skyVis = ArrayList<Double>()
    private val skyCn4 = ArrayList<Double>()
    private val skyCnMed = ArrayList<Double>()
    private val skyHdop = ArrayList<Double>()
    var fullSeen = false
    var agc = false

    /** One GnssStatus update (about 1 per second) with its de-duplicated figures. */
    fun onSky(s: GnssQuality.Summary, dop: GnssQuality.Dop?) {
        skyN++
        skyStrong.add(s.strong.toDouble())
        skyUsed.add(s.used.toDouble())
        skyVis.add(s.visible.toDouble())
        skyCn4.add(s.cnTop4)
        skyCnMed.add(s.cnMed)
        if (dop != null) skyHdop.add(dop.h)
    }

    /** One raw epoch: the clock and every signal measured in it. */
    fun onEpoch(clock: ClockObs, meas: List<RawMeas>) {
        val e = epochs++
        if (firstNs == Long.MIN_VALUE) { firstNs = clock.timeNanos; lastDisc = clock.disc }
        lastNs = clock.timeNanos
        if (clock.disc != lastDisc) { jumps++; lastDisc = clock.disc }
        measTotal += meas.size
        var usableNow = 0
        for (m in meas) {
            val sat = "${m.cons}${m.svid}"
            val band = GnssQuality.band(m.freqHz).ifEmpty { "?" }
            val key = "$sat/$band/${m.code}"
            val sg = sigs[key] ?: if (sigs.size < GnssTuning.MAX_SIGNALS) Sig().also { sigs[key] = it } else null
            val time = (m.state and STATE_CODE_LOCK) != 0 &&
                (m.state and (STATE_TOW_DECODED or STATE_TOW_KNOWN or STATE_GLO_TOD_DECODED or STATE_GLO_TOD_KNOWN)) != 0
            if (time) prOk++
            if (m.code.isNotEmpty()) codes.add(m.code)
            val b = bands.getOrPut(band) { BandAcc() }
            b.sats.add(sat); b.sum += m.cn0; b.n++
            consSats.getOrPut(m.cons) { HashSet() }.add(sat)
            if (band == GnssQuality.L5 && time) { l5Sats.add(sat); consL5.getOrPut(m.cons) { HashSet() }.add(sat) }
            val valid = (m.adrState and ADR_VALID) != 0
            val flagged = (m.adrState and (ADR_RESET or ADR_CYCLE_SLIP)) != 0
            if ((m.adrState and ADR_CYCLE_SLIP) != 0) slip++
            if ((m.adrState and ADR_RESET) != 0) reset++
            if (valid) {
                adrValid++
                if ((m.adrState and ADR_HALF_RESOLVED) == 0) half++
            }
            val usable = valid && !flagged
            if (usable) { adrUsable++; usableNow++ }
            if (sg != null) {
                sg.n++
                sg.lastEpoch = e
                if (usable) { sg.usable++; sg.run++ } else sg.closeRun()
            }
        }
        for (sg in sigs.values) if (sg.lastEpoch != e) sg.closeRun()   // not measured in this epoch: the run ends
        usablePerEpoch.add(usableNow.toDouble())
        lastEpochUsable = if (meas.isEmpty()) -1.0 else usableNow.toDouble() / meas.size
    }

    /** Epochs per second from the hardware clock (0 until two epochs). */
    fun hz(): Double {
        if (epochs < 2 || lastNs <= firstNs) return 0.0
        return (epochs - 1) / ((lastNs - firstNs) / 1e9)
    }

    /** What the one-second page event carries from the raw side. adr = usable-ADR fraction of the last epoch, -1 unknown. */
    data class Live(val adr: Double, val slip: Int, val disc: Int, val hz: Double, val epochs: Int)

    fun live() = Live(lastEpochUsable, slip + reset, jumps, hz(), epochs)

    data class Verdict(val cls: String, val why: List<String>, val conf: String)

    /** Seconds the probe has run. */
    private fun dur(now: Long) = ((now - startMs).coerceAtLeast(0)) / 1000.0

    fun classify(caps: DeviceCaps, now: Long): Verdict {
        val d = dur(now)
        val strong = Probe.median(skyStrong)
        val skyOk = skyN > 0 && strong >= GnssTuning.SKY_MIN_STRONG_SATS
        val conf = when {
            d < GnssTuning.PROBE_MIN_S -> "short"
            !skyOk -> "low_sky"
            else -> "ok"
        }
        if (caps.meas == false) return Verdict("N", listOf("noraw"), "ok")   // the phone says so: no sky needed
        if (epochs == 0) {
            return if (d >= GnssTuning.NORAW_MIN_S && skyOk) Verdict("N", listOf("noraw"), "ok")
            else Verdict("", listOf("noraw"), if (conf == "ok") "short" else conf)
        }
        val judged = sigs.values.filter { it.n >= GnssTuning.CLASS_MIN_SIGNAL_EPOCHS }
        val fracs = judged.map { it.usable.toDouble() / it.n }
        val dual = l5Sats.size >= GnssTuning.CLASS_MIN_L5_SATS
        val adrOk = fracs.size >= GnssTuning.CLASS_ADR_MIN_SIGNALS && median(fracs) >= GnssTuning.CLASS_ADR_MIN_FRAC
        val clockOk = jumps <= GnssTuning.CLASS_MAX_CLOCK_JUMPS
        if (dual && adrOk && clockOk) return Verdict("A", listOf("dual", "adr"), conf)   // never taken back
        val cls: String
        val why: List<String>
        if (dual) {
            cls = "B"
            why = listOf("dual", if (adrOk && !clockOk) "disc" else "noadr")
        } else {
            cls = "C"
            why = listOf("one_freq")
        }
        return if (conf == "ok") Verdict(cls, why, conf) else Verdict("", why, conf)
    }

    private fun skyJson(): JSONObject {
        val strong = median(skyStrong)
        return JSONObject()
            .put("su", median(skyUsed).toInt()).put("sv", median(skyVis).toInt())
            .put("cn4", r1(median(skyCn4))).put("cnMed", r1(median(skyCnMed)))
            .put("hdop", if (skyHdop.isEmpty()) JSONObject.NULL else r2(median(skyHdop)))
            .put("ok", skyN > 0 && strong >= GnssTuning.SKY_MIN_STRONG_SATS)
    }

    /** The report the worker copies or shares: no position, no identifier of the person or the phone's serial. */
    fun report(caps: DeviceCaps, app: String, now: Long, reqFull: Boolean): JSONObject {
        val v = classify(caps, now)
        val dev = JSONObject().put("maker", caps.maker).put("model", caps.model)
            .put("soc", caps.soc ?: JSONObject.NULL).put("sdk", caps.sdk).put("rel", caps.release)
            .put("hw", caps.hw ?: JSONObject.NULL).put("year", caps.year)
        val sigJ: Any = caps.sig?.let { l ->
            JSONArray().also { a ->
                for (t in l.take(40)) a.put(JSONArray().put(t.first.toString()).put(r3(t.second)).put(t.third))
            }
        } ?: JSONObject.NULL
        val capsJ = JSONObject().put("meas", caps.meas ?: JSONObject.NULL).put("nav", caps.nav ?: JSONObject.NULL)
            .put("adr", caps.adr ?: JSONObject.NULL).put("ant", caps.ant ?: JSONObject.NULL).put("sig", sigJ)
        val bandsJ = JSONObject()
        for ((k, b) in bands) {
            if (k == "?") continue
            bandsJ.put(k, JSONObject().put("sats", b.sats.size).put("cn", if (b.n > 0) r1(b.sum / b.n) else 0.0))
        }
        val consJ = JSONObject()
        for ((c, s) in consSats) consJ.put(c.toString(), JSONObject().put("n", s.size).put("l5", consL5[c]?.size ?: 0))
        val judged = sigs.values.filter { it.n >= GnssTuning.CLASS_MIN_SIGNAL_EPOCHS }
        val hz = hz()
        val contS = if (hz > 0) median(sigs.values.flatMap { s -> s.runs + (if (s.run > 0) listOf(s.run) else emptyList()) }
            .map { it.toDouble() / hz }) else 0.0
        val adrJ = JSONObject().put("valid", adrValid).put("usable", adrUsable).put("slip", slip).put("reset", reset)
            .put("half", half).put("satsUsableMed", median(usablePerEpoch).toInt()).put("contMedS", r1(contS))
            .put("judged", judged.size)
        val measJ = JSONObject().put("epochs", epochs)
            .put("perEpoch", if (epochs > 0) r1(measTotal.toDouble() / epochs) else 0.0).put("prOk", prOk)
            .put("adr", adrJ).put("disc", jumps).put("agc", agc)
            .put("codeTypes", JSONArray().also { a -> codes.take(12).forEach { a.put(it) } })
        return JSONObject().put("v", 1).put("kind", "biruni-gnss-report").put("app", app).put("t", now)
            .put("dur", Math.round(dur(now)).toInt()).put("dev", dev).put("caps", capsJ)
            .put("req", JSONObject().put("full", reqFull).put("fullSeen", fullSeen).put("hz", r2(hz)))
            .put("sky", skyJson()).put("bands", bandsJ).put("cons", consJ).put("meas", measJ)
            .put("cls", v.cls).put("why", JSONArray(v.why)).put("conf", v.conf)
    }
}
