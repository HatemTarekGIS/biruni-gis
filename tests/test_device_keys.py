"""Device key continuity (plan C9) and the PC photo server's limits (C10):
- an item signed by the phone's device key (dp/ds, BDK1|id|t|sha256) is verified; the first key per member is kept in
  devices.json (public keys only); the same key later is fine (dev_ok True);
- another key, or no signature once a key is on file, is a new device: per-member QR mode refuses it ("approve it in
  the team list") and keeps the pending key; shared mode takes it and marks it (dev_ok False, dev_new True);
- approving the pending key lets the new phone in; forgetting the key makes the next phone the first again;
- a phone that never signs (an older page) is accepted as before, not verified;
- a tampered body or a signature over another id fails verification;
- PC server limits: the wrong-token limiter, 429 per device and per address, 507 on a full disk, the personal QR
  secrets stored encrypted (secret_p), the camera-time shift flag (taken_raw / time_shift)."""
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.vendor import ensure_vendor  # noqa: E402

ensure_vendor()
from cryptography.hazmat.primitives import hashes  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402

from biruni.field_photos import server  # noqa: E402

failures = []


def check(cond, msg):
    print(f"  [{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    if not cond:
        failures.append(msg)


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class Phone:
    """A phone's device key: signs what sealItem signs."""

    def __init__(self):
        self.sk = ec.generate_private_key(ec.SECP256R1())
        self.dp = b64u(self.sk.public_key().public_bytes(serialization.Encoding.X962,
                                                         serialization.PublicFormat.UncompressedPoint))

    def sign(self, meta, data, **over):
        m = dict(meta)
        text = server.device_text(m, data)
        r, s = decode_dss_signature(self.sk.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
        m.update(dp=self.dp, ds=b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big")))
        m.update(over)
        return m


JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF\x00" + os.urandom(1500) + b"\xff\xd9"
work = tempfile.mkdtemp(prefix="biruni_devkeys_")
n = [0]


def meta(**kw):
    n[0] += 1
    t = int(time.time() * 1000)
    return dict({"id": "dk-photo-%04d" % n[0], "lat": 30.04, "lon": 31.23, "acc": 4, "t": t, "device_id": "DEVICE0001"}, **kw)


def body():
    return JPEG + os.urandom(16)


try:
    print("=== device keys: shared mode ===", flush=True)
    st = server.PhotoStore(os.path.join(work, "shared"))
    a, b = Phone(), Phone()
    data = body()
    rec, new = st.save(a.sign(meta(), data), data)
    check(rec.get("dev_ok") is True, "a signed item from a first phone is verified (dev_ok)")
    devs = server.read_devices(st.folder)["devices"]
    check(devs.get("DEVICE0001", {}).get("pub") == a.dp and set(devs["DEVICE0001"]) <= {"pub", "first", "last", "name", "pending"},
          "the first key is kept (public key only)")
    check("BEGIN" not in open(os.path.join(st.folder, "devices.json")).read(), "devices.json holds no private key")
    data = body()
    rec, _ = st.save(a.sign(meta(), data), data)
    check(rec.get("dev_ok") is True and not rec.get("dev_new"), "the same phone again is still verified")
    data = body()
    rec, _ = st.save(b.sign(meta(), data), data)
    check(rec.get("dev_ok") is not True and rec.get("dev_new") is True,
          "another phone for the same device id is taken in shared mode, marked as a new device, not verified")
    check(server.read_devices(st.folder)["devices"]["DEVICE0001"]["pending"][-1]["pub"] == b.dp, "its key waits as pending")
    data = body()
    rec, _ = st.save(meta(), data)
    check(rec.get("dev_ok") is not True and rec.get("dev_new") is True, "an unsigned item once a key is on file is a new device too")
    data = body()
    data2 = body()
    m2 = a.sign(meta(), data)   # signature made over another body
    rec, _ = st.save(m2, data2)
    check(rec.get("dev_ok") is not True, "a signature over other bytes does not verify")
    m3 = a.sign(meta(), data2)
    m3["id"] = "dk-photo-9999"
    rec, _ = st.save(m3, data2)
    check(rec.get("dev_ok") is not True, "a signature over another id does not verify")
    check(st.approve_device("DEVICE0001") is True and server.read_devices(st.folder)["devices"]["DEVICE0001"]["pub"] == b.dp,
          "approving makes the pending key the one on file")
    data = body()
    rec, _ = st.save(b.sign(meta(), data), data)
    check(rec.get("dev_ok") is True, "the approved phone is verified now")
    check(st.forget_device("DEVICE0001") is True and "DEVICE0001" not in server.read_devices(st.folder)["devices"],
          "forgetting drops the key on file")
    data = body()
    c = Phone()
    rec, _ = st.save(c.sign(meta(), data), data)
    check(rec.get("dev_ok") is True, "the next phone that signs becomes the first again")
    # a phone that never signs: as before
    data = body()
    rec, _ = st.save(meta(device_id="OLDPHONE01"), data)
    check(rec.get("dev_ok") is not True and not rec.get("dev_new") and "OLDPHONE01" not in server.read_devices(st.folder)["devices"],
          "a phone that never signs is accepted, not verified, and nothing is recorded for it")

    print("=== device keys: personal QR mode ===", flush=True)
    st2 = server.PhotoStore(os.path.join(work, "personal"))
    st2.set_qr_mode("per_surveyor")
    ali = st2.issue_surveyor_key("Ali")
    p1, p2 = Phone(), Phone()
    data = body()
    rec, _ = st2.save(p1.sign(meta(sk=ali["secret"]), data), data)
    check(rec.get("dev_ok") is True and rec.get("surveyor") == "Ali", "the member's first phone is verified")
    data = body()
    refused = None
    try:
        st2.save(p2.sign(meta(sk=ali["secret"]), data), data)
    except server.BlockedDeviceError as e:
        refused = e
    check(refused is not None and "approve it in the team list" in refused.reason,
          "another phone for the same member is refused with the reason (%s)" % (refused and refused.reason))
    check(ali["id"] in st2.pending_devices(), "the refused phone's key waits as pending for the team list")
    rej = open(os.path.join(st2.folder, server.REJECTED_NAME), encoding="utf-8").read()
    check("approve it in the team list" in rej, "the refusal is in the rejected list")
    data = body()
    refused = None
    try:
        st2.save(meta(sk=ali["secret"]), data)
    except server.BlockedDeviceError as e:
        refused = e
    check(refused is not None, "an unsigned item for a member with a phone on file is refused too")
    check(st2.approve_device(ali["id"]) is True, "the owner approves")
    data = body()
    rec, _ = st2.save(p2.sign(meta(sk=ali["secret"]), data), data)
    check(rec.get("dev_ok") is True, "the new phone is let in and verified")

    print("=== surveyor secrets and the server's limits ===", flush=True)
    raw = open(os.path.join(st2.folder, server.SURVEYOR_KEYS_NAME), encoding="utf-8").read()
    check(ali["secret"] not in raw and "secret_p" in raw, "personal QR secrets are not on disk in plain text (secret_p)")
    back = server.read_surveyor_keys(st2.folder)
    check(any(s.get("secret") == ali["secret"] for s in back["surveyors"].values()), "they read back as before")
    old = os.path.join(work, "plain")
    os.makedirs(old)
    with open(os.path.join(old, server.SURVEYOR_KEYS_NAME), "w", encoding="utf-8") as f:
        json.dump({"qr_mode": "per_surveyor", "surveyors": {"srv_1": {"id": "srv_1", "name": "Old", "secret": "S" * 20}}}, f)
    st3 = server.PhotoStore(old)
    raw = open(os.path.join(old, server.SURVEYOR_KEYS_NAME), encoding="utf-8").read()
    check("S" * 20 not in raw and "secret_p" in raw, "a file written before secrets were protected is rewritten encrypted")
    check(st3.has_room(1) is True and st3.has_room(1 << 60) is False, "has_room says no when the drive cannot hold more")

    # camera time vs phone time
    t_now = int(time.time() * 1000)
    rec = server.clean_meta({"id": "dk-time-0001", "lat": 30.0, "lon": 31.0, "t": t_now + 3 * 3600 * 1000, "tu": 1,
                             "dt": -3 * 3600 * 1000})
    check(rec.get("time_shift") is True and rec.get("taken_raw"), "a phone clock corrected by more than an hour keeps the raw time and is flagged (time_shift, taken_raw)")


    print("=== the photo server's limits ===", flush=True)
    import http.client
    import socket
    import ssl
    import urllib.parse

    def free_pair():
        for _ in range(50):
            with socket.socket() as sk_:
                sk_.bind(("127.0.0.1", 0))
                pt = sk_.getsockname()[1]
            try:
                with socket.socket() as a_, socket.socket() as b_:
                    a_.bind(("0.0.0.0", pt))
                    b_.bind(("0.0.0.0", pt + 1))
                return pt
            except OSError:
                continue
        raise RuntimeError("no two free ports")

    port = free_pair()
    TEXTS = {"title": "t", "intro": "x", "start": "S", "waiting": "w", "shoot": "T", "note": "n", "sent": "s",
             "queued": "q", "connected": "c", "lost": "l", "denied": "d", "insecure": "i"}
    srv = server.PhotoServer(os.path.join(work, "srv"), os.path.join(work, "cert"), {"en": TEXTS}, "en", [], port,
                             ["127.0.0.1"])
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    def req(method, path, body=None, headers=None):
        try:
            c = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=15)
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse()
            data = r.read()
            c.close()
            return r.status, data
        except (ConnectionError, http.client.HTTPException, OSError):
            return 0, b""

    def send(m, data=None, headers=None):
        data = data or body()
        q = urllib.parse.quote(json.dumps(m))
        h = {"Content-Type": "image/jpeg"}
        h.update(headers or {})
        return req("POST", f"{srv.path()}photo?m={q}", data, h)[0]

    st_, _ = req("GET", srv.path() + "ping")
    check(st_ == 200, "the server answers on its token path")
    # a device that sends too fast is slowed (60 a minute per device id)
    codes = [send(meta(device_id="FLOODDEV01", t=int(time.time() * 1000))) for _ in range(63)]
    check(codes.count(200) == 60 and codes[-1] == 429, "a device id is limited to 60 items a minute (429 after that): %s" % sorted(set(codes)))
    # a wrong token from one address is limited: 30 a minute, then silence
    atk = {"Cf-Connecting-Ip": "203.0.113.9"}
    res = [req("GET", "/nope-%d/" % i, headers=atk)[0] for i in range(34)]
    check(set(res[:30]) == {404} and 0 in res[30:] or all(r in (0, 404) for r in res[30:]),
          "wrong tokens are answered with 404")
    st_, _ = req("GET", srv.path() + "ping", headers=atk)
    check(st_ in (0, 404), "after 30 wrong tokens in a minute that address gets nothing, even the right token (%s)" % st_)
    st_, _ = req("GET", srv.path() + "ping", headers={"Cf-Connecting-Ip": "203.0.113.10"})
    check(st_ == 200, "another address is not affected")
    # a full disk is told to the phone so that it keeps the photo (507)
    srv.store.has_room = lambda need: False
    check(send(meta(device_id="DISKDEV001")) == 507, "under 2 GB free the photo is answered 507 (the phone keeps it and retries)")
    srv.stop() if hasattr(srv, "stop") else None
finally:
    shutil.rmtree(work, ignore_errors=True)

print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
