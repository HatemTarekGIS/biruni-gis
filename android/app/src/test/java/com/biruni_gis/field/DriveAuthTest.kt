package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DriveAuthTest {
    private val now = 1_800_000_000_000L
    private val st = "0123456789abcdef0123456789abcdef"
    private val folder = "biruni-photos-00112233aabbccdd"
    private fun link(until: Long = now + 60_000) = DriveAuth.Pending(st, DriveAuth.KIND_LINK, until, "")
    private fun pick() = DriveAuth.Pending(st, DriveAuth.KIND_PICK, now + 60_000, folder)
    private val ret = DriveAuth.RETURN_URL

    @Test fun stateIsFreshHex() {
        val a = DriveAuth.newState()
        assertTrue(Regex("^[0-9a-f]{32}$").matches(a))
        assertNotEquals(a, DriveAuth.newState())
    }

    @Test fun authUrlIsExact() {
        val u = DriveAuth.authUrl(st)
        assertTrue(u.startsWith("https://accounts.google.com/o/oauth2/v2/auth?client_id="))
        assertTrue(u.contains("&redirect_uri=https%3A%2F%2Fphotos.biruni-gis.com%2Fp%2Fdrive%2F&"))
        assertTrue(u.contains("&response_type=token&"))
        assertTrue(u.contains("&scope=https%3A%2F%2Fwww.googleapis.com%2Fauth%2Fdrive.file&"))
        assertTrue(u.contains("&state=$st&prompt=select_account"))
        assertFalse(u.contains("include_granted_scopes") || u.contains("login_hint"))
    }

    @Test fun goodToken() {
        val r = DriveAuth.accept(link(), "$ret#access_token=ya29.a-b_c~d&token_type=Bearer&expires_in=3599" +
            "&scope=https://www.googleapis.com/auth/drive.file&state=$st", now)
        assertTrue(r is DriveAuth.Result.Token)
        r as DriveAuth.Result.Token
        assertEquals("ya29.a-b_c~d", r.token)
        assertEquals(now + 3_599_000, r.expMs)
    }

    @Test fun scopeMayBeAbsentButNotWrong() {
        assertTrue(DriveAuth.accept(link(), "$ret#access_token=abc&state=$st", now) is DriveAuth.Result.Token)
        val r = DriveAuth.accept(link(), "$ret#access_token=abc&scope=https://www.googleapis.com/auth/drive&state=$st", now)
        assertEquals("scope", (r as DriveAuth.Result.Error).code)
    }

    @Test fun wrongStateIsIgnored() {
        assertNull(DriveAuth.accept(link(), "$ret#access_token=abc&state=ffffffffffffffffffffffffffffffff", now))
        assertNull(DriveAuth.accept(link(), "$ret#access_token=abc", now))
        assertNull(DriveAuth.accept(link(), "$ret#access_token=abc&state=XYZ", now))
    }

    @Test fun nothingPendingIsLost() {
        assertEquals("lost", (DriveAuth.accept(null, "$ret#access_token=abc&state=$st", now) as DriveAuth.Result.Error).code)
        assertEquals("lost", (DriveAuth.accept(null, ret, now) as DriveAuth.Result.Error).code)
    }

    @Test fun expiredAndDenied() {
        assertEquals("expired", (DriveAuth.accept(link(now - 1), "$ret#access_token=abc&state=$st", now)
            as DriveAuth.Result.Error).code)
        assertEquals("denied", (DriveAuth.accept(link(), "$ret#error=access_denied&state=$st", now)
            as DriveAuth.Result.Error).code)
        assertEquals("other", (DriveAuth.accept(link(), "$ret#error=server_error&state=$st", now)
            as DriveAuth.Result.Error).code)
    }

    @Test fun badTokensAndDuplicates() {
        assertEquals("other", (DriveAuth.accept(link(), "$ret#access_token=a%3Cb&state=$st", now) as DriveAuth.Result.Error).code)
        assertEquals("other", (DriveAuth.accept(link(), "$ret#access_token=" + "a".repeat(4097) + "&state=$st", now)
            as DriveAuth.Result.Error).code)
        assertNull(DriveAuth.accept(link(), "$ret#access_token=a&access_token=b&state=$st", now))   // refused whole
        assertNull(DriveAuth.params("$ret#a=1&a=2"))
    }

    @Test fun queryFormAndPlusKept() {
        val r = DriveAuth.accept(link(), "$ret?access_token=ab+c&state=$st", now)
        assertEquals("other", (r as DriveAuth.Result.Error).code)          // '+' kept, and '+' is not a token char
        assertEquals("ab+c", DriveAuth.params("$ret?x=ab+c")!!["x"])
        assertTrue(DriveAuth.accept(link(), "$ret?access_token=abc&state=$st", now) is DriveAuth.Result.Token)
    }

    @Test fun folderRules() {
        val ok = DriveAuth.accept(pick(), "$ret#folder=1AbC_def-123456&name=$folder&state=$st", now)
        assertTrue(ok is DriveAuth.Result.Folder)
        assertEquals("1AbC_def-123456", (ok as DriveAuth.Result.Folder).id)
        assertEquals("other", (DriveAuth.accept(pick(), "$ret#folder=1AbC_def-123456&name=biruni-photos-ffffffffffffffff&state=$st",
            now) as DriveAuth.Result.Error).code)
        assertEquals("other", (DriveAuth.accept(pick(), "$ret#folder=short&name=$folder&state=$st", now)
            as DriveAuth.Result.Error).code)
    }

    @Test fun pickCancel() {
        assertEquals("cancel", (DriveAuth.accept(pick(), "$ret#error=pick_cancel&state=$st", now) as DriveAuth.Result.Error).code)
    }

    @Test fun kindsAreNotInterchangeable() {
        assertEquals("other", (DriveAuth.accept(pick(), "$ret#access_token=abc&state=$st", now) as DriveAuth.Result.Error).code)
        assertEquals("other", (DriveAuth.accept(link(), "$ret#folder=1AbC_def-123456&name=$folder&state=$st", now)
            as DriveAuth.Result.Error).code)
    }

    @Test fun pickUrlChecksArgs() {
        val u = DriveAuth.pickUrl(st, folder, "abc.def", now + 1000, "ar")!!
        assertEquals("https://drive.biruni-gis.com/link/#app=1&st=$st&name=$folder&l=ar&t=abc.def&exp=${now + 1000}", u)
        assertNull(DriveAuth.pickUrl(st, "other-folder", "abc", now, "ar"))
        assertNull(DriveAuth.pickUrl(st, folder, "a<b", now, "ar"))
        assertTrue(DriveAuth.pickUrl(st, folder, "abc", now, "x\"y")!!.contains("&l=en&"))
    }

    @Test fun pendingSurvivesSaveRestore() {
        val p = DriveAuth.Pending.fromLine(pick().toLine())!!
        assertEquals(st, p.state); assertEquals(DriveAuth.KIND_PICK, p.kind); assertEquals(folder, p.name)
        assertNull(DriveAuth.Pending.fromLine("bad|link|1|"))
    }
}
