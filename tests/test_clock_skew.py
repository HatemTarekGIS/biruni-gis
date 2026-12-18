"""P1 clock skew test:
- phone clock 3 hours ahead sends lpos; PC rejects off-time envelope and replies with signed {t:'ltime', now} (BRLT1|<now>);
- phone verifies BRLT1, updates SKEW, re-sends lpos with NOW(), gets lack, and PC stores the true time;
- photos sealed while skew was unknown carry tu:1 inside and a bounded outer dt correction applied by clean_meta.
Time fix of 2026-12-18 (a stale `ts` moved whole blocks of a track by hours):
- every envelope carries sk (the skew added to ts); the office adds sk to the items' raw times only for a fresh envelope;
- without sk a positive drift (a slow clock, a stale skew, a late delivery) is never added; a negative one is, as before;
- the page takes an ltime only as the answer to an envelope it sent in the last 2 minutes.
"""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import bridge, handover, ladder, ladder_page, server  # noqa: E402

failures = []


def check(cond, msg):
    print(f"  [{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    if not cond:
        failures.append(msg)


print("=== P1 Clock Skew Test ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_p1_skew_")

try:
    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    lad = ladder.Ladder(key)
    true_now_ms = int(time.time() * 1000)
    skew_ms = 3 * 3600 * 1000   # phone clock is 3 hours ahead
    phone_clock_ms = true_now_ms + skew_ms

    # 1. Phone (in Node running CORE_JS + LADDER_JS) has Date.now() shifted +3h ahead.
    # First tick sends lpos with ts = phone_clock_ms (+3h).
    # PC Ladder.take rejects it as off-time and returns signed {t:'ltime', now}.
    # Phone receives ltime via SIG.arrived, verifies BRLT1, updates SKEW (~ -3h),
    # re-sends lpos with NOW(), PC accepts it and adjusts position timestamp t to true time!
    env_ahead = lad.seal({
        "t": "lpos", "v": 1, "d": "dev_skew_0001", "e": "ep_skew",
        "lo": 1, "bl": 1,
        "b": [[1, {"id": "dev_skew_0001", "name": "Hatem", "lat": 30.0444, "lon": 31.2357, "acc": 4, "t": phone_clock_ms}]],
        "n": "n_ahead_1", "ts": phone_clock_ms,
    })
    pts_rejected, ltime_sealed = lad.take(env_ahead, "mqtt", server.clean_pos, lambda p: p)
    ltime_obj = lad.open(ltime_sealed) if ltime_sealed else None
    check(pts_rejected == [] and isinstance(ltime_obj, dict) and ltime_obj.get("t") == "ltime"
          and abs(ltime_obj.get("now", 0) - true_now_ms) < 5000,
          f"PC rejects +3h off-time lpos and replies with signed ltime ({ltime_obj})")

    # Run Node simulation of phone receiving ltime, updating SKEW, and re-sending lpos with NOW()
    node = shutil.which("node") or next(
        (p for p in (r"C:\Program Files\nodejs\node.exe",) if os.path.isfile(p)), "node"
    )
    def prelude(f):
        f.write("const crypto = require('crypto').webcrypto; globalThis.crypto = crypto;\n")
        f.write("const REAL_NOW = Date.now;\n")
        f.write(f"Date.now = () => REAL_NOW() + {skew_ms};\n")
        f.write("globalThis.location = {hostname:'example.com', hash:'#k=" + key + "&i=" + pin + "'};\n")
        f.write("const store = {}; globalThis.localStorage = {getItem:k=>store[k]||null, setItem:(k,v)=>{store[k]=String(v)}, removeItem:k=>{delete store[k]}};\n")
        f.write("globalThis.keep = (k,v)=>{if(v==null)delete store[k];else store[k]=String(v)};\n")
        f.write("globalThis.kept = k=>store[k]||null;\n")
        f.write("globalThis.ROOM = '" + key[:12] + "';\n")
        f.write("globalThis.DEVID = 'dev_skew_0001';\n")
        f.write("globalThis.GPSMODE = true;\n")
        f.write("globalThis.T = {};\n")
        f.write("globalThis.$ = () => null;\n")
        f.write("globalThis.lineOpen = () => false;\n")
        f.write("globalThis.WebSocket = class { close(){} };\n")
        f.write("globalThis.fetch = async ()=>({ok:false});\n")
        f.write(bridge._core() + "\n")
        f.write(ladder_page.LADDER_JS + "\n")

    node_script = os.path.join(work, "skew_flow.js")
    with open(node_script, "w", encoding="utf-8") as f:
        prelude(f)
        f.write(r"""
(async () => {
 await bridgeKey('""" + key + r"""');
 noteSentN('n_ahead_1');    /* the envelope this ltime answers was sent just now */
 let gotLtime = false;
 SIG.on = (o, kind) => {
  if (o.t === 'ltime') gotLtime = true;
 };
 /* Phone tries a forged ltime first -> must be refused and not change SKEW */
 const forgedLtime = await seal({t:'ltime', now: REAL_NOW(), n: rid(), ts: REAL_NOW(), ip: 'bad', is: 'bad'});
 await SIG.arrived(forgedLtime, 'mqtt');
 const skewAfterForged = SKEW;
 const refusedAfterForged = SIG.refused || 0;

 /* Now phone receives the genuine signed ltime from PC */
 await SIG.arrived(""" + json.dumps(ltime_sealed) + r""", 'mqtt');
 const skewAfterValid = SKEW;
 const nowCorrected = NOW();

 /* Build the re-sent lpos using NOW() */
 const env2 = {
  t: 'lpos', v: 1, d: DEVID, e: 'ep_skew', lo: 1, bl: 1,
  b: [[1, {id: DEVID, name: 'Hatem', lat: 30.0444, lon: 31.2357, acc: 4, t: Date.now()}]],
  n: rid(), ts: NOW(), sk: skewNow()
 };
 const sealed2 = await seal(env2, true);
 const nostrEv = await nostrEvent('hello', BK.topic);
 console.log(JSON.stringify({
  skewAfterForged, refusedAfterForged, gotLtime, SKEW_OK,
  skewAfterValid, nowDiff: Math.abs(nowCorrected - REAL_NOW()),
  nostrDiff: Math.abs(nostrEv.created_at * 1000 - REAL_NOW()),
  sealed2
 }));
 process.exit(0);
})();
""")
    proc = subprocess.run([node, node_script], capture_output=True, text=True, timeout=15)
    check(proc.returncode == 0, f"Node clock skew simulation ran (rc={proc.returncode}, err={proc.stderr.strip()})")
    sim = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.stdout.strip() else {}
    check(sim.get("skewAfterForged") == 0 and sim.get("refusedAfterForged") == 1,
          f"forged ltime is refused and leaves SKEW=0 ({sim})")
    check(sim.get("gotLtime") is True and sim.get("SKEW_OK") is True
          and abs(sim.get("skewAfterValid", 0) - (-skew_ms)) < 5000
          and sim.get("nowDiff", 999999) < 5000
          and sim.get("nostrDiff", 999999) < 5000,
          f"genuine ltime sets SKEW (~-3h) and NOW() / nostrEvent match real time ({sim})")

    # Now pass sealed2 (re-sent by phone after learning SKEW) to PC Ladder.take
    pts_ok, lack_sealed = lad.take(sim["sealed2"], "mqtt", server.clean_pos, lambda p: p)
    lack_obj = lad.open(lack_sealed) if lack_sealed else None
    check(len(pts_ok) == 1 and isinstance(lack_obj, dict) and lack_obj.get("t") == "lack" and lack_obj.get("upto") == 1,
          f"re-sent lpos with NOW() is accepted by PC and returns lack upto=1 ({lack_obj})")
    check(len(pts_ok) == 1 and abs(pts_ok[0]["t"] - true_now_ms) < 5000 and abs(pts_ok[0].get("ck", 0) + skew_ms) < 5000,
          f"the item (raw phone time, +3 h) is stored at the true time with ck = -3 h ({pts_ok and (pts_ok[0]['t'] - true_now_ms, pts_ok[0].get('ck'))})")

    # 2. The office's rule for the items' times (Ladder._correction)
    def pc_take(seq, raw_t, ts, sk=None, n=None, lo=None):
        env = {"t": "lpos", "v": 1, "d": "dev_skew_0001", "e": "ep_skew_%d" % seq, "lo": 1, "bl": 1,
               "b": [[1, {"id": "dev_skew_0001", "name": "Hatem", "lat": 30.05, "lon": 31.24, "acc": 4, "t": raw_t}]],
               "n": n or ("n_t2_%d" % seq), "ts": ts}
        if sk is not None:
            env["sk"] = sk
        pts, _ = lad.take(lad.seal(env), "mqtt", server.clean_pos, lambda p: p)
        return pts[0] if pts else None

    H = 3600 * 1000
    # (a) the bug of 2026-12-17: the envelope's ts is 4 h behind the office clock (a stale skew), no sk: raw t kept
    r = pc_take(1, true_now_ms - 5000, true_now_ms - 4 * H)
    check(r and r["t"] == true_now_ms - 5000 and "ck" not in r,
          f"ts 4 h behind, no sk: the raw time is kept, nothing added ({r and (r['t'] - true_now_ms, r.get('ck'))})")
    # (b) a slow clock (2 min), no sk: also kept (it cannot be told from a late delivery)
    r = pc_take(2, true_now_ms - 120_000, true_now_ms - 120_000)
    check(r and r["t"] == true_now_ms - 120_000 and "ck" not in r, "ts 2 min behind, no sk: raw kept")
    # (c) ts ahead of the office, inside what _valid_env lets through, no sk: taken back as before
    r = pc_take(3, true_now_ms + 600_000, true_now_ms + 600_000)
    check(r and abs(r["t"] - true_now_ms) < 5000 and abs(r.get("ck", 0) + 600_000) < 5000,
          f"ts 10 min ahead, no sk: corrected as before, ck stored ({r and (r['t'] - true_now_ms, r.get('ck'))})")
    # (d) a fresh envelope with sk: raw + sk, and ck is on the line
    r = pc_take(4, true_now_ms - 3 * H, true_now_ms - 1000, sk=3 * H)
    check(r and abs(r["t"] - true_now_ms) < 5000 and r.get("ck") == 3 * H,
          f"fresh envelope with sk=+3 h: corrected, ck=3 h ({r and (r['t'] - true_now_ms, r.get('ck'))})")
    # (e) a stale envelope with sk (kept and delivered late): raw kept
    r = pc_take(5, true_now_ms - 3 * H, true_now_ms - 4 * H, sk=3 * H)
    check(r and r["t"] == true_now_ms - 3 * H and "ck" not in r, "stale envelope with sk: raw kept")
    # (f) sk out of range / not a number: treated as absent (and 0 changes nothing)
    r = pc_take(6, true_now_ms - 5000, true_now_ms - 1000, sk=90 * 24 * H)
    check(r and r["t"] == true_now_ms - 5000 and "ck" not in r, "sk beyond 30 days: nothing added")
    r = pc_take(7, true_now_ms - 5000, true_now_ms - 1000, sk="3h")
    check(r and r["t"] == true_now_ms - 5000 and "ck" not in r, "sk that is not a number: nothing added")
    r = pc_take(8, true_now_ms - 5000, true_now_ms - 1000, sk=0)
    check(r and r["t"] == true_now_ms - 5000 and "ck" not in r, "sk 0: nothing added, no ck")

    # 2b. The phone page: an old or unasked ltime changes nothing
    def make_off_time(n):
        e = lad.seal({"t": "lpos", "v": 1, "d": "dev_skew_0001", "e": "ep_x", "lo": 1, "bl": 1, "b": [],
                      "n": n, "ts": true_now_ms + 3 * H})
        _, lt = lad.take(e, "mqtt", server.clean_pos, lambda p: p)
        return lt

    lt_old, lt_never, lt_late = make_off_time("n_old_1"), make_off_time("n_never_1"), make_off_time("n_late_1")

    def old_office_ltime(now_ms):    # an office without rn / is2: BRLT1 only
        ip, sig = lad.sign(f"BRLT1|{now_ms}")
        return lad.seal({"t": "ltime", "now": now_ms, "n": "legacy_%d" % now_ms, "ts": now_ms, "ip": ip, "is": sig})

    replay_script = os.path.join(work, "skew_replay.js")
    with open(replay_script, "w", encoding="utf-8") as f:
        prelude(f)
        f.write(r"""
const OUT = {};
let CLOCK_ADD = 0;                                   /* the page's two clocks, moved together to wait minutes */
const perfNow = performance.now.bind(performance);
performance.now = () => perfNow() + CLOCK_ADD;
const dateNow0 = Date.now;
Date.now = () => dateNow0() + CLOCK_ADD;
async function fresh() { CLOCK_ADD = 0; SKEW = 0; SKEW_OK = false; CLK.anchor = null; delete store['biruni-tmax']; }
(async () => {
 await bridgeKey('""" + key + r"""');
 /* 1. answered at once to an envelope just sent: taken (the phone is 3 h ahead: SKEW about -3 h) */
 await fresh(); noteSentN('n_old_1');
 await SIG.arrived(""" + json.dumps(lt_old) + r""", 'mqtt');
 OUT.fresh_ok = Math.abs(SKEW + 3 * 3600 * 1000) < 5000;
 /* 2. the same kind of answer read 10 minutes after its envelope: ignored */
 await fresh(); noteSentN('n_late_1'); CLOCK_ADD += 10 * 60 * 1000;
 await SIG.arrived(""" + json.dumps(lt_late) + r""", 'mqtt');
 OUT.late_ignored = SKEW === 0 && !SKEW_OK;
 /* 3. an answer for a nonce this page never sent: ignored */
 await fresh();
 await SIG.arrived(""" + json.dumps(lt_never) + r""", 'mqtt');
 OUT.never_ignored = SKEW === 0 && !SKEW_OK;
 /* 4. an old office (no rn): taken only while an envelope was sent lately and only in the direction a refusal explains */
 await fresh(); CLOCK_ADD += 10 * 60 * 1000;     /* everything sent before is now old */
 await SIG.arrived(""" + json.dumps(old_office_ltime(true_now_ms - 7)) + r""", 'mqtt');
 OUT.legacy_no_send_ignored = SKEW === 0 && !SKEW_OK;
 await fresh(); noteSentN('n_recent_legacy');
 await SIG.arrived(""" + json.dumps(old_office_ltime(true_now_ms - 3)) + r""", 'mqtt');
 OUT.legacy_ahead_ok = Math.abs(SKEW + 3 * 3600 * 1000) < 5000;
 await fresh(); noteSentN('n_recent_legacy_2');
 await SIG.arrived(""" + json.dumps(old_office_ltime(true_now_ms + 4 * 3600 * 1000)) + r""", 'mqtt');
 OUT.legacy_behind_ignored = SKEW === 0 && !SKEW_OK;
 /* 5. every envelope the page builds says its skew */
 await fresh(); SKEW = -123456;
 OUT.sk_now = skewNow();
 console.log(JSON.stringify(OUT));
 process.exit(0);
})();
""")
    proc = subprocess.run([node, replay_script], capture_output=True, text=True, timeout=30)
    check(proc.returncode == 0, f"Node ltime replay simulation ran (rc={proc.returncode}, err={proc.stderr.strip()[:300]})")
    rp = json.loads(proc.stdout.strip().splitlines()[-1]) if proc.stdout.strip() else {}
    check(rp.get("fresh_ok") is True, f"an ltime answering an envelope sent just now is taken ({rp})")
    check(rp.get("late_ignored") is True, "an ltime read 10 minutes after its envelope was sent is ignored (an old answer replayed)")
    check(rp.get("never_ignored") is True, "an ltime for a nonce this page never sent is ignored")
    check(rp.get("legacy_no_send_ignored") is True, "an old office's ltime with nothing sent lately is ignored")
    check(rp.get("legacy_ahead_ok") is True, "an old office's ltime saying the phone is hours ahead (what a refusal explains) is taken")
    check(rp.get("legacy_behind_ignored") is True, "an old office's ltime saying the phone is hours behind is ignored")
    check(rp.get("sk_now") == -123456, f"skewNow() reports the skew NOW() adds ({rp.get('sk_now')})")

    # 3. Photos sealed while skew was unknown carry tu:1 inside and bounded outer dt correction
    rec_corrected = server.clean_meta({
        "id": "photo-skew-0001", "lat": 30.0444, "lon": 31.2357,
        "t": phone_clock_ms, "tu": 1, "dt": -skew_ms,
    })
    taken_ts = dt.datetime.fromisoformat(rec_corrected["taken"]).timestamp() * 1000
    check(abs(taken_ts - true_now_ms) < 5000,
          f"clean_meta applies outer dt correction when tu=1 ({rec_corrected['taken']})")

    # Without tu=1, outer dt is ignored (cannot shift time of a photo whose clock was already known)
    rec_no_tu = server.clean_meta({
        "id": "photo-skew-0002", "lat": 30.0444, "lon": 31.2357,
        "t": phone_clock_ms, "dt": -skew_ms,
    })
    taken_no_tu_ts = dt.datetime.fromisoformat(rec_no_tu["taken"]).timestamp() * 1000
    check(abs(taken_no_tu_ts - phone_clock_ms) < 5000,
          "clean_meta ignores outer dt when tu!=1")

    # Outer dt is bounded to +-30 days
    rec_huge_dt = server.clean_meta({
        "id": "photo-skew-0003", "lat": 30.0444, "lon": 31.2357,
        "t": true_now_ms, "tu": 1, "dt": 90 * 24 * 3600 * 1000,
    })
    taken_huge_ts = dt.datetime.fromisoformat(rec_huge_dt["taken"]).timestamp() * 1000
    check(abs((taken_huge_ts - true_now_ms) - 30 * 24 * 3600 * 1000) < 5000,
          "clean_meta clamps outer dt to at most 30 days")

finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
