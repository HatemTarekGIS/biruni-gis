package com.biruni_gis.field

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Seals each queued item at rest. The key never leaves the phone's Keystore and cannot be exported or backed up. */
interface Sealer {
    fun seal(plain: ByteArray): ByteArray
    fun open(blob: ByteArray): ByteArray?
}

class KeystoreSealer(private val alias: String = ALIAS) : Sealer {
    private val key: SecretKey by lazy { loadOrMake() }

    private fun loadOrMake(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(alias, null) as? SecretKey)?.let { return it }
        val g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        g.init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build())
        return g.generateKey()
    }

    override fun seal(plain: ByteArray): ByteArray {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, key)
        val iv = c.iv
        return byteArrayOf(iv.size.toByte()) + iv + c.doFinal(plain)
    }

    override fun open(blob: ByteArray): ByteArray? = try {
        val n = blob[0].toInt()
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, blob, 1, n))
        c.doFinal(blob, 1 + n, blob.size - 1 - n)
    } catch (e: Exception) {
        null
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
