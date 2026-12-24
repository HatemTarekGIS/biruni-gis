package com.biruni_gis.field

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyStore
import javax.crypto.AEADBadTagException
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** The Keystore cannot give or use its key now (busy, restarting, or the key is not found): it says nothing about the blob. */
open class KeyUnavailable(cause: Throwable? = null) : Exception("keystore", cause)

/** The Keystore answered that there is no such key. */
class KeyMissing : KeyUnavailable()

/** Seals each queued item at rest. The key never leaves the phone's Keystore and cannot be exported or backed up. */
interface Sealer {
    /** create: a key that is not there may be made. Throws KeyUnavailable (KeyMissing when it is not there and may not be made). */
    fun seal(plain: ByteArray, create: Boolean = true): ByteArray

    /** null = this key did not seal it, or it is damaged. Throws KeyUnavailable when that cannot be told now. Never makes a key. */
    fun open(blob: ByteArray): ByteArray?
}

class KeystoreSealer(private val alias: String = ALIAS) : Sealer {
    @Volatile private var key: SecretKey? = null

    private fun stored(): SecretKey? {
        key?.let { return it }
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        return (ks.getKey(alias, null) as? SecretKey)?.also { key = it }
    }

    private fun make(): SecretKey {
        val g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        g.init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build())
        return g.generateKey().also { key = it }
    }

    /** Runs one Keystore step; a failure forgets the key handle, so the next step asks the Keystore for it again. */
    private fun <T> step(run: () -> T): T = try {
        run()
    } catch (e: KeyUnavailable) {
        throw e
    } catch (e: AEADBadTagException) {
        throw e
    } catch (e: Exception) {
        key = null
        throw KeyUnavailable(e)
    }

    override fun seal(plain: ByteArray, create: Boolean): ByteArray = step {
        val k = stored() ?: if (create) make() else throw KeyMissing()
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, k)
        val iv = c.iv
        byteArrayOf(iv.size.toByte()) + iv + c.doFinal(plain)
    }

    override fun open(blob: ByteArray): ByteArray? {
        val n = if (blob.isEmpty()) return null else blob[0].toInt()
        if (n !in 12..16 || blob.size < 1 + n + 16) return null          // not a blob of ours
        return try {
            step {
                val k = stored() ?: throw KeyMissing()
                val c = Cipher.getInstance("AES/GCM/NoPadding")
                c.init(Cipher.DECRYPT_MODE, k, GCMParameterSpec(128, blob, 1, n))
                c.doFinal(blob, 1 + n, blob.size - 1 - n)
            }
        } catch (e: AEADBadTagException) {
            null
        }
    }

    companion object {
        private const val ALIAS = "biruni-queue-1"

        /** Removes a key from the Keystore (the send settings' key goes with the shift). */
        fun delete(alias: String) {
            try {
                KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(alias)
            } catch (e: Exception) {
                // nothing to delete, or the Keystore is busy: the sealed blob is already gone
            }
        }
    }
}
