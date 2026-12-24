package com.biruni_gis.field

import android.content.Context
import org.json.JSONObject

/**
 * The room key and the office's keys for native sending, for the length of one shift. The settings are sealed with a
 * Keystore key of their own (it never leaves the Keystore) and kept in private preferences; the shift's end wipes both
 * the blob and the Keystore key. The preferences are in the "sharedpref" domain, which data_extraction_rules.xml keeps
 * out of cloud backup and device transfer (and allowBackup is off), so neither the blob nor anything else leaves the phone.
 * No exception or log line here carries any of the content.
 */
class KeyVault(private val ctx: Context, private val sealerOf: () -> Sealer = { KeystoreSealer(ALIAS) }) {
    private val prefs get() = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    @Synchronized
    fun save(cfg: SendConfig): Boolean = try {
        val blob = sealerOf().seal(cfg.toJson().toString().toByteArray(Charsets.UTF_8))
        prefs.edit().putString("v", NativeCrypto.b64u(blob)).commit()
    } catch (e: Exception) {
        false
    }

    /** The settings, or null when there are none or they cannot be opened (a wiped Keystore key, or a busy Keystore). They are checked again. */
    @Synchronized
    fun load(): SendConfig? {
        val raw = NativeCrypto.unb64u(prefs.getString("v", null)) ?: return null
        val plain = try { sealerOf().open(raw) } catch (e: KeyUnavailable) { null } ?: return null
        return try { SendConfig.parse(JSONObject(String(plain, Charsets.UTF_8))) } catch (e: Exception) { null }
    }

    /** The shift is over (or never had native sending): nothing of the settings stays. */
    @Synchronized
    fun wipe() {
        prefs.edit().clear().commit()
        KeystoreSealer.delete(ALIAS)       // a fresh Sealer is made for each use, so no old key handle outlives this
    }

    companion object {
        private const val PREFS = "sendvault"
        private const val ALIAS = "biruni-send-1"
    }
}

/** What native sending keeps besides the secrets: this phone's own epoch per room (kept with the queue, never the page's)
 *  and the relay quota's times. Nothing secret: random text and times. */
object SendMemo {
    private const val PREFS = "sendmemo"

    /** The epoch of this room's queue: random, made once, at most 20 rooms are remembered. */
    @Synchronized
    fun epoch(ctx: Context, rt: String): String {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        p.getString("e-$rt", null)?.takeIf { it.length in 6..64 }?.let { return it }
        val e = NativeCrypto.b64u(NativeCrypto.randomBytes(9))
        val ed = p.edit()
        val old = p.all.keys.filter { it.startsWith("e-") }
        if (old.size >= 20) for (k in old.take(old.size - 19)) ed.remove(k)
        ed.putString("e-$rt", e).apply()
        return e
    }

    @Synchronized
    fun quota(ctx: Context): String = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("q", "") ?: ""

    @Synchronized
    fun saveQuota(ctx: Context, v: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString("q", v.take(2000)).apply()
    }
}
