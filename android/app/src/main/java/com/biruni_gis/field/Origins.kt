package com.biruni_gis.field

import java.net.URI

/** The only place the app's WebView may show: Biruni's phone page. Everything else opens in the browser. */
object Origins {
    const val HOST = "photos.biruni-gis.com"
    const val ORIGIN = "https://$HOST"
    const val HOME = "$ORIGIN/p/"

    /** True for https://photos.biruni-gis.com/p/... (no user info, no other port, no other scheme). */
    fun isPage(url: String?): Boolean {
        val path = pathOf(url) ?: return false
        // the Google Drive return address carries a token in its fragment: never shown in the WebView (DriveAuth)
        return path.startsWith("/p/") && !path.startsWith("/p/drive")
    }

    /** https://photos.biruni-gis.com/p/drive/ exactly: where Google's sign-in and the Drive helper come back. */
    fun isDriveReturn(url: String?): Boolean = pathOf(url) == DriveAuth.RETURN_PATH

    private fun pathOf(url: String?): String? {
        if (url == null || url.length > 8192) return null
        val u = try { URI(url) } catch (e: Exception) { return null }
        if (u.scheme != "https" || u.host != HOST || u.rawUserInfo != null || !(u.port == -1 || u.port == 443)) return null
        return u.rawPath ?: ""
    }

    /** Same origin as the page (its scripts, styles and fetches may load inside the WebView). */
    fun isOrigin(url: String?): Boolean {
        if (url == null) return false
        val u = try { URI(url) } catch (e: Exception) { return false }
        return u.scheme == "https" && u.host == HOST && u.rawUserInfo == null && (u.port == -1 || u.port == 443)
    }

    /** The link to open at start: the office's link the app was opened with, else the page (which restores the last one). */
    fun startUrl(intentUrl: String?): String = if (isPage(intentUrl)) intentUrl!! else HOME

    /** Where a rebuilt WebView goes after its renderer died: the page it was showing (kept in memory only, its
     *  address carries the room key), else the launch link, else home. */
    fun reloadUrl(current: String?, launch: String?): String = if (isPage(current)) current!! else startUrl(launch)
}
