"""Tests for the Cloudflare Worker Biruni relay (relay/hub.js, worker.js, wrangler.toml, deploy_relay.ps1).

Run:  engine\\bin\\python-qgis.bat tests\\test_relay_worker.py
"""
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
RELAY = os.path.join(ROOT, "relay")
DEPLOY_PS1 = os.path.join(ROOT, "scripts", "deploy_relay.ps1")
NODE = shutil.which("node") or next(
    (p for p in (r"C:\Program Files\nodejs\node.exe", r"C:\Program Files (x86)\nodejs\node.exe") if os.path.isfile(p)),
    "node",
)
POWERSHELL = shutil.which("powershell") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- 1. node tests on relay/hub.js ---------------------------------------------------------------
NODE_SCRIPT = r"""
import assert from 'node:assert/strict';
import { Hub } from './hub.js';

const T1 = 'biruni' + '0'.repeat(40);
const T2 = 'biruni' + 'a'.repeat(40);
const FRAME = 'A'.repeat(32);

// Invalid topic -> 1008
{
  const h = new Hub();
  assert.deepEqual(h.join('s1', 'bad', 1000), { close: 1008 });
  assert.deepEqual(h.join('s1', 'biruni' + '0'.repeat(39), 1000), { close: 1008 });
  assert.deepEqual(h.join('s1', 'biruni' + 'g'.repeat(40), 1000), { close: 1008 });
}

// No echo to sender, fan-out to peers
{
  const h = new Hub();
  assert.deepEqual(h.join('s1', T1, 1000), { to: [], replay: [] });
  assert.deepEqual(h.join('s2', T1, 1000), { to: [], replay: [] });
  assert.deepEqual(h.join('s3', T1, 1000), { to: [], replay: [] });
  const r = h.message('s1', FRAME, 1010);
  assert.deepEqual(r.to.sort(), ['s2', 's3']);
  assert.equal(r.to.includes('s1'), false);
}

// Replay of last 60 s, capped at 8, older than 60 s dropped
{
  const h = new Hub();
  h.join('s1', T1, 1000);
  h.message('s1', 'OldFrame' + 'B'.repeat(24), 1000);
  for (let i = 0; i < 25; i++) {
    const f = 'Msg_' + String(i).padStart(2, '0') + '_' + 'C'.repeat(24);
    assert.equal(h.message('s1', f, 50000 + i * 200).close, undefined);
  }
  const j = h.join('s2', T1, 70000);
  assert.equal(j.replay.length, 8);
  assert.equal(j.replay[0].startsWith('Msg_17_'), true);
  assert.equal(j.replay[7].startsWith('Msg_24_'), true);
  // After >60s past all messages, replay is empty
  const j2 = h.join('s3', T1, 140000);
  assert.deepEqual(j2.replay, []);
}

// Close codes 1008 (bad frame) and 1009 (>90000)
{
  const h = new Hub();
  h.join('s1', T1, 1000);
  assert.deepEqual(h.message('s1', 'short', 1000), { close: 1008 });
  assert.deepEqual(h.message('s1', 'A'.repeat(23), 1000), { close: 1008 });
  assert.deepEqual(h.message('s1', 'bad/chars+here===' + 'A'.repeat(20), 1000), { close: 1008 });
  assert.deepEqual(h.message('s1', 12345, 1000), { close: 1008 });
  assert.deepEqual(h.message('s1', 'A'.repeat(90001), 1000), { close: 1009 });
  assert.equal(h.message('s1', 'A'.repeat(90000), 1000).close, undefined);
}

// Rate limit: 5/s, burst 20 -> 1013
{
  const h = new Hub();
  h.join('s1', T1, 1000);
  for (let i = 0; i < 20; i++) {
    assert.equal(h.message('s1', FRAME, 1000).close, undefined);
  }
  assert.deepEqual(h.message('s1', FRAME, 1000), { close: 1013 });
  // After 200 ms, 1 token refilled
  assert.equal(h.message('s1', FRAME, 1200).close, undefined);
}

// Room cap: 64 sockets -> 65th closes 1013; leave frees slot
{
  const h = new Hub();
  for (let i = 0; i < 64; i++) {
    assert.equal(h.join('u' + i, T1, 1000).close, undefined);
  }
  assert.deepEqual(h.join('u64', T1, 1000), { close: 1013 });
  h.leave('u0');
  assert.equal(h.join('u64', T1, 1000).close, undefined);
}

// 2000 rooms cap -> 2001st closes 1013
{
  const h = new Hub();
  for (let i = 0; i < 2000; i++) {
    const topic = 'biruni' + i.toString(16).padStart(40, '0');
    assert.equal(h.join('r' + i, topic, 1000).close, undefined);
  }
  assert.deepEqual(h.join('extra', T2, 1000), { close: 1013 });
}

// roomPerHour = 600, a team of 4 (one share): about 600 messages pass, then the room is blocked for 10 minutes
{
  const h = new Hub({ roomPerHour: 600 });
  for (let s = 0; s < 4; s++) {
    assert.equal(h.join('rs' + s, T1, 1000).close, undefined);
  }
  let ok = 0;
  let t = 1000;
  let res;
  do {
    res = h.message('rs' + (ok % 4), FRAME, t);
    if (res.close === undefined) ok += 1;
    t += 50;
  } while (res.close === undefined && ok < 700);
  assert.deepEqual(res, { close: 1013 });
  assert.equal(ok >= 600 && ok <= 610, true, 'accepted ' + ok);
  assert.deepEqual(h.join('lateJoin', T1, t + 300000), { close: 1013 });
  assert.equal(h.snapshot().blocked[T1] > 0, true);
  assert.equal(h.dirty, true);
  // After 10 minutes the room unblocks and refilled tokens allow joining and sending
  assert.equal(h.join('afterBlock', T1, t + 600000).close, undefined);
  assert.equal(h.message('afterBlock', FRAME, t + 600000).close, undefined);
}

// roomPerHour = 600: 1 token is back after 6 s (without triggering the 10-min block)
{
  const h = new Hub({ roomPerHour: 600 });
  h.join('t0', T1, 1000);
  h.join('t1', T1, 1000);
  const room = h.rooms.get(T1);
  room.tokens = 0;
  room.lastRefill = 1000;
  assert.equal(h.message('t0', FRAME, 7000).close, undefined);
  assert.deepEqual(h.message('t1', FRAME, 7000), { close: 1013 });
  assert.equal(h.rooms.get(T1).blockedUntil > 0, true);
}

// The room's share grows with its sockets: 8 sockets (two shares) send 700 messages with no block, once
{
  const h = new Hub({ roomPerHour: 600 });
  for (let s = 0; s < 8; s++) {
    assert.equal(h.join('g' + s, T1, 1000).close, undefined);
  }
  for (let i = 0; i < 700; i++) {
    assert.equal(h.message('g' + (i % 8), FRAME, 1000 + i * 50).close, undefined);
  }
  // leaving and joining again gives no second grant
  for (let s = 4; s < 8; s++) h.leave('g' + s);
  h.message('g0', FRAME, 40000);
  for (let s = 4; s < 8; s++) h.join('g' + s, T1, 40001);
  h.message('g0', FRAME, 40100);
  assert.equal(h.rooms.get(T1).maxScale, 2);
  assert.equal(h.rooms.get(T1).tokens < 1200, true);
}

// One flooding socket is closed alone: the room is not blocked and the others carry on
{
  const h = new Hub({ roomPerHour: 600 });
  h.join('flood', T1, 1000);
  h.join('calm', T1, 1000);
  let ok = 0;
  let t = 1000;
  let res;
  do {
    res = h.message('flood', FRAME, t);
    if (res.close === undefined) ok += 1;
    t += 200;
  } while (res.close === undefined && ok < 700);
  assert.deepEqual(res, { close: 1013 });
  assert.equal(ok >= 300 && ok <= 310, true, 'accepted ' + ok);
  assert.equal(h.rooms.get(T1).blockedUntil, 0);
  assert.equal(h.message('calm', FRAME, t).close, undefined);
  assert.equal(h.join('late', T1, t).close, undefined);
}

// Default Hub() has no room or day budget
{
  const h = new Hub();
  for (let s = 0; s < 35; s++) {
    assert.equal(h.join('d' + s, T1, 1000).close, undefined);
  }
  for (let i = 0; i < 650; i++) {
    const sid = 'd' + Math.floor(i / 20);
    assert.equal(h.message(sid, FRAME, 1000).close, undefined);
  }
}

// dayBudget closes messages and joins with 1013 and resets on the next UTC day
{
  const h = new Hub({ dayBudget: 5 });
  const day0 = Date.UTC(2026, 10, 18, 23, 59, 0);
  const day1 = Date.UTC(2026, 10, 19, 0, 0, 1);
  assert.equal(h.join('u1', T1, day0).close, undefined);
  for (let i = 0; i < 5; i++) {
    assert.equal(h.message('u1', FRAME, day0 + i).close, undefined);
  }
  assert.deepEqual(h.message('u1', FRAME, day0 + 10), { close: 1013 });
  assert.deepEqual(h.join('u2', T2, day0 + 20), { close: 1013 });
  assert.equal(h.join('u2', T2, day1).close, undefined);
  assert.equal(h.message('u2', FRAME, day1).close, undefined);
}

// Per-network rules: join and message without an ip are unchanged (every test above); with one:
// at most 48 open sockets
{
  const h = new Hub();
  for (let i = 0; i < 48; i++) {
    assert.equal(h.join('a' + i, T1, 1000, 'netA').close, undefined);
  }
  assert.deepEqual(h.join('a48', T2, 1000, 'netA'), { close: 1013 });
  assert.equal(h.join('b0', T2, 1000, 'netB').close, undefined);
  h.leave('a0');
  assert.equal(h.join('a48', T1, 1000, 'netA').close, undefined);
  // the same id joining again does not count twice
  assert.equal(h.join('a48', T1, 1001, 'netA').close, undefined);
  assert.equal(h.ips.get('netA').sockets, 48);
}

// at most 30 new rooms an hour; joining an existing room is free; the window then opens again
{
  const h = new Hub();
  const topic = (i) => 'biruni' + (i + 100).toString(16).padStart(40, '0');
  for (let i = 0; i < 30; i++) {
    assert.equal(h.join('n' + i, topic(i), 1000, 'netC').close, undefined);
  }
  assert.deepEqual(h.join('n30', topic(30), 2000, 'netC'), { close: 1013 });
  assert.equal(h.join('n31', topic(0), 2000, 'netC').close, undefined);   // existing room
  assert.equal(h.join('o0', topic(30), 2000, 'netD').close, undefined);   // another network
  assert.equal(h.join('n32', topic(31), 1000 + 3600000 + 1, 'netC').close, undefined);
}

// a network may send at most 1/16 of the day's budget
{
  const h = new Hub({ dayBudget: 1600 });
  h.join('p', T1, 1000, 'netE');
  h.join('q', T1, 1000, 'netF');
  h.join('r', T1, 1000);
  let t = 1000;
  for (let i = 0; i < 100; i++) {
    t += 250;
    assert.equal(h.message('p', FRAME, t).close, undefined, 'msg ' + i);
  }
  t += 250;
  assert.deepEqual(h.message('p', FRAME, t), { close: 1013 });
  assert.equal(h.message('q', FRAME, t).close, undefined);   // another network
  assert.equal(h.message('r', FRAME, t).close, undefined);   // no network known: no per-network rule
  assert.equal(h.dayCount, 102);
}

// replay is bounded by bytes: 256 KB a room, oldest first
{
  const h = new Hub();
  const BIG = (i) => String(i).padStart(4, '0') + 'A'.repeat(89996);
  h.join('w', T1, 1000);
  for (let i = 0; i < 5; i++) {
    assert.equal(h.message('w', BIG(i), 1000 + i * 250).close, undefined);
  }
  const j = h.join('w2', T1, 3000);
  assert.equal(j.replay.length, 2);
  assert.equal(j.replay[0].startsWith('0003'), true);
  assert.equal(j.replay[1].startsWith('0004'), true);
  assert.equal(h.replayBytes, 180000);
}

// 80 rooms x 20 frames x 90 KB stay under 24 MB; 400 rooms stay under it too and the oldest rooms lose their replay first
{
  const h = new Hub();
  const sum = () => [...h.rooms.values()].reduce((n, r) => n + r.msgs.reduce((m, x) => m + x.text.length, 0), 0);
  const topic = (i) => 'biruni' + (i + 5000).toString(16).padStart(40, '0');
  for (let r = 0; r < 80; r++) {
    h.join('x' + r, topic(r), 1000 + r);
    for (let k = 0; k < 20; k++) {
      assert.equal(h.message('x' + r, String(k).padStart(2, '0') + 'B'.repeat(89998), 1000 + r).close, undefined);
    }
  }
  assert.equal(h.replayBytes < 24 * 1024 * 1024, true, 'bytes ' + h.replayBytes);
  assert.equal(h.replayBytes, sum());
  for (let r = 80; r < 400; r++) {
    h.join('x' + r, topic(r), 1000 + r);
    for (let k = 0; k < 20; k++) {
      assert.equal(h.message('x' + r, String(k).padStart(2, '0') + 'B'.repeat(89998), 1000 + r).close, undefined);
    }
  }
  assert.equal(h.replayBytes <= 25165824, true, 'bytes ' + h.replayBytes);
  assert.equal(h.replayBytes, sum());
  assert.equal(h.rooms.get(topic(0)).msgs.length, 0, 'the oldest room lost its replay');
  assert.equal(h.rooms.get(topic(399)).msgs.length, 2, 'the newest room kept its replay');
}

// a dropped replay message lets go of its memory: one quiet message at the head of the queue, then 48 busy sockets of one
// network, inside every limit. What the hub still refers to, and what the process really holds, stay near the counted bytes.
{
  const h = new Hub({ roomPerHour: 600, dayBudget: 1600000 });
  let t = 1e12;
  let k = 0;
  h.join('quiet', T1, t, 'net0');
  assert.equal(h.message('quiet', FRAME, t).close, undefined);
  const ids = [];
  for (let r = 0; r < 12; r++) {
    for (let s = 0; s < 4; s++) {
      const id = `m${r}_${s}`;
      assert.equal(h.join(id, 'biruni' + (r + 9000).toString(16).padStart(40, '0'), t, 'net1').close, undefined);
      ids.push(id);
    }
  }
  const heap = () => { gc(); return process.memoryUsage().heapUsed + process.memoryUsage().external; };
  const before = heap();
  let sent = 0;
  for (let step = 0; step < 200; step++) {
    t += 200;
    for (const id of ids) {
      if (!h.message(id, Buffer.alloc(89990, 66).toString('latin1') + String(1e9 + k++), t).close) sent += 1;
    }
  }
  const held = h.fifo.reduce((n, m) => n + m.text.length, 0);
  assert.equal(sent > 5000, true, 'sent ' + sent);
  assert.equal(held, h.replayBytes, `the hub counts ${h.replayBytes} and still refers to ${held}`);
  const grown = heap() - before;
  assert.equal(grown < 24 * 1024 * 1024, true, 'the process grew by ' + grown);
  assert.equal(h.fifo.length <= 2 * 97 + 1025, true, 'queue entries ' + h.fifo.length);
  // the quiet message is still replayed, and so are the last ones of a busy room
  assert.deepEqual(h.join('late', T1, t, 'net2').replay, [FRAME]);
  const busy = h.rooms.get('biruni' + (9000).toString(16).padStart(40, '0')).msgs;
  assert.equal(busy.length, 2);
  assert.equal(busy.every((m) => m.text.length === 90000), true);
  // once everything is too old nothing is left
  h.join('end', T2, t + 120000, 'net2');
  h.join('end2', T2, t + 120001, 'net2');
  assert.equal(h.replayBytes, 0);
  assert.equal(h.fifo.slice(h.fifoHead).length, 0);
}

// pruning needs no timer: every call looks at up to 20 rooms
{
  const h = new Hub();
  const topic = (i) => 'biruni' + (i + 9000).toString(16).padStart(40, '0');
  for (let i = 0; i < 100; i++) {
    h.join('y' + i, topic(i), 1000);
    h.message('y' + i, FRAME, 1000);
    h.leave('y' + i);
  }
  assert.equal(h.rooms.size, 100);
  for (let i = 0; i < 7; i++) {
    h.join('z' + i, T1, 200000 + i);
  }
  assert.equal(h.rooms.size, 1);
  assert.equal(h.replayBytes, 0);
}

// new rooms are refused at 85% of the day's budget, rooms that exist go on to 100%
{
  const h = new Hub({ dayBudget: 100 });
  h.join('e', T1, 1000);
  let t = 1000;
  for (let i = 0; i < 85; i++) {
    t += 250;
    assert.equal(h.message('e', FRAME, t).close, undefined, 'msg ' + i);
  }
  assert.deepEqual(h.join('f', T2, t), { close: 1013 });
  assert.equal(h.join('g', T1, t).close, undefined);
  for (let i = 85; i < 100; i++) {
    t += 250;
    assert.equal(h.message('e', FRAME, t).close, undefined, 'msg ' + i);
  }
  t += 250;
  assert.deepEqual(h.message('e', FRAME, t), { close: 1013 });
  assert.deepEqual(h.join('h', T1, t), { close: 1013 });
}

// snapshot / restore: the day's count and the blocked rooms survive; garbage does not
{
  const h = new Hub({ roomPerHour: 600, dayBudget: 1000000 });
  h.join('s', T1, 5000);
  h.join('s2', T1, 5000);
  const room = h.rooms.get(T1);
  room.tokens = 0;
  room.lastRefill = 5000;
  h.message('s', FRAME, 5000);
  assert.equal(h.snapshot().blocked[T1], 5000 + 600000);
  assert.equal(h.dirty, true);
  const snap = JSON.parse(JSON.stringify(h.snapshot()));
  const h2 = new Hub({ roomPerHour: 600, dayBudget: 1000000 });
  assert.equal(h2.restore(snap, 6000), true);
  assert.equal(h2.dayCount, h.dayCount);
  assert.equal(h2.day, h.day);
  assert.deepEqual(h2.join('t', T1, 6000), { close: 1013 });
  assert.equal(h2.join('t', T1, 5000 + 600001).close, undefined);
  // the count really carries on
  const h3 = new Hub({ dayBudget: 10 });
  h3.restore({ day: Math.floor(1e12 / 86400000), dayCount: 8, blocked: {} }, 1e12);
  h3.join('u', T2, 1e12);
  assert.equal(h3.message('u', FRAME, 1e12).close, undefined);
  assert.equal(h3.message('u', FRAME, 1e12 + 300).close, undefined);
  assert.deepEqual(h3.message('u', FRAME, 1e12 + 600), { close: 1013 });
  // a new day starts at zero
  const h4 = new Hub({ dayBudget: 10 });
  h4.restore({ day: 1, dayCount: 9, blocked: {} }, 1e12);
  h4.join('u', T2, 1e12);
  assert.equal(h4.dayCount, 0);
  // garbage is ignored
  const h5 = new Hub();
  assert.equal(h5.restore(null), false);
  assert.equal(h5.restore('x'), false);
  assert.equal(h5.restore({ day: 'a', dayCount: -4, blocked: { nope: 1e15, [T1]: 'x', [T2]: 1e15 } }, 1000), true);
  assert.equal(h5.dayCount, 0);
  assert.equal(h5.rooms.size, 1);
  assert.equal(h5.rooms.get(T2).blockedUntil, 1e15);
  // it is written on every 256th counted message
  const h6 = new Hub({ dayBudget: 100000 });
  h6.join('v', T1, 1000);
  let t = 1000;
  for (let i = 0; i < 255; i++) {
    t += 250;
    h6.message('v', FRAME, t);
  }
  assert.equal(h6.dirty, false);
  t += 250;
  h6.message('v', FRAME, t);
  assert.equal(h6.dirty, true);
  assert.equal(h6.snapshot().dayCount, 256);
}

// maskIp: IPv4 as is, IPv6 cut to its /64, IPv4 inside IPv6 as IPv4, junk -> ''
{
  assert.equal(Hub.maskIp('203.0.113.9'), '203.0.113.9');
  assert.equal(Hub.maskIp('2001:db8:1:2:aaaa:bbbb:cccc:dddd'), Hub.maskIp('2001:DB8:1:2::1'));
  assert.notEqual(Hub.maskIp('2001:db8:1:2::1'), Hub.maskIp('2001:db8:1:3::1'));
  assert.equal(Hub.maskIp('::ffff:1.2.3.4'), '1.2.3.4');
  assert.equal(Hub.maskIp('fe80::1%eth0'), Hub.maskIp('fe80::2'));
  for (const bad of ['', 'junk', '1:2:3:4:5:6:7:8:9', '1::2::3', '300.1.1.1', '::g']) assert.equal(Hub.maskIp(bad), '', bad);
}

console.log('HUB_JS_OK');
"""

p_hub = subprocess.run(
    [NODE, "--expose-gc", "--input-type=module", "-e", NODE_SCRIPT],
    cwd=RELAY,
    capture_output=True,
    text=True,
    encoding="utf-8",
    timeout=30,
)
check(p_hub.returncode == 0 and "HUB_JS_OK" in p_hub.stdout,
      f"hub.js pure logic tests pass ({p_hub.stderr.strip() or p_hub.stdout.strip()})")

# ---- 1b. node tests on worker.js mailbox routes --------------------------------------------------
MB_NODE_SCRIPT = r"""
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import worker from '../relay/worker.js';
import { FakeR2 } from './mb_fake_r2.mjs';

const SECRET = crypto.randomBytes(32).toString('base64url');
const ROOM = '0123456789abcdef';
const ROOM2 = 'fedcba9876543210';
const DEV = 'dev_phone-01';
const NAME = '000001-0123456789ab.bfp';
const KEY = `o/${ROOM}/${DEV}/${NAME}`;

function makeToken(secret, purpose, room) {
  return crypto.createHmac('sha256', Buffer.from(secret, 'utf8'))
    .update(`${purpose}|${room}`, 'utf8')
    .digest('base64url');
}

function makePutSig(secret, key, size, sha, e) {
  return crypto.createHmac('sha256', Buffer.from(secret, 'utf8'))
    .update(`PUT|${key}|${size}|${sha}|${e}`, 'utf8')
    .digest('base64url');
}

const UT = makeToken(SECRET, 'up', ROOM);
const OT = makeToken(SECRET, 'of', ROOM);
const VW = makeToken(SECRET, 'vw', ROOM);
const UT2 = makeToken(SECRET, 'up', ROOM2);
const OT2 = makeToken(SECRET, 'of', ROOM2);

const seenBodies = [];

async function call(env, path, { method = 'GET', headers = {}, body } = {}) {
  const h = new Headers(headers);
  let reqBody = body;
  if (body !== undefined && body !== null) {
    const buf = Buffer.isBuffer(body) ? body : Buffer.from(String(body), 'utf8');
    if (!h.has('Content-Length')) {
      h.set('Content-Length', String(buf.length));
    }
    reqBody = buf;
  }
  const req = new Request(`https://biruni-relay.test.workers.dev${path}`, {
    method,
    headers: h,
    body: reqBody,
  });
  const res = await worker.fetch(req, env);
  const buf = Buffer.from(await res.arrayBuffer());
  const text = buf.toString('utf8');
  seenBodies.push(text);
  let data = null;
  try {
    data = JSON.parse(text);
  } catch {}
  return { status: res.status, headers: res.headers, buf, text, data };
}

async function test(name, fn) {
  try {
    await fn();
    console.log(`PASS ${name}`);
  } catch (err) {
    console.log(`FAIL ${name}: ${err && err.message ? err.message : err}`);
    process.exitCode = 1;
  }
}

await test('v_without_binding', async () => {
  const env = {};
  const rv = await call(env, '/v');
  assert.equal(rv.status, 200);
  assert.deepEqual(rv.data, { rel: 4, mb: false });
  assert.equal(rv.headers.get('Cache-Control'), 'no-store');

  const rt = await call(env, '/t');
  assert.equal(rt.status, 200);
  assert.equal(typeof rt.data.now, 'number');
  assert.equal(Math.abs(rt.data.now - Date.now()) < 5000, true);

  const rs = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${UT}` },
    body: JSON.stringify({ room: ROOM, dev: DEV, name: NAME, size: 4, sha: 'a'.repeat(64) }),
  });
  assert.equal(rs.status, 501);
  assert.deepEqual(rs.data, { error: 'no-mailbox' });

  const rp = await call(env, `/mb/${KEY}?e=9999999999&z=4&h=${'a'.repeat(64)}&s=${UT}`, {
    method: 'PUT',
    body: Buffer.from('abcd'),
  });
  assert.equal(rp.status, 501);

  const rl = await call(env, `/mb/list?room=${ROOM}`, {
    headers: { Authorization: `Bearer ${OT}` },
  });
  assert.equal(rl.status, 501);
});

await test('v_binding_without_secret', async () => {
  const r1 = await call({ MB: new FakeR2() }, '/v');
  assert.equal(r1.status, 200);
  assert.deepEqual(r1.data, { rel: 4, mb: false });

  const r2 = await call({ MB_SECRET: SECRET }, '/v');
  assert.equal(r2.status, 200);
  assert.deepEqual(r2.data, { rel: 4, mb: false });
});

await test('relay_route_unchanged', async () => {
  const env = { MB: new FakeR2(), MB_SECRET: SECRET };
  const topic = 'biruni' + '0'.repeat(40);
  const rRelay = await call(env, `/r/${topic}`);
  assert.equal(rRelay.status, 426);
  assert.equal(rRelay.text, 'Upgrade Required');

  const r404 = await call(env, '/x');
  assert.equal(r404.status, 404);
  assert.equal(r404.text, 'Not found');

  const rVSub = await call(env, '/v/extra');
  assert.equal(rVSub.status, 404);
});

const env = { MB: new FakeR2(), MB_SECRET: SECRET };
const payload1 = Buffer.from('BFP1-test-payload-bytes-001', 'utf8');
const sha1 = crypto.createHash('sha256').update(payload1).digest('hex');

await test('sign_and_put_ok', async () => {
  const rv = await call(env, '/v');
  assert.deepEqual(rv.data, { rel: 4, mb: true });

  const rs = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${UT}` },
    body: JSON.stringify({ room: ROOM, dev: DEV, name: NAME, size: payload1.length, sha: sha1 }),
  });
  assert.equal(rs.status, 200);
  assert.equal(typeof rs.data.url, 'string');
  assert.equal(rs.data.url.startsWith(`/mb/${KEY}?`), true);

  const rp = await call(env, rs.data.url, {
    method: 'PUT',
    body: payload1,
  });
  assert.equal(rp.status, 201);
  assert.deepEqual(rp.data, { ok: true });

  const rl = await call(env, `/mb/list?room=${ROOM}`, {
    headers: { Authorization: `Bearer ${OT}` },
  });
  assert.equal(rl.status, 200);
  assert.equal(rl.data.objects.length, 1);
  assert.equal(rl.data.objects[0].key, KEY);
  assert.equal(rl.data.objects[0].size, payload1.length);
  assert.equal(rl.data.objects[0].sha, sha1);
  assert.equal(rl.data.more, false);

  const rg = await call(env, `/mb/${KEY}`, {
    headers: { Authorization: `Bearer ${OT}` },
  });
  assert.equal(rg.status, 200);
  assert.equal(Buffer.compare(rg.buf, payload1), 0);
});

await test('expired_url', async () => {
  const nameExp = '000002-0123456789ab.bfp';
  const keyExp = `o/${ROOM}/${DEV}/${nameExp}`;
  const nowSec = Math.floor(Date.now() / 1000);

  const pastE = nowSec - 1;
  const sigPast = makePutSig(SECRET, keyExp, payload1.length, sha1, pastE);
  const rPast = await call(env, `/mb/${keyExp}?e=${pastE}&z=${payload1.length}&h=${sha1}&s=${sigPast}`, {
    method: 'PUT',
    body: payload1,
  });
  assert.equal(rPast.status, 403);

  const futureE = nowSec + 601;
  const sigFut = makePutSig(SECRET, keyExp, payload1.length, sha1, futureE);
  const rFut = await call(env, `/mb/${keyExp}?e=${futureE}&z=${payload1.length}&h=${sha1}&s=${sigFut}`, {
    method: 'PUT',
    body: payload1,
  });
  assert.equal(rFut.status, 403);
  assert.equal(await env.MB.head(keyExp), null);
});

await test('wrong_size', async () => {
  const nameSz = '000003-0123456789ab.bfp';
  const keySz = `o/${ROOM}/${DEV}/${nameSz}`;
  const rs = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${UT}` },
    body: JSON.stringify({ room: ROOM, dev: DEV, name: nameSz, size: payload1.length, sha: sha1 }),
  });
  assert.equal(rs.status, 200);

  // Body one byte short -> Content-Length != z -> 400
  const shortBuf = payload1.subarray(0, payload1.length - 1);
  const rShort = await call(env, rs.data.url, {
    method: 'PUT',
    body: shortBuf,
  });
  assert.equal(rShort.status, 400);

  // Changed z in query -> signature mismatch -> 403
  const badZUrl = rs.data.url.replace(`z=${payload1.length}`, `z=${payload1.length - 1}`);
  const rBadZ = await call(env, badZUrl, {
    method: 'PUT',
    body: shortBuf,
  });
  assert.equal(rBadZ.status, 403);
  assert.equal(await env.MB.head(keySz), null);
});

await test('wrong_sha', async () => {
  const nameSha = '000004-0123456789ab.bfp';
  const keySha = `o/${ROOM}/${DEV}/${nameSha}`;
  const rs = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${UT}` },
    body: JSON.stringify({ room: ROOM, dev: DEV, name: nameSha, size: payload1.length, sha: sha1 }),
  });
  assert.equal(rs.status, 200);

  const otherBytes = Buffer.alloc(payload1.length, 0x7a);
  const rBad = await call(env, rs.data.url, {
    method: 'PUT',
    body: otherBytes,
  });
  assert.equal(rBad.status, 400);
  assert.equal(await env.MB.head(keySha), null);
});

await test('overwrite_refused', async () => {
  const otherPayload = Buffer.from('BFP1-different-content-9999', 'utf8');
  const otherSha = crypto.createHash('sha256').update(otherPayload).digest('hex');

  const rsDiff = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${UT}` },
    body: JSON.stringify({ room: ROOM, dev: DEV, name: NAME, size: otherPayload.length, sha: otherSha }),
  });
  assert.equal(rsDiff.status, 200);

  const r409 = await call(env, rsDiff.data.url, {
    method: 'PUT',
    body: otherPayload,
  });
  assert.equal(r409.status, 409);

  // Stored bytes remain payload1
  const rg = await call(env, `/mb/${KEY}`, {
    headers: { Authorization: `Bearer ${OT}` },
  });
  assert.equal(rg.status, 200);
  assert.equal(Buffer.compare(rg.buf, payload1), 0);

  // Same content gives 200 {ok:true, had:true}
  const rsSame = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${UT}` },
    body: JSON.stringify({ room: ROOM, dev: DEV, name: NAME, size: payload1.length, sha: sha1 }),
  });
  assert.equal(rsSame.status, 200);
  const r200 = await call(env, rsSame.data.url, {
    method: 'PUT',
    body: payload1,
  });
  assert.equal(r200.status, 200);
  assert.deepEqual(r200.data, { ok: true, had: true });
});

await test('viewer_token_refused', async () => {
  const signBody = JSON.stringify({ room: ROOM, dev: DEV, name: NAME, size: payload1.length, sha: sha1 });

  // vw token on sign -> 403
  const rVw = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${VW}` },
    body: signBody,
  });
  assert.equal(rVw.status, 403);

  // ot on sign -> 403
  const rOt = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${OT}` },
    body: signBody,
  });
  assert.equal(rOt.status, 403);

  // ut on list -> 403
  const rUtList = await call(env, `/mb/list?room=${ROOM}`, {
    headers: { Authorization: `Bearer ${UT}` },
  });
  assert.equal(rUtList.status, 403);

  // ut on GET /mb/o -> 403
  const rUtGet = await call(env, `/mb/${KEY}`, {
    headers: { Authorization: `Bearer ${UT}` },
  });
  assert.equal(rUtGet.status, 403);

  // another room's ut on sign -> 403
  const rUt2 = await call(env, '/mb/sign', {
    method: 'POST',
    headers: { Authorization: `Bearer ${UT2}` },
    body: signBody,
  });
  assert.equal(rUt2.status, 403);

  // another room's ot on list / GET -> 403
  const rOt2List = await call(env, `/mb/list?room=${ROOM}`, {
    headers: { Authorization: `Bearer ${OT2}` },
  });
  assert.equal(rOt2List.status, 403);

  // no bearer -> 401
  const rNoAuthSign = await call(env, '/mb/sign', {
    method: 'POST',
    body: signBody,
  });
  assert.equal(rNoAuthSign.status, 401);

  const rNoAuthList = await call(env, `/mb/list?room=${ROOM}`);
  assert.equal(rNoAuthList.status, 401);

  const rNoAuthGet = await call(env, `/mb/${KEY}`);
  assert.equal(rNoAuthGet.status, 401);
});

await test('no_delete_path', async () => {
  const rd1 = await call(env, `/mb/${KEY}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${UT}` },
  });
  assert.equal(rd1.status, 405);

  const rd2 = await call(env, `/mb/${KEY}`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${OT}` },
  });
  assert.equal(rd2.status, 405);

  const rd3 = await call(env, `/mb/rc/${ROOM}/${DEV}.json`, {
    method: 'DELETE',
    headers: { Authorization: `Bearer ${OT}` },
  });
  assert.equal(rd3.status, 405);
});

await test('receipts', async () => {
  const rcPath = `/mb/rc/${ROOM}/${DEV}.json`;
  const rc1 = JSON.stringify({ v: 1, room: ROOM, dev: DEV, items: [[1, 1, '01234567']] });
  const rc2 = JSON.stringify({ v: 1, room: ROOM, dev: DEV, items: [[1, 2, '01234567']] });

  // ot PUT rc twice is ok
  const rp1 = await call(env, rcPath, {
    method: 'PUT',
    headers: { Authorization: `Bearer ${OT}` },
    body: rc1,
  });
  assert.equal(rp1.status, 200);

  const rp2 = await call(env, rcPath, {
    method: 'PUT',
    headers: { Authorization: `Bearer ${OT}` },
    body: rc2,
  });
  assert.equal(rp2.status, 200);

  // ut PUT gives 403
  const rpUt = await call(env, rcPath, {
    method: 'PUT',
    headers: { Authorization: `Bearer ${UT}` },
    body: rc1,
  });
  assert.equal(rpUt.status, 403);

  // ut GET gives 200
  const rgUt = await call(env, rcPath, {
    headers: { Authorization: `Bearer ${UT}` },
  });
  assert.equal(rgUt.status, 200);
  assert.equal(rgUt.text, rc2);

  // ot GET also gives 200
  const rgOt = await call(env, rcPath, {
    headers: { Authorization: `Bearer ${OT}` },
  });
  assert.equal(rgOt.status, 200);
  assert.equal(rgOt.text, rc2);

  // another room's ut GET gives 403
  const rgUt2 = await call(env, rcPath, {
    headers: { Authorization: `Bearer ${UT2}` },
  });
  assert.equal(rgUt2.status, 403);

  // 300 KB receipt gives 413
  const bigRc = Buffer.alloc(300 * 1024, 0x61);
  const rpBig = await call(env, rcPath, {
    method: 'PUT',
    headers: { Authorization: `Bearer ${OT}` },
    body: bigRc,
  });
  assert.equal(rpBig.status, 413);
});

await test('cors', async () => {
  const goodOrigin = 'https://photos.biruni-gis.com';
  const rOpt = await call(env, '/mb/sign', {
    method: 'OPTIONS',
    headers: { Origin: goodOrigin },
  });
  assert.equal(rOpt.status, 204);
  assert.equal(rOpt.headers.get('Access-Control-Allow-Origin'), goodOrigin);
  assert.equal(rOpt.headers.get('Access-Control-Allow-Methods'), 'GET, POST, PUT, OPTIONS');
  assert.equal(rOpt.headers.get('Access-Control-Allow-Headers'), 'Authorization, Content-Type');
  assert.equal(rOpt.headers.get('Access-Control-Max-Age'), '86400');

  const rEvilOpt = await call(env, '/mb/sign', {
    method: 'OPTIONS',
    headers: { Origin: 'https://evil.example' },
  });
  assert.equal(rEvilOpt.status, 403);
  assert.equal(rEvilOpt.headers.get('Access-Control-Allow-Origin'), null);

  const rEvilGet = await call(env, '/v', {
    headers: { Origin: 'https://evil.example' },
  });
  assert.equal(rEvilGet.status, 403);
  assert.equal(rEvilGet.headers.get('Access-Control-Allow-Origin'), null);
});

await test('sign_body_guards', async () => {
  const body = JSON.stringify({ room: ROOM, dev: DEV, name: NAME, size: 4, sha: 'a'.repeat(64) });
  // a declared size over 1 KB is refused without reading the body (even with a token that is wrong)
  let pulled = 0;
  const stream = new ReadableStream({ pull(c) { pulled += 1; c.enqueue(new Uint8Array(100)); } }, { highWaterMark: 0 });
  let req = new Request('https://biruni-relay.test.workers.dev/mb/sign', {
    method: 'POST', body: stream, duplex: 'half',
    headers: { Authorization: `Bearer ${UT}`, 'Content-Length': '5000000' },
  });
  let res = await worker.fetch(req, env);
  assert.equal(res.status, 413);
  assert.equal(pulled, 0, 'the body was not read');
  // no declared size (chunked) -> 411, not read
  pulled = 0;
  const stream2 = new ReadableStream({ pull(c) { pulled += 1; c.enqueue(new Uint8Array(100)); } }, { highWaterMark: 0 });
  req = new Request('https://biruni-relay.test.workers.dev/mb/sign', {
    method: 'POST', body: stream2, duplex: 'half', headers: { Authorization: `Bearer ${UT}` },
  });
  res = await worker.fetch(req, env);
  assert.equal(res.status, 411);
  assert.equal(pulled, 0, 'the body was not read');
  // not a number
  const rBadCl = await call(env, '/mb/sign', {
    method: 'POST', headers: { Authorization: `Bearer ${UT}`, 'Content-Length': 'abc' }, body,
  });
  assert.equal(rBadCl.status, 411);
  // a small declared size with a bigger real body: read only up to 1 KB, then refused
  const rLie = await call(env, '/mb/sign', {
    method: 'POST', headers: { Authorization: `Bearer ${UT}`, 'Content-Length': '10' }, body: 'x'.repeat(5000),
  });
  assert.equal(rLie.status, 413);
  // still no bearer -> 401 first
  const rNo = await call(env, '/mb/sign', { method: 'POST', body });
  assert.equal(rNo.status, 401);
  // an honest request is unchanged
  const rOk = await call(env, '/mb/sign', {
    method: 'POST', headers: { Authorization: `Bearer ${UT}` },
    body: JSON.stringify({ room: ROOM, dev: DEV, name: '000090-0123456789ab.bfp', size: 4, sha: 'a'.repeat(64) }),
  });
  assert.equal(rOk.status, 200);
});

await test('receipt_body_guards', async () => {
  const rcPath = `/mb/rc/${ROOM}/${DEV}.json`;
  let pulled = 0;
  const mk = (headers) => new Request(`https://biruni-relay.test.workers.dev${rcPath}`, {
    method: 'PUT', duplex: 'half', headers,
    body: new ReadableStream({ pull(c) { pulled += 1; c.enqueue(new Uint8Array(100)); } }, { highWaterMark: 0 }),
  });
  // wrong token: refused before the size is even looked at
  let res = await worker.fetch(mk({ Authorization: `Bearer ${UT}`, 'Content-Length': '9999999' }), env);
  assert.equal(res.status, 403);
  // right token, declared size too big -> 413 without reading
  res = await worker.fetch(mk({ Authorization: `Bearer ${OT}`, 'Content-Length': '9999999' }), env);
  assert.equal(res.status, 413);
  // right token, nothing declared -> 411 without reading
  res = await worker.fetch(mk({ Authorization: `Bearer ${OT}` }), env);
  assert.equal(res.status, 411);
  assert.equal(pulled, 0, 'the body was not read');
  // a lie about the size is caught while reading
  const rLie = await call(env, rcPath, {
    method: 'PUT', headers: { Authorization: `Bearer ${OT}`, 'Content-Length': '10' }, body: Buffer.alloc(400 * 1024, 0x61),
  });
  assert.equal(rLie.status, 413);
});

function stubBucket(pages) {
  // pages: function(prefix, cursor) -> { objects, truncated, cursor }
  return { list: async ({ prefix, cursor }) => pages(prefix, cursor), head: async () => null, put: async () => ({}) };
}
function fakeObjs(prefix, n, size) {
  return Array.from({ length: n }, (_, i) => ({ key: `${prefix}${String(i).padStart(6, '0')}.bfp`, size, uploaded: new Date() }));
}
const signBody = (nm) => JSON.stringify({ room: ROOM, dev: DEV, name: nm, size: 4, sha: 'a'.repeat(64) });

await test('device_cap', async () => {
  const mk = (n, size) => ({ MB_SECRET: SECRET, MB: stubBucket((prefix) => (
    prefix === `o/${ROOM}/${DEV}/`
      ? { objects: fakeObjs(prefix, n, size), truncated: false, cursor: '' }
      : { objects: [], truncated: false, cursor: '' }
  )) });
  const sign = (e) => call(e, '/mb/sign', { method: 'POST', headers: { Authorization: `Bearer ${UT}` }, body: signBody('000091-0123456789ab.bfp') });
  let r = await sign(mk(999, 10));
  assert.equal(r.status, 200);
  r = await sign(mk(1000, 10));
  assert.equal(r.status, 429);
  assert.equal(r.headers.get('Retry-After'), '3600');
  assert.deepEqual(r.data, { error: 'quota' });
  r = await sign(mk(3, 800 * 1024 * 1024));   // 2.4 GB
  assert.equal(r.status, 429);
  r = await sign(mk(3, 600 * 1024 * 1024));   // 1.8 GB
  assert.equal(r.status, 200);
  // with the real fake bucket: 1000 objects of this device stop it, another device does not
  const real = { MB: new FakeR2(), MB_SECRET: SECRET };
  for (let i = 0; i < 1000; i++) {
    real.MB.map.set(`o/${ROOM}/${DEV}/${String(i).padStart(6, '0')}-0123456789ab.bfp`, { buf: Buffer.alloc(1), uploaded: new Date(), customMetadata: {} });
  }
  assert.equal((await sign(real)).status, 429);
  const other = await call(real, '/mb/sign', { method: 'POST', headers: { Authorization: `Bearer ${UT}` },
    body: JSON.stringify({ room: ROOM, dev: 'other_phone', name: '000001-0123456789ab.bfp', size: 4, sha: 'a'.repeat(64) }) });
  assert.equal(other.status, 200, 'another device of the room is not stopped: the room page is full only at 2000');
});

await test('room_cap', async () => {
  const mk = (second) => ({ MB_SECRET: SECRET, MB: stubBucket((prefix, cursor) => {
    if (prefix === `o/${ROOM}/${DEV}/`) return { objects: [], truncated: false, cursor: '' };
    if (!cursor) return { objects: fakeObjs(prefix, 1000, 1), truncated: true, cursor: 'c1' };
    return { objects: fakeObjs(prefix + 'z', second, 1), truncated: false, cursor: '' };
  }) });
  const sign = (e) => call(e, '/mb/sign', { method: 'POST', headers: { Authorization: `Bearer ${UT}` }, body: signBody('000092-0123456789ab.bfp') });
  assert.equal((await sign(mk(999))).status, 200);
  const full = await sign(mk(1000));
  assert.equal(full.status, 429);
  assert.equal(full.headers.get('Retry-After'), '3600');
  // a room with fewer than 1001 objects is never refused on the room page
  const small = { MB_SECRET: SECRET, MB: stubBucket(() => ({ objects: fakeObjs('o/x/', 5, 1), truncated: false, cursor: '' })) };
  assert.equal((await sign(small)).status, 200);
});

await test('no_secret_echo', async () => {
  for (const b of seenBodies) {
    assert.equal(b.includes(SECRET), false, 'response body leaked SECRET');
    assert.equal(b.includes(UT), false, 'response body leaked UT');
    assert.equal(b.includes(OT), false, 'response body leaked OT');
    assert.equal(b.includes(VW), false, 'response body leaked VW');
    assert.equal(b.includes(UT2), false, 'response body leaked UT2');
    assert.equal(b.includes(OT2), false, 'response body leaked OT2');
  }
});
"""

p_mb = subprocess.run(
    [NODE, "--input-type=module", "-e", MB_NODE_SCRIPT],
    cwd=HERE,
    capture_output=True,
    text=True,
    encoding="utf-8",
    timeout=30,
)
for line in p_mb.stdout.splitlines():
    if line.startswith("PASS "):
        check(True, line[5:])
    elif line.startswith("FAIL "):
        check(False, line[5:])
if p_mb.returncode != 0 and "FAIL " not in p_mb.stdout:
    check(False, f"mailbox node tests failed ({p_mb.stderr.strip() or p_mb.stdout.strip()})")

# ---- 1c. node tests on HubDO and the entry point (fake Durable Object runtime) ---------------------
DO_NODE_SCRIPT = r"""
import assert from 'node:assert/strict';
import worker, { HubDO } from '../relay/worker.js';

const TOPIC = 'biruni' + '1'.repeat(40);
const TOPIC2 = 'biruni' + '2'.repeat(40);
const FRAME = 'A'.repeat(32);
const NET1 = 'v6:2001:0db8:0001:0002';
const NET2 = '203.0.113.9';
const TODAY = String(Math.floor(Date.now() / 86400000));

// a Response that may carry status 101 (node refuses it)
const RealResponse = globalThis.Response;
globalThis.Response = class extends RealResponse {
  constructor(body, init) {
    if (init && init.status === 101) {
      super(null, { status: 200 });
      this.fake101 = true;
      this.webSocket = init.webSocket;
    } else {
      super(body, init);
    }
  }
};
globalThis.WebSocketRequestResponsePair = class {};
class FakeWs {
  constructor() { this.att = null; this.sent = []; this.closed = null; this.tags = []; }
  serializeAttachment(v) { this.att = JSON.parse(JSON.stringify(v)); }
  deserializeAttachment() { return this.att ? JSON.parse(JSON.stringify(this.att)) : null; }
  send(m) { this.sent.push(m); }
  close(code) { this.closed = code; }
}
globalThis.WebSocketPair = class { constructor() { this[0] = new FakeWs(); this[1] = new FakeWs(); } };

function makeCtx(store, { sync = true, sockets = [] } = {}) {
  const writes = [];
  const clone = (v) => JSON.parse(JSON.stringify(v));
  const storage = sync
    ? { kv: {
        get: (k) => store.get(k),
        put: (k, v) => { writes.push(k); store.set(k, clone(v)); },
        delete: (k) => store.delete(k),
        list: ({ prefix }) => [...store.entries()].filter(([k]) => k.startsWith(prefix)),
      } }
    : {
        get: async (k) => store.get(k),
        put: async (k, v) => { writes.push(k); store.set(k, clone(v)); },
        delete: async (k) => store.delete(k),
        list: async ({ prefix }) => new Map([...store.entries()].filter(([k]) => k.startsWith(prefix))),
      };
  return {
    writes, sockets, storage,
    blockConcurrencyWhile: async (fn) => { await fn(); },
    setWebSocketAutoResponse() {},
    acceptWebSocket(ws, tags) { ws.tags = tags; sockets.push(ws); },
    getWebSockets(tag) { return sockets.filter((w) => !tag || w.tags.includes(tag)); },
  };
}
const req = (net, topic = TOPIC) => new Request(`https://hub.test/r/${topic}`, { headers: net ? { 'X-Biruni-Ip': net } : {} });
const tick = () => new Promise((r) => setTimeout(r, 0));
const ENVV = { ROOM_PER_HOUR: '600', DAY_BUDGET: '100000' };

async function test(name, fn) {
  try {
    await fn();
    console.log(`PASS ${name}`);
  } catch (err) {
    console.log(`FAIL ${name}: ${err && err.stack ? err.stack.split('\n').slice(0, 3).join(' | ') : err}`);
    process.exitCode = 1;
  }
}

await test('do_ip_key_is_keyed_daily_and_stores_no_address', async () => {
  const store = new Map([['salt:1', 'x'.repeat(32)]]);
  const ctx = makeCtx(store);
  const dobj = new HubDO(ctx, ENVV);
  const r1 = await dobj.fetch(req(NET1));
  assert.equal(r1.fake101, true);
  await dobj.fetch(req(NET1));
  await dobj.fetch(req(NET2));
  await dobj.fetch(req(null));
  const [a, b, c, d] = ctx.sockets.map((w) => w.att.ip);
  assert.match(a, /^[0-9a-f]{16}$/);
  assert.equal(a, b, 'the same network gets the same code on the same day');
  assert.notEqual(a, c);
  assert.equal(d, '', 'no network known: no code');
  const keys = [...store.keys()].filter((k) => k.startsWith('salt:'));
  assert.deepEqual(keys, ['salt:' + TODAY], 'older salts are deleted, today one exists');
  const dump = JSON.stringify([...store.entries()]) + JSON.stringify(ctx.sockets.map((w) => w.att));
  assert.equal(dump.includes('2001:0db8'), false);
  assert.equal(dump.includes('203.0.113.9'), false);
  assert.equal(ctx.sockets[0].att.topic, TOPIC);
  assert.equal(typeof ctx.sockets[0].att.id, 'string');
  // a second object with the same storage reads the same salt (hibernation) and gives the same code
  const ctx2 = makeCtx(store, { sockets: ctx.sockets });
  const dobj2 = new HubDO(ctx2, ENVV);
  await dobj2.fetch(req(NET1));
  assert.equal(ctx2.sockets[ctx2.sockets.length - 1].att.ip, a);
});

await test('do_counters_survive_hibernation', async () => {
  const store = new Map();
  const ctx = makeCtx(store);
  const dobj = new HubDO(ctx, ENVV);
  for (let i = 0; i < 13; i++) await dobj.fetch(req(NET1));
  const socks = ctx.sockets.slice();
  assert.equal(socks.length, 13);
  const ip = socks[0].att.ip;
  assert.equal(dobj.hub.ips.get(ip).rooms, 1);
  let sent = 0;
  for (const ws of socks) {
    for (let k = 0; k < 20 && sent < 255; k++) {
      await dobj.webSocketMessage(ws, FRAME);
      sent += 1;
    }
  }
  assert.equal(sent, 255);
  assert.equal(store.has('snap'), false, 'nothing is written before the 256th message');
  await dobj.webSocketMessage(socks[12], FRAME);
  assert.deepEqual(store.get('snap').dayCount, 256);
  assert.equal(ctx.writes.filter((k) => k === 'snap').length, 1);
  // the object is evicted and a new one starts from the same storage and the same live sockets
  const ctx2 = makeCtx(store, { sockets: socks });
  const dobj2 = new HubDO(ctx2, ENVV);
  assert.equal(dobj2.hub.dayCount, 256);
  await dobj2.webSocketMessage(socks[0], FRAME);
  assert.equal(dobj2.hub.dayCount, 257);
  const e = dobj2.hub.ips.get(ip);
  assert.equal(e.sockets, 13, 'the sockets of the room were counted again from their attachments');
  assert.equal(e.rooms, 0, 'a restored room is not a new room');
});

await test('do_blocked_room_survives_hibernation', async () => {
  const store = new Map();
  const ctx = makeCtx(store);
  const dobj = new HubDO(ctx, ENVV);
  await dobj.fetch(req(NET1));
  await dobj.fetch(req(NET1));
  const [w1, w2] = ctx.sockets;
  dobj.hub.rooms.get(TOPIC).tokens = 0;
  await dobj.webSocketMessage(w1, FRAME);
  assert.equal(w1.closed, 1013);
  assert.equal(typeof store.get('snap').blocked[TOPIC], 'number');
  const ctx2 = makeCtx(store, { sockets: [w2] });
  const dobj2 = new HubDO(ctx2, ENVV);
  await dobj2.fetch(req(NET2));
  const fresh = ctx2.sockets[ctx2.sockets.length - 1];
  assert.equal(fresh.closed, 1013, 'a join to a blocked room is still refused after the restart');
  await dobj2.fetch(req(NET2, TOPIC2));
  assert.equal(ctx2.sockets[ctx2.sockets.length - 1].closed, null, 'another room is fine');
});

await test('do_without_sync_kv_uses_async_storage', async () => {
  const store = new Map([['snap', { day: Math.floor(Date.now() / 86400000), dayCount: 77, blocked: {} }]]);
  const ctx = makeCtx(store, { sync: false });
  const dobj = new HubDO(ctx, ENVV);
  await tick();
  assert.equal(dobj.hub.dayCount, 77);
  await dobj.fetch(req(NET1));
  assert.match(ctx.sockets[0].att.ip, /^[0-9a-f]{16}$/);
  assert.equal([...store.keys()].filter((k) => k.startsWith('salt:')).length, 1);
});

await test('do_replay_and_limits_after_join', async () => {
  const store = new Map();
  const ctx = makeCtx(store);
  const dobj = new HubDO(ctx, ENVV);
  await dobj.fetch(req(NET1));
  await dobj.fetch(req(NET2));
  await dobj.webSocketMessage(ctx.sockets[0], FRAME);
  assert.deepEqual(ctx.sockets[1].sent, [FRAME]);
  await dobj.fetch(req(NET2));
  assert.deepEqual(ctx.sockets[2].sent, [FRAME], 'replay still works');
  // the 49th socket of one network is refused
  const d3 = new HubDO(makeCtx(new Map()), ENVV);
  for (let i = 0; i < 49; i++) await d3.fetch(req(NET1));
  const all = d3.ctx.sockets;
  assert.equal(all.filter((w) => w.closed === 1013).length, 1);
});

await test('entry_overwrites_the_network_header', async () => {
  let seen = null;
  const env = { HUB: { idFromName: () => 'x', get: () => ({ fetch: async (r) => { seen = r; return new RealResponse('ok'); } }) } };
  const mk = (h) => new Request(`https://relay.test/r/${TOPIC}`, { headers: { Upgrade: 'websocket', Origin: 'https://photos.biruni-gis.com', ...h } });
  await worker.fetch(mk({ 'CF-Connecting-IP': '2001:db8:1:2:3:4:5:6' }), env);
  assert.equal(seen.headers.get('X-Biruni-Ip'), 'v6:2001:0db8:0001:0002');
  assert.equal(seen.headers.get('Upgrade'), 'websocket');
  await worker.fetch(mk({ 'CF-Connecting-IP': '203.0.113.9', 'X-Biruni-Ip': 'evil' }), env);
  assert.equal(seen.headers.get('X-Biruni-Ip'), '203.0.113.9');
  await worker.fetch(mk({ 'X-Biruni-Ip': 'evil' }), env);
  assert.equal(seen.headers.get('X-Biruni-Ip'), null, 'a header from the caller never reaches the hub');
  assert.equal(seen.url, `https://relay.test/r/${TOPIC}`);
});
"""

p_do = subprocess.run(
    [NODE, "--input-type=module", "-e", DO_NODE_SCRIPT],
    cwd=HERE,
    capture_output=True,
    text=True,
    encoding="utf-8",
    timeout=60,
)
for line in p_do.stdout.splitlines():
    if line.startswith("PASS "):
        check(True, line[5:])
    elif line.startswith("FAIL "):
        check(False, line[5:])
if p_do.returncode != 0 and "FAIL " not in p_do.stdout:
    check(False, f"HubDO node tests failed ({p_do.stderr.strip()[-600:] or p_do.stdout.strip()})")

# ---- 2. node --check worker.js ------------------------------------------------------------------
p_chk = subprocess.run(
    [NODE, "--check", "worker.js"],
    cwd=RELAY,
    capture_output=True,
    text=True,
    encoding="utf-8",
    timeout=15,
)
check(p_chk.returncode == 0, f"node --check worker.js passes ({p_chk.stderr.strip()})")

# ---- 3. wrangler.toml settings -------------------------------------------------------------------
with open(os.path.join(RELAY, "wrangler.toml"), encoding="utf-8") as f:
    toml = f.read()
check("new_sqlite_classes" in toml and "custom_domain" in toml,
      "wrangler.toml contains new_sqlite_classes and custom_domain")
check('ROOM_PER_HOUR = "600"' in toml and 'DAY_BUDGET = "1600000"' in toml,
      "wrangler.toml sets ROOM_PER_HOUR=600 and DAY_BUDGET=1600000")
check("r2_buckets" not in toml and "MB_SECRET" not in toml,
      "wrangler.toml has no r2_buckets or MB_SECRET")
with open(os.path.join(RELAY, "worker.js"), encoding="utf-8") as f:
    worker_js = f.read()
check("ROOM_PER_HOUR" in worker_js and "DAY_BUDGET" in worker_js,
      "worker.js forwards ROOM_PER_HOUR and DAY_BUDGET to Hub")

# ---- 4. No token-like string in relay\ or deploy_relay.ps1 --------------------------------------
TOKEN_RES = [
    re.compile(r"cfat_[A-Za-z0-9_-]{10,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9_.-]{16,}"),
    re.compile(r"(?<![A-Za-z0-9_])[A-Za-z0-9_-]{36,}(?![A-Za-z0-9_])"),
]
# Allow known harmless identifiers/comments
ALLOW_SUBSTR = ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "WebSocketRequestResponsePair")

token_hits = []
scan_files = [DEPLOY_PS1] + [
    os.path.join(RELAY, fn) for fn in sorted(os.listdir(RELAY))
    if os.path.isfile(os.path.join(RELAY, fn)) and fn != "package-lock.json"   # integrity hashes of npm packages
]
for fp in scan_files:
    with open(fp, encoding="utf-8", errors="replace") as f:
        for lineno, line in enumerate(f, 1):
            for rx in TOKEN_RES:
                for m in rx.finditer(line):
                    tok = m.group(0)
                    if any(a in tok for a in ALLOW_SUBSTR):
                        continue
                    token_hits.append((os.path.basename(fp), lineno, tok))

check(not token_hits, f"no token-like string in relay\\ or deploy_relay.ps1 ({token_hits})")

# ---- 4b. wrangler is pinned exactly, with a lock file; the deploy script installs from the lock and floats nothing
pkg = json.load(open(os.path.join(RELAY, "package.json"), encoding="utf-8"))
lock = json.load(open(os.path.join(RELAY, "package-lock.json"), encoding="utf-8"))
pin = pkg.get("devDependencies", {}).get("wrangler", "")
check(re.fullmatch(r"\d+\.\d+\.\d+", pin) is not None and pkg.get("private") is True,
      f"relay/package.json pins wrangler exactly ({pin})")
check(lock["packages"].get("node_modules/wrangler", {}).get("version") == pin
      and lock["packages"][""]["devDependencies"]["wrangler"] == pin
      and all(v.get("resolved", "https://registry.npmjs.org/").startswith("https://registry.npmjs.org/")
              and "integrity" in v for k, v in lock["packages"].items() if k),
      "relay/package-lock.json has that wrangler and every package with an integrity hash from the npm registry")
with open(DEPLOY_PS1, encoding="utf-8-sig") as f:
    ps1 = f.read()
check("npm ci --ignore-scripts" in ps1 and "npx --no-install wrangler" in ps1 and "wrangler@4" not in ps1 and "--yes" not in ps1,
      "deploy_relay.ps1: npm ci --ignore-scripts, then the locked wrangler (no floating version, no --yes)")
check("TWO TOKENS" in ps1 and "deploy_stats.ps1" in ps1, "deploy_relay.ps1 documents the two tokens")
check(os.path.isfile(os.path.join(ROOT, ".github", "dependabot.yml")), "dependabot.yml exists")

# ---- 5. deploy_relay.ps1 exits non-zero when env vars empty --------------------------------------
env = dict(os.environ, CLOUDFLARE_API_TOKEN="", CLOUDFLARE_ACCOUNT_ID="")
p_ps = subprocess.run(
    [POWERSHELL, "-NoProfile", "-File", DEPLOY_PS1],
    cwd=ROOT,
    env=env,
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
    timeout=30,
)
check(p_ps.returncode != 0, f"deploy_relay.ps1 exits non-zero with empty env vars (rc={p_ps.returncode})")

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
