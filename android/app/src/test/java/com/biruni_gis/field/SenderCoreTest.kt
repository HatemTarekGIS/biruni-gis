package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.util.Random

/** The decisions of native sending, with fake carriers and a real (test) office that signs real acknowledgements. */
class SenderCoreTest {
    private val v = Vectors.json
    private val key = NativeCrypto.unb64u(v.getString("key"))!!
    private val dev = v.getString("dev")
    private val epoch = v.getString("epoch")
    private val office = TestOffice.create()

    private var mono = 1_000_000L
    private var wall = v.getLong("now")
    private val store = FakeStore()
    private var ackSeq = 0

    private val tunnelNames = ArrayList<String>()
    private val tunnelSent = ArrayList<String>()
    private val relaySent = ArrayList<String>()
    private var tunnelBehaviour: (String) -> List<String>? = { null }
    private var relayBehaviour: (String) -> List<String>? = { null }
    private val tunnelCarrier = object : Carrier {
        override fun exchange(sealed: String, accept: (String) -> Boolean): Boolean = run(sealed, tunnelSent, tunnelBehaviour, accept)
    }
    private val relayCarrier = object : Carrier {
        override fun exchange(sealed: String, accept: (String) -> Boolean): Boolean = run(sealed, relaySent, relayBehaviour, accept)
    }
    private fun run(sealed: String, log: MutableList<String>, how: (String) -> List<String>?, accept: (String) -> Boolean): Boolean {
        log.add(sealed)
        val r = how(sealed) ?: return false
        for (a in r) if (accept(a)) return true
        return true
    }

    private val tunnelAsked = ArrayList<String>()
    private val savedQuota = ArrayList<String>()
    private val tunNamed = ArrayList<String>()

    private fun cfg(tun: String = "abc-def-123", own: String = "wss://relay.biruni-gis.com", to: List<String> = listOf(office.text)) =
        SendConfig(key, office.text, to, dev, "Ziad", "sk-1", tun, own)

    private fun core(c: SendConfig = cfg(), quota: RelayQuota = RelayQuota(), tunnelOk: Boolean = true, relayOk: Boolean = true) =
        SenderCore(store, "rt1", c, epoch,
            tunnel = { n -> tunnelAsked.add(n); if (tunnelOk) tunnelCarrier else null },
            relay = { if (relayOk) relayCarrier else null },
            clock = { mono }, wall = { wall }, rnd = Random(7), quota = quota,
            onTunnelName = { tunNamed.add(it) }, onQuota = { savedQuota.add(it) })

    private fun fix(t: Long = wall, pad: String? = null): JSONObject =
        JSONObject().put("lat", 24.7).put("lon", 46.7).put("acc", 5.0).put("t", t).also { if (pad != null) it.put("pad", pad) }

    private fun fill(n: Int) { repeat(n) { store.add(fix(wall - 1000L * (n - it))) } }

    private fun advance(ms: Long) { mono += ms; wall += ms }

    private var nonceN = 0
    private fun freshN(): String = NativeCrypto.b64u(("ack-" + (nonceN++).toString().padStart(8, '0')).toByteArray())

    /** What the real office answers to `sealed`: a signed lack for everything in it. */
    private fun lackFor(sealed: String, who: TestOffice = office, upto: Long? = null, w: Int? = 1, th: String? = "abc-def-123", d: String = dev, e: String = epoch): String {
        val (outer, items) = office.read(key, sealed)!!
        val up = upto ?: items.last().first
        return NativeCrypto.sealRoom(key, who.lack(d, e, up, freshN(), outer.getString("n"), w, th).toString())
    }

    private fun ltimeFor(sealed: String, theirNow: Long): String {
        val (outer, _) = office.read(key, sealed)!!
        val rn = outer.getString("n")
        val o = JSONObject().put("t", "ltime").put("n", freshN()).put("rn", rn).put("now", theirNow).put("ip", office.text)
            .put("is2", office.sign("BRLT2|$theirNow|$rn"))
        return NativeCrypto.sealRoom(key, o.toString())
    }

    @Before fun setUp() { tunnelBehaviour = { s -> listOf(lackFor(s)) }; relayBehaviour = { s -> listOf(lackFor(s)) } }

    // ---- sending and acknowledging

    /** Rows wait but cannot be read now (the Keystore): never "all sent", and the next try is not a second later for ever. */
    @Test fun rowsThatCannotBeReadNowAreAPauseAndNotAnEmptyQueue() {
        val shut = object : RowStore {
            override fun drain(rt: String, after: Long, max: Int) = emptyList<FixQueue.Row>()
            override fun ack(rt: String, upto: Long) = 0
            override fun count(rt: String) = 3L
        }
        val c = SenderCore(shut, "rt1", cfg(), epoch, tunnel = { tunnelCarrier }, relay = { relayCarrier },
            clock = { mono }, wall = { wall }, rnd = Random(7))
        var tries = 0
        val end = mono + 3_600_000L
        while (mono < end) {
            assertEquals(SenderCore.Result.FAILED, c.flushOnce())
            tries++
            val at = c.nextAttemptAt(mono)!!
            assertTrue(at - mono >= 5_000L)
            advance(at - mono)
        }
        assertTrue("$tries tries in an hour", tries <= 20)
        assertFalse(c.healthy(mono))
        assertTrue(tunnelSent.isEmpty() && relaySent.isEmpty())
    }

    @Test fun nothingToSendIsEmpty() {
        assertEquals(SenderCore.Result.EMPTY, core().flushOnce())
        assertTrue(tunnelSent.isEmpty())
    }

    @Test fun rowsAreSentAndDeletedOnlyByAVerifiedAck() {
        fill(5)
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertEquals(0L, store.count("rt1"))
        assertTrue(c.healthy(c.now()))
        assertEquals("tunnel", c.lastRoute)
        val (outer, items) = office.read(key, tunnelSent[0])!!
        assertEquals(5, items.size)
        assertEquals(dev, outer.getString("d"))
        assertEquals(epoch, outer.getString("e"))
        assertEquals(wall, outer.getLong("ts"))
        assertEquals("no correction yet: sk is 0", 0L, outer.getLong("sk"))
        assertEquals(5L, outer.getLong("bl"))
        val it0 = items[0].second
        assertEquals(dev, it0.getString("id"))
        assertEquals("Ziad", it0.getString("name"))
        assertEquals("sk-1", it0.getString("sk"))
        assertEquals("shiftABC1", it0.getString("sh"))
        assertEquals("app", it0.getString("src"))
    }

    @Test fun noAnswerKeepsTheRowsAndBacksOff() {
        fill(3)
        tunnelBehaviour = { null }
        val c = core()
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertEquals(3L, store.count("rt1"))
        assertFalse(c.healthy(c.now()))
        assertEquals(SenderCore.Result.WAIT, c.flushOnce())                   // too soon: nothing is sent
        assertEquals(1, tunnelSent.size)
        val first = c.nextAttemptAt(c.now())!! - c.now()
        assertTrue("first back-off $first", first in 5_000L..6_250L)
        advance(first)
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        val second = c.nextAttemptAt(c.now())!! - c.now()
        assertTrue("second back-off $second", second in 10_000L..12_500L)
        // the back-off never exceeds 5 minutes
        repeat(15) { advance(second + 700_000); c.flushOnce() }
        assertTrue(c.nextAttemptAt(c.now())!! - c.now() <= Backoff.MAX_MS)
    }

    @Test fun anHourWithoutInternetThenEverythingGoesAtOnce() {
        fill(150)
        tunnelBehaviour = { null }
        relayBehaviour = { null }
        val c = core()
        repeat(3600) { c.flushOnce(); advance(1_000) }                        // an hour: asked every second, as the ticker does
        assertEquals(150L, store.count("rt1"))                                // nothing lost
        assertTrue("few tries: ${tunnelSent.size + relaySent.size}", tunnelSent.size + relaySent.size < 25)
        tunnelBehaviour = { s -> listOf(lackFor(s)) }
        relayBehaviour = { s -> listOf(lackFor(s)) }
        advance(SenderCore.MIN_GAP_MS)
        c.networkBack()
        var waited = 0
        while (store.count("rt1") > 0 && waited < 60) { c.flushOnce(); advance(1_000); waited++ }
        assertEquals("all of it within a minute", 0L, store.count("rt1"))
        assertTrue("took $waited s", waited <= 20)
    }

    @Test fun anHourWithTheOfficeOffThenItGoesWithoutBeingTold() {
        fill(20)
        tunnelBehaviour = { null }
        relayBehaviour = { emptyList() }
        val c = core()
        repeat(3600) { c.flushOnce(); advance(1_000) }
        tunnelBehaviour = { s -> listOf(lackFor(s)) }
        relayBehaviour = { s -> listOf(lackFor(s)) }
        var waited = 0
        while (store.count("rt1") > 0 && waited < 1000) { c.flushOnce(); advance(1_000); waited++ }
        assertEquals(0L, store.count("rt1"))
        assertTrue("took $waited s", waited <= 305)
    }

    @Test fun anAnswerThatIsNotAnAckIsAFailureToo() {
        fill(2)
        tunnelBehaviour = { listOf("not-a-sealed-string", NativeCrypto.sealRoom(key, "{\"t\":\"hello\"}")) }
        val c = core()
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertEquals(2L, store.count("rt1"))
    }

    @Test fun aForgedAckDeletesNothing() {
        fill(4)
        val stranger = TestOffice.create()
        tunnelBehaviour = { s -> listOf(lackFor(s, who = stranger)) }           // right room key, wrong office
        val c = core()
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertEquals(4L, store.count("rt1"))
        assertEquals(0L, c.okAt)
    }

    @Test fun anAckForAnotherDeviceOrEpochDeletesNothing() {
        fill(4)
        tunnelBehaviour = { s -> listOf(lackFor(s, d = "dev-bbbb-0002")) }
        val c = core()
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        advance(60_000)
        tunnelBehaviour = { s -> listOf(lackFor(s, e = "ep-87654321")) }
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertEquals(4L, store.count("rt1"))
    }

    @Test fun anAckBeyondWhatWasSentIsRefused() {
        fill(4)
        tunnelBehaviour = { s -> listOf(lackFor(s, upto = 99)) }
        val c = core()
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertEquals(4L, store.count("rt1"))
    }

    @Test fun aReplayedAckIsNotBelievedTwice() {
        fill(2)
        var saved: String? = null
        tunnelBehaviour = { s -> listOf(lackFor(s).also { saved = it }) }
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        fill(2)
        advance(10_000)
        val old = saved!!
        tunnelBehaviour = { listOf(old) }                                    // the same bytes again
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertEquals(2L, store.count("rt1"))
    }

    @Test fun anAckCanOnlyDeleteWhatItNames() {
        fill(10)
        tunnelBehaviour = { s -> listOf(lackFor(s, upto = 4)) }
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertEquals(6L, store.count("rt1"))
        assertEquals(5L, store.rows.first().i)
    }

    // ---- limits

    @Test fun anEnvelopeHoldsAtMostSixtyItems() {
        fill(100)
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertEquals(60, office.read(key, tunnelSent[0])!!.second.size)
        assertEquals(40L, store.count("rt1"))
        assertEquals(100L, office.read(key, tunnelSent[0])!!.first.getLong("bl"))
        advance(6_000)
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertEquals(0L, store.count("rt1"))
    }

    @Test fun anEnvelopeIsNeverOverNinetyThousandCharacters() {
        val rnd = Random(1)
        repeat(60) { store.add(fix(pad = NativeCrypto.b64u(ByteArray(2200).also { rnd.nextBytes(it) }))) }
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        val sent = tunnelSent[0]
        assertTrue("${sent.length}", sent.length <= SenderCore.MAX_CHARS)
        val n = office.read(key, sent)!!.second.size
        assertTrue("items $n", n in 1..59)
        assertEquals(60L - n, store.count("rt1"))
    }

    @Test fun oneItemTooBigToSendIsAFailureNotACrash() {
        val rnd = Random(2)
        store.add(fix(pad = NativeCrypto.b64u(ByteArray(120_000).also { rnd.nextBytes(it) })))
        val c = core()
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertTrue(tunnelSent.isEmpty())
        assertEquals(1L, store.count("rt1"))
    }

    @Test fun twoSendsAreAtLeastFiveSecondsApart() {
        fill(2)
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        fill(2)
        advance(4_900)
        assertEquals(SenderCore.Result.WAIT, c.flushOnce())
        advance(200)
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
    }

    // ---- routes and the relay's quota

    @Test fun threeTunnelFailuresSendThroughTheRelayThenTheTunnelIsTriedAgainAfterTenMinutes() {
        fill(2)
        tunnelBehaviour = { null }
        val c = core()
        repeat(3) { assertEquals(SenderCore.Result.FAILED, c.flushOnce()); advance(26_000) }
        assertEquals(3, tunnelSent.size)
        assertEquals(SenderCore.Result.SENT, c.flushOnce())                    // the relay answers
        assertEquals(3, tunnelSent.size)
        assertEquals(1, relaySent.size)
        assertEquals("relay", c.lastRoute)
        assertEquals(1, savedQuota.size)
        // more rows; the tunnel is still resting and the relay was used a moment ago: nothing goes out
        fill(1)
        advance(60_000)
        assertEquals(SenderCore.Result.WAIT, c.flushOnce())
        assertEquals(3, tunnelSent.size)
        assertEquals(1, relaySent.size)
        advance(11 * 60_000L)                                                // the tunnel's rest is over
        tunnelBehaviour = { s -> listOf(lackFor(s)) }
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertEquals(4, tunnelSent.size)
        assertEquals("tunnel", c.lastRoute)
    }

    @Test fun withoutATunnelNameTheRelayIsUsedAndWithoutEitherNothingIs() {
        fill(2)
        val c = core(cfg(tun = ""))
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertEquals(1, relaySent.size)
        assertTrue(tunnelSent.isEmpty())
        val none = core(cfg(tun = "", own = ""))
        fill(1)
        advance(10_000)
        assertEquals(SenderCore.Result.WAIT, none.flushOnce())
        assertNull(none.nextAttemptAt(none.now()))
    }

    @Test fun aCarrierThatCannotBeBuiltCountsAsAFailure() {
        fill(2)
        val c = core(tunnelOk = false)
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertEquals(2L, store.count("rt1"))
        assertEquals(1, tunnelAsked.size)
    }

    @Test fun relayQuotaIsTwentyFourADayAndTenMinutesApart() {
        val q = RelayQuota()
        var t = 1_000_000_000L
        assertTrue(q.allowed(t))
        q.record(t)
        assertFalse(q.allowed(t + 9 * 60_000L))
        assertTrue(q.allowed(t + 10 * 60_000L))
        repeat(23) { t += 10 * 60_000L; assertTrue("$it", q.allowed(t)); q.record(t) }       // 24 in 230 minutes
        t += 10 * 60_000L
        assertFalse(q.allowed(t))                                                              // the 25th, same day
        val first = 1_000_000_000L
        assertEquals(first + RelayQuota.DAY_MS, q.nextAt(t))
        assertFalse(q.allowed(first + RelayQuota.DAY_MS - 1))
        assertTrue(q.allowed(first + RelayQuota.DAY_MS))
    }

    @Test fun relayQuotaSurvivesARestartAndForgetsTimesFromTheFuture() {
        val q = RelayQuota()
        q.record(5_000_000L)
        val again = RelayQuota(q.dump())
        assertFalse(again.allowed(5_000_000L + 60_000L))
        assertTrue(again.allowed(5_000_000L + RelayQuota.MIN_GAP_MS))
        val bad = RelayQuota("garbage,,-5,0,9999999999999999")
        assertTrue(bad.allowed(1_000L))
        // a clock that went far backwards: the entry from "the future" is dropped instead of blocking the relay for a day
        val q2 = RelayQuota("900000000000")
        assertTrue(q2.allowed(5_000_000L))
    }

    @Test fun theQuotaIsUsedByTheCoreOnlyForTheRelay() {
        val quota = RelayQuota()
        repeat(24) { quota.record(wall - 3_600_000L + it * 100L) }       // used up (the gap rule is also in force)
        fill(2)
        val c = core(cfg(tun = ""), quota = quota)
        assertEquals(SenderCore.Result.WAIT, c.flushOnce())
        assertTrue(relaySent.isEmpty())
        val at = c.nextAttemptAt(c.now())!!
        assertTrue(at - c.now() > 20 * 3_600_000L)
    }

    // ---- what the office says besides "got it"

    @Test fun theOfficeCanTellThePhoneAnotherTunnelAndThatItIsWatched() {
        fill(2)
        tunnelBehaviour = { s -> listOf(lackFor(s, w = 1, th = "new-tunnel-99")) }
        val c = core()
        assertFalse(c.watched(c.now()))
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertTrue(c.watched(c.now()))
        assertFalse(c.watched(c.now() + SenderCore.WATCH_MS + 1))
        assertEquals(listOf("new-tunnel-99"), tunNamed)
        assertEquals("new-tunnel-99", c.cfg.tun)
        fill(1)
        advance(6_000)
        c.flushOnce()
        assertEquals("new-tunnel-99", tunnelAsked.last())
        // not watched any more
        tunnelBehaviour = { s -> listOf(lackFor(s, w = 0, th = "new-tunnel-99")) }
        fill(1)
        advance(6_000)
        c.flushOnce()
        assertFalse(c.watched(c.now()))
    }

    @Test fun aTunnelNameWithBadCharactersFromTheOfficeIsIgnored() {
        fill(2)
        tunnelBehaviour = { s -> listOf(lackFor(s, w = 1, th = "evil.example.com/x")) }
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertEquals("abc-def-123", c.cfg.tun)
        assertTrue(tunNamed.isEmpty())
    }

    @Test fun aClockCorrectionMovesOnlyTheEnvelopesTimeStamp() {
        fill(3)
        val thirtyDays = 30L * 86_400_000L
        var first = true
        tunnelBehaviour = { s -> if (first) { first = false; listOf(ltimeFor(s, wall + thirtyDays)) } else listOf(lackFor(s)) }
        val c = core()
        val itemTimes = store.rows.map { it.t }
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        assertEquals(3L, store.count("rt1"))
        assertEquals(wall, office.read(key, tunnelSent[0])!!.first.getLong("ts"))
        assertEquals(SenderCore.Result.WAIT, c.flushOnce())              // five seconds' rule still holds, but no back-off was added
        advance(5_000)
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        val (outer, items) = office.read(key, tunnelSent[1])!!
        assertEquals(wall + thirtyDays, outer.getLong("ts"))
        assertEquals("sk is the offset that was added to ts", thirtyDays, outer.getLong("sk"))
        assertEquals(0L, office.read(key, tunnelSent[0])!!.first.getLong("sk"))
        assertEquals(itemTimes, items.map { it.second.getLong("t") })        // the positions' own times are untouched
    }

    @Test fun anUnsignedClockCorrectionIsIgnored() {
        fill(2)
        val stranger = TestOffice.create()
        tunnelBehaviour = { s ->
            val (outer, _) = office.read(key, s)!!
            val rn = outer.getString("n")
            val theirs = wall + 86_400_000L
            listOf(NativeCrypto.sealRoom(key, JSONObject().put("t", "ltime").put("n", freshN()).put("rn", rn).put("now", theirs)
                .put("ip", stranger.text).put("is2", stranger.sign("BRLT2|$theirs|$rn")).toString()))
        }
        val c = core()
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        advance(60_000)
        c.flushOnce()
        assertEquals(wall, office.read(key, tunnelSent[1])!!.first.getLong("ts"))
    }

    @Test fun aTimeMessageAnsweringAnOldEnvelopeIsNotBelieved() {
        fill(2)
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())               // envelope 1, acknowledged
        val first = tunnelSent[0]
        fill(2)
        advance(AckGuard.NONCE_MS + 1_000)                                 // envelope 1 is now older than two minutes
        tunnelBehaviour = { _ -> listOf(ltimeFor(first, wall + 86_400_000L)) }   // a signed time message that answers envelope 1
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        advance(60_000)
        tunnelBehaviour = { s -> listOf(lackFor(s)) }
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        val outer = office.read(key, tunnelSent[2])!!.first
        assertEquals(wall, outer.getLong("ts"))
        assertEquals(0L, outer.getLong("sk"))
    }

    @Test fun aTimeMessageAnsweringTheEnvelopeJustSentIsBelieved() {
        fill(2)
        var once = true
        tunnelBehaviour = { s -> if (once) { once = false; listOf(ltimeFor(s, wall + 3_600_000L)) } else listOf(lackFor(s)) }
        val c = core()
        assertEquals(SenderCore.Result.FAILED, c.flushOnce())
        advance(5_000)
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        val outer = office.read(key, tunnelSent[1])!!.first
        assertEquals(3_600_000L, outer.getLong("sk"))
        assertEquals(wall + 3_600_000L, outer.getLong("ts"))
    }

    // ---- health and updates

    @Test fun healthMeansAnAckInTheLastTenMinutesOrNothingWaiting() {
        fill(2)
        val c = core()
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertTrue(c.healthy(c.now() + SenderCore.HEALTHY_MS))
        fill(1)
        assertFalse(c.healthy(c.now() + SenderCore.HEALTHY_MS + 1))
        assertTrue(c.healthy(c.now() + 5))
    }

    @Test fun updateChangesTheTunnelAndTheRecipients() {
        fill(2)
        val other = TestOffice.create()
        val c = core()
        c.update("fresh-name-1", listOf(office.text, other.text))
        assertEquals("fresh-name-1", c.cfg.tun)
        assertEquals(2, c.cfg.to.size)
        tunnelBehaviour = { s -> listOf(lackFor(s, th = "fresh-name-1")) }          // the office's own tunnel name wins
        assertEquals(SenderCore.Result.SENT, c.flushOnce())
        assertNotNull(other.open(NativeCrypto.unb64u(office.read(key, tunnelSent[0])!!.first.getString("x"))!!))
        c.update(null, null)
        assertEquals("fresh-name-1", c.cfg.tun)
    }

    @Test fun theNonceOfEachEnvelopeIsNew() {
        fill(1)
        tunnelBehaviour = { null }
        val c = core()
        val seen = HashSet<String>()
        repeat(6) { advance(700_000); c.flushOnce() }
        for (s in tunnelSent + relaySent) assertTrue(seen.add(office.read(key, s)!!.first.getString("n")))
        assertTrue(seen.size >= 6)
        assertTrue(seen.all { NativeCrypto.unb64u(it) != null })
    }
}
