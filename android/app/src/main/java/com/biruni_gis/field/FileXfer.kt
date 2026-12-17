package com.biruni_gis.field

import java.io.IOException
import java.io.OutputStream
import java.security.MessageDigest

/**
 * The rules of the page's file transfer (cap "file1"), with nothing from Android in it so they run in plain unit tests.
 * The page sends a sealed backup (.bfx), a rescued photo (.jpg) or the photo log as Excel (.xlsx, cap "xlsx1") in numbered chunks; the app checks every chunk, chains
 * their hashes and only then keeps the file. Chain: c0 = 32 zero bytes, c(i+1) = SHA-256(c(i) || SHA-256(chunk i)),
 * the page's sum is hex(c(n)). A chunk that is missing, repeated, out of order, or a file of another size never matches.
 */
object FileXfer {
    const val MAX_FILE = 256L * 1024 * 1024
    const val MAX_FILES = 16
    const val CHUNK_BIN = 1 shl 20          // one binary frame carries up to 1 MiB
    const val CHUNK_B64 = 192 * 1024        // raw bytes per base64 message (about 256 K characters)
    const val MAX_B64_MSG = 300_000         // characters; the cap for a fileChunk message only (the others stay at 64,000)
    const val IDLE_MS = 30_000L             // an open transfer with no chunk for this long may be replaced
    const val KEEP_MS = 15 * 60_000L        // the cache copy of a transfer is kept this long, then deleted
    const val MAX_NAME = 80
    const val HEADER = 12                   // "BFC1" + x (u32, big endian) + seq (u32, big endian)
    private const val SPARE = 8L * 1024 * 1024
    private val MAGIC = byteArrayOf(0x42, 0x46, 0x43, 0x31)    // "BFC1"
    private val ZERO = ByteArray(32)

    /** A name that is safe to keep: the last path part, only [A-Za-z0-9._-] (anything else becomes _), at most 80
     *  characters, ending in .bfx, .jpg or .xlsx, with at least one letter or digit before the dot. null = refused. */
    fun cleanName(raw: String): String? {
        val base = raw.substringAfterLast('/').substringAfterLast('\\')
        if (base.isEmpty() || base.length > MAX_NAME) return null
        val name = buildString(base.length) {
            for (c in base) append(if (c in 'A'..'Z' || c in 'a'..'z' || c in '0'..'9' || c == '.' || c == '_' || c == '-') c else '_')
        }
        val ext = when {
            name.endsWith(".bfx", ignoreCase = true) -> ".bfx"
            name.endsWith(".jpg", ignoreCase = true) -> ".jpg"
            name.endsWith(".xlsx", ignoreCase = true) -> ".xlsx"
            else -> return null
        }
        val stem = name.dropLast(ext.length)
        if (stem.none { it in 'A'..'Z' || it in 'a'..'z' || it in '0'..'9' }) return null
        return stem + ext.lowercase()
    }

    fun mimeOf(name: String): String = when {
        name.endsWith(".jpg", ignoreCase = true) -> "image/jpeg"
        name.endsWith(".xlsx", ignoreCase = true) -> "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else -> "application/octet-stream"
    }

    /** Raw bytes the page may send in one chunk. */
    fun chunkFor(bin: Boolean): Int = if (bin) CHUNK_BIN else CHUNK_B64

    /** Free space the phone needs for a file of this size: its cache copy, its copy in Downloads, and some spare. */
    fun need(size: Long): Long = size * 2 + SPARE

    /** An open transfer that has not heard from the page for IDLE_MS. */
    fun stale(lastAt: Long, now: Long): Boolean = now - lastAt > IDLE_MS

    /** A decoded binary frame: the payload is bytes[off until bytes.size]. */
    class Frame(val x: Int, val seq: Int, val off: Int)

    fun parseFrame(bytes: ByteArray): Frame? {
        if (bytes.size <= HEADER || bytes.size > HEADER + CHUNK_BIN) return null
        for (i in 0 until 4) if (bytes[i] != MAGIC[i]) return null
        val x = u32(bytes, 4)
        val seq = u32(bytes, 8)
        if (x <= 0 || seq < 0) return null      // 31-bit numbers only; a set top bit reads negative here
        return Frame(x, seq, HEADER)
    }

    private fun u32(b: ByteArray, at: Int): Int =
        ((b[at].toInt() and 0xff) shl 24) or ((b[at + 1].toInt() and 0xff) shl 16) or
            ((b[at + 2].toInt() and 0xff) shl 8) or (b[at + 3].toInt() and 0xff)

    /** The chunk of a base64 message (URL-safe, padding optional); null if it is not base64. */
    fun decode(b64: String): ByteArray? = try {
        java.util.Base64.getUrlDecoder().decode(b64)
    } catch (e: IllegalArgumentException) {
        null
    }

    fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it.toInt() and 0xff) }

    /** Takes the chunks of one file in order, writes them to out and keeps the hash chain. */
    class Assembler(private val size: Long, private val out: OutputStream) {
        private var chain = ZERO
        private var next = 0
        var got = 0L
            private set

        /** null = taken. "seq": not the chunk expected next (out of order, repeated or missing) · "size": empty, or
         *  more bytes than the file declared · "io": the phone could not write it. Nothing changes on a refusal. */
        fun add(seq: Int, bytes: ByteArray, off: Int, len: Int): String? {
            if (seq != next) return "seq"
            if (len <= 0 || off < 0 || off + len > bytes.size || got + len > size) return "size"
            try { out.write(bytes, off, len) } catch (e: IOException) { return "io" }
            val sha = MessageDigest.getInstance("SHA-256")
            sha.update(bytes, off, len)
            val h = MessageDigest.getInstance("SHA-256")
            h.update(chain)
            h.update(sha.digest())
            chain = h.digest()
            next++
            got += len
            return null
        }

        /** null = whole and as the page said. "size": fewer bytes than declared · "sum": the chain differs · "io". */
        fun finish(sumHex: String): String? {
            if (got != size) return "size"
            try { out.flush() } catch (e: IOException) { return "io" }
            return if (sumHex.equals(hex(chain), ignoreCase = true)) null else "sum"
        }
    }
}
