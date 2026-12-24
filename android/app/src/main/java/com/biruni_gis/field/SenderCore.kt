package com.biruni_gis.field

import org.json.JSONObject

/** One way to reach the office: the tunnel's POST or the relay's WebSocket (a Bluetooth carrier could be a third). */
interface Carrier {
    /**
     * Sends `sealed` and offers every answer string to `accept`, which returns true when it was the awaited
     * acknowledgement (the carrier then stops waiting). Returns false on any transport failure (never throws a
     * secret into a message). Answers over 256 KB are dropped.
     */
    fun exchange(sealed: String, accept: (String) -> Boolean): Boolean

    /** False when the last exchange never left the phone (no network): it then costs nothing of the relay's quota. */
    val reached: Boolean get() = true
}

/** 5 s, doubling to 10 min, with a little jitter. */
class Backoff(private val rnd: java.util.Random) {
    var fails = 0
        private set
    @Volatile var until = 0L
        private set

    fun onFail(now: Long) {
        fails++
        val base = minOf(MAX_MS, BASE_MS shl minOf(fails - 1, 10))
        until = now + minOf(MAX_MS, (base * (1.0 + 0.25 * rnd.nextDouble())).toLong())
    }

    fun reset() { fails = 0; until = 0 }

    companion object {
        const val BASE_MS = 5_000L
        const val MAX_MS = 300_000L
    }
}

/** The relay is only a fallback: at most 24 connections a day, at least 10 minutes apart (kept across restarts). */
class RelayQuota(saved: String = "") {
    private val times = ArrayList<Long>()

    init {
        for (p in saved.split(',')) p.toLongOrNull()?.takeIf { it > 0 }?.let { times.add(it) }
        times.sort()
    }

    private fun prune(now: Long) { times.removeAll { now - it >= DAY_MS || it > now + 60_000L } }     // a time in the future is a clock gone wrong: forgotten

    @Synchronized fun allowed(now: Long): Boolean = nextAt(now) <= now

    /** When the next connection is allowed (now or earlier = allowed). */
    @Synchronized fun nextAt(now: Long): Long {
        prune(now)
        val gap = (times.lastOrNull() ?: Long.MIN_VALUE / 2) + MIN_GAP_MS
        val day = if (times.size >= MAX_PER_DAY) times[times.size - MAX_PER_DAY] + DAY_MS else Long.MIN_VALUE / 2
        return maxOf(gap, day)
    }

    @Synchronized fun record(now: Long) { prune(now); times.add(now) }

    @Synchronized fun dump(): String = times.joinToString(",")

    companion object {
        const val MAX_PER_DAY = 24
        const val MIN_GAP_MS = 10 * 60_000L
        const val DAY_MS = 86_400_000L
    }
}

/**
 * The decisions of native sending without Android or a network (tested on the JVM with fake carriers): what goes into
 * an envelope, which route, the back-off, the relay's daily quota, and what an acknowledgement may do. The thread,
 * the wake lock and the sockets are NativeSender's and the carriers'.
 */
class SenderCore(
    private val store: RowStore,
    private val rt: String,
    config: SendConfig,
    private val epoch: String,
    private val tunnel: (String) -> Carrier?,
    private val relay: () -> Carrier?,
    private val clock: () -> Long,          // monotonic ms: gaps, back-off, nonce ages (a wall-clock jump cannot stall or flood it)
    private val wall: () -> Long,           // wall ms: the envelope's time stamp and the relay quota's day
    private val rnd: java.util.Random = java.security.SecureRandom(),
    private val quota: RelayQuota = RelayQuota(),
    private val onTunnelName: (String) -> Unit = {},
    private val onQuota: (String) -> Unit = {},
) {
    enum class Result { SENT, EMPTY, WAIT, FAILED }
    private enum class Route { TUNNEL, RELAY }

    @Volatile var cfg: SendConfig = config
        private set
    private val guard = AckGuard(config.pin, config.dev, epoch)
    private val backoff = Backoff(rnd)
    private val nonces = LinkedHashMap<String, Long>()
    private var highSent = 0L
    private var minGapUntil = 0L
    @Volatile private var tunnelFails = 0
    @Volatile private var tunnelRetryAt = 0L
    private var clockOffset = 0L
    /** Monotonic ms of the last verified acknowledgement (0 = never), and the same moment on the wall clock. */
    @Volatile var okAt = 0L
        private set
    @Volatile var okWall = 0L
        private set
    @Volatile private var watchedUntil = 0L
    @Volatile var lastRoute = ""
        private set

    fun now(): Long = clock()

    /** A verified acknowledgement in the last 10 minutes, or nothing waits: the page need not relay the queue itself. */
    fun healthy(now: Long): Boolean = (okAt > 0 && now - okAt in 0..HEALTHY_MS) || store.count(rt) == 0L

    /** The office looks at the vehicle map live (valid 5 minutes from the acknowledgement that said so). */
    fun watched(now: Long): Boolean = now < watchedUntil

    /** The page knows a newer tunnel name or other recipients. */
    fun update(tun: String?, to: List<String>?) {
        val c = cfg
        val newTun = tun ?: c.tun
        if (newTun != c.tun) { tunnelFails = 0; tunnelRetryAt = 0 }
        cfg = c.copy(tun = newTun, to = to ?: c.to)
    }

    /** The phone has internet again: no pause of the time without it is waited out. */
    fun networkBack() {
        backoff.reset()
        tunnelFails = 0
        tunnelRetryAt = 0
    }

    private fun pick(now: Long): Route? {
        if (now < minGapUntil || now < backoff.until) return null
        val c = cfg
        if (c.tun.isNotEmpty() && (tunnelFails < 3 || now >= tunnelRetryAt)) return Route.TUNNEL
        if (c.own.isNotEmpty() && quota.allowed(wall())) return Route.RELAY
        return null
    }

    /** When something may be sent again (monotonic ms), for an alarm: null = no route exists at all (wait for the page's news). */
    fun nextAttemptAt(now: Long): Long? {
        val c = cfg
        val base = maxOf(now, minGapUntil, backoff.until)
        val opts = ArrayList<Long>()
        if (c.tun.isNotEmpty()) opts.add(if (tunnelFails < 3) base else maxOf(base, tunnelRetryAt))
        if (c.own.isNotEmpty()) opts.add(maxOf(base, now + (quota.nextAt(wall()) - wall())))
        return opts.minOrNull()
    }

    /** One attempt: the oldest rows (up to 60, at most 90,000 characters sealed), one carrier, one verified answer. */
    fun flushOnce(): Result {
        val now = clock()
        val rows = store.drain(rt, 0, MAX_ITEMS)
        if (rows.isEmpty()) {
            // rows wait that cannot be opened now (the Keystore): a pause like after a failed send, never "all sent"
            if (store.count(rt) == 0L) return Result.EMPTY
            if (now >= backoff.until) backoff.onFail(now)
            return Result.FAILED
        }
        val route = pick(now) ?: return Result.WAIT
        val c = cfg
        val carrier = (if (route == Route.TUNNEL) tunnel(c.tun) else relay())
        minGapUntil = now + MIN_GAP_MS
        if (carrier == null) return fail(now, route)
        val nonce = NativeCrypto.b64u(NativeCrypto.randomBytes(9))
        val sk = clockOffset
        val sealed = build(c, rows, store.count(rt), nonce, wall() + sk, sk) ?: return fail(now, route)
        nonces[nonce] = now
        while (nonces.size > 16) nonces.remove(nonces.keys.first())
        highSent = maxOf(highSent, sealed.second)
        lastRoute = if (route == Route.TUNNEL) "tunnel" else "relay"
        var acked = false
        var clockFix = false
        val transport = try {
            carrier.exchange(sealed.first) { reply -> handle(reply).also { r -> if (r == 1) acked = true else if (r == 2) clockFix = true } != 0 }
        } catch (e: Exception) {
            false
        }
        if (route == Route.RELAY && carrier.reached) { quota.record(wall()); onQuota(quota.dump()) }
        if (acked) {
            backoff.reset()
            if (route == Route.TUNNEL) tunnelFails = 0
            return Result.SENT
        }
        if (transport && clockFix) return Result.FAILED     // the next try carries the corrected time; no back-off for that
        return fail(now, route)
    }

    private fun fail(now: Long, route: Route): Result {
        backoff.onFail(now)
        if (route == Route.TUNNEL) {
            tunnelFails++
            if (tunnelFails >= 3) tunnelRetryAt = now + TUNNEL_RETRY_MS
        }
        return Result.FAILED
    }

    /** 0 = not the awaited answer, 1 = an acknowledgement (applied), 2 = a clock correction (applied). */
    private fun handle(reply: String): Int {
        val o = NativeCrypto.openRoom(cfg.key, reply) ?: return 0
        val now = clock()
        return when (val v = guard.check(o, highSent, HashMap(nonces), now, wall())) {
            is AckGuard.Verdict.Ack -> {
                store.ack(rt, v.upto)
                okAt = now
                okWall = wall()
                v.watched?.let { watchedUntil = if (it) now + WATCH_MS else 0L }
                val th = v.tunnel
                if (th != null && th != cfg.tun) {
                    cfg = cfg.copy(tun = th)
                    tunnelFails = 0
                    tunnelRetryAt = 0
                    onTunnelName(th)
                }
                1
            }
            is AckGuard.Verdict.Clock -> { clockOffset = v.offsetMs; 2 }
            else -> 0
        }
    }

    /** The envelope with as many of the rows as fit (60 items, 90,000 characters). second = the highest row id in it. */
    private fun build(c: SendConfig, rows: List<FixQueue.Row>, waiting: Long, nonce: String, ts: Long, sk: Long): Pair<String, Long>? {
        var n = minOf(rows.size, MAX_ITEMS)
        while (n >= 1) {
            val items = rows.subList(0, n).map { it.i to item(c, it) }
            val s = try {
                NativeCrypto.lpos(c.key, c.to, c.dev, epoch, rows[0].i, waiting, items, nonce, ts, sk)
            } catch (e: Exception) {
                return null
            }
            if (s.length <= MAX_CHARS) return s to rows[n - 1].i
            n /= 2
        }
        return null
    }

    private fun item(c: SendConfig, r: FixQueue.Row): JSONObject {
        val o = JSONObject(r.body.toString())
        o.put("id", c.dev).put("name", c.who)
        if (c.sk.isNotEmpty()) o.put("sk", c.sk)
        o.put("sh", r.sh).put("src", "app")
        return o
    }

    companion object {
        const val MAX_ITEMS = 60
        const val MAX_CHARS = 90_000
        const val MIN_GAP_MS = 5_000L
        const val HEALTHY_MS = 10 * 60_000L
        const val WATCH_MS = 5 * 60_000L
        const val TUNNEL_RETRY_MS = 10 * 60_000L
    }
}
