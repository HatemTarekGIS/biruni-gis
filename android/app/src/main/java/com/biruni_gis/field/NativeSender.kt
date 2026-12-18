package com.biruni_gis.field

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.os.PowerManager
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Sends the shift's queue to the office on its own, whatever the page is doing: one worker thread, one request at a time
 * (SenderCore decides what, where and when; the carriers do the network). A partial wake lock is held only while a
 * flush runs, with a timeout, so a stuck connection can never keep the phone awake.
 */
class NativeSender(ctx: Context, val core: SenderCore, private val onProgress: () -> Unit) {
    private val lock = ctx.getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "biruni:send").apply { setReferenceCounted(false) }
    private val pool = ThreadPoolExecutor(1, 1, 0L, TimeUnit.MILLISECONDS, ArrayBlockingQueue<Runnable>(4)) { r ->
        Thread(r, "biruni-send").apply { isDaemon = true }
    }
    private val pending = AtomicBoolean(false)
    @Volatile private var closed = false
    private val net: ConnectivityManager? = ctx.getSystemService(ConnectivityManager::class.java)

    /** A network came (after none, or another one): what waits goes at once, without waiting out an old pause. */
    private val netWatch = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            core.networkBack()
            kick()
        }
    }
    private val watching = try {
        net?.registerDefaultNetworkCallback(netWatch)
        net != null
    } catch (e: RuntimeException) {
        false                                // refused by the system: the timed retries still send
    }

    /** Something may be waiting: try to send it (many kicks in a row make one run). */
    fun kick() {
        if (closed || !pending.compareAndSet(false, true)) return
        lock.acquire(WAKE_MS)                // taken here, on the caller's thread, so the phone cannot fall asleep before the worker starts
        held()
        try {
            pool.execute {
                pending.set(false)
                try { pump(System.nanoTime() + WINDOW_MS * 1_000_000L) } finally { release() }
                onProgress()
            }
        } catch (e: RejectedExecutionException) {
            pending.set(false)
            release()
        }
    }

    /** The shift is over: send what waits for at most `maxMs`, then call `done` (on the worker thread). */
    fun finalFlush(maxMs: Long, done: () -> Unit) {
        if (closed) { done(); return }
        lock.acquire(maxMs + 10_000)
        held()
        try {
            pool.execute {
                try { pump(System.nanoTime() + maxMs * 1_000_000L) } finally { release() }
                try { done() } catch (e: Exception) {}
            }
        } catch (e: RejectedExecutionException) {
            release()
            done()
        }
    }

    private fun pump(endNanos: Long) {
        var rounds = 0
        while (!closed && rounds++ < MAX_ROUNDS && System.nanoTime() < endNanos) {
            when (core.flushOnce()) {
                SenderCore.Result.SENT -> TrackStats.flushes.incrementAndGet()
                SenderCore.Result.EMPTY -> return
                SenderCore.Result.FAILED -> { TrackStats.flushes.incrementAndGet(); return }
                SenderCore.Result.WAIT -> {
                    val now = core.now()
                    val at = core.nextAttemptAt(now) ?: return
                    val wait = at - now
                    if (wait > SenderCore.MIN_GAP_MS + 1000 || System.nanoTime() + wait * 1_000_000L >= endNanos) return
                    try { Thread.sleep(wait.coerceAtLeast(50)) } catch (e: InterruptedException) { return }
                }
            }
        }
    }

    private var heldAt = 0L

    /** The lock is held from now (for the battery log's wake-lock seconds); a second acquire while held starts nothing new. */
    @Synchronized private fun held() { if (heldAt == 0L) heldAt = android.os.SystemClock.elapsedRealtime() }

    private fun release() {
        try { if (lock.isHeld) lock.release() } catch (e: Exception) {}
        synchronized(this) {
            if (heldAt != 0L) { TrackStats.wlMs.addAndGet(android.os.SystemClock.elapsedRealtime() - heldAt); heldAt = 0L }
        }
    }

    fun close() {
        closed = true
        if (watching) try { net?.unregisterNetworkCallback(netWatch) } catch (e: RuntimeException) {}
        pool.shutdown()
        release()
    }

    companion object {
        const val WINDOW_MS = 140_000L
        const val WAKE_MS = 150_000L
        const val MAX_ROUNDS = 100
    }
}
