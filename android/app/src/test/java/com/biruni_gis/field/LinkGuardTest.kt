package com.biruni_gis.field

import com.biruni_gis.field.LinkGuard.Action
import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LinkGuardTest {
    private val link = "https://photos.biruni-gis.com/p/#k=abc&i=def&o=x.workers.dev"
    private val caps = setOf("gnss1", "share1", "work1", "file1", "link1")

    @Test fun aPageThatTakesLinksGetsItForwarded() {
        assertEquals(Action.FORWARD, LinkGuard.decide(link, true, caps))
        assertEquals(Action.FORWARD, LinkGuard.decide("https://photos.biruni-gis.com/p/index.html#k=a", true, setOf("link1")))
    }

    @Test fun anOlderPageAsksFirst() {
        assertEquals(Action.ASK, LinkGuard.decide(link, true, null))                       // no hello yet
        assertEquals(Action.ASK, LinkGuard.decide(link, true, emptySet()))                 // a hello with no caps
        assertEquals(Action.ASK, LinkGuard.decide(link, true, setOf("gnss1", "file1")))    // caps, but not link1
    }

    @Test fun withNoPageOpenItLoadsAsAColdStartDoes() {
        assertEquals(Action.LOAD, LinkGuard.decide(link, false, null))
        assertEquals(Action.LOAD, LinkGuard.decide(link, false, caps))
    }

    @Test fun whatIsNotAPageIsIgnoredInEveryState() {
        for (bad in listOf(null, "", "https://evil.com/p/#k=abc", "http://photos.biruni-gis.com/p/",
            "https://photos.biruni-gis.com/p/drive/#access_token=x", "https://photos.biruni-gis.com/p/./drive/",
            "javascript:alert(1)", "intent://x#Intent;end")) {
            for (open in listOf(true, false)) for (c in listOf(null, caps)) {
                assertEquals("$bad", Action.IGNORE, LinkGuard.decide(bad, open, c))
            }
        }
    }

    @Test fun capsFromAHello() {
        assertEquals(setOf("link1", "x"), LinkGuard.parseCaps(JSONArray("""["link1","x"]""")))
        assertTrue(LinkGuard.parseCaps(null).isEmpty())            // an old page says nothing
        assertTrue(LinkGuard.parseCaps(JSONArray("[]")).isEmpty())
    }

    @Test fun capsTolerateJunk() {
        val c = LinkGuard.parseCaps(JSONArray("""["link1", 5, null, "", {"a":1}, ["link1"], "${"y".repeat(40)}"]"""))
        assertEquals(setOf("link1"), c)                            // only short strings count
        val many = JSONArray((1..100).map { "c$it" })
        assertTrue(LinkGuard.parseCaps(many).size <= 32)
        assertFalse(LinkGuard.parseCaps(JSONArray("""["Link1"]""")).contains("link1"))   // exact name
    }

    @Test fun theAppAnnouncesTheCap() {
        assertTrue("link1" in NativeBridge.CAPS)
        assertEquals("link1", LinkGuard.CAP)
    }
}
