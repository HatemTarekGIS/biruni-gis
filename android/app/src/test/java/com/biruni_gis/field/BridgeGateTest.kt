package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BridgeGateTest {
    private val gated = listOf("shiftStart", "gnssStart", "driveLink", "drivePick", "openSettings", "shareText", "batteryLog")
    private val free = listOf("hello", "state", "shiftStop", "shiftPolicy", "drain", "ack", "work", "gnssInfo", "gnssStop",
        "gnssReport", "fileBegin", "fileChunk", "fileEnd", "fileShare", "fileAbort", "sendTo", "nope")

    @Test fun theTableIsExactlyTheDecidedSeven() {
        assertEquals(gated.toSet(), BridgeGate.FRONT_ONLY)
    }

    @Test fun inFrontNothingIsRefused() {
        for (op in gated + free) assertFalse(op, BridgeGate.hidden(op, appInFront = true))
    }

    @Test fun behindTheSixAreRefused() {
        for (op in gated) assertTrue(op, BridgeGate.hidden(op, appInFront = false))
    }

    @Test fun behindTheRestStaysAvailable() {
        // sending, draining, stopping and the file transfer must keep working while the app is behind
        for (op in free) assertFalse(op, BridgeGate.hidden(op, appInFront = false))
    }

    @Test fun aRunningShiftMayBePickedUpAgainBehind() {
        assertFalse(BridgeGate.hidden("shiftStart", appInFront = false, resumingSameShift = true))
        assertTrue(BridgeGate.hidden("shiftStart", appInFront = false, resumingSameShift = false))
        // the exception is for shiftStart only
        for (op in gated - "shiftStart") assertTrue(op, BridgeGate.hidden(op, appInFront = false, resumingSameShift = true))
    }
}
