package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PhotoRulesTest {
    @Test fun leavesRoomForSending() {
        val mb = 1024L * 1024
        assertTrue(PhotoRules.room(400 * mb, 5 * mb))
        assertFalse(PhotoRules.room(302 * mb, 5 * mb))
        assertFalse(PhotoRules.room(400 * mb, 0))
    }

    @Test fun namesAreSafe() {
        assertEquals("20261217_090422_ab12cd34.jpg", PhotoRules.pageName("20261217_090422_ab12cd34.jpg"))
        assertEquals("x.jpg", PhotoRules.pageName("../../DCIM/x.jpg"))
        assertNull(PhotoRules.pageName("x.bfx"))
        assertNull(PhotoRules.pageName("x.xlsx"))
        assertNull(PhotoRules.pageName(""))
        assertTrue(Regex("\\d{8}_\\d{6}\\.jpg").matches(PhotoRules.firstName(1_797_500_000_000)))
    }
}
