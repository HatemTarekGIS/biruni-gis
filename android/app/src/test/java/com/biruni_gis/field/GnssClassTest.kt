package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class GnssClassTest {
    private val t0 = 1_800_000_000_000L
    private val good = Probe.STATE_CODE_LOCK or Probe.STATE_TOW_DECODED

    private fun sky(p: Probe, strong: Int = 12, secs: Int = 60) {
        val sats = (1..14).map { i ->
            SatObs('G', i, if (i <= strong) 38f else 22f, 40f, i * 20f, true, 1575.42e6)
        }
        repeat(secs) { p.onSky(GnssQuality.summary(sats), GnssQuality.dop(sats)) }
    }

    /** n satellites on L1 and l5 of them also on L5; adr(s, epoch) gives the ADR state of satellite s. */
    private fun feed(p: Probe, epochs: Int, n: Int, l5: Int, disc: (Int) -> Int = { 0 },
                     adr: (Int, Int) -> Int = { _, _ -> Probe.ADR_VALID }) {
        for (e in 0 until epochs) {
            val m = ArrayList<RawMeas>()
            for (s in 1..n) {
                m.add(RawMeas('G', s, 35.0, 1575.42e6, "C", good, adr(s, e)))
                if (s <= l5) m.add(RawMeas('G', s, 32.0, 1176.45e6, "Q", good, adr(s, e)))
            }
            p.onEpoch(ClockObs(e * 1_000_000_000L, disc(e)), m)
        }
    }

    private val caps = DeviceCaps("Acme", "Phone 1", "Acme X1", 35, "15", "chip", 2023, true, true, "yes", false, null)
    private fun now(secs: Int) = t0 + secs * 1000L

    @Test fun classAHasDualFrequencyAndCarrierPhase() {
        val p = Probe(t0)
        sky(p); feed(p, 60, 10, 8)
        val v = p.classify(caps, now(60))
        assertEquals("A", v.cls); assertEquals("ok", v.conf); assertEquals(listOf("dual", "adr"), v.why)
    }

    @Test fun classBWhenThereIsNoUsableCarrierPhase() {
        val p = Probe(t0)
        sky(p); feed(p, 60, 10, 8) { _, _ -> 0 }
        val v = p.classify(caps, now(60))
        assertEquals("B", v.cls); assertEquals(listOf("dual", "noadr"), v.why)
    }

    @Test fun slipsAndResetsAreNotUsable() {
        val p = Probe(t0)
        sky(p)
        feed(p, 60, 10, 8, adr = { _, e -> if (e % 2 == 0) Probe.ADR_VALID else Probe.ADR_VALID or Probe.ADR_CYCLE_SLIP })
        // exactly half usable: still passes the 0.5 median
        assertEquals("A", p.classify(caps, now(60)).cls)
        val q = Probe(t0)
        sky(q)
        feed(q, 60, 10, 8, adr = { _, e -> if (e % 3 == 0) Probe.ADR_VALID else Probe.ADR_VALID or Probe.ADR_RESET })
        assertEquals("B", q.classify(caps, now(60)).cls)
    }

    @Test fun aClockJumpKeepsItFromA() {
        val p = Probe(t0)
        sky(p); feed(p, 60, 10, 8, disc = { if (it < 30) 0 else 1 })
        val v = p.classify(caps, now(60))
        assertEquals("B", v.cls); assertEquals(listOf("dual", "disc"), v.why)
        assertEquals(1, p.live().disc)
    }

    @Test fun classCIsOneFrequency() {
        val p = Probe(t0)
        sky(p); feed(p, 60, 10, 0)
        assertEquals("C", p.classify(caps, now(60)).cls)
        val q = Probe(t0)
        sky(q); feed(q, 60, 10, 3)      // only 3 satellites on L5 is not enough
        assertEquals("C", q.classify(caps, now(60)).cls)
    }

    @Test fun classNWhenThePhoneHasNoRawOrNoneArrives() {
        val p = Probe(t0)
        sky(p)
        val no = caps.copy(meas = false)
        assertEquals("N", p.classify(no, now(10)).cls)             // the phone says so: no sky or time needed
        assertEquals("N", p.classify(caps, now(30)).cls)           // sky is fine, nothing arrived for 30 s
        assertEquals("", p.classify(caps, now(10)).cls)            // too early to say
    }

    @Test fun poorSkyIsInconclusiveNeverClassC() {
        val p = Probe(t0)
        sky(p, strong = 4); feed(p, 60, 10, 0)
        val v = p.classify(caps, now(60))
        assertEquals("", v.cls); assertEquals("low_sky", v.conf)
    }

    @Test fun poorSkyNeverTakesAClassAAway() {
        val p = Probe(t0)
        sky(p, strong = 3); feed(p, 60, 10, 8)
        val v = p.classify(caps, now(60))
        assertEquals("A", v.cls); assertEquals("low_sky", v.conf)
    }

    @Test fun aShortProbeCannotDecideBorC() {
        val p = Probe(t0)
        sky(p, secs = 20); feed(p, 20, 10, 0)
        val v = p.classify(caps, now(20))
        assertEquals("", v.cls); assertEquals("short", v.conf)
        val q = Probe(t0)
        sky(q, secs = 20); feed(q, 20, 10, 8)
        assertEquals("A", q.classify(caps, now(20)).cls)
    }

    @Test fun liveFiguresFollowTheRawSide() {
        val p = Probe(t0)
        feed(p, 11, 6, 0, adr = { s, _ -> if (s <= 3) Probe.ADR_VALID else Probe.ADR_VALID or Probe.ADR_CYCLE_SLIP })
        val l = p.live()
        assertEquals(11, l.epochs)
        assertEquals(1.0, l.hz, 0.001)
        assertEquals(0.5, l.adr, 0.001)
        assertEquals(3 * 11, l.slip)
    }

    @Test fun theReportHasTheAgreedShapeAndNoPosition() {
        val p = Probe(t0)
        sky(p); feed(p, 60, 10, 8)
        p.fullSeen = true
        val r = p.report(caps.copy(sig = listOf(Triple('G', 1176.45, "Q"))), "0.3.0", now(60), true)
        for (k in listOf("v", "kind", "app", "t", "dur", "dev", "caps", "req", "sky", "bands", "cons", "meas", "cls", "why", "conf")) {
            assertTrue("missing $k", r.has(k))
        }
        assertEquals("biruni-gnss-report", r.getString("kind"))
        assertEquals("A", r.getString("cls"))
        assertEquals(60, r.getInt("dur"))
        assertTrue(r.getJSONObject("req").getBoolean("fullSeen"))
        assertEquals(10, r.getJSONObject("cons").getJSONObject("G").getInt("n"))
        assertEquals(8, r.getJSONObject("cons").getJSONObject("G").getInt("l5"))
        assertEquals(8, r.getJSONObject("bands").getJSONObject("L5").getInt("sats"))
        val meas = r.getJSONObject("meas")
        assertEquals(60, meas.getInt("epochs"))
        assertEquals(18.0, meas.getDouble("perEpoch"), 0.001)
        assertEquals(18, meas.getJSONObject("adr").getInt("satsUsableMed"))
        assertEquals(60.0, meas.getJSONObject("adr").getDouble("contMedS"), 1.0)
        assertEquals("Phone 1", r.getJSONObject("dev").getString("model"))
        // nothing that places or names the person: no coordinates, no serial, no id
        val text = r.toString().lowercase()
        for (bad in listOf("\"lat\"", "\"lon\"", "latitude", "longitude", "serial", "imei", "android_id", "\"fix\"")) {
            assertFalse("report carries $bad", text.contains(bad))
        }
        JSONObject(r.toString())     // and it is valid JSON
    }
}
