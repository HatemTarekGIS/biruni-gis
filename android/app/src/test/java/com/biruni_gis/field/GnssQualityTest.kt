package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class GnssQualityTest {
    private fun sat(c: Char, id: Int, cn: Float, el: Float, az: Float, used: Boolean, f: Double = 1575.42e6) =
        SatObs(c, id, cn, el, az, used, f)

    @Test fun bandsFollowTheFrequency() {
        assertEquals("L1", GnssQuality.band(1575.42e6))
        assertEquals("L5", GnssQuality.band(1176.45e6))      // GPS L5, Galileo E5a, BeiDou B2a share it
        assertEquals("L5", GnssQuality.band(1176.45e6 + 0.9e6))
        assertEquals("L2", GnssQuality.band(1227.60e6))
        assertEquals("E5b", GnssQuality.band(1207.14e6))
        assertEquals("B1", GnssQuality.band(1561.098e6))
        assertEquals("G1", GnssQuality.band(1602.5625e6))     // GLONASS channel -4..+6 sits around 1602
        assertEquals("", GnssQuality.band(0.0))
        assertEquals("X", GnssQuality.band(1300.0e6))
    }

    @Test fun constellationLetters() {
        assertEquals('G', GnssQuality.consChar(1))
        assertEquals('R', GnssQuality.consChar(3))
        assertEquals('E', GnssQuality.consChar(6))
        assertEquals('C', GnssQuality.consChar(5))
        assertEquals('U', GnssQuality.consChar(0))
    }

    @Test fun twoFrequenciesOfOneSatelliteCountOnce() {
        val s = listOf(
            sat('G', 5, 38f, 60f, 10f, true), sat('G', 5, 35f, 60f, 10f, true, 1176.45e6),
            sat('E', 9, 40f, 50f, 100f, true), sat('E', 9, 36f, 50f, 100f, true, 1176.45e6),
            sat('R', 3, 30f, 40f, 200f, false),
            sat('C', 12, 0f, 20f, 300f, false),            // listed but not tracked: not visible
        )
        val r = GnssQuality.summary(s)
        assertEquals(2, r.used)
        assertEquals(3, r.visible)
        assertEquals(2, r.l5)
        assertEquals(1, r.cons['G']); assertEquals(1, r.cons['E'])
        assertTrue(r.cnMed in 38.0..40.0)                  // the best signal of each used satellite: 38 and 40
        assertEquals(36.0, r.cnTop4, 0.01)                 // (40 + 38 + 30) / 3
        assertEquals(3, r.strong)
    }

    @Test fun emptyStatusIsQuiet() {
        val r = GnssQuality.summary(emptyList())
        assertEquals(0, r.used); assertEquals(0, r.visible); assertEquals(0.0, r.cnMed, 0.0)
        assertNull(GnssQuality.dop(emptyList()))
    }

    @Test fun dopOfAKnownGeometry() {
        // one satellite at the zenith and three on the horizon 120 degrees apart: the textbook case.
        // GtG = diag(1.5, 1.5) + [[1, 1], [1, 4]] on (up, clock) -> Q = diag(2/3, 2/3) + 1/3 [[4, -1], [-1, 1]]
        val s = listOf(
            sat('G', 1, 40f, 90f, 0f, true), sat('G', 2, 40f, 0f, 0f, true),
            sat('G', 3, 40f, 0f, 120f, true), sat('G', 4, 40f, 0f, 240f, true),
        )
        val d = GnssQuality.dop(s)
        assertNotNull(d)
        assertEquals(Math.sqrt(4.0 / 3.0), d!!.h, 1e-6)
        assertEquals(Math.sqrt(4.0 / 3.0), d.v, 1e-6)
        assertEquals(Math.sqrt(8.0 / 3.0), d.p, 1e-6)
    }

    @Test fun dopIgnoresUnusedAndDuplicates() {
        val used = listOf(
            sat('G', 1, 40f, 90f, 0f, true), sat('G', 2, 40f, 0f, 0f, true),
            sat('G', 3, 40f, 0f, 120f, true), sat('G', 4, 40f, 0f, 240f, true),
        )
        val noisy = used + listOf(sat('G', 1, 30f, 90f, 0f, true, 1176.45e6), sat('G', 9, 40f, 30f, 45f, false))
        assertEquals(GnssQuality.dop(used)!!.p, GnssQuality.dop(noisy)!!.p, 1e-9)
    }

    @Test fun dopNeedsFourAndASpreadOutSky() {
        val three = listOf(sat('G', 1, 40f, 50f, 0f, true), sat('G', 2, 40f, 50f, 120f, true), sat('G', 3, 40f, 50f, 240f, true))
        assertNull(GnssQuality.dop(three))
        // four satellites in one line of sight direction: singular
        val line = (1..4).map { sat('G', it, 40f, 45f, 90f, true) }
        assertNull(GnssQuality.dop(line))
    }

    @Test fun anOpenSkyHasASmallDopAndACornerHasABigOne() {
        val open = listOf(
            sat('G', 1, 40f, 85f, 0f, true), sat('G', 2, 40f, 30f, 0f, true), sat('G', 3, 40f, 30f, 90f, true),
            sat('G', 4, 40f, 30f, 180f, true), sat('G', 5, 40f, 30f, 270f, true), sat('G', 6, 40f, 15f, 45f, true),
        )
        val corner = listOf(
            sat('G', 1, 40f, 40f, 10f, true), sat('G', 2, 40f, 50f, 30f, true), sat('G', 3, 40f, 35f, 50f, true),
            sat('G', 4, 40f, 45f, 20f, true), sat('G', 5, 40f, 30f, 40f, true), sat('G', 6, 40f, 55f, 60f, true),
        )
        assertTrue(GnssQuality.dop(open)!!.h < 1.5)
        assertTrue(GnssQuality.dop(corner)!!.h > GnssQuality.dop(open)!!.h * 2)
    }

    @Test fun twoConstellationsGetOneClockEach() {
        val s = listOf(
            sat('G', 1, 40f, 80f, 0f, true), sat('G', 2, 40f, 20f, 60f, true), sat('G', 3, 40f, 25f, 180f, true),
            sat('E', 4, 40f, 30f, 280f, true), sat('E', 5, 40f, 55f, 120f, true), sat('E', 6, 40f, 15f, 330f, true),
        )
        val d = GnssQuality.dop(s)
        assertNotNull(d)
        assertTrue(d!!.p >= d.h && d.h > 0)
    }
}
