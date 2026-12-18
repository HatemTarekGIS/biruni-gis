package com.biruni_gis.field

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class SendConfigTest {
    private val v = Vectors.json
    private fun good(): JSONObject = JSONObject().put("key", v.getString("key")).put("pin", v.getString("pin_short"))
        .put("to", JSONArray(listOf(v.getJSONArray("office").getString(0), v.getJSONArray("office").getString(1))))
        .put("dev", v.getString("dev")).put("who", "Ziad").put("sk", "").put("tun", "abc-def-123").put("own", "wss://relay.biruni-gis.com")

    @Test fun aGoodObjectParsesAndRoundTrips() {
        val c = SendConfig.parse(good())!!
        assertEquals(v.getString("topic"), c.topic)
        assertEquals(2, c.to.size)
        val again = SendConfig.parse(c.toJson())!!
        assertEquals(c.toJson().toString().length, again.toJson().toString().length)
        assertEquals("wss://relay.biruni-gis.com", again.own)
    }

    @Test fun oneBadFieldRefusesTheWhole() {
        fun bad(f: (JSONObject) -> Unit) { val o = good(); f(o); assertNull(SendConfig.parse(o)) }
        bad { it.put("key", NativeCrypto.b64u(ByteArray(31))) }
        bad { it.put("key", "not base64!") }
        bad { it.remove("key") }
        bad { it.put("pin", "short") }
        bad { it.put("pin", NativeCrypto.b64u(ByteArray(65))) }                   // not on the curve
        bad { it.put("to", JSONArray()) }
        bad { it.put("to", JSONArray(List(9) { v.getJSONArray("office").getString(0) })) }
        bad { it.put("to", JSONArray(listOf(v.getJSONArray("office").getString(0), v.getJSONArray("office").getString(0)))) }   // twice
        bad { it.put("to", JSONArray(listOf(NativeCrypto.b64u(ByteArray(65).also { b -> b[0] = 4 })))) }
        bad { it.put("to", JSONArray(listOf(5))) }
        bad { it.put("dev", "short") }
        bad { it.put("dev", "a b c d e f g h") }
        bad { it.put("who", "x".repeat(41)) }
        bad { it.put("who", "line\nbreak") }
        bad { it.put("sk", 7) }
        bad { it.put("tun", "UPPER") }
        bad { it.put("tun", "a.b.c") }
        bad { it.put("tun", "evil.com/x") }
        bad { it.put("own", "wss://evil.example.com") }
        bad { it.put("own", "ws://relay.biruni-gis.com") }
        bad { it.put("own", "wss://relay.biruni-gis.com.evil.com") }
        bad { it.put("own", "wss://relay.biruni-gis.com:444") }
        bad { it.put("own", "https://relay.biruni-gis.com") }
        assertNull(SendConfig.parse(null))
    }

    @Test fun optionalFieldsMayBeEmptyOrNull() {
        val o = good().put("tun", JSONObject.NULL).put("own", "").put("sk", JSONObject.NULL).put("who", "")
        val c = SendConfig.parse(o)!!
        assertEquals("", c.tun)
        assertEquals("", c.own)
        assertEquals("", c.sk)
    }

    @Test fun ownAcceptsOnlyOurRelay() {
        assertEquals("wss://relay.biruni-gis.com", SendConfig.validOwn("wss://relay.biruni-gis.com/r/"))
        assertEquals("wss://relay.biruni-gis.com", SendConfig.validOwn("wss://relay.biruni-gis.com/"))
        assertEquals("", SendConfig.validOwn(""))
        assertEquals("", SendConfig.validOwn(null))
        assertNull(SendConfig.validOwn("wss://relay.biruni-gis.com/r/biruni"))
        assertNull(SendConfig.validOwn("wss://relay.biruni-gis.com@evil.com"))
    }

    @Test fun pinsInEitherFormMatchTheSameOffice() {
        val full = v.getString("pin_full")
        val short = v.getString("pin_short")
        assertTrue(SendConfig.samePin(full, short))
        assertTrue(SendConfig.samePin(short, full))
        assertTrue(SendConfig.samePin(full, full))
        assertFalse(SendConfig.samePin(full, v.getString("pin2_full")))
        assertFalse(SendConfig.samePin(short, v.getString("pin2_full")))
        assertFalse(SendConfig.samePin("x", short))
        assertEquals(short, SendConfig.validPin(short))
        assertEquals(full, SendConfig.validPin(full))
        assertNull(SendConfig.validPin("bad"))
        assertNull(SendConfig.validPin(null))
    }

    @Test fun theSecretsDoNotReachTheStringForm() {
        // a data class prints its fields: the config is never logged, but make sure nothing there prints a key as text
        val c = SendConfig.parse(good())!!
        assertFalse(c.toString().contains(v.getString("key")))
    }
}

class BatteryLogTest {
    private fun tmp(): File = File.createTempFile("batlog", ".csv").also { it.deleteOnExit() }
    private val oldHeader = "wall_ms,elapsed_ms,charge_uah,level_pct,charging,state,gps_s,fixes,flushes,wakeups,why"

    @Test fun linesAreAppendedUnderAHeader() {
        val f = tmp().also { it.delete() }
        val l = BatteryLog(f)
        assertEquals("", l.text())
        l.append(BatteryLog.line(1, 2, 3_000_000, 80, true, "m", 12_000, 5, 1, 0, "start"))
        l.append(BatteryLog.line(2, 3, -1, 79, false, "p", 0, 6, 2, 1, "state"))
        val t = l.text().lines().filter { it.isNotEmpty() }
        assertEquals(BatteryLog.HEADER, t[0])
        // the walk columns are -1 (not measured) when a caller gives none; mode is empty
        assertEquals("1,2,3000000,80,1,m,12,5,1,0,start,,-1,-1,-1,-1,-1,-1", t[1])
        assertEquals("2,3,-1,79,0,p,0,6,2,1,state,,-1,-1,-1,-1,-1,-1", t[2])
        l.clear()
        assertEquals("", l.text())
    }

    @Test fun theNewHeaderIsTheOldOnePlusSevenColumns() {
        assertEquals(oldHeader, BatteryLog.HEADER_OLD)
        assertEquals(oldHeader + ",mode,steps,sens_s,wl_s,gps_on,rej,screen", BatteryLog.HEADER)
        assertEquals(18, BatteryLog.HEADER.split(',').size)
        assertEquals(11, BatteryLog.HEADER_OLD.split(',').size)
    }

    @Test fun theWalkColumnsAreWrittenInOrder() {
        val s = BatteryLog.line(10, 20, 2_500_000, 71, false, "rec", 90_000, 88, 0, 0, "rec",
            mode = "rec", steps = 120, sensS = 90, wlS = 0, gpsOn = 1, rej = 2, screen = 0)
        assertEquals("10,20,2500000,71,0,rec,90,88,0,0,rec,rec,120,90,0,1,2,0", s)
        assertEquals(17, s.count { it == ',' })
    }

    @Test fun aFieldCannotInjectLinesOrCoordinates() {
        val s = BatteryLog.line(1, 2, 3, 4, false, "m\n9,9", 0, 0, 0, 0, "why,24.7,46.7\n", mode = "w,1\n2")
        assertFalse(s.contains('\n'))
        assertEquals(17, s.count { it == ',' })
        val f = tmp().also { it.delete() }
        BatteryLog(f).append("a\nb\r\nc")
        assertEquals(2, f.readLines().size)                 // header + one line
    }

    @Test fun theFileStaysUnderItsCapAndKeepsTheHeaderAndNewestLines() {
        val f = tmp().also { it.delete() }
        val l = BatteryLog(f, cap = 4_000)
        repeat(500) { l.append(BatteryLog.line(it.toLong(), it.toLong(), 1, 50, false, "m", 0, 0, 0, 0, "tick")) }
        assertTrue("${f.length()}", f.length() <= 4_000)
        val t = l.text().lines().filter { it.isNotEmpty() }
        assertEquals(BatteryLog.HEADER, t[0])
        assertTrue(t.last().startsWith("499,"))
        assertTrue(t.size > 20)
        // lines are whole: none is cut in the middle
        assertTrue(t.drop(1).all { it.split(',').size == 18 })
    }

    @Test fun anOldFileIsRotatedNotMixed() {
        val f = tmp()
        f.writeText(oldHeader + "\n1,2,3,80,0,m,4,5,6,7,tick\n", Charsets.UTF_8)
        val l = BatteryLog(f)
        l.append(BatteryLog.line(9, 9, 1, 50, false, "m", 0, 0, 0, 0, "tick"))
        val cur = l.text().lines().filter { it.isNotEmpty() }
        assertEquals(listOf(BatteryLog.HEADER), cur.take(1))
        assertEquals(2, cur.size)                           // the new header and the new line only
        assertTrue(cur[1].startsWith("9,9,"))
        val old = l.rotated()
        assertEquals(1, old.size)
        assertTrue(old[0].name.endsWith(".v1"))
        assertEquals(listOf(oldHeader, "1,2,3,80,0,m,4,5,6,7,tick"), old[0].readLines())
        old[0].delete()
    }

    @Test fun aSecondOldFileGoesToTheNextName() {
        val f = tmp()
        val l = BatteryLog(f)
        for (round in 1..3) {
            f.writeText(oldHeader + "\n$round,2,3,80,0,m,4,5,6,7,tick\n", Charsets.UTF_8)
            BatteryLog(f).append(BatteryLog.line(round.toLong(), 1, 1, 50, false, "m", 0, 0, 0, 0, "tick"))
        }
        assertEquals(listOf("v1", "v2", "v3"), l.rotated().map { it.name.substringAfterLast('.') })
        // a fourth one replaces the first: at most three rotated files stay
        f.writeText(oldHeader + "\n4,2,3,80,0,m,4,5,6,7,tick\n", Charsets.UTF_8)
        BatteryLog(f).append(BatteryLog.line(4, 1, 1, 50, false, "m", 0, 0, 0, 0, "tick"))
        assertEquals(3, l.rotated().size)
        assertTrue(l.rotated()[0].readLines()[1].startsWith("4,"))
        l.rotated().forEach { it.delete() }
    }

    @Test fun aRotatedFileIsKeptUnderTheSameCap() {
        val f = tmp()
        val sb = StringBuilder(oldHeader).append('\n')
        repeat(400) { sb.append("$it,2,3,80,0,m,4,5,6,7,tick\n") }       // about 8 KB
        f.writeText(sb.toString(), Charsets.UTF_8)
        val l = BatteryLog(f, cap = 3_000)
        l.append(BatteryLog.line(1, 1, 1, 50, false, "m", 0, 0, 0, 0, "tick"))
        val old = l.rotated().single()
        assertTrue("${old.length()}", old.length() <= 3_000)
        assertEquals(oldHeader, old.readLines()[0])
        assertTrue(old.readLines().last().startsWith("399,"))
        old.delete()
    }

    @Test fun oldAndNewLinesAreBothRead() {
        val text = oldHeader + "\n1,2,3000000,80,1,m,12,5,1,0,start\n" +
            BatteryLog.HEADER + "\n" +
            "10,20,2500000,71,0,rec,90,88,0,0,rec,rec,120,90,0,1,2,0\n" +
            "garbage\n" + "1,2,3\n" + "a,b,c,d,e,f,g,h,i,j,k\n" + "1,2,3,4,5,6,7,8,9,10,w,m,x,1,1,1,1,1\n"
        val rows = BatteryLog.parse(text)
        assertEquals(2, rows.size)
        assertEquals(1L, rows[0].wallMs)
        assertEquals(3_000_000L, rows[0].chargeUah)
        assertTrue(rows[0].charging)
        assertEquals("", rows[0].mode)                      // the old line: walk columns are "not measured"
        assertEquals(-1L, rows[0].steps)
        assertEquals(-1, rows[0].screen)
        assertEquals("rec", rows[1].mode)
        assertEquals(120L, rows[1].steps)
        assertEquals(1, rows[1].gpsOn)
        assertEquals(0, rows[1].screen)
        assertEquals(0, BatteryLog.parse("").size)
    }

    @Test fun aRecordingLineIsWhyRec() {
        val s = BatteryLog.line(1, 2, 3, 4, false, "rec", 0, 0, 0, 0, "rec", mode = "rec")
        assertEquals("rec", BatteryLog.parse(BatteryLog.HEADER + "\n" + s)[0].why)
    }

    @Test fun aUnwritablePathDoesNotThrow() {
        val l = BatteryLog(File(tmp().parentFile, "no-such-dir/x/y.csv"))
        l.append("x")
        assertEquals("", l.text())
    }
}

class ShiftLiveTest {
    @Test fun healthNeedsANativeShiftAndAFreshAckOrNothingWaiting() {
        ShiftLive.reset()
        assertFalse(ShiftLive.healthy(1_000, 0))                       // not native
        ShiftLive.native = true
        assertTrue(ShiftLive.healthy(1_000, 0))                        // nothing waits
        assertFalse(ShiftLive.healthy(1_000, 3))
        ShiftLive.okMono = 1_000
        assertTrue(ShiftLive.healthy(1_000 + ShiftLive.HEALTHY_MS, 3))
        assertFalse(ShiftLive.healthy(1_000 + ShiftLive.HEALTHY_MS + 1, 3))
        assertFalse(ShiftLive.healthy(500, 3))                         // a reading from before: not believed
        ShiftLive.reset()
        assertEquals("person", ShiftLive.kind)
        assertFalse(ShiftLive.native)
    }

    @Test fun thePageRestsOnlyWhenItHasNoWorkOfItsOwn() {
        ShiftLive.reset()
        ShiftLive.native = true
        ShiftLive.okMono = 100
        assertTrue(ShiftLive.pageMayRest(200, 5, 0))
        assertFalse(ShiftLive.pageMayRest(200, 5, 1))
        assertFalse(ShiftLive.pageMayRest(100 + ShiftLive.HEALTHY_MS + 1, 5, 0))
        ShiftLive.reset()
    }

    @Test fun statsCountAndReset() {
        TrackStats.reset()
        TrackStats.fixes.incrementAndGet()
        TrackStats.flushes.addAndGet(3)
        assertEquals(1L, TrackStats.fixes.get())
        assertEquals(3L, TrackStats.flushes.get())
        TrackStats.reset()
        assertEquals(0L, TrackStats.flushes.get())
    }
}

class VehicleItemsTest {
    @Test fun aVehiclePositionCarriesStateErrorAndMaxSpeed() {
        val o = Items.vpos(24.7, 46.7, 8.0, 612.0, 11.5, 90.0, 1_800_000_000_000L, "m", 25.0, 14.0, 1_799_999_999_000L)!!
        assertEquals("m", o.getString("st"))
        assertEquals(25.0, o.getDouble("pe"), 1e-9)
        assertEquals(14.0, o.getDouble("vm"), 1e-9)
        assertEquals(1_799_999_999_000L, o.getLong("gt"))
        assertEquals(Items.POS, Items.kind(o))
        assertFalse(Items.vpos(24.7, 46.7, 8.0, null, 0.0, null, 1, "x", 1.0, 1.0, null) != null)       // unknown state
        assertNull(Items.vpos(24.7, 46.7, 8.0, null, 0.0, null, 1, "s", Double.NaN, 1.0, null))
        assertNull(Items.vpos(91.0, 46.7, 8.0, null, 0.0, null, 1, "s", 1.0, 1.0, null))
        assertNull(Items.vpos(24.7, 46.7, 8.0, null, 0.0, null, 0, "s", 1.0, 1.0, null))
        val big = Items.vpos(24.7, 46.7, 8.0, null, 0.0, null, 5, "s", 5000.0, 900.0, null)!!
        assertEquals(1000.0, big.getDouble("pe"), 1e-9)
        assertEquals(200.0, big.getDouble("vm"), 1e-9)
        assertFalse(big.has("gt"))
    }

    @Test fun aBeatIsAMarkerNotAPosition() {
        val b = Items.beat(1_800_000_000_000L, 0.876, true)!!
        assertEquals(Items.BEAT, Items.kind(b))
        assertEquals(3, b.getInt("g"))
        assertEquals("p", b.getString("st"))
        assertEquals(0.88, b.getDouble("bat"), 1e-9)
        assertTrue(b.getBoolean("chg"))
        assertFalse(b.has("lat"))
        assertNull(Items.beat(0, 0.5, false))
        assertNull(Items.beat(5, Double.NaN, false))
        assertEquals(1.0, Items.beat(5, 7.0, false)!!.getDouble("bat"), 1e-9)
        assertNotNull(Items.gap(1000, 5000, "nofix"))
    }
}

class VehicleShiftLogicTest {
    private val t0 = 1_797_148_800_000L
    private val always = HoursPolicy.parse("[]", 0)

    @Test fun aVehicleShiftMakesNoGapOrPositionItself() {
        val l = ShiftLogic("live", always, t0, 12 * 3_600_000L, t0, vehicle = true)
        val s = l.onFix(t0 + 600_000, Items.pos(30.0, 31.0, 5f, null, null, null, t0 + 600_000))
        assertTrue(s.items.isEmpty())                                  // no "nofix" gap: the policy parks the GPS on purpose
        assertEquals(t0 + 600_000, l.lastFix)
        l.touch(t0 + 700_000)
        assertEquals(t0 + 700_000, l.lastFix)
        l.touch(t0)
        assertEquals(t0 + 700_000, l.lastFix)                          // never backwards
    }

    @Test fun aVehicleShiftStillEndsAfterTheCapAndPausesOutsideHours() {
        val l = ShiftLogic("live", always, t0, 3_600_000L, t0, vehicle = true)
        assertEquals(ShiftLogic.Action.STOP, l.tick(t0 + 3_600_000L).action)
        val h = ShiftLogic("live", HoursPolicy.parse("[[0,480,1020]]", 0), t0, 12 * 3_600_000L, t0, vehicle = true)
        assertEquals(ShiftLogic.Action.NONE, h.tick(t0 + 60_000).action)
        assertEquals(ShiftLogic.Action.PAUSE, h.tick(t0 + 10 * 3_600_000L).action)
    }
}
