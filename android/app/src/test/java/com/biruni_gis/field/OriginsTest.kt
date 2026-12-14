package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OriginsTest {
    @Test fun acceptsThePage() {
        assertTrue(Origins.isPage("https://photos.biruni-gis.com/p/"))
        assertTrue(Origins.isPage("https://photos.biruni-gis.com/p/#k=abc&i=def&l=ar"))
        assertTrue(Origins.isPage("https://photos.biruni-gis.com:443/p/?x=1"))
    }

    @Test fun refusesLookAlikes() {
        assertFalse(Origins.isPage("http://photos.biruni-gis.com/p/"))
        assertFalse(Origins.isPage("https://photos.biruni-gis.com.evil.com/p/"))
        assertFalse(Origins.isPage("https://evil.com/p/#photos.biruni-gis.com"))
        assertFalse(Origins.isPage("https://user@photos.biruni-gis.com/p/"))
        assertFalse(Origins.isPage("https://photos.biruni-gis.com:8443/p/"))
        assertFalse(Origins.isPage("https://photos.biruni-gis.com/d/"))
        assertFalse(Origins.isPage("javascript:alert(1)"))
        assertFalse(Origins.isPage("file:///sdcard/p/index.html"))
        assertFalse(Origins.isPage(null))
        assertFalse(Origins.isPage("https://photos.biruni-gis.com/p/" + "x".repeat(9000)))
    }

    @Test fun startUrl() {
        assertEquals(Origins.HOME, Origins.startUrl(null))
        assertEquals(Origins.HOME, Origins.startUrl("https://evil.com/p/"))
        val link = "https://photos.biruni-gis.com/p/#k=abc"
        assertEquals(link, Origins.startUrl(link))
    }

    @Test fun reloadUrl() {
        val page = "https://photos.biruni-gis.com/p/?x=1#k=abc&i=def&l=ar"
        assertEquals(page, Origins.reloadUrl(page, "https://photos.biruni-gis.com/p/#k=old"))   // hash and query kept
        val link = "https://photos.biruni-gis.com/p/#k=launch"
        assertEquals(link, Origins.reloadUrl(null, link))
        assertEquals(link, Origins.reloadUrl("https://photos.biruni-gis.com/p/drive/#access_token=x", link))
        assertEquals(link, Origins.reloadUrl("https://evil.com/p/#k=abc", link))
        assertEquals(link, Origins.reloadUrl("https://photos.biruni-gis.com.evil.com/p/", link))
        assertEquals(link, Origins.reloadUrl("http://photos.biruni-gis.com/p/", link))
        assertEquals(Origins.HOME, Origins.reloadUrl(null, null))
        assertEquals(Origins.HOME, Origins.reloadUrl("https://evil.com/", "https://evil.com/p/"))
    }

    @Test fun driveReturnIsNeverThePage() {
        val r = "https://photos.biruni-gis.com/p/drive/"
        assertTrue(Origins.isDriveReturn(r))
        assertTrue(Origins.isDriveReturn("$r#access_token=x&state=y"))
        assertTrue(Origins.isDriveReturn("$r?folder=x"))
        assertFalse(Origins.isPage(r))
        assertFalse(Origins.isPage("$r#access_token=x"))
        assertFalse(Origins.isPage("https://photos.biruni-gis.com/p/drive"))
        assertEquals(Origins.HOME, Origins.startUrl("$r#access_token=x"))
        assertFalse(Origins.isDriveReturn("http://photos.biruni-gis.com/p/drive/"))
        assertFalse(Origins.isDriveReturn("https://photos.biruni-gis.com.evil.com/p/drive/"))
        assertFalse(Origins.isDriveReturn("https://u@photos.biruni-gis.com/p/drive/"))
        assertFalse(Origins.isDriveReturn("https://photos.biruni-gis.com:8443/p/drive/"))
        assertFalse(Origins.isDriveReturn("https://photos.biruni-gis.com/p/drive"))
        assertFalse(Origins.isDriveReturn("https://photos.biruni-gis.com/p/drive/x"))
        assertFalse(Origins.isDriveReturn(null))
    }

    @Test fun origin() {
        assertTrue(Origins.isOrigin("https://photos.biruni-gis.com/vendor/zxing/scan.js"))
        assertFalse(Origins.isOrigin("https://biruni-gis.com/"))
    }
}
