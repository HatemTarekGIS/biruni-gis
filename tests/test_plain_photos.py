r"""Photos sent as normal pictures (field_photos/plain.py): the office's choice, recommended and the default.

- Python and the phone page make the very same bytes, and a picture viewer still reads the file;
- nobody without the office's QR code can make one: a wrong code, a changed picture, changed data, a changed tag;
- the member's secret code is not in the file, and the tag says whose it was;
- the choice reaches phones only in the list signed by the office's real pin: every way to switch sealing off from
  outside is tried;
- sealed and plain items both open, before and after a switch; Drive, .bfp, bundles and the backup PC.

Run:  engine\bin\python-qgis.bat tests\test_plain_photos.py
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import QgsApplication  # noqa: E402
from qgis.PyQt.QtGui import QImage  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from biruni.field_photos import bridge, drive, emergency, envelope, handover, plain, recipients, server  # noqa: E402
from biruni.field_photos.handover import HandoverKey  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def why(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        return str(e) or type(e).__name__
    return ""


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


work = tempfile.mkdtemp(prefix="biruni_plain_")
try:
    img = QImage(64, 48, QImage.Format.Format_RGB32)
    img.fill(0x2277AA)
    jpg_p, png_p = os.path.join(work, "a.jpg"), os.path.join(work, "a.png")
    img.save(jpg_p, "JPG")
    img.save(png_p, "PNG")
    with open(jpg_p, "rb") as f:
        JPG = f.read()
    with open(png_p, "rb") as f:
        PNG = f.read()
    K, K2 = bridge.new_key(), bridge.new_key()
    SK = "member-secret-0123456789"
    DEV = "dev-plain-01"
    META = {"id": "ph-plain-0001", "t": 1766100000000, "lat": 30.1, "lon": 31.2, "device_id": DEV, "by": "أحمد"}
    pa = plain.auth(K)

    # ---- the format ------------------------------------------------------------------------------------------------
    one = plain.wrap(JPG, dict(META, sk=SK), pa, SK)
    check(SK.encode() not in one, "the member's secret code is nowhere in the file")
    check(plain.is_plain(one) and one.startswith(JPG), "the picture comes first, untouched")
    for name, raw in (("jpg", JPG), ("png", PNG)):
        p = os.path.join(work, "v." + name)
        with open(p, "wb") as f:
            f.write(plain.wrap(raw, META, pa))
        q = QImage(p)
        check(not q.isNull() and q.width() == 64, f"a picture reader opens the plain .{name}")
    m, d = plain.open_item(one, [pa], [SK])
    check(d == JPG and m == dict(META, sk=SK), "it opens, and the tag says which member's code made it")
    m, d = plain.open_item(plain.wrap(JPG, dict(META, sk="liar"), pa), [pa], [SK])
    check("sk" not in m, "a code claimed inside the data counts for nothing")
    check(why(plain.open_item, plain.wrap(JPG, META, plain.auth(K2)), [pa], [SK]) == "not from this office's code",
          "made with another office's code: refused")
    check(why(plain.open_item, plain.wrap(JPG, META, pa, "unknown"), [pa], [SK]) == "not from this office's code",
          "made with an unknown member's code: refused")
    for at, what in ((30, "the picture"), (len(JPG) + 5, "the data"), (len(one) - 20, "the tag")):
        t = bytearray(one)
        t[at] ^= 1
        check(why(plain.open_item, bytes(t), [pa], [SK]) == "not from this office's code", f"{what} changed: refused")
    t = bytearray(one)
    t[-8:-4] = (10 ** 9).to_bytes(4, "big")
    check(why(plain.open_item, bytes(t), [pa], [SK]) == "damaged", "an impossible length: refused")
    check(not plain.is_plain(b"\x02" + one) and not plain.is_plain(b"\x01" + one), "a sealed item is never taken for a plain one")
    check(why(plain.wrap, b"\x02abc", META, pa) != "" and why(plain.wrap, JPG, dict(META, note="x" * 70000), pa) != "",
          "data that looks sealed, and too much data, are not wrapped")

    # ---- the office's computer ---------------------------------------------------------------------------------------
    cert = os.path.join(work, "cert")
    photos = os.path.join(work, "photos")
    os.makedirs(photos)
    srv = server.PhotoServer(photos, cert, server.all_phone_texts(), port=0, bind="127.0.0.1")
    entry = srv.store.issue_surveyor_key("Mona")
    sec = entry.get("secret") or (entry.get("entry") or {}).get("secret")
    srv.set_plain_auth(K, local=False)
    sealed_outer = {"id": META["id"], "sealed": 1}

    def send(blob, **over):
        return srv.take_photo(dict(sealed_outer, **over), blob, "127.0.0.1")

    code, obj = send(plain.wrap(JPG, META, pa))
    check(code == 200 and obj["h"] == hashlib.sha256(plain.wrap(JPG, META, pa)).hexdigest(),
          "a plain photo is received; the receipt names the phone's own file")
    rec = srv.store.records[META["id"]]
    with open(rec["photo"], "rb") as f:
        check(f.read() == JPG, "the office keeps the picture exactly as taken")
    code, _ = send(plain.wrap(JPG, META, pa))
    check(code == 200 and len(srv.store.records) == 1, "the same photo again: one record")
    m2 = dict(META, id="ph-plain-0002")
    code, _ = send(plain.wrap(PNG, m2, pa, sec), id=m2["id"])
    check(code == 200 and srv.store.records[m2["id"]]["surveyor"] == "Mona", "a member's own code: the member's name")
    code, obj = send(plain.wrap(JPG, dict(META, id="ph-bad-1"), plain.auth(K2)), id="ph-bad-1")
    check(code == 403 and obj.get("reason") and "ph-bad-1" not in srv.store.records, "a stranger's photo: refused with the reason")
    code, _ = send(plain.wrap(b"MZ" + b"\0" * 500, dict(META, id="ph-bad-2"), pa), id="ph-bad-2")
    check(code == 400 and "ph-bad-2" not in srv.store.records, "a program with a valid tag: not a photo, refused")
    code, _ = send(one[:-1] + b"X", id="ph-bad-3")
    check(code == 400, "neither sealed nor plain: refused")
    check(srv.handover.last_sealed == 0, "plain photos do not count as photos that need the keys")
    m3 = dict(META, id="ph-sealed-1")
    code, _ = send(handover.seal(srv.handover.public, m3, JPG), id=m3["id"])
    check(code == 200 and srv.handover.last_sealed > 0, "a sealed photo still opens, and is remembered as one")
    srv.store.revoke_surveyor_key(entry.get("id") or (entry.get("entry") or {}).get("id"))
    code, obj = send(plain.wrap(PNG, dict(META, id="ph-revoked-1"), pa, sec), id="ph-revoked-1")
    check(code == 403 and "ph-revoked-1" not in srv.store.records, f"a revoked member's code: refused ({code} {obj})")
    srv.set_plain_auth(K2)
    m4 = dict(META, id="ph-oldqr")
    code, _ = send(plain.wrap(JPG, m4, pa), id=m4["id"])
    check(code == 200, "taken before the QR code was replaced: still opens")
    check(len(plain.remembered(cert)) == 2, "the office's codes are remembered, protected")
    with open(os.path.join(cert, plain.FILE), encoding="ascii") as f:
        check(pa.hex() not in f.read(), "and not readable in the file")

    # ---- Google Drive ------------------------------------------------------------------------------------------------
    def drv(blob, name=None, dev=DEV, ext="jpg"):
        name = name or f"000001-{hashlib.sha256(blob).hexdigest()[:12]}.{ext}"
        return drive.take_blob(blob, dev, name, drive.auth_keys(K2, None), srv.handover.kid, drive.room_tag(K2),
                               srv.handover, srv.store)

    md = dict(META, id="ph-drive-1")
    r, new = drv(plain.wrap(JPG, md, pa))
    check(new and r["route"] == "drive", "a plain .jpg in Drive is taken in")
    r, new = drv(plain.wrap(PNG, dict(META, id="ph-drive-2"), pa), ext="png")
    check(new, "a plain .png in Drive is taken in")
    check("another phone" in why(drv, plain.wrap(JPG, md, pa), dev="other"), "copied into another phone's folder: refused")
    check("name" in why(drv, plain.wrap(JPG, md, pa), name="000001-000000000000.jpg"), "renamed: refused")
    check(why(drv, JPG) == "not a photo from this office's phones", "a stranger's ordinary picture: refused")
    check(why(drv, plain.wrap(PNG, md, pa)) != "", "a .png under the name .jpg: refused")
    check(why(drv, plain.wrap(JPG, dict(md, id="x-9"), plain.auth(bridge.new_key()))) == "not from this office's code",
          "tagged by another office: refused")
    for bad in ("../000001-000000000000.jpg", "000001-000000000000.jpg.exe", "000001-000000000000.svg"):
        check(why(drv, plain.wrap(JPG, md, pa), name=bad) != "", f"the name {bad}: refused")

    # ---- the choice ----------------------------------------------------------------------------------------------------
    f1 = os.path.join(work, "office1")
    office = HandoverKey(f1)
    check(recipients.signed(f1, office.public, K) is None and not recipients.is_plain(f1), "no choice yet: no list, phones seal")
    recipients.set_plain(f1, True, auto=True)
    check(recipients.is_plain(f1) and not recipients.chosen(f1), "a new office's default is not a choice")
    l_plain = json.loads(recipients.signed(f1, office.public, K)["l"])
    check(l_plain["plain"] == 1, "the signed list says it")
    s0 = recipients.load(f1)["seq"]
    recipients.set_plain(f1, False)
    check(recipients.load(f1)["seq"] > s0 and "plain" not in json.loads(recipients.signed(f1, office.public, K)["l"]),
          "encrypting: a newer list that does not mention it, as lists always were")
    recipients.set_plain(f1, True)
    bpc = HandoverKey(os.path.join(work, "bpc"))
    recipients.add(f1, bpc.public, "backup", office_pub=office.public)
    check(recipients.is_plain(f1) and recipients.chosen(f1), "the choice survives adding a backup computer")
    kept = recipients.load(f1)
    f2 = os.path.join(work, "office2")
    recipients.set_plain(f2, True, auto=True)
    enc = {"seq": 5, "r": kept["r"]}
    recipients.merge(f2, enc)
    check(not recipients.is_plain(f2) and len(recipients.load(f2)["r"]) == 1,
          "a restored key backup replaces a new computer's default, even when the backup is older")

    # ---- reminders -------------------------------------------------------------------------------------------------------
    now = 1_800_000_000
    st = {}
    check(plain.keys_quiet(f1, st.get, now), "plain and nothing sealed lately: the key reminders rest")
    st[plain.LAST_SEALED] = str(now - 5 * 86400)
    check(not plain.keys_quiet(f1, st.get, now), "a sealed photo came in this month: they stay")
    st = {"biruni/field-photos/drive-archive-format": "aes"}
    check(not plain.keys_quiet(f1, st.get, now), "an encrypted archive: they stay")
    check(not plain.keys_quiet(f2, {}.get, now), "an office that encrypts: they stay")

    # ---- the backup computer and the emergency key --------------------------------------------------------------------------
    pack = recipients.open_office_pack(bpc, recipients.office_pack(bpc.public, {"a": K}, None, office.public))
    bstore = server.PhotoStore(os.path.join(work, "bphotos"))
    fp = os.path.join(work, "x.jpg")
    with open(fp, "wb") as f:
        f.write(plain.wrap(JPG, META, pa))
    fq = os.path.join(work, "y.jpg")
    with open(fq, "wb") as f:
        f.write(plain.wrap(JPG, META, plain.auth(K2)))
    res = recipients.import_files([fp, fq], bstore, bpc, pack)
    check(res["imported"] == 1 and len(res["refused"]) == 1, "a backup computer takes the office's plain photos, not others'")
    check("not encrypted" in why(emergency.open_blob, bpc._key, plain.wrap(JPG, META, pa)), "the emergency key says it is not needed")

    # ---- the phone (node): same bytes, and nobody outside the office can switch sealing off ------------------------------------
    sk_id, pin = bridge.identity(K)
    room = K[:12]

    def make_rl(signer, lst):
        t = recipients.canonical(lst)
        ip, sig = recipients.sign_with(signer, t)
        return {"l": t, "ip": ip, "is": sig}

    base = {"v": 1, "seq": 30_000_000, "room": room, "made": 1,
            "r": [{"k": office.kid, "p": office.public, "role": "office", "scope": list(recipients.KINDS), "n": ""}]}
    P = dict(base, plain=1)
    case = {"office": office.public, "other": bpc.public, "data": b64u(JPG), "meta": dict(META, sk=SK),
            "plain": make_rl(sk_id, P), "sealed": make_rl(sk_id, dict(base, seq=30_000_001)),
            "forged": make_rl(bridge.identity(K2)[0], P), "room": make_rl(sk_id, dict(P, room="otherroom123")),
            "again": make_rl(sk_id, dict(P, seq=30_000_002))}
    pg = server.PAGE
    js = pg[pg.index("const H64="):pg.index("const sleepH=")] + pg[pg.index("/* ---- no-loss P3"):pg.index("/* the link's offer and answer, short")]
    js += pg[pg.index("async function sealFor("):pg.index("/* ---- no-loss P3")] if "async function sealFor(" not in js else ""
    script = os.path.join(work, "p.js")
    with open(script, "w", encoding="utf-8") as f:
        f.write("globalThis.crypto = globalThis.crypto||require('crypto').webcrypto;\nconst store={};"
                "globalThis.localStorage={getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=v},removeItem:k=>{delete store[k]}};\n"
                "const PIN=process.argv[3]==='pin';globalThis.location={hostname:'example.com',hash:'#k=" + K
                + "'+(PIN?'&i=" + pin + "':'')};\nglobalThis.WebSocket=class{close(){}};globalThis.fetch=async()=>({ok:false});\n")
        f.write(bridge._core() + "\nfunction keep(k,v){if(v==null)delete store[k];else store[k]=v}function kept(k){return store[k]??null}\n")
        f.write("let KEYB='" + K + "',ROOM='" + room + "',PCKEY='" + office.public + "',SURVKEY='';\n" + js + r"""
(async()=>{const c=JSON.parse(require('fs').readFileSync(process.argv[2],'utf8'));await bridgeKey(KEYB);const r={};
 const raw=H64.dec(c.data),item=()=>({meta:Object.assign({},c.meta),blob:new Blob([raw])});
 const first=async()=>new Uint8Array(await (await sealItem(item())).arrayBuffer())[0];
 r.none=[plainOn(),await first()];
 await rlTake(c.forged);r.forged=plainOn();await rlTake(c.room);r.room=plainOn();
 await rlPk(c.office,null);r.bare=plainOn();
 await rlTake(c.plain);r.plain=plainOn();
 const b=await sealItem(item());r.kind=await plainKind(b);r.bytes=H64.enc(await b.arrayBuffer());
 r.sealedKind=await plainKind(new Blob([new Uint8Array([2]),b]));
 PCKEY=c.other;r.otherKey=plainOn();PCKEY=c.office;
 store['biruni-sq-'+ROOM]=JSON.stringify({rl:30000001});r.floor=plainOn();delete store['biruni-sq-'+ROOM];
 const t=ID.tofu;ID.tofu=true;r.tofu=plainOn();ID.tofu=t;const p0=ID.pin;ID.pin=null;r.nopin=plainOn();ID.pin=p0;
 await rlTake(c.sealed);r.off=[plainOn(),await first()];
 await rlTake(c.plain);r.rollback=plainOn();
 await rlTake(c.again);r.again=plainOn();
 console.log(JSON.stringify(r))})().catch(e=>{console.error(String(e&&e.stack||e));process.exit(2)});
""")
    cp = os.path.join(work, "c.json")
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(case, f)
    node = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
    for mode in ("pin", "nopin"):
        pr = subprocess.run([node, script, cp, mode], capture_output=True, text=True, timeout=60)
        check(pr.returncode == 0, f"[{mode}] the page's code ran ({pr.stderr.strip()[:500]})")
        r = json.loads(pr.stdout.strip().splitlines()[-1]) if pr.returncode == 0 else {}
        check(r.get("none") == [False, 1], f"[{mode}] with no list the phone seals")
        check(r.get("forged") is False and r.get("room") is False and r.get("bare") is False,
              f"[{mode}] another signer, another room, a bare hello: still seals")
        if mode == "nopin":
            check(r.get("plain") is False and r.get("again") is False, "[nopin] a link without the office's pin never stops sealing")
            continue
        check(r.get("plain") is True and r.get("kind") == "jpg" and r.get("sealedKind") == "", "[pin] the office's list: normal pictures")
        got = base64.urlsafe_b64decode(r["bytes"] + "=" * (-len(r["bytes"]) % 4))
        m, d = plain.open_item(got, [pa], [SK])
        check(d == JPG and m["id"] == META["id"] and m["sk"] == SK and SK.encode() not in got, "[pin] the office opens the phone's own file")
        js_meta = json.loads(got[len(JPG):-plain.TAIL].decode("utf-8"))
        check(plain.wrap(JPG, dict(js_meta, sk=SK), pa, SK) == got, "[pin] Python makes the very same bytes")
        check(r["otherKey"] is False and r["floor"] is False and r["tofu"] is False and r["nopin"] is False,
              "[pin] another office key, a newer list announced, a first-seen pin, no pin: seals")
        check(r["off"] == [False, 1], "[pin] the office turns encryption on: the phone seals again")
        check(r["rollback"] is False and r["again"] is True, "[pin] the old list cannot be played back; a newer one counts")

    # ---- the pages -----------------------------------------------------------------------------------------------------------------
    pub = bridge.phone_page(server.all_phone_texts()) if bridge.phone_page.__code__.co_argcount else bridge.phone_page()
    pub = pub if isinstance(pub, str) else pub.decode("utf-8")
    check("__PLAIN" not in pub, "the published page has no unfilled place, and carries no key")
    check(b"__PLAIN" not in srv.page and plain.auth(K2) not in srv.page and b64u(plain.auth(K2)).encode() not in srv.page,
          "through the bridge the server's page carries no check key")
    srv.set_plain_auth(K2, local=True)
    check(b64u(plain.auth(K2)).encode() in srv.page and b"PLAIN_LOCAL=''==='1'" in srv.page, "nearby phones: the check key, and sealing on")
    recipients.set_plain(cert, True)
    srv.refresh_recipients()
    check(b"PLAIN_LOCAL='1'==='1'" in srv.page and srv._plain_now(), "nearby phones follow the office's choice at once")
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
