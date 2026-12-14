package com.biruni_gis.field

/**
 * Plain data for the GNSS quality engine. The Android classes (GnssStatus, GnssMeasurement, Location) are copied
 * into these by GnssMonitor, so everything that decides something (GnssQuality, GnssClass) runs on the JVM tests.
 */

/** One signal of one satellite as GnssStatus lists it (a satellite on two frequencies has two rows).
 *  cons: G GPS, R GLONASS, E Galileo, C BeiDou, J QZSS, I NavIC, S SBAS, U unknown. freqHz 0 = not reported. */
data class SatObs(
    val cons: Char,
    val svid: Int,
    val cn0: Float,
    val elev: Float,
    val az: Float,
    val used: Boolean,
    val freqHz: Double = 0.0,
    val bbCn0: Float = 0f,
)

/** One raw measurement of one signal in one epoch (the fields the classification needs, no more). */
data class RawMeas(
    val cons: Char,
    val svid: Int,
    val cn0: Double,
    val freqHz: Double,
    val code: String,
    val state: Int,
    val adrState: Int,
)

/** The receiver clock of one epoch: the hardware clock in ns and its discontinuity counter. */
data class ClockObs(val timeNanos: Long, val disc: Int)

/** A GNSS-only position (GPS_PROVIDER), as the page needs it. Null accuracy = the receiver did not say. */
data class FixObs(
    val lat: Double,
    val lon: Double,
    val acc: Double?,
    val vacc: Double?,
    val alt: Double?,
    val spd: Double?,
    val t: Long,
)

/** What the phone says about its GNSS (all nullable: an old Android answers less). */
data class DeviceCaps(
    val maker: String = "",
    val model: String = "",
    val soc: String? = null,
    val sdk: Int = 0,
    val release: String = "",
    val hw: String? = null,
    val year: Int = 0,
    val meas: Boolean? = null,
    val nav: Boolean? = null,
    val adr: String? = null,                         // "yes" | "no" | "unknown" | null
    val ant: Boolean? = null,
    val sig: List<Triple<Char, Double, String>>? = null,   // [constellation, MHz, code]
)

/**
 * Every threshold of the engine, in one place. They are first guesses from the research, NOT calibrated on a
 * phone: the page labels every number built on them "uncalibrated" until the field tests (plan section 6).
 */
object GnssTuning {
    const val BAND_TOL_MHZ = 1.0            // a signal is on L1 / L5 / ... within this of the nominal frequency
    const val CLASS_MIN_L5_SATS = 4         // class A and B: satellites seen on L5 / E5a / B2a
    const val CLASS_ADR_MIN_SIGNALS = 5     // class A: signals with enough epochs to judge their carrier phase
    const val CLASS_ADR_MIN_FRAC = 0.5      // class A: median usable-ADR fraction of those signals
    const val CLASS_MAX_CLOCK_JUMPS = 0     // class A: no hardware clock discontinuity during the probe
    const val CLASS_MIN_SIGNAL_EPOCHS = 10  // a signal seen in fewer epochs is not judged
    const val SKY_MIN_STRONG_SATS = 8       // fewer satellites with C/N0 >= SKY_STRONG_CN0 = not enough sky
    const val SKY_STRONG_CN0 = 30.0
    const val PROBE_MIN_S = 45              // a probe shorter than this cannot decide B, C or N
    const val NORAW_MIN_S = 20              // no raw epochs at all for this long, with sky = N
    const val LIVE_MAX_MS = 600_000L        // the monitor always unregisters after this (full tracking is device-wide)
    const val LIVE_MIN_MS = 5_000L
    const val TICK_MS = 1_000L              // one event a second
    const val MAX_SIGNALS = 400             // the probe never keeps more signals than this (memory)
}
