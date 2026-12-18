package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BridgeGateTest {
    private val gated = listOf("shiftStart", "gnssStart", "driveLink", "drivePick", "openSettings", "shareText", "batteryLog", "walkRec", "shiftSaver")
    private val free = listOf("hello", "state", "shiftStop", "shiftPolicy", "drain", "ack", "work", "gnssInfo", "gnssStop",
        "gnssReport", "fileBegin", "fileChunk", "fileEnd", "fileShare", "fileAbort", "sendTo", "walkFix", "nope")

    @Test fun theTableIsExactlyTheDecidedNine() {
        assertEquals(gated.toSet(), BridgeGate.FRONT_ONLY)
    }

    @Test fun inFrontNothingIsRefused() {
        for (op in gated + free) assertFalse(op, BridgeGate.hidden(op, appInFront = true))
    }

    @Test fun behindTheGatedOnesAreRefused() {
        for (op in gated) assertTrue(op, BridgeGate.hidden(op, appInFront = false))
    }

    @Test fun behindTheRestStaysAvailable() {
        // sending, draining, stopping and the file transfer must keep working while the app is behind
        for (op in free) assertFalse(op, BridgeGate.hidden(op, appInFront = false))
    }

    @Test fun theWalkRecorderIsFrontOnlyLikeTheBatteryLog() {
        // a recording starts a foreground run that the owner must see begin: never from a page that runs behind another app
        assertTrue(BridgeGate.hidden("walkRec", appInFront = false))
        assertFalse(BridgeGate.hidden("walkRec", appInFront = true))
        assertTrue(BridgeGate.hidden("walkRec", appInFront = false, resumingSameShift = true))
        assertEquals(BridgeGate.hidden("batteryLog", appInFront = false), BridgeGate.hidden("walkRec", appInFront = false))
    }

    @Test fun aRunningShiftMayBePickedUpAgainBehind() {
        assertFalse(BridgeGate.hidden("shiftStart", appInFront = false, resumingSameShift = true))
        assertTrue(BridgeGate.hidden("shiftStart", appInFront = false, resumingSameShift = false))
        // the exception is for shiftStart only
        for (op in gated - "shiftStart") assertTrue(op, BridgeGate.hidden(op, appInFront = false, resumingSameShift = true))
    }
}

class BridgeGateWalkTest {
    @Test fun theSavingModeNeedsTheAppInFrontButTheStepPlacedPositionDoesNot() {
        assertTrue(BridgeGate.hidden("shiftSaver", appInFront = false))
        assertFalse(BridgeGate.hidden("shiftSaver", appInFront = true))
        assertTrue(BridgeGate.hidden("shiftSaver", appInFront = false, resumingSameShift = true))
        // a photo taken behind another app still asks for its position, and nothing visible starts
        assertFalse(BridgeGate.hidden("walkFix", appInFront = false))
        assertEquals(9, BridgeGate.FRONT_ONLY.size)
    }

    @Test fun theCapsAppearOnlyWithTheSensors() {
        assertFalse("walk1" in NativeBridge.capsFor(false))
        assertFalse("fc1" in NativeBridge.capsFor(false))
        assertTrue("walk1" in NativeBridge.capsFor(true))
        assertTrue("fc1" in NativeBridge.capsFor(true))
        assertTrue("wrec1" in NativeBridge.capsFor(true))
        assertEquals(NativeBridge.CAPS, NativeBridge.capsFor(false))
        assertEquals(NativeBridge.CAPS.size + 4, NativeBridge.capsFor(true).size)
        assertEquals(NativeBridge.capsFor(true).size, NativeBridge.capsFor(true).toSet().size)
    }
}
