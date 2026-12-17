package com.biruni_gis.field

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.OutputStream
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FileXferTest {
    private fun b(s: String) = s.toByteArray(Charsets.ISO_8859_1)
    private fun frame(x: Int, seq: Int, payload: ByteArray): ByteArray {
        val h = byteArrayOf(0x42, 0x46, 0x43, 0x31,
            (x ushr 24).toByte(), (x ushr 16).toByte(), (x ushr 8).toByte(), x.toByte(),
            (seq ushr 24).toByte(), (seq ushr 16).toByte(), (seq ushr 8).toByte(), seq.toByte())
        return h + payload
    }
    private fun b64u(a: ByteArray) = java.util.Base64.getUrlEncoder().withoutPadding().encodeToString(a)

    // the same vectors as tests/test_phone_native.py computes in Python
    private val vec1 = "f191db04b526f1e7a178d5da326687c0b27b531fbabde4f555ca7fdd6a239964"      // "abc", "def"
    private val vec2 = "ef08354f50eeb55c80b6a24373530f8421e68b451867311663b649f29be2075d"      // 0..255, ff x5, "z"

    @Test fun cleanNameKeepsOnlyTheBaseNameAndTheTwoExtensions() {
        assertEquals("biruni-20261214.bfx", FileXfer.cleanName("biruni-20261214.bfx"))
        assertEquals("biruni-rescue-a1_b2.jpg", FileXfer.cleanName("biruni-rescue-a1_b2.jpg"))
        assertEquals("x.bfx", FileXfer.cleanName("../../etc/x.bfx"))
        assertEquals("x.bfx", FileXfer.cleanName("..\\..\\x.bfx"))
        assertEquals("x.bfx", FileXfer.cleanName("/sdcard/x.bfx"))
        assertEquals("A.jpg", FileXfer.cleanName("A.JPG"))                      // the extension's case is folded
    }

    @Test fun cleanNameRefusesTheRest() {
        assertNull(FileXfer.cleanName(""))
        assertNull(FileXfer.cleanName("x.bfx.exe"))
        assertNull(FileXfer.cleanName("x.exe"))
        assertNull(FileXfer.cleanName("x"))
        assertNull(FileXfer.cleanName(".."))
        assertNull(FileXfer.cleanName("a/.."))
        assertNull(FileXfer.cleanName(".bfx"))
        assertNull(FileXfer.cleanName("__.bfx"))                      // nothing but separators before the dot
        assertNull(FileXfer.cleanName("x.bfx/"))                      // a folder, not a file
        assertNull(FileXfer.cleanName("x.png"))
    }

    @Test fun cleanNameArabicAndLength() {
        assertNull(FileXfer.cleanName("نسخة.bfx"))                     // no letter or digit of its own is left
        assertEquals("____-1.bfx", FileXfer.cleanName("نسخة-1.bfx"))
        assertEquals("a_b_c.bfx", FileXfer.cleanName("a b\u0000c.bfx"))
        val ok = "a".repeat(FileXfer.MAX_NAME - 4) + ".bfx"
        assertEquals(ok, FileXfer.cleanName(ok))
        assertNull(FileXfer.cleanName("a".repeat(FileXfer.MAX_NAME - 3) + ".bfx"))
    }

    @Test fun mimeAndLimits() {
        assertEquals("image/jpeg", FileXfer.mimeOf("a.jpg"))
        assertEquals("Biruni-photo-log_2026-12-01_2026-12-17.xlsx", FileXfer.cleanName("Biruni-photo-log_2026-12-01_2026-12-17.xlsx"))
        assertEquals("a.xlsx", FileXfer.cleanName("a.XLSX"))
        assertNull(FileXfer.cleanName("a.xlsm"))                      // no macros
        assertNull(FileXfer.cleanName("a.xlsx.apk"))
        assertEquals("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", FileXfer.mimeOf("a.xlsx"))
        assertEquals("application/octet-stream", FileXfer.mimeOf("a.bfx"))
        assertEquals(FileXfer.CHUNK_BIN, FileXfer.chunkFor(true))
        assertEquals(FileXfer.CHUNK_B64, FileXfer.chunkFor(false))
        assertTrue(FileXfer.need(1000) > 2000)
        assertTrue(FileXfer.need(10_000_000) >= 20_000_000)
        assertFalse(FileXfer.stale(1000, 1000 + FileXfer.IDLE_MS))
        assertTrue(FileXfer.stale(1000, 1001 + FileXfer.IDLE_MS))
        assertFalse(FileXfer.stale(5000, 1000))                       // a clock that went back is not stale
        // a base64 message of the biggest chunk fits the cap for fileChunk (the key names and quotes add about 80)
        assertTrue((FileXfer.CHUNK_B64 + 2) / 3 * 4 + 120 < FileXfer.MAX_B64_MSG)
    }

    @Test fun spaceNeededAtTheEndIsTheKeptCopyOnly() {
        // begin needs the cache copy and the kept copy; at the end the cache copy exists, so only the kept one is left
        val size = 10L * 1024 * 1024
        assertEquals(size * 2 + 8L * 1024 * 1024, FileXfer.need(size))
        assertEquals(size + 8L * 1024 * 1024, SaveQuota.needAtEnd(size))
        assertTrue(SaveQuota.needAtEnd(size) < FileXfer.need(size))
    }

    @Test fun parseFrame() {
        val f = FileXfer.parseFrame(frame(0x01020304, 7, b("hello")))!!
        assertEquals(0x01020304, f.x)
        assertEquals(7, f.seq)
        assertEquals(FileXfer.HEADER, f.off)
        assertNull(FileXfer.parseFrame(ByteArray(0)))
        assertNull(FileXfer.parseFrame(frame(1, 0, ByteArray(0))))                       // header only
        assertNull(FileXfer.parseFrame(frame(1, 0, b("x")).copyOf(11)))                   // short header
        val bad = frame(1, 0, b("x")); bad[3] = 0x32
        assertNull(FileXfer.parseFrame(bad))                                              // bad magic
        assertNull(FileXfer.parseFrame(frame(1, 0, ByteArray(FileXfer.CHUNK_BIN + 1))))   // oversize
        assertNotNull(FileXfer.parseFrame(frame(1, 0, ByteArray(FileXfer.CHUNK_BIN))))
        assertNull(FileXfer.parseFrame(frame(0, 0, b("x"))))                              // x is never 0
        assertNull(FileXfer.parseFrame(frame(-1, 0, b("x"))))                             // top bit set
        assertNull(FileXfer.parseFrame(frame(1, -1, b("x"))))
    }

    @Test fun decodeBase64Url() {
        val raw = byteArrayOf(0xfb.toByte(), 0xff.toByte(), 0xfe.toByte(), 1, 2)         // gives - and _ in url-safe base64
        assertArrayEquals(raw, FileXfer.decode(b64u(raw)))
        assertArrayEquals(raw, FileXfer.decode(java.util.Base64.getUrlEncoder().encodeToString(raw)))   // padded is fine too
        assertNull(FileXfer.decode("a+b/"))                                               // the standard alphabet is not
        assertNull(FileXfer.decode("!!!!"))
    }

    private fun run(chunks: List<ByteArray>, size: Long = chunks.sumOf { it.size }.toLong()): Pair<FileXfer.Assembler, ByteArrayOutputStream> {
        val out = ByteArrayOutputStream()
        val a = FileXfer.Assembler(size, out)
        chunks.forEachIndexed { i, c -> assertNull(a.add(i, c, 0, c.size)) }
        return a to out
    }

    @Test fun chainVectors() {
        val (a, out) = run(listOf(b("abc"), b("def")))
        assertNull(a.finish(vec1))
        assertEquals("abcdef", out.toString("ISO-8859-1"))
        assertEquals(6L, a.got)
        val c = listOf(ByteArray(256) { it.toByte() }, ByteArray(5) { 0xff.toByte() }, b("z"))
        assertNull(run(c).first.finish(vec2))
        assertNull(run(c).first.finish(vec2.uppercase()))
        assertEquals("sum", run(c).first.finish(vec1))
    }

    @Test fun chunkBoundariesCountInTheChain() {
        assertEquals("sum", run(listOf(b("abcd"), b("ef"))).first.finish(vec1))         // same bytes, other split
        assertEquals("sum", run(listOf(b("abcdef"))).first.finish(vec1))
    }

    @Test fun outOfOrderDuplicateAndMissingChunks() {
        val out = ByteArrayOutputStream()
        val a = FileXfer.Assembler(6, out)
        assertEquals("seq", a.add(1, b("def"), 0, 3))        // out of order: nothing was taken
        assertEquals(0, out.size())
        assertNull(a.add(0, b("abc"), 0, 3))
        assertEquals("seq", a.add(0, b("abc"), 0, 3))        // a duplicate
        assertEquals("seq", a.add(2, b("def"), 0, 3))        // one is missing
        assertEquals("size", a.finish(vec1))                 // only 3 of 6 bytes
        assertNull(a.add(1, b("def"), 0, 3))                 // the refusals changed nothing
        assertNull(a.finish(vec1))
        assertEquals("abcdef", out.toString("ISO-8859-1"))
    }

    @Test fun overflowAndEmptyChunks() {
        val out = ByteArrayOutputStream()
        val a = FileXfer.Assembler(4, out)
        assertNull(a.add(0, b("abc"), 0, 3))
        assertEquals("size", a.add(1, b("de"), 0, 2))        // more than declared
        assertEquals("size", a.add(1, b("d"), 0, 0))         // empty
        assertEquals("size", a.add(1, b("d"), 0, 5))         // longer than the array
        assertEquals("size", a.add(1, b("d"), -1, 1))
        assertEquals(3L, a.got)
        assertNull(a.add(1, b("d"), 0, 1))
        assertEquals("sum", a.finish("00".repeat(32)))
    }

    @Test fun writeFailureIsReported() {
        val a = FileXfer.Assembler(3, object : OutputStream() {
            override fun write(b: Int) { throw IOException("full") }
            override fun write(b: ByteArray, off: Int, len: Int) { throw IOException("full") }
        })
        assertEquals("io", a.add(0, b("abc"), 0, 3))
        assertEquals(0L, a.got)
    }

    @Test fun binaryAndBase64PathsGiveTheSameFileAndSum() {
        val data = ByteArray(300_000) { (it * 31 + 7).toByte() }
        val parts = data.toList().chunked(100_000).map { it.toByteArray() }
        val viaFrames = ByteArrayOutputStream()
        val viaText = ByteArrayOutputStream()
        val fa = FileXfer.Assembler(data.size.toLong(), viaFrames)
        val ta = FileXfer.Assembler(data.size.toLong(), viaText)
        parts.forEachIndexed { i, p ->
            val fr = FileXfer.parseFrame(frame(99, i, p))!!
            val bytes = frame(99, i, p)
            assertNull(fa.add(fr.seq, bytes, fr.off, bytes.size - fr.off))
            val d = FileXfer.decode(b64u(p))!!
            assertNull(ta.add(i, d, 0, d.size))
        }
        assertArrayEquals(data, viaFrames.toByteArray())
        assertArrayEquals(viaFrames.toByteArray(), viaText.toByteArray())
        var c = ByteArray(32)
        for (p in parts) {
            val md = java.security.MessageDigest.getInstance("SHA-256")
            md.update(c); md.update(java.security.MessageDigest.getInstance("SHA-256").digest(p))
            c = md.digest()
        }
        val sum = FileXfer.hex(c)
        assertNull(fa.finish(sum))
        assertNull(ta.finish(sum))
    }
}
