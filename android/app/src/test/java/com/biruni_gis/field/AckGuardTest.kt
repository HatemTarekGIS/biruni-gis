package com.biruni_gis.field

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The acknowledgements the real ladder.py made, and forged ones: only the pinned office may delete rows. */
class AckGuardTest {
    private val v = Vectors.json
    private val key = NativeCrypto.unb64u(v.getString("key"))!!
    private val dev = v.getString("dev")
    private val epoch = v.getString("epoch")
    private val now = v.getLong("now")

    private fun ack(name: String): JSONObject = NativeCrypto.openRoom(key, v.getJSONObject("acks").getJSONObject(name).getString("sealed"))!!
    private fun rn(name: String): String = v.getJSONObject("acks").getJSONObject(name).getString("rn")
    private fun guard(pin: String = v.getString("pin_full")) = AckGuard(pin, dev, epoch)
    private fun sentAll(): Map<String, Long> = v.getJSONObject("acks").keys().asSequence()
        .mapNotNull { k -> v.getJSONObject("acks").getJSONObject(k).optString("rn").takeIf { it.isNotEmpty() } }.associateWith { now - 1000 }

    private fun ok(r: AckGuard.Verdict) = r as AckGuard.Verdict.Ack

    @Test fun theRealAckIsBelieved() {
        val r = ok(guard().check(ack("full"), 10, sentAll(), now))
        assertEquals(3L, r.upto)
        assertEquals(true, r.watched)
        assertEquals("abc-def-123", r.tunnel)
    }

    @Test fun theShortPinWorksToo() {
        val r = ok(guard(v.getString("pin_short")).check(ack("full"), 10, sentAll(), now))
        assertEquals(3L, r.upto)
    }

    @Test fun anAckWithoutVehicleFieldsStillDeletes() {
        val r = ok(guard().check(ack("plain"), 10, sentAll(), now))
        assertEquals(2L, r.upto)
        assertNull(r.watched)
        assertNull(r.tunnel)
    }

    @Test fun notWatchedMeansWatchedFalse() {
        val r = ok(guard().check(ack("w0"), 10, sentAll(), now))
        assertEquals(1L, r.upto)
        assertEquals(false, r.watched)
        assertNull(r.tunnel)
    }

    @Test fun anotherPhonesOrEpochsAckIsRefused() {
        assertTrue(guard().check(ack("other_dev"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(guard().check(ack("other_epoch"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
    }

    @Test fun anAckFromAnotherOfficeIsRefused() {
        assertTrue(guard().check(ack("wrong_pin"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        // the same ack under the other office's pin is fine for that pin (so the refusal is about the pin, not the ack)
        val other = ack("wrong_pin")
        assertTrue(other.getString("ip") == v.getString("pin2_full"))
        assertTrue(AckGuard(v.getString("pin2_full"), dev, epoch).check(other, 10, sentAll(), now) is AckGuard.Verdict.Ack)
    }

    @Test fun forgedNumbersAreRefused() {
        assertTrue(guard().check(ack("forged_upto"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(guard().check(ack("forged_is2"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
    }

    @Test fun aForgedWatchFieldIsIgnoredButTheAckStands() {
        val r = ok(guard().check(ack("forged_ws"), 10, sentAll(), now))
        assertEquals(3L, r.upto)
        assertNull(r.watched)
        assertNull(r.tunnel)                      // the evil tunnel name did not get through
    }

    @Test fun aReplayIsRefused() {
        val g = guard()
        assertTrue(g.check(ack("full"), 10, sentAll(), now) is AckGuard.Verdict.Ack)
        assertTrue(g.check(ack("full"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
    }

    @Test fun aRefusedAckDoesNotBurnItsNonce() {
        val g = guard()
        assertTrue(g.check(ack("full"), 1, sentAll(), now) is AckGuard.Verdict.Refused)      // upto 3 > highest sent 1
        assertTrue(g.check(ack("full"), 10, sentAll(), now) is AckGuard.Verdict.Ack)
    }

    @Test fun rowsNeverSentAreNotAcknowledged() {
        assertTrue(guard().check(ack("full"), 2, sentAll(), now) is AckGuard.Verdict.Refused)
        assertEquals(3L, ok(guard().check(ack("full"), 3, sentAll(), now)).upto)
    }

    @Test fun anOldOrUnknownNonceDropsTheVehicleFieldsOnly() {
        val old = sentAll().mapValues { now - AckGuard.NONCE_MS - 1 }
        val r = ok(guard().check(ack("full"), 10, old, now))
        assertEquals(3L, r.upto)
        assertNull(r.watched)
        val none = ok(guard().check(ack("full").put("n", "AAAAAAAAAAAA"), 10, emptyMap(), now))      // not even sent
        assertNull(none.tunnel)
    }

    @Test fun aSignedAckCannotBeReSignedByTheRoomKeyHolder() {
        // someone who has the room key (any teammate) can write any text, but cannot sign it
        val forged = ack("full").put("upto", 9).put("n", "BBBBBBBBBBBB")
        assertTrue(guard().check(forged, 10, sentAll(), now) is AckGuard.Verdict.Refused)
        val own = TestOffice.create()
        val mine = own.lack(dev, epoch, 5, "CCCCCCCCCCCC", null, null, null)
        assertTrue(guard().check(mine, 10, sentAll(), now) is AckGuard.Verdict.Refused)          // a key of their own, not the pin
        // and a pin of their own accepts their own (so the helper itself is sound)
        assertTrue(AckGuard(own.text, dev, epoch).check(mine, 10, sentAll(), now) is AckGuard.Verdict.Ack)
        assertTrue(AckGuard(own.shortPin, dev, epoch).check(own.lack(dev, epoch, 5, "DDDDDDDDDDDD", null, null, null), 10, sentAll(), now) is AckGuard.Verdict.Ack)
    }

    @Test fun malformedMessagesAreRefused() {
        val g = guard()
        val a = ack("plain")
        assertTrue(g.check(null, 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).put("t", "other"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).put("upto", "2"), 10, sentAll(), now) is AckGuard.Verdict.Refused)     // a string is not a number
        assertTrue(g.check(JSONObject(a.toString()).put("upto", 2.5), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).put("upto", -1), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).put("n", ""), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).put("n", "x".repeat(65)), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).put("ip", "AAAA"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).also { it.remove("is2") }, 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).also { it.remove("is") }, 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(g.check(JSONObject(a.toString()).put("is", "AAAA"), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        // the untouched one still passes: none of the refusals above burnt its nonce
        assertTrue(g.check(a, 10, sentAll(), now) is AckGuard.Verdict.Ack)
    }

    @Test fun theClockCorrectionNeedsTheOfficesSignatureOverAKnownNonce() {
        val l = ack("ltime")
        val r = guard().check(l, 10, sentAll(), now)
        assertTrue(r is AckGuard.Verdict.Clock)
        assertEquals(l.getLong("now") - now, (r as AckGuard.Verdict.Clock).offsetMs)
        // a nonce this phone never sent
        assertTrue(guard().check(l, 10, emptyMap(), now) is AckGuard.Verdict.Refused)
        // a forged time under the real signature
        assertTrue(guard().check(JSONObject(l.toString()).put("now", l.getLong("now") + 5_000_000), 10, sentAll(), now) is AckGuard.Verdict.Refused)
        // a made-up one from another office
        val own = TestOffice.create()
        val e = JSONObject().put("t", "ltime").put("n", "EEEEEEEEEEEE").put("rn", rn("ltime")).put("now", now + 1000).put("ip", own.text)
            .put("is2", own.sign("BRLT2|${now + 1000}|${rn("ltime")}"))
        assertTrue(guard().check(e, 10, sentAll(), now) is AckGuard.Verdict.Refused)
        assertTrue(AckGuard(own.text, dev, epoch).check(e, 10, sentAll(), now) is AckGuard.Verdict.Clock)
    }

    @Test fun anAbsurdClockOffsetIsRefused() {
        val own = TestOffice.create()
        val far = now + AckGuard.MAX_OFFSET_MS + 10_000
        val e = JSONObject().put("t", "ltime").put("n", "FFFFFFFFFFFF").put("rn", "nonceX").put("now", far).put("ip", own.text)
            .put("is2", own.sign("BRLT2|$far|nonceX"))
        assertFalse(AckGuard(own.text, dev, epoch).check(e, 10, mapOf("nonceX" to now - 1), now) is AckGuard.Verdict.Clock)
    }
}
