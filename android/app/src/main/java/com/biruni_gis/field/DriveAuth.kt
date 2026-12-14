package com.biruni_gis.field

import java.net.URLDecoder
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom

/**
 * Linking the field member's Google Drive from inside the app.
 *
 * Google refuses its sign-in inside an embedded WebView, so the app opens it in the browser (an Auth Tab, else a
 * Custom Tab) with Google's OAuth 2.0 implicit flow. Google sends the browser back to
 * https://photos.biruni-gis.com/p/drive/#access_token=...&state=... ; the Auth Tab returns that address to the app,
 * or Android hands it over as a verified App Link, or the small page there offers a "Return to Biruni" button.
 * The office folder is chosen the same way on the Drive helper page (Google's Picker cannot run in the WebView),
 * which comes back as /p/drive/#folder=<id>&name=<name>&state=... .
 *
 * Every flow carries a fresh random state kept only in the app; an answer is taken only when its state matches,
 * once, within TTL_MS. A forged address (another app, a stale link) cannot inject a token or a folder, and cannot
 * cancel a real flow either: a mismatch is ignored. Pure JVM code (no android.*) so it is unit tested; it never logs.
 */
object DriveAuth {
    const val CLIENT_ID = "890626226614-mcaetshbj40i1ffpfrg9l42d50dhl1c4.apps.googleusercontent.com"
    const val SCOPE = "https://www.googleapis.com/auth/drive.file"
    const val RETURN_PATH = "/p/drive/"
    const val RETURN_URL = Origins.ORIGIN + RETURN_PATH
    const val HELPER = "https://drive.biruni-gis.com/link/"
    const val TTL_MS = 600_000L
    const val KIND_LINK = "link"
    const val KIND_PICK = "pick"

    private val HEX32 = Regex("^[0-9a-f]{32}$")
    private val TOKEN = Regex("^[A-Za-z0-9._~-]{1,4096}$")
    private val FOLDER_ID = Regex("^[\\w-]{10,128}$")
    private val FOLDER_NAME = Regex("^biruni-photos-[0-9a-f]{16}$")
    private val LANG = Regex("^[a-z]{2}(_[A-Z]{2})?$")
    private val rnd = SecureRandom()

    class Pending(val state: String, val kind: String, val until: Long, val name: String) {
        fun toLine(): String = listOf(state, kind, until.toString(), name).joinToString("|")
        companion object {
            fun fromLine(s: String?): Pending? {
                val p = s?.split("|") ?: return null
                if (p.size != 4 || !HEX32.matches(p[0]) || (p[1] != KIND_LINK && p[1] != KIND_PICK)) return null
                val until = p[2].toLongOrNull() ?: return null
                return Pending(p[0], p[1], until, p[3])
            }
        }
    }

    sealed class Result {
        class Token(val token: String, val expMs: Long) : Result()
        class Folder(val id: String, val name: String) : Result()
        class Error(val code: String) : Result()
    }

    fun newState(): String {
        val b = ByteArray(16)
        rnd.nextBytes(b)
        return b.joinToString("") { "%02x".format(it) }
    }

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

    fun authUrl(state: String): String =
        "https://accounts.google.com/o/oauth2/v2/auth?client_id=" + enc(CLIENT_ID) +
            "&redirect_uri=" + enc(RETURN_URL) + "&response_type=token&scope=" + enc(SCOPE) +
            "&state=" + state + "&prompt=select_account"

    fun validFolderName(name: String?) = name != null && FOLDER_NAME.matches(name)
    fun validToken(token: String?) = token != null && TOKEN.matches(token)

    /** The Drive helper page in app mode, which opens Google's Picker with the token it is given. null = bad args. */
    fun pickUrl(state: String, name: String, token: String, exp: Long, lang: String): String? {
        if (!HEX32.matches(state) || !validFolderName(name) || !validToken(token) || exp <= 0) return null
        val l = if (LANG.matches(lang)) lang else "en"
        return HELPER + "#app=1&st=" + state + "&name=" + name + "&l=" + l + "&t=" + token + "&exp=" + exp
    }

    /** The parameters of a return address: its fragment, else its query. Duplicates or oversize refuse it all. */
    fun params(url: String?): Map<String, String>? {
        if (url == null || url.length > 8192) return null
        val hash = url.indexOf('#')
        val raw = if (hash >= 0) url.substring(hash + 1) else {
            val q = url.indexOf('?')
            if (q < 0) return null
            url.substring(q + 1)
        }
        if (raw.isEmpty()) return null
        val out = HashMap<String, String>()
        for (part in raw.split("&")) {
            if (part.isEmpty()) continue
            val eq = part.indexOf('=')
            if (eq <= 0) return null
            val k = part.substring(0, eq)
            // '+' stays '+': tokens may hold it and Google never form-encodes the fragment
            val v = try { URLDecoder.decode(part.substring(eq + 1).replace("+", "%2B"), "UTF-8") } catch (e: Exception) {
                return null
            }
            if (out.containsKey(k)) return null
            out[k] = v
        }
        return out
    }

    fun sameState(a: String, b: String): Boolean =
        MessageDigest.isEqual(a.toByteArray(Charsets.US_ASCII), b.toByteArray(Charsets.US_ASCII))

    /**
     * Whether "lost" (an answer came but no flow is waiting) may be reported to the page. The browser's own result
     * (trusted: it came back through onActivityResult) always may; an address that merely arrived as an intent or a
     * launch link may only when a flow was started in the last TTL_MS (flowStartedAt, 0 = none). Otherwise any link
     * or app could make the page show a fake "Drive link lost" error.
     */
    fun lostAllowed(trusted: Boolean, flowStartedAt: Long, now: Long): Boolean =
        trusted || (flowStartedAt > 0 && now >= flowStartedAt && now - flowStartedAt <= TTL_MS)

    /**
     * What a return address means for the pending flow. null = not ours (no or wrong state): ignore it and keep the
     * flow. The caller ends the flow on any non-null result. lostOk: see lostAllowed; false = no pending flow means
     * ignore (null) instead of "lost".
     */
    fun accept(p: Pending?, url: String?, now: Long, lostOk: Boolean = true): Result? {
        val lost = if (lostOk) Result.Error("lost") else null
        val m = params(url) ?: return if (p == null) lost else null
        val st = m["state"] ?: return null
        if (!HEX32.matches(st)) return null
        if (p == null) return lost
        if (!sameState(st, p.state)) return null
        if (now > p.until) return Result.Error("expired")
        m["error"]?.let { return Result.Error(when (it) { "access_denied" -> "denied"; "pick_cancel" -> "cancel"; else -> "other" }) }
        return when (p.kind) {
            KIND_LINK -> {
                val tok = m["access_token"] ?: return Result.Error("other")
                if (m.containsKey("folder") || !validToken(tok)) return Result.Error("other")
                val scope = m["scope"]
                if (scope != null && !scope.split(" ").contains(SCOPE)) return Result.Error("scope")
                val secs = m["expires_in"]?.toLongOrNull()?.coerceIn(60, 3600) ?: 3600
                Result.Token(tok, now + secs * 1000)
            }
            else -> {
                val id = m["folder"] ?: return Result.Error("other")
                if (m.containsKey("access_token") || !FOLDER_ID.matches(id)) return Result.Error("other")
                if (m["name"] != p.name) return Result.Error("other")
                Result.Folder(id, p.name)
            }
        }
    }
}
