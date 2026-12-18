"""Protocol v2 signatures of the phone bridge (plan C8, C2, C3, C4): the page (CORE_JS, in Node) signs and checks
BRH2 (relay hello, one signature over every field), BRH3 (carried hello), BRGD1 (guide with a rising `gt`), BRAK3
(acknowledgement over every field the phone acts on), BRLT2 (time answer bound to an envelope this page sent), and
the first-signer pin (TOFU). Old signatures (BRH0, BRH1, BRAK1/2, BRLT1) keep working until strict mode is on
(the link says c=2, or a v2-signed hello was seen); in strict mode a message without its v2 signature is refused
(a stripped signature is a downgrade). Also: the PC's time answer (Ladder.take) carries rn/is2 that the phone checks."""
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

from biruni.field_photos import bridge, ladder, server  # noqa: E402

failures = []


def check(cond, msg):
    print(f"  [{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    if not cond:
        failures.append(msg)


print("=== bridge signatures v2 ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_sig_v2_")
try:
    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    other_key = bridge.new_key()
    other_sk, other_pin = bridge.identity(other_key)
    lad = ladder.Ladder(key)
    true_now = int(time.time() * 1000)
    env = lad.seal({"t": "lpos", "v": 1, "d": "dev_v2_000001", "e": "ep_v2", "lo": 1, "bl": 1,
                    "b": [[1, {"id": "dev_v2_000001", "name": "A", "lat": 30.04, "lon": 31.23, "acc": 4,
                               "t": true_now + 3 * 3600 * 1000}]],
                    "n": "n_v2_env_1", "ts": true_now + 3 * 3600 * 1000})
    _pts, ltime_sealed = lad.take(env, "mqtt", server.clean_pos, lambda p: p)
    lt = lad.open(ltime_sealed) if ltime_sealed else {}
    check(lt.get("rn") == "n_v2_env_1" and isinstance(lt.get("is2"), str) and isinstance(lt.get("is"), str),
          f"the PC's time answer names the envelope (rn) and carries BRLT2 beside BRLT1 ({sorted(lt)})")

    node = shutil.which("node") or next((p for p in (r"C:\Program Files\nodejs\node.exe",) if os.path.isfile(p)), "node")
    script = os.path.join(work, "sigv2.js")
    with open(script, "w", encoding="utf-8") as f:
        f.write("const crypto = require('crypto').webcrypto; globalThis.crypto = crypto;\n")
        f.write("const REAL_NOW = Date.now;\n")
        f.write("globalThis.location = {hostname:'example.com', hash:''};\n")
        f.write("const store = {}; globalThis.localStorage = {getItem:k=>(k in store?store[k]:null), setItem:(k,v)=>{store[k]=String(v)}, removeItem:k=>{delete store[k]}};\n")
        f.write("globalThis.keep = (k,v)=>{if(v==null)delete store[k];else store[k]=String(v)};\n")
        f.write("globalThis.kept = k=>(k in store?store[k]:null);\n")
        f.write("globalThis.ROOM = '" + key[:12] + "';\nglobalThis.DEVID = 'dev_v2_000001';\nglobalThis.GPSMODE = true;\n")
        f.write("globalThis.T = {};\nglobalThis.$ = () => null;\nglobalThis.lineOpen = () => false;\n")
        f.write("globalThis.WebSocket = class { close(){} };\nglobalThis.fetch = async ()=>({ok:false});\n")
        f.write(bridge._core() + "\n")
        f.write("const KEY=" + json.dumps(key) + ", SK=" + json.dumps(sk_b64) + ", PIN=" + json.dumps(pin) + ";\n")
        f.write("const OSK=" + json.dumps(other_sk) + ", OPIN=" + json.dumps(other_pin) + ";\n")
        f.write("const LT=" + json.dumps(ltime_sealed) + ";\n")
        f.write(r"""
const R = {};
const ACC = [];
async function setup(hash, keep) {
  if (!keep) for (const k of Object.keys(store)) delete store[k];
  location.hash = hash;
  ID.pin = null; ID.sk = null; ID.pub = null; ID.tofu = false; ID.cv2link = false;
  await idInit(KEY);
  SIG.refused = 0; ACC.length = 0; SIG.seen.clear(); SKEW = 0; SKEW_OK = false;
  try { CLK.anchor = null; } catch (e) {}
}
SIG.on = (o) => { ACC.push(o); };
async function deliver(obj, opt) {
  opt = opt || {};
  obj.n = rid(); obj.ts = NOW();
  if (!opt.presigned) await SIG._sign(obj);
  if (opt.after) opt.after(obj);
  const s = await seal(obj, true);
  const r0 = SIG.refused || 0, a0 = ACC.length;
  await SIG.arrived(s, 'mqtt');
  return {acc: ACC.length > a0 ? ACC[ACC.length - 1] : null, refused: (SIG.refused || 0) - r0};
}
const hello = (extra) => Object.assign({t: 'rhello', sid: 'sid-1', pk: 'PKPKPK', cv: 2, sq: {rl: 5}, e: 'ep1',
  kinds: ['a', 'b'], form: [{name: 'x', type: 'text'}]}, extra || {});
const ack = (extra) => Object.assign({t: 'rack', id: 'p1', kind: 'original', nonce: 'nn1', status: 200, c: 1, h: 'ab', rt: 5,
  reason: 'ok'}, extra || {});

(async () => {
  await bridgeKey(KEY);
  /* ---- 1. relay hello: BRH2 over every field (link says c=2, so strict) ---- */
  await setup('#k=' + KEY + '&i=' + PIN + '&c=2&s=' + SK);
  R.strict_on = strictOn();
  let r = await deliver(hello());
  R.h2_ok = !!(r.acc && r.acc.v2 === true) && r.refused === 0;
  r = await deliver(hello(), {after: o => { o.sq = {rl: 1}; }});
  R.h2_tamper_sq = r.acc === null && r.refused === 1;
  r = await deliver(hello(), {after: o => { o.form = [{name: 'evil', type: 'text'}]; }});
  R.h2_tamper_form = r.acc === null && r.refused === 1;
  r = await deliver(hello(), {after: o => { o.tun = 'evil.example.com'; }});
  R.h2_tamper_added = r.acc === null && r.refused === 1;
  r = await deliver(hello({dr: 1}));
  R.h2_dr_ok = !!(r.acc && r.acc.v2 === true && r.acc.dr === 1) && r.refused === 0;
  r = await deliver(hello({dr: 0}), {after: o => { o.dr = 1; }});
  R.h2_dr_tamper = r.acc === null && r.refused === 1;
  r = await deliver(hello(), {after: o => { o.dr = 1; }});
  R.h2_dr_added = r.acc === null && r.refused === 1;
  r = await deliver(hello({cv: undefined}), {after: o => { delete o.is2; }});
  R.h2_stripped_strict = r.acc === null && r.refused === 1;
  /* a hello of an old PC (no cv, no is2, BRH0 only) is refused in strict mode: that is the downgrade */
  R.legacy_at = !!SIG._legacyAt;

  /* ---- 2. an old link (no c=2): legacy hello passes; a v2 hello then turns strict on, for good ---- */
  await setup('#k=' + KEY + '&i=' + PIN + '&s=' + SK);
  R.strict_off = strictOn() === false;
  r = await deliver(hello({cv: undefined, sq: undefined}));
  R.legacy_ok = !!r.acc && r.acc.v2 !== true && r.refused === 0;
  R.still_off = strictOn() === false;
  r = await deliver(hello());
  R.v2_after = !!(r.acc && r.acc.v2) && strictOn() === true && store['biruni-cv-' + KEY.slice(0, 12)] === '2';
  r = await deliver(hello({cv: undefined, sq: undefined}));
  R.legacy_after_v2 = r.acc === null && r.refused === 1;
  /* a page that restarts keeps strict (the link has no c=2, the page remembers) */
  await setup('#k=' + KEY + '&i=' + PIN + '&s=' + SK, true);
  R.strict_kept = strictOn() === true;
  await setup('#k=' + KEY + '&i=' + PIN + '&s=' + SK);
  r = await deliver(hello({cv: undefined, sq: undefined, v2: true, dr: 1}));
  R.claimed_v2 = !!r.acc && r.acc.v2 !== true && strictOn() === false;
  /* no pin at all: never strict */
  await setup('#k=' + KEY + '&s=' + SK);
  store['biruni-cv-' + KEY.slice(0, 12)] = '2';
  ID.pin = null;
  R.nopin_not_strict = strictOn() === false;

  /* ---- 3. acknowledgements: BRAK3 over every field the phone acts on ---- */
  await setup('#k=' + KEY + '&i=' + PIN + '&c=2&s=' + SK);
  r = await deliver(ack());
  R.ack3_ok = !!(r.acc && r.acc.v3 === true) && r.refused === 0;
  r = await deliver(ack(), {after: o => { o.status = 409; }});
  R.ack3_status = r.acc === null && r.refused === 1;
  r = await deliver(ack(), {after: o => { o.reason = 'other'; }});
  R.ack3_reason = r.acc === null && r.refused === 1;
  r = await deliver(ack(), {after: o => { o.c = 9; }});
  R.ack3_count = r.acc === null && r.refused === 1;
  r = await deliver(ack(), {after: o => { delete o.is3; }});
  R.ack3_stripped_strict = r.acc === null && r.refused === 1;
  await setup('#k=' + KEY + '&i=' + PIN + '&s=' + SK);
  r = await deliver(ack(), {after: o => { delete o.is3; }});
  R.ack1_legacy_ok = !!r.acc && r.acc.v3 !== true && r.refused === 0;
  r = await deliver(ack({nonce: 'x'}), {after: o => { o.nonce = 'y'; }});
  R.ack1_tamper_nonce = r.acc === null && r.refused === 1;

  /* ---- 4. guide: BRGD1, gt only goes up, an older guide is ignored ---- */
  await setup('#k=' + KEY + '&i=' + PIN + '&c=2&s=' + SK);
  const gA = {t: 'rguide', g: {a: 1}}, gB = {t: 'rguide', g: {a: 2}};
  gA.n = rid(); gA.ts = NOW(); await SIG._sign(gA);
  gB.n = rid(); gB.ts = NOW(); await SIG._sign(gB);
  R.gt_rises = gB.gt > gA.gt;
  r = await deliver(gB, {presigned: true});
  R.guide_ok = !!(r.acc && r.acc.signed === true) && r.refused === 0;
  r = await deliver(gA, {presigned: true});
  R.guide_older_ignored = r.acc === null && r.refused === 0;
  const gC = {t: 'rguide', g: {a: 3}};
  gC.n = rid(); gC.ts = NOW(); await SIG._sign(gC);
  r = await deliver(gC, {presigned: true, after: o => { o.g = {a: 'evil'}; }});
  R.guide_tamper = r.acc === null && r.refused === 1;
  r = await deliver({t: 'rguide', g: {a: 4}}, {presigned: true});
  R.guide_unsigned_strict = r.acc === null && r.refused === 1;

  /* ---- 5. time answers: BRLT2 binds the answer to an envelope this page sent ---- */
  const now3 = REAL_NOW() + 3 * 3600 * 1000;
  const nowM3 = REAL_NOW() - 3 * 3600 * 1000;    /* a phone whose clock is 3 h AHEAD: what an office's refusal explains */
  async function ltime(rn, withV2, now) {
    const g = await IDSIGN('BRLT1|' + now), g2 = await IDSIGN('BRLT2|' + now + '|' + rn);
    const o = {t: 'ltime', now: now, n: rid(), ts: now, ip: g.pub, is: g.sig};
    if (withV2) { o.rn = rn; o.is2 = g2.sig; }
    return await seal(o, true);
  }
  await setup('#k=' + KEY + '&i=' + PIN + '&c=2&s=' + SK);
  noteSentN('mine-1');
  let a0 = ACC.length;
  await SIG.arrived(await ltime('mine-1', true, now3), 'mqtt');
  R.lt2_ok = ACC.length === a0 + 1 && Math.abs(SKEW - 3 * 3600 * 1000) < 5000;
  SKEW = 0; a0 = ACC.length;
  await SIG.arrived(await ltime('not-mine', true, now3), 'mqtt');
  R.lt2_foreign_rn_strict = ACC.length === a0 && SKEW === 0 && (SIG.refused || 0) >= 1;
  a0 = ACC.length; const rf0 = SIG.refused || 0;
  await SIG.arrived(await ltime('mine-1', false, now3), 'mqtt');
  R.lt1_strict_refused = ACC.length === a0 && SKEW === 0 && (SIG.refused || 0) === rf0 + 1;
  /* not strict: the old answer still works (weak), once, while the clock is unknown, for an envelope sent lately and
     only when it says the phone is ahead (what a refusal explains); "3 h behind" is never an answer to a refusal */
  await setup('#k=' + KEY + '&i=' + PIN + '&s=' + SK);
  noteSentN('mine-legacy');
  a0 = ACC.length;
  await SIG.arrived(await ltime('mine-1', false, now3), 'mqtt');
  R.lt1_legacy_behind_ignored = ACC.length === a0 && SKEW === 0;
  await SIG.arrived(await ltime('mine-1', false, nowM3), 'mqtt');
  R.lt1_legacy_ok = ACC.length === a0 + 1 && Math.abs(SKEW + 3 * 3600 * 1000) < 5000;
  /* with a trusted time anchor, a weak answer 3 hours away is ignored; a signed one for our envelope is taken */
  await setup('#k=' + KEY + '&i=' + PIN + '&s=' + SK);
  noteTime(REAL_NOW(), 'anchor'); const sk0 = SKEW;
  a0 = ACC.length;
  await SIG.arrived(await ltime('mine-1', false, nowM3), 'mqtt');
  R.lt1_weak_vs_anchor = ACC.length === a0 && SKEW === sk0;
  noteSentN('mine-2');
  await SIG.arrived(await ltime('mine-2', true, now3), 'mqtt');
  R.lt2_beats_anchor = Math.abs(SKEW - 3 * 3600 * 1000) < 5000;
  /* a time answer signed by someone else is refused whatever it says */
  await setup('#k=' + KEY + '&i=' + PIN + '&s=' + SK);
  const mine = ID.sk, minePub = ID.pub;
  const kp = await crypto.subtle.generateKey({name: 'ECDSA', namedCurve: 'P-256'}, true, ['sign']);
  const j = await crypto.subtle.exportKey('jwk', kp.privateKey);
  ID.sk = kp.privateKey; ID.pub = b64u.enc(cat(new Uint8Array([4]), b64u.dec(j.x), b64u.dec(j.y)));
  a0 = ACC.length; const rf1 = SIG.refused || 0;
  await SIG.arrived(await ltime('mine-1', true, now3), 'mqtt');
  R.lt_foreign_key = ACC.length === a0 && (SIG.refused || 0) === rf1 + 1;
  ID.sk = mine; ID.pub = minePub;

  /* the PC's own answer (made in Python) opens on a phone that sent that envelope */
  await setup('#k=' + KEY + '&i=' + PIN + '&c=2');
  noteSentN('n_v2_env_1'); a0 = ACC.length;
  await SIG.arrived(LT, 'mqtt');
  R.pc_ltime_ok = ACC.length === a0 + 1 && Math.abs(SKEW) < 60000;
  R.pc_ltime_skew = SKEW;

  /* ---- 6. first signer pin (a link with no &i=) ---- */
  globalThis.rsid = 'r1';
  await setup('#k=' + KEY + '&s=' + SK);
  R.tofu_before = ID.pin === null;
  r = await deliver(hello({sid: 'r1', cv: undefined, sq: undefined}));
  R.tofu_set = ID.tofu === true && ID.pin === PIN && store['biruni-tofu-' + KEY.slice(0, 16)] === '1' && !!r.acc;
  /* then another key is refused */
  const kp2 = await crypto.subtle.generateKey({name: 'ECDSA', namedCurve: 'P-256'}, true, ['sign']);
  const j2 = await crypto.subtle.exportKey('jwk', kp2.privateKey);
  const mine2 = ID.sk, mine2Pub = ID.pub;
  ID.sk = kp2.privateKey; ID.pub = b64u.enc(cat(new Uint8Array([4]), b64u.dec(j2.x), b64u.dec(j2.y)));
  r = await deliver(hello({sid: 'r1', cv: undefined, sq: undefined}));
  R.tofu_other_refused = r.acc === null && r.refused === 1;
  ID.sk = mine2; ID.pub = mine2Pub;
  /* an answer for a session that is not this page's own never sets a pin */
  await setup('#k=' + KEY + '&s=' + SK);
  r = await deliver(hello({sid: 'not-mine', cv: undefined, sq: undefined}));
  R.tofu_foreign_sid = ID.pin === null;
  /* a pin the link brings replaces a first-signer pin; a stored real pin is never replaced by a link */
  await setup('#k=' + KEY + '&s=' + SK);
  await deliver(hello({sid: 'r1', cv: undefined, sq: undefined}));
  await setup('#k=' + KEY + '&i=' + OPIN + '&s=' + SK, true);
  R.link_replaces_tofu = ID.pin === OPIN && ID.tofu === false;
  await setup('#k=' + KEY + '&i=' + PIN + '&s=' + SK);
  await setup('#k=' + KEY + '&i=' + OPIN + '&s=' + SK, true);
  R.stored_pin_kept = ID.pin === PIN;

  console.log(JSON.stringify(R));
  process.exit(0);
})();
""")
    proc = subprocess.run([node, script], capture_output=True, text=True, timeout=60)
    check(proc.returncode == 0, f"Node simulation ran (rc={proc.returncode}, err={proc.stderr.strip()[:300]})")
    out = proc.stdout.strip().splitlines()
    R = json.loads(out[-1]) if out else {}
    names = {
        "strict_on": "a link with &i= and &c=2 is strict",
        "h2_ok": "BRH2: a v2 relay hello opens and is marked v2",
        "h2_tamper_sq": "BRH2: a changed `sq` after signing is refused",
        "h2_tamper_form": "BRH2: a changed form is refused",
        "h2_tamper_added": "BRH2: an added field (tunnel host) is refused",
        "h2_dr_ok": "BRH2: a hello that says dr (Google Drive) is taken",
        "h2_dr_tamper": "BRH2: a changed dr is refused",
        "h2_dr_added": "BRH2: an added dr is refused",
        "claimed_v2": "a legacy hello that calls itself v2 is not believed",
        "h2_stripped_strict": "BRH2: a hello without is2 is refused in strict mode",
        "legacy_at": "the page notes that the PC only speaks the old protocol (so it can say the computer needs updating)",
        "strict_off": "a link without c=2 and no stored v2 is not strict",
        "legacy_ok": "BRH0 only: an old PC's hello still works while not strict",
        "still_off": "a legacy hello does not turn strict on",
        "v2_after": "the first valid v2 hello turns strict on and remembers it",
        "legacy_after_v2": "after that a legacy hello is refused (downgrade)",
        "strict_kept": "a restarted page keeps strict from its own memory",
        "nopin_not_strict": "without a pin there is no strict mode",
        "ack3_ok": "BRAK3: a v3 acknowledgement opens and is marked v3",
        "ack3_status": "BRAK3: a changed status is refused",
        "ack3_reason": "BRAK3: a changed reason is refused",
        "ack3_count": "BRAK3: a changed count is refused",
        "ack3_stripped_strict": "BRAK3: a stripped is3 is refused in strict mode",
        "ack1_legacy_ok": "BRAK1 only: an old PC's acknowledgement still works while not strict",
        "ack1_tamper_nonce": "BRAK1: a changed nonce is refused",
        "gt_rises": "BRGD1: each guide's gt is higher than the last",
        "guide_ok": "BRGD1: a signed guide opens",
        "guide_older_ignored": "BRGD1: an older guide than one taken is ignored (not an error)",
        "guide_tamper": "BRGD1: a changed guide is refused",
        "guide_unsigned_strict": "BRGD1: an unsigned guide is refused in strict mode",
        "lt2_ok": "BRLT2: a time answer for an envelope this page sent sets the clock",
        "lt2_foreign_rn_strict": "BRLT2: an answer for an envelope this page did not send is refused in strict mode",
        "lt1_strict_refused": "BRLT1 only: refused in strict mode",
        "lt1_legacy_behind_ignored": "BRLT1 only: an answer saying the phone is hours BEHIND is ignored (a refusal cannot explain it)",
        "lt1_legacy_ok": "BRLT1 only: still works while not strict, for an envelope sent lately, when it says the phone is ahead",
        "lt1_weak_vs_anchor": "a weak (v1) time answer 3 hours away from a trusted time is ignored",
        "lt2_beats_anchor": "a signed v2 time answer is taken even against the anchor",
        "lt_foreign_key": "a time answer signed by another key is refused",
        "pc_ltime_ok": "the PC's own time answer (Python) opens on a phone that sent that envelope",
        "tofu_before": "a link with no pin starts with none",
        "tofu_set": "the first signer of the page's own session becomes the pin (marked first-signer)",
        "tofu_other_refused": "then a hello from another key is refused",
        "tofu_foreign_sid": "a hello for a session this page did not start never sets a pin",
        "link_replaces_tofu": "a link's real pin replaces a first-signer pin",
        "stored_pin_kept": "a real stored pin is never replaced by a link",
    }
    for k, text in names.items():
        check(R.get(k) is True, f"{text} [{k}={R.get(k)}]")

    # ---- 7. rcgot proof (unsigned / replayed refused) and brTake resend (same seq vs lower/diff) ----
    brand_js = server.PAGE.split("/*BRAND{*/", 1)[1].split("/*}BRAND*/", 1)[0]
    script2 = os.path.join(work, "sigv2_phase1.js")
    with open(script2, "w", encoding="utf-8") as f:
        f.write("const crypto = require('crypto').webcrypto; globalThis.crypto = crypto;\n")
        f.write("globalThis.location = {hostname:'example.com', pathname:'/p/', search:'', hash:''};\n")
        f.write("const store = {}; globalThis.localStorage = {getItem:k=>(k in store?store[k]:null), setItem:(k,v)=>{store[k]=String(v)}, removeItem:k=>{delete store[k]}};\n")
        f.write("globalThis.keep = (k,v)=>{if(v==null)delete store[k];else store[k]=String(v)};\n")
        f.write("globalThis.kept = k=>(k in store?store[k]:null);\n")
        f.write("globalThis.ROOM = '" + key[:12] + "';\nglobalThis.DEVID = 'dev_v2_000001';\nglobalThis.GPSMODE = false;\n")
        f.write("globalThis.KEYB = '" + key + "';\nglobalThis.VIAONLY = false;\nglobalThis.PCKEY = '';\nglobalThis.BRAND64 = '';\n")
        f.write("globalThis.T = {};\nglobalThis.KINDS = [];\nglobalThis.FORM = [];\nglobalThis.dev = 'test';\n")
        f.write("globalThis.DRV = {on:false, HOLD:new Map(), go:()=>false, holds:()=>false};\n")
        f.write("const el = () => ({style:{}, classList:{toggle(){},add(){},remove(){}}, removeAttribute(){}, setAttribute(){}, textContent:'', className:''});\n")
        f.write("globalThis.$ = el; globalThis.document = {hidden:false, documentElement:{style:{removeProperty(){},setProperty(){}}}, title:'', addEventListener(){}};\n")
        f.write("globalThis.window = globalThis; globalThis.isSecureContext = true; globalThis.addEventListener = () => {}; globalThis.matchMedia = () => ({matches:false});\n")
        f.write("globalThis.hhex = b => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2,'0')).join('');\n")
        f.write("globalThis.sqFloor = () => 0; globalThis.status = () => {}; globalThis.toast = () => {};\n")
        f.write("globalThis.drawKinds = () => {}; globalThis.drawForm = () => {}; globalThis.sealWaiting = () => {};\n")
        f.write("globalThis.setGuide = () => {}; globalThis.flush = () => {}; globalThis.tellPos = () => {}; globalThis.drivePump = () => {};\n")
        f.write("globalThis.all = async () => []; globalThis.put = async x => x;\n")
        f.write("globalThis.WebSocket = class { close(){} send(){} }; globalThis.fetch = async () => ({ok:false});\n")
        f.write(bridge._core() + "\n")
        f.write(brand_js + "\n")
        f.write(bridge.PHONE_JS.replace("(async()=>{await startBridge(KEYB);", "(async()=>{return;await startBridge(KEYB);") + "\n")
        f.write("const KEY=" + json.dumps(key) + ", SK=" + json.dumps(sk_b64) + ", PIN=" + json.dumps(pin) + ";\n")
        rack = lad.ack("photo001", "original", "nonce01", 200, 1, "a" * 64, true_now, "تم حفظ الصورة")
        f.write("const receipt=" + json.dumps(rack) + ";\n")
        f.write("const refusal=" + json.dumps(lad.ack(rack["id"], "original", rack["nonce"], 403, 0, "", rack["rt"], "محظور")) + ";\n")
        f.write(r"""
(async () => {
  const R2 = {};
  location.hash = '#k=' + KEY + '&i=' + PIN + '&c=2&s=' + SK;
  await bridgeKey(KEY);
  SIG.on = onSignal;
  SIG.relays = [{kind:'nostr', up:true, backoffUntil:0, send(){}}];

  let got=null,posts=0;
  const f={kind:'original',tun:true,h:receipt.h,nonce:receipt.nonce,resolve:r=>{got=r}};
  acks.set(receipt.id,f);
  for(const change of [{is3:'AA'},{is2:'AA'},{is2:null},{is3:null},{is:null},{nonce:'other'},
                       {reason:'changed'},{h:'other'},{status:403},{status:500}]){
    await handleAck({...receipt,...change},false);
    if(got||!acks.has(receipt.id))throw Error('accepted bad tunnel receipt');
  }
  f.h='wrong';await handleAck(receipt,false);f.h=receipt.h;
  R2.bad_rack=!got&&acks.has(receipt.id);
  drop();await handleAck(receipt,false);
  R2.good_rack=got&&got.status===200&&got.h===receipt.h;
  got=null;acks.set(refusal.id,f);await handleAck(refusal,false);
  R2.signed_refusal=got&&got.status===403&&got.auth===false&&got.reason==='محظور'&&!acks.has(refusal.id);
  TP.cap=true;SIG._tun={up:true,base:'https://invalid'};
  globalThis.fetch=async()=>{posts++;throw Error('unexpected post')};
  ID.pin='';await sendTunnel({meta:{sealed:1},blob:new Blob(['x'])});
  ID.pin=PIN;ID.tofu=true;await sendTunnel({meta:{sealed:1},blob:new Blob(['x'])});
  ID.tofu=false;R2.pin_required=posts===0;
  /* a surveyor's mobile data: a photo the office cannot take rests longer each time, a failing way stops everything, a new address starts afresh */
  const ph={id:'restphoto1',meta:{sealed:1},blob:new Blob(['x'])},u0=Date.now();
  TP.hold(ph.id);const r1=TP.rest.get(ph.id)[1]-u0;TP.hold(ph.id);const r2=TP.rest.get(ph.id)[1]-u0;
  for(let i=0;i<20;i++)TP.hold(ph.id);const r9=TP.rest.get(ph.id)[1]-u0;
  R2.rests=!TP.fits(ph)&&TP.fits({...ph,id:'another1'})&&r1>=6e5&&r2>=12e5&&r9<=216e5+5000;
  TP.slow();const s1=TP.until-u0;TP.slow();const s2=TP.until-u0;const shut=!TP.ok()&&TP.can();TP.fresh();
  R2.pauses=s1>=3e4&&s2>=6e4&&shut&&TP.ok();
  R2.big_header=!TP.fits({...ph,id:'another2',meta:{sealed:1,x:'y'.repeat(13000)}});
  let host='',moves=0;
  globalThis.LAD={onTun:h=>{host=h;moves++}};
  async function tun(h,tt){const m={t:'tun',h,tt,n:rid(),ts:NOW()};await SIG._sign(m);return m}
  for(const m of [await tun('newer',20),await tun('newer',20),await tun('older',10),await tun('legacy',0),
                  {...await tun('tampered',30),tt:40}])await SIG.arrived(await seal(m),'nostr');
  R2.tun_order=host==='newer'&&moves===2&&kept('biruni-tunt-'+ROOM)==='20';

  // Send one real probe so PROBES holds its nonce
  const beforeProofN = PC_PROOF_N;
  await probe();
  const nonce = [...PROBES.keys()][0];
  R2.probe_recorded = typeof nonce === 'string' && nonce.length > 0;

  // 1. Unsigned rcgot gives no proof and is refused
  const rf0 = SIG.refused || 0;
  const unsigned = {t:'rcgot', nonce:nonce, rt:Date.now(), items:[], n:rid(), ts:NOW()};
  await SIG.arrived(await seal(unsigned, true), 'nostr');
  await sleep(30);
  R2.rcgot_unsigned_no_proof = PC_PROOF_N === beforeProofN && (SIG.refused || 0) === rf0 + 1;

  // 2. Signed rcgot with matching nonce gives proof once
  const signed1 = {t:'rcgot', tun:await tun('awakened',21), nonce:nonce, rt:Date.now(), items:[], n:rid(), ts:NOW()};
  await SIG._sign(signed1);
  await SIG.arrived(await seal(signed1, true), 'nostr');
  await sleep(30);
  R2.tun_probe=host==='awakened';
  R2.rcgot_signed_ok = PC_PROOF_N === beforeProofN + 1 && PC_PROOF_AT > 0;

  // 3. Replayed rcgot (same nonce and valid signature, fresh envelope id n) gives NO second proof
  const replay = Object.assign({}, signed1, {n:rid(), ts:NOW()});
  const after1 = PC_PROOF_N;
  await SIG.arrived(await seal(replay, true), 'nostr');
  await sleep(30);
  R2.rcgot_replay_no_proof = PC_PROOF_N === after1;

  // 4. Signed rcgot for a nonce this page never sent gives no proof
  const foreign = {t:'rcgot', nonce:'never-sent-nonce', rt:Date.now(), items:[], n:rid(), ts:NOW()};
  await SIG._sign(foreign);
  await SIG.arrived(await seal(foreign, true), 'nostr');
  await sleep(30);
  R2.rcgot_foreign_no_proof = PC_PROOF_N === after1;

  // 5. brTake: initial seq=5 accepted; resent identical seq=5 returns true and NOT refused;
  //    same seq=5 with different text refused; lower seq=4 refused.
  async function mkBrand(seq, name) {
    const l = JSON.stringify({v:1, seq:seq, room:ROOM, made:1700000000, n:name, w:'', ac:'12A594'});
    const text = 'BRBR1|' + hhex(await crypto.subtle.digest('SHA-256', enc.encode(l)));
    const g = await IDSIGN(text);
    return {l:l, ip:g.pub, is:g.sig};
  }
  SIG.refused = 0;
  const b5 = await mkBrand(5, 'Survey Office');
  const okFirst = await brTake(b5);
  const okResend = await brTake({l:b5.l, ip:b5.ip, is:b5.is});
  R2.br_resend_same_ok = okFirst === true && okResend === true && (SIG.refused || 0) === 0;

  const b5diff = await mkBrand(5, 'Other Office');
  const okDiff = await brTake(b5diff);
  R2.br_same_seq_diff_refused = okDiff === false && (SIG.refused || 0) === 1;

  const b4 = await mkBrand(4, 'Survey Office');
  const okLower = await brTake(b4);
  R2.br_lower_seq_refused = okLower === false && (SIG.refused || 0) === 2;

  console.log(JSON.stringify(R2));
  process.exit(0);
})();
""")
    proc2 = subprocess.run([node, script2], capture_output=True, text=True, timeout=60)
    check(proc2.returncode == 0, f"Phase 1 sig Node simulation ran (rc={proc2.returncode}, err={proc2.stderr.strip()[:300]})")
    out2 = proc2.stdout.strip().splitlines()
    R2 = json.loads(out2[-1]) if out2 else {}
    names2 = {
        "bad_rack": "forged, unsigned, mismatched or incomplete receipts keep the original",
        "good_rack": "Python BRAK signatures with Arabic text pass handleAck after drop",
        "pin_required": "no tunnel posts without an explicit pin",
        "signed_refusal": "a refusal the office signed ends the retries and deletes nothing by itself",
        "rests": "a photo the office cannot take rests 10 min, doubled up to 6 h; the others go on",
        "pauses": "a failing way pauses for all photos, doubled; a success or a new address starts afresh",
        "big_header": "a photo whose header is too large for this way is left to the others",
        "tun_order": "equal BRTN2 allowed, stale, forged and downgraded addresses refused",
        "tun_probe": "rcgot teaches the phone the new address",
        "probe_recorded": "probe() records a fresh nonce",
        "rcgot_unsigned_no_proof": "unsigned rcgot gives no proof and is refused",
        "rcgot_signed_ok": "signed rcgot for matching fresh nonce gives proof",
        "rcgot_replay_no_proof": "replayed rcgot (same nonce, new envelope n) gives no second proof",
        "rcgot_foreign_no_proof": "signed rcgot for an unknown nonce gives no proof",
        "br_resend_same_ok": "brand resent with same seq and identical br.l returns true and is not counted as refused",
        "br_same_seq_diff_refused": "brand with same seq and different text is refused and counted",
        "br_lower_seq_refused": "brand with lower seq is refused and counted",
    }
    for k, text in names2.items():
        check(R2.get(k) is True, f"{text} [{k}={R2.get(k)}]")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
