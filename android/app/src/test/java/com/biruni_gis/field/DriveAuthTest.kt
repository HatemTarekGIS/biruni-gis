package com.biruni_gis.field

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.fail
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

    @Test fun fakeLostIsIgnoredWithoutARecentFlow() {
        // an address that merely arrived (intent or launch link) and no flow of ours: nothing is shown to the page
        assertNull(DriveAuth.accept(null, "$ret#state=$st", now, lostOk = false))
        assertNull(DriveAuth.accept(null, "$ret#access_token=abc&state=$st", now, lostOk = false))
        assertNull(DriveAuth.accept(null, ret, now, lostOk = false))
        // a pending flow is unaffected by the switch
        assertTrue(DriveAuth.accept(link(), "$ret#access_token=abc&state=$st", now, lostOk = false) is DriveAuth.Result.Token)
        assertNull(DriveAuth.accept(link(), "$ret#access_token=abc&state=ffffffffffffffffffffffffffffffff", now, lostOk = false))
        // default stays "lost"
        assertEquals("lost", (DriveAuth.accept(null, "$ret#state=$st", now) as DriveAuth.Result.Error).code)
    }

    @Test fun lostIsAllowedOnlyForTrustedOrRecentFlows() {
        assertTrue(DriveAuth.lostAllowed(true, 0, now))                                       // the browser's own answer
        assertFalse(DriveAuth.lostAllowed(false, 0, now))                                     // no flow ever started
        assertTrue(DriveAuth.lostAllowed(false, now - 60_000, now))
        assertTrue(DriveAuth.lostAllowed(false, now - DriveAuth.TTL_MS, now))
        assertFalse(DriveAuth.lostAllowed(false, now - DriveAuth.TTL_MS - 1, now))            // older than 10 minutes
        assertFalse(DriveAuth.lostAllowed(false, now + 5_000, now))                           // a clock that went backwards
    }

    @Test fun theTokenIsNeverWrittenToSavedStateOrPrefs() {
        // the only thing saved across a process death is the pending line: state, kind, deadline, folder name
        val tok = "ya29.SECRET-token_value~1"
        val pick = DriveAuth.Pending(st, DriveAuth.KIND_PICK, now + 60_000, folder)
        for (p in listOf(link(), pick)) {
            val line = p.toLine()
            assertFalse(line.contains(tok))
            assertEquals(4, line.split("|").size)
            val back = DriveAuth.Pending.fromLine(line)!!
            assertEquals(p.state, back.state)
            assertEquals(p.kind, back.kind)
        }
        // a Pending has no field that could hold a token
        val names = DriveAuth.Pending::class.java.declaredFields.map { it.name.lowercase() }
        assertFalse(names.any { "token" in it || "access" in it })
        // a token that arrived is handed over as a result and nothing remembers it
        val r = DriveAuth.accept(link(), "$ret#access_token=$tok&state=$st", now) as DriveAuth.Result.Token
        assertEquals(tok, r.token)
        assertFalse(link().toLine().contains(r.token))
    }

    @Test fun noSourceFileStoresATokenInPrefsOrState() {
        // AND-F3: the Drive token lives in memory and in the message to the page only
        val root = listOf(java.io.File("src/main/java/com/biruni_gis/field"),
            java.io.File("app/src/main/java/com/biruni_gis/field")).firstOrNull { it.isDirectory }
        assertNotNull("sources not found from " + java.io.File(".").absolutePath, root)
        val files = root!!.listFiles { f -> f.name.endsWith(".kt") }!!
        assertTrue(files.size > 10)
        val store = Regex("""(putString|putStringSet|putExtra|putCharSequence|writeText|write\()""")
        for (f in files) {
            for ((i, line) in f.readLines().withIndex()) {
                if (line.trimStart().startsWith("//") || line.trimStart().startsWith("*")) continue
                if (store.containsMatchIn(line) && Regex("(?i)token|access").containsMatchIn(line)) {
                    fail("${f.name}:${i + 1} stores something token-like: $line")
                }
            }
        }
        // the Drive flow's only prefs value is one timestamp
        val main = java.io.File(root, "MainActivity.kt").readText()
        assertTrue(main.contains("putLong(\"flowAt\""))
        assertFalse(main.contains("putString(\"flow"))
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
