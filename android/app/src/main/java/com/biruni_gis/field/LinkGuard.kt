package com.biruni_gis.field

import org.json.JSONArray

/**
 * What the app does with a Biruni link that arrives while it is already open (a tap on a QR or a message, or another
 * app's intent), without Android in it so it runs in plain unit tests. A link can carry another project's room, relay
 * and computer key, so the app never swaps the page under the worker silently:
 *   FORWARD: the open page said hello with cap "link1": it gets {ev:"link", url} and asks the worker itself
 *   ASK:     an older page: the app asks first (Stay is the default), and loads the link only on Open
 *   LOAD:    no page is open (nothing to leave): the link opens as a cold start does
 *   IGNORE:  not a link to the page (Origins.isPage)
 */
object LinkGuard {
    enum class Action { IGNORE, FORWARD, ASK, LOAD }

    const val CAP = "link1"
    private const val MAX_CAPS = 32
    private const val MAX_CAP_LEN = 32

    /** pageOpen: a Biruni page is showing. pageCaps: what the page's hello said (null = no hello yet, or an old page). */
    fun decide(url: String?, pageOpen: Boolean, pageCaps: Set<String>?): Action = when {
        !Origins.isPage(url) -> Action.IGNORE
        !pageOpen -> Action.LOAD
        pageCaps != null && CAP in pageCaps -> Action.FORWARD
        else -> Action.ASK
    }

    /** The caps of a page's hello. An absent or malformed list is an old page: no caps. Unknown names are kept. */
    fun parseCaps(a: JSONArray?): Set<String> {
        if (a == null) return emptySet()
        val out = LinkedHashSet<String>()
        for (i in 0 until minOf(a.length(), MAX_CAPS)) {
            val s = a.opt(i) as? String ?: continue
            if (s.isNotEmpty() && s.length <= MAX_CAP_LEN) out.add(s)
        }
        return out
    }
}
