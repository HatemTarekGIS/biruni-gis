const TOPIC_RE = /^biruni[0-9a-f]{40}$/;
const FRAME_RE = /^[A-Za-z0-9_-]{24,90000}$/;
const MAX_ROOMS = 2000;
const MAX_ROOM_SOCKETS = 64;
const REPLAY_WINDOW_MS = 60000;
const REPLAY_MAX = 8;
const REPLAY_ROOM_BYTES = 262144;      // replay kept for one room
const REPLAY_HUB_BYTES = 25165824;     // replay kept for the whole hub (24 MB); the oldest goes first
const RATE_PER_SEC = 5;
const BURST = 20;
const MAX_FRAME_LEN = 90000;
const ROOM_BLOCK_MS = 600000;
const HOUR_MS = 3600000;
const DAY_MS = 86400000;

// Per network (the caller gives a keyed, daily code, never the address itself)
const IP_MAX_SOCKETS = 48;
const IP_MAX_NEW_ROOMS_PER_HOUR = 30;
const IP_DAY_SHARE = 16;               // one network may use at most 1/16 of the day budget
const MAX_IPS = 20000;
// Budget kept for rooms that already exist: new rooms are refused from this share of the day budget on
const NEW_ROOM_RESERVE = 0.85;
// One socket inside a room may use at most half of the room's hourly share (and never less than this many)
const SOCKET_HOUR_MIN = 300;
// A room's hourly share grows with its sockets: one share per 4 sockets, at most 8 shares
const ROOM_SCALE_MAX = 8;
const PRUNE_STEP = 20;                 // rooms looked at per call

export class Hub {
  constructor({ roomPerHour = 0, dayBudget = 0 } = {}) {
    this.rooms = new Map();
    this.sockets = new Map();
    this.roomPerHour = Number(roomPerHour) || 0;
    this.dayBudget = Number(dayBudget) || 0;
    this.day = null;
    this.dayCount = 0;
    this.ips = new Map();
    this.fifo = [];                    // every replay message, oldest first (dead ones are skipped)
    this.fifoHead = 0;
    this.replayBytes = 0;
    this.replayCount = 0;              // live messages in the fifo; the rest are dead entries without their text
    this.dirty = false;                // the owner should write snapshot() to storage
    this._pruneIt = null;
  }

  // An address becomes a network name: IPv4 as it is, IPv6 cut to its /64. '' when it cannot be read.
  static maskIp(raw) {
    let s = String(raw || '').trim().toLowerCase();
    if (!s) return '';
    const pct = s.indexOf('%');
    if (pct >= 0) s = s.slice(0, pct);
    if (s.indexOf(':') < 0) {
      return /^\d{1,3}(\.\d{1,3}){3}$/.test(s) && s.split('.').every((n) => Number(n) <= 255) ? s : '';
    }
    const colon = s.lastIndexOf(':');
    if (s.indexOf('.', colon) >= 0) {
      const v4 = s.slice(colon + 1);
      if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(v4)) return '';
      const p = v4.split('.').map(Number);
      if (p.some((n) => n > 255)) return '';
      s = s.slice(0, colon + 1) + ((p[0] << 8) | p[1]).toString(16) + ':' + ((p[2] << 8) | p[3]).toString(16);
    }
    let groups;
    const dbl = s.indexOf('::');
    if (dbl >= 0) {
      if (s.indexOf('::', dbl + 1) >= 0) return '';
      const head = s.slice(0, dbl) ? s.slice(0, dbl).split(':') : [];
      const tail = s.slice(dbl + 2) ? s.slice(dbl + 2).split(':') : [];
      const fill = 8 - head.length - tail.length;
      if (fill < 1) return '';
      groups = head.concat(new Array(fill).fill('0'), tail);
    } else {
      groups = s.split(':');
    }
    if (groups.length !== 8 || !groups.every((g) => /^[0-9a-f]{1,4}$/.test(g))) return '';
    const n = groups.map((g) => parseInt(g, 16));
    if (n.slice(0, 5).every((x) => x === 0) && n[5] === 0xffff) {
      return [n[6] >> 8, n[6] & 255, n[7] >> 8, n[7] & 255].join('.');   // IPv4 inside IPv6
    }
    return 'v6:' + groups.slice(0, 4).map((g) => g.padStart(4, '0')).join(':');
  }

  // The few numbers that must outlive a hibernation of the owner: the day's count and the blocked rooms.
  snapshot() {
    const blocked = {};
    for (const [topic, room] of this.rooms) {
      if (room.blockedUntil) blocked[topic] = room.blockedUntil;
    }
    return { day: this.day, dayCount: this.dayCount, blocked };
  }

  restore(obj, now = Date.now()) {
    if (!obj || typeof obj !== 'object') return false;
    if (Number.isInteger(obj.day) && obj.day >= 0) {
      this.day = obj.day;
      const c = Math.floor(Number(obj.dayCount));
      this.dayCount = Number.isFinite(c) && c > 0 ? c : 0;
    }
    const blocked = obj.blocked && typeof obj.blocked === 'object' ? Object.entries(obj.blocked) : [];
    for (const [topic, until] of blocked.slice(0, MAX_ROOMS)) {
      const u = Number(until);
      if (!TOPIC_RE.test(topic) || !Number.isFinite(u) || u <= now) continue;
      let room = this.rooms.get(topic);
      if (!room) {
        room = this._newRoom(now);
        this.rooms.set(topic, room);
      }
      room.blockedUntil = u;
    }
    return true;
  }

  _newRoom(now) {
    return { sockets: new Set(), msgs: [], bytes: 0, tokens: this.roomPerHour, maxScale: 1, lastRefill: now, blockedUntil: 0 };
  }

  _syncDay(now) {
    const d = Math.floor(now / DAY_MS);
    if (d !== this.day) {
      if (this.day !== null) this.dirty = true;
      this.day = d;
      this.dayCount = 0;
      for (const [key, e] of this.ips) {
        e.msgs = 0;
        if (e.sockets === 0) this.ips.delete(key);
      }
    }
  }

  _ipEntry(key, now) {
    let e = this.ips.get(key);
    if (!e) {
      if (this.ips.size >= MAX_IPS) {
        for (const [k, x] of this.ips) {
          if (x.sockets === 0) this.ips.delete(k);
          if (this.ips.size < MAX_IPS) break;
        }
      }
      e = { sockets: 0, roomsStart: now, rooms: 0, msgs: 0 };
      this.ips.set(key, e);
    }
    return e;
  }

  // The fifo keeps a dead entry until it is compacted, so the entry lets go of its text (up to 90 KB) and its room here:
  // otherwise the memory in use would be many times the counted bytes.
  _dropMsg(m) {
    if (m.dead) return;
    const len = m.text.length;
    const room = m.room;
    m.dead = true;
    m.text = '';
    m.room = null;
    this.replayBytes -= len;
    this.replayCount -= 1;
    const i = room.msgs.indexOf(m);
    if (i >= 0) room.msgs.splice(i, 1);
    room.bytes -= len;
  }

  _expire(room, now) {
    for (const m of room.msgs.slice()) {
      if (now - m.ts > REPLAY_WINDOW_MS) this._dropMsg(m);
    }
  }

  // The hub-wide replay budget: the oldest message of any room goes first.
  _evict() {
    while (this.replayBytes > REPLAY_HUB_BYTES && this.fifoHead < this.fifo.length) {
      this._dropMsg(this.fifo[this.fifoHead]);
      this.fifoHead += 1;
    }
    this._compactFifo();
  }

  _compactFifo() {
    while (this.fifoHead < this.fifo.length && this.fifo[this.fifoHead].dead) this.fifoHead += 1;
    // dead entries behind a live head count too: the queue is never longer than twice the live messages plus 1024
    if (this.fifo.length > 2 * this.replayCount + 1024) {
      this.fifo = this.fifo.filter((m) => !m.dead);
      this.fifoHead = 0;
    }
  }

  _prune(now) {
    for (const [topic, room] of this.rooms) {
      this._pruneRoom(topic, room, now);
    }
    this._compactFifo();
  }

  _pruneRoom(topic, room, now) {
    this._expire(room, now);
    if (room.blockedUntil && now >= room.blockedUntil) {
      room.blockedUntil = 0;
    }
    if (room.sockets.size === 0 && room.msgs.length === 0 && !room.blockedUntil) {
      this.rooms.delete(topic);
    }
  }

  // A little housekeeping on every call (at most PRUNE_STEP rooms, round robin), so nothing needs a timer.
  _pruneSome(now) {
    if (!this._pruneIt) this._pruneIt = this.rooms.entries();
    for (let i = 0; i < PRUNE_STEP; i++) {
      const step = this._pruneIt.next();
      if (step.done) {
        this._pruneIt = null;
        break;
      }
      this._pruneRoom(step.value[0], step.value[1], now);
    }
    this._compactFifo();
  }

  // ip: the caller's keyed network code ('' = unknown: the per-network rules are off).
  // restore: true when a socket that survived a hibernation is entered again (no limits, nothing counted as new).
  join(id, topic, now = Date.now(), ip = '', restore = false) {
    if (typeof topic !== 'string' || !TOPIC_RE.test(topic)) {
      return { close: 1008 };
    }
    this._syncDay(now);
    if (!restore && this.dayBudget > 0 && this.dayCount >= this.dayBudget) {
      return { close: 1013 };
    }
    if (this.sockets.has(id)) {
      this.leave(id);
    }
    this._pruneSome(now);
    let room = this.rooms.get(topic);
    if (!restore && room && room.blockedUntil > now) {
      return { close: 1013 };
    }
    if (room && room.blockedUntil && now >= room.blockedUntil) {
      room.blockedUntil = 0;
    }
    const net = ip ? this._ipEntry(ip, now) : null;
    if (!restore && net && net.sockets >= IP_MAX_SOCKETS) {
      return { close: 1013 };
    }
    if (!room) {
      if (!restore) {
        if (this.dayBudget > 0 && this.dayCount >= NEW_ROOM_RESERVE * this.dayBudget) {
          return { close: 1013 };
        }
        if (net) {
          if (now - net.roomsStart >= HOUR_MS || now < net.roomsStart) {
            net.roomsStart = now;
            net.rooms = 0;
          }
          if (net.rooms >= IP_MAX_NEW_ROOMS_PER_HOUR) {
            return { close: 1013 };
          }
        }
        if (this.rooms.size >= MAX_ROOMS) {
          this._prune(now);
          if (this.rooms.size >= MAX_ROOMS) {
            return { close: 1013 };
          }
        }
      }
      if (net && !restore) net.rooms += 1;
      room = this._newRoom(now);
      this.rooms.set(topic, room);
    }
    if (!room.sockets.has(id) && room.sockets.size >= MAX_ROOM_SOCKETS) {
      return { close: 1013 };
    }
    room.sockets.add(id);
    const hourCap = this.roomPerHour > 0 ? Math.max(SOCKET_HOUR_MIN, this.roomPerHour / 2) : 0;
    this.sockets.set(id, { topic, tokens: BURST, lastRefill: now, ip: net ? ip : '', hTokens: hourCap, hRefill: now });
    if (net) net.sockets += 1;
    this._expire(room, now);
    return { to: [], replay: room.msgs.map((m) => m.text) };
  }

  message(id, text, now = Date.now()) {
    const sock = this.sockets.get(id);
    if (!sock) {
      return { close: 1008 };
    }
    if (typeof text !== 'string') {
      return { close: 1008 };
    }
    if (text.length > MAX_FRAME_LEN) {
      return { close: 1009 };
    }
    if (!FRAME_RE.test(text)) {
      return { close: 1008 };
    }
    this._syncDay(now);
    if (this.dayBudget > 0 && this.dayCount >= this.dayBudget) {
      return { close: 1013 };
    }
    const room = this.rooms.get(sock.topic);
    if (!room) {
      return { close: 1008 };
    }
    if (room.blockedUntil > now) {
      return { close: 1013 };
    }
    if (room.blockedUntil && now >= room.blockedUntil) {
      room.blockedUntil = 0;
    }
    this._pruneSome(now);
    const net = sock.ip ? this.ips.get(sock.ip) : null;
    if (net && this.dayBudget > 0 && net.msgs >= Math.ceil(this.dayBudget / IP_DAY_SHARE)) {
      return { close: 1013 };
    }
    const elapsed = Math.max(0, now - sock.lastRefill);
    sock.tokens = Math.min(BURST, sock.tokens + (elapsed * RATE_PER_SEC) / 1000);
    sock.lastRefill = now;
    if (sock.tokens < 1) {
      return { close: 1013 };
    }
    if (this.roomPerHour > 0) {
      // this socket's own share of the hour: when it is used up only this socket is closed
      const hourCap = Math.max(SOCKET_HOUR_MIN, this.roomPerHour / 2);
      const hElapsed = Math.max(0, now - sock.hRefill);
      sock.hTokens = Math.min(hourCap, sock.hTokens + (hElapsed * hourCap) / HOUR_MS);
      sock.hRefill = now;
      if (sock.hTokens < 1) {
        return { close: 1013 };
      }
      const scale = Math.min(ROOM_SCALE_MAX, Math.max(1, Math.ceil(room.sockets.size / 4)));
      if (scale > room.maxScale) {
        // a bigger team gets its bigger share at once, once per size reached (leaving and rejoining gives nothing)
        room.tokens += this.roomPerHour * (scale - room.maxScale);
        room.maxScale = scale;
      }
      const roomCap = this.roomPerHour * scale;
      const rElapsed = Math.max(0, now - room.lastRefill);
      room.tokens = Math.min(roomCap, room.tokens + (rElapsed * roomCap) / HOUR_MS);
      room.lastRefill = now;
      if (room.tokens < 1) {
        room.blockedUntil = now + ROOM_BLOCK_MS;
        this.dirty = true;
        return { close: 1013 };
      }
      room.tokens -= 1;
      sock.hTokens -= 1;
    }
    sock.tokens -= 1;
    if (this.dayBudget > 0) {
      this.dayCount += 1;
      if (this.dayCount % 256 === 0) this.dirty = true;
    }
    if (net) net.msgs += 1;

    this._expire(room, now);
    const m = { text, ts: now, room, dead: false };
    room.msgs.push(m);
    room.bytes += text.length;
    this.fifo.push(m);
    this.replayBytes += text.length;
    this.replayCount += 1;
    while (room.msgs.length > REPLAY_MAX || room.bytes > REPLAY_ROOM_BYTES) {
      this._dropMsg(room.msgs[0]);
    }
    this._evict();
    const to = [];
    for (const sid of room.sockets) {
      if (sid !== id) {
        to.push(sid);
      }
    }
    return { to, replay: [] };
  }

  leave(id) {
    const sock = this.sockets.get(id);
    if (!sock) {
      return { to: [], replay: [] };
    }
    this.sockets.delete(id);
    const net = sock.ip ? this.ips.get(sock.ip) : null;
    if (net && net.sockets > 0) net.sockets -= 1;
    const room = this.rooms.get(sock.topic);
    if (room) {
      room.sockets.delete(id);
      if (room.sockets.size === 0 && room.msgs.length === 0 && !room.blockedUntil) {
        this.rooms.delete(sock.topic);
      }
    }
    return { to: [], replay: [] };
  }
}
