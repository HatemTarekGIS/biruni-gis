package com.biruni_gis.field

import java.net.URI

/** The only place the app's WebView may show: Biruni's phone page. Everything else opens in the browser. */
object Origins {
    const val HOST = "photos.biruni-gis.com"
    const val ORIGIN = "https://$HOST"
    const val HOME = "$ORIGIN/p/"

    /** True for https://photos.biruni-gis.com/p/... (no user info, no other port, no other scheme). */
    fun isPage(url: String?): Boolean {
        if (url == null || url.length > 8192) return false
        val u = try { URI(url) } catch (e: Exception) { return false }
        return u.scheme == "https" && u.host == HOST && u.rawUserInfo == null &&
            (u.port == -1 || u.port == 443) && (u.rawPath ?: "").startsWith("/p/")
    }

    /** Same origin as the page (its scripts, styles and fetches may load inside the WebView). */
    fun isOrigin(url: String?): Boolean {
        if (url == null) return false
        val u = try { URI(url) } catch (e: Exception) { return false }
        return u.scheme == "https" && u.host == HOST && u.rawUserInfo == null && (u.port == -1 || u.port == 443)
    }

    /** The link to open at start: the office's link the app was opened with, else the page (which restores the last one). */
    fun startUrl(intentUrl: String?): String = if (isPage(intentUrl)) intentUrl!! else HOME
}
