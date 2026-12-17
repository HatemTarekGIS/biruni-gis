"""Local HTTPS and fake cloudflared only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import os
import queue
import socket
import ssl
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from urllib.parse import quote

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import bridge, handover, ladder, parts, server, tunnel


def framed(obj):
    j = json.dumps(obj).encode()
    return len(j).to_bytes(4, "big") + j


def post(body, path=None, method="POST", length=None, ip="192.0.2.1"):
    con = http.client.HTTPSConnection("127.0.0.1", srv.httpd.server_port, context=ssl._create_unverified_context())
    con.request(method, path or url, body, {"Content-Length": str(length or len(body)),
                "Content-Type": "text/plain", "Cf-Connecting-Ip": ip})
    r = con.getresponse()
    data = r.read()
    con.close()
    if not path:
        assert r.getheader("Access-Control-Allow-Origin") == "*"
    return r.status, data


def part(i, **change):
    hdr = dict(base, i=i)
    hdr.update(change)
    iv = os.urandom(12)
    pt = b"BTP1" + framed(hdr) + blob[i*parts.PART:(i+1)*parts.PART]
    code, body = post(iv + srv.ladder._aes.encrypt(iv, pt, None))
    assert code == 200, code
    return srv.ladder.open(body.decode())


with tempfile.TemporaryDirectory() as work:
    srv = server.PhotoServer(os.path.join(work, "photos"), os.path.join(work, "cert"), {}, port=0,
                             addresses=["127.0.0.1"], bind="127.0.0.1")
    try:
        srv.set_ladder(bridge.new_key())
        folder = srv.parts.folder
        url = "/x/" + srv.ladder.topic + "/p"
        meta = dict(id="photo0001", lat=30, lon=31, t=int(time.time()*1000), device_id="testdevice0001")
        jpg = b"\xff\xd8\xff" + os.urandom(550000)
        blob = handover.seal(srv.handover.public, meta, jpg)
        base = dict(id=meta["id"], h=hashlib.sha256(blob).hexdigest(), size=len(blob), k=3, ts=meta["t"],
                    nonce="once", kind="original", meta={"sealed": True})
        assert post(b"", "/x/wrong/p")[0] == 404 and post(b"", method="OPTIONS")[0] == 204
        assert post(b"", length=parts.PART + 16385)[0] == 413
        # cut short by a weak network: never counted as an attack
        raw = ssl._create_unverified_context().wrap_socket(socket.create_connection(("127.0.0.1", srv.httpd.server_port)))
        raw.sendall(f"POST {url} HTTP/1.1\r\nHost: x\r\nContent-Length: 5000\r\n\r\nabc".encode())
        raw.close()
        time.sleep(.3)
        assert not srv._x_fails
        assert part(2)["need"] == [0, 1]
        assert part(2)["need"] == [0, 1]
        assert part(0, size=len(blob)+1)["e"] == "hash"
        part(0)  # lost reply, next attempt starts at zero with a new nonce
        assert part(0, nonce="again")["need"] == [1]
        with patch.object(srv.store, "save", wraps=srv.store.save) as save, ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda _: part(1, nonce="again"), range(2)))
            assert save.call_count == 1
        ack = next(r for r in replies if r.get("status") == 200)
        assert ack["status"] == 200 and ack["nonce"] == "again" and ack["h"] == base["h"], ack
        assert part(0, nonce="replay")["nonce"] == "replay"
        assert srv.events.get_nowait()[0] == "photo" and srv.events.empty()
        for i in range(3):
            reply = part(i, h="0"*64)
        assert reply["e"] == "hash" and not srv.parts.uploads
        assert part(0, meta={"sealed": False})["e"] == "clear"
        assert part(0, ts=0)["e"] == "time"
        for bad in ({"k": 4}, {"size": 0}, {"size": parts.MAX_PHOTO+1}, {"nonce": "X|Y"}, {"id": "../"}):
            assert part(0, **bad)["e"] == "hash"
        assert part(3)["e"] == "hash"
        with patch.object(parts, "RATE", 0):
            assert part(0)["e"] == "rate"
        with patch.object(srv.store, "has_room", return_value=False):
            assert part(0, id="testfull")["e"] == "full"
        with patch.object(parts, "MAX_PER_IP", 1):
            assert part(1, id="other001")["need"] == [0, 2]
            assert part(0, id="other002")["e"] == "busy"
            with patch.object(parts, "GIVE_WAY", -1):
                assert part(0, id="other002")["need"] == [1, 2]
        with patch.object(parts, "MAX_UPLOADS", 1):
            assert part(0, id="other003")["e"] == "busy"
        with patch.object(parts, "MAX_BYTES", parts.PART):
            assert part(0, id="other003")["e"] == "busy"
        with patch.object(parts, "IDLE", 0):
            srv.parts.sweep()
            assert not srv.parts.uploads
        iv = os.urandom(12)
        assert post(iv + srv.ladder._aes.encrypt(iv, b"BTP1bad header", None))[0] == 200
        assert not srv._x_fails
        assert post(b"broken")[0] == 403 and len(srv._x_fails) == 1
        with patch.object(srv, "_x_block_until", time.monotonic()+5):
            assert post(b"blocked")[0] == 429
        # garbage from one address closes the door to that address only
        for _ in range(29):
            post(b"broken")
        assert post(b"broken")[0] == 429 and post(b"broken", ip="192.0.2.9")[0] == 403
        srv._x_fails.clear()
        # an absent or full temporary drive: the office says so, and the phone keeps its photo
        with patch.object(srv, "parts", None):
            assert part(0)["e"] == "full"
        old = srv.path() + "photo?m="
        assert post(jpg, old + "bad") == (400, b"")
        code, body = post(jpg, old + quote(json.dumps(dict(meta, id="photo0002"))))
        j = json.loads(body)
        assert code == 200 and body == json.dumps(dict(ok=True, id="photo0002", c=1,
            h=hashlib.sha256(jpg).hexdigest(), rt=j["rt"])).encode()
        def small(ident, data):
            global blob
            blob = handover.seal(srv.handover.public, dict(meta, id=ident), data)
            return part(0, id=ident, h=hashlib.sha256(blob).hexdigest(), size=len(blob), k=1)

        assert small(meta["id"], jpg[:512])["e"] == "hash"
        assert srv.store.ledger.receipt_info(meta["id"])[1] == base["h"]
        assert small("photo003", b"bad")["status"] == 400
        # the same photo came by the network first; sealed again and again it is acknowledged, saved once, its receipt unchanged
        kept = srv.store.ledger.receipt_info("photo0002")[1]
        while not srv.events.empty():
            srv.events.get_nowait()
        for _ in range(2):
            blob = handover.seal(srv.handover.public, dict(meta, id="photo0002"), jpg)
            for i in range(3):
                r = part(i, id="photo0002", h=hashlib.sha256(blob).hexdigest(), size=len(blob))
            assert r.get("status") == 200 and r["h"] == hashlib.sha256(blob).hexdigest(), r
        assert srv.events.empty() and srv.store.ledger.receipt_info("photo0002")[1] == kept
        with patch.object(srv.store, "save", side_effect=OSError("disk")):
            assert small("photo004", jpg[:512])["e"] == "full"
        srv.store.block_device(meta["device_id"], "blocked")
        refused = small("photo005", jpg[:512])
        assert refused["status"] == 403 and refused["reason"] == "blocked" and refused["is3"]
        assert post(jpg, old + quote(json.dumps(meta))) == (403, json.dumps(
            {"ok": False, "error": "blocked", "reason": "blocked"}).encode())
        for _ in range(60):
            srv._rate_hit(("dev", meta["device_id"]), 60)
        assert small("photo006", jpg[:512])["e"] == "rate"
        assert post(jpg, old + quote(json.dumps(meta))) == (429, b"")
        with patch.object(tempfile, "tempdir", work):
            stale = tempfile.mkdtemp(prefix=parts.PREFIX)
            other = tempfile.mkdtemp(prefix="unrelated-")
            live = parts.PartStore(srv.store)
            for path in (stale, other, live.folder):
                os.utime(path, (1, 1))
            parts._cleanup()
            assert os.path.isdir(live.folder) and os.path.isdir(other) and not os.path.exists(stale)
            live.close()
    finally:
        srv.stop()
    assert not os.path.exists(folder)
print("PASS parts, receipts, replay, limits, expiry, legacy route and shutdown", flush=True)


class Fake:
    def __init__(self, exe, port):
        self.events = queue.Queue()
        self.stopped = threading.Event()
        self.events.put(("url", "https://local.trycloudflare.com"))
        started.put(self)

    def stop(self):
        self.stopped.set()


started = queue.Queue()
with patch.object(bridge, "TUNNEL", "https://{h}.invalid"), patch.object(tunnel, "find_exe", return_value="fake"), \
        patch.object(tunnel, "Tunnel", Fake), patch.object(ladder.TunnelLink, "BACKOFF", 0.1), \
        patch.object(ladder.TunnelLink, "_online", return_value=True) as online:
    link = ladder.TunnelLink(123)
    first = started.get(timeout=2)
    first.events.put(("ended", 1))
    assert first.stopped.wait(2) and started.empty()
    second = started.get(timeout=2)
    assert link.poll() == ("url", "local") and link.poll()[0] == "down"
    second.events.put(("error", "failed"))
    assert second.stopped.wait(2)
    link.stop()
    time.sleep(.3)
    assert started.empty()
    with patch.object(ladder.TunnelLink, "WATCH", .01), patch.object(ladder.TunnelLink, "_reachable", return_value=False) as ping:
        link = ladder.TunnelLink(123, "topic")
        t = started.get(timeout=2)
        assert not t.stopped.wait(.15) and ping.call_count >= 4
        # never reached from here: the office network, not the tunnel - no restart even with internet
        assert not t.stopped.wait(.2)
        ping.side_effect = lambda url, data=None: True
        assert not t.stopped.wait(.1)
        ping.side_effect = None
        ping.return_value = False
        assert t.stopped.wait(2)
        link.stop()
    # an hour without internet here: no restart during it, and a tunnel that died in it is replaced soon after, with no pause
    net = {"on": True}
    with patch.object(ladder.TunnelLink, "WATCH", .02), patch.object(ladder.TunnelLink, "NET_POLL", .02), \
            patch.object(ladder.TunnelLink, "BACKOFF", .05), \
            patch.object(ladder.TunnelLink, "_reachable", side_effect=lambda url, data=None: net["on"]):
        online.side_effect = lambda: net["on"]
        link = ladder.TunnelLink(123, "topic")
        t = started.get(timeout=2)
        time.sleep(.1)
        net["on"] = False
        assert not t.stopped.wait(.4)
        t.events.put(("ended", 1))            # cloudflared gave up meanwhile
        assert t.stopped.wait(2)
        time.sleep(.4)
        assert started.empty()                # no useless tries while there is no internet
        net["on"] = True
        t2 = started.get(timeout=1)
        assert not t2.stopped.wait(.1)
        link.stop()
    # a cut download: tried again by itself, never given up
    tries = []
    with patch.object(tunnel, "find_exe", side_effect=[None, "x", "x", "x"]), \
            patch.object(tunnel, "download", side_effect=lambda **k: tries.append(1) or (_ for _ in ()).throw(
                RuntimeError("the downloaded file is not the pinned cloudflared build"))), \
            patch.object(ladder.random, "uniform", return_value=.001):
        link = ladder.TunnelLink(123)
        assert started.get(timeout=3) and tries == [1]
        link.stop()
    gate = threading.Event()

    class Slow(Fake):
        def __init__(self, *args):
            super().__init__(*args)
            gate.wait(2)

    with patch.object(tunnel, "Tunnel", Slow):
        link = ladder.TunnelLink(123)
        t = started.get(timeout=2)
        link.stop()
        gate.set()
        assert t.stopped.wait(2)
    with patch.object(tunnel, "Tunnel", side_effect=OSError("not pinned")) as refused:
        link = ladder.TunnelLink(123)
        time.sleep(.3)
        assert refused.call_count == 1 and link.poll()[0] == "error"
        link.stop()

# any answer is internet, a refusal too (cloudflare.com answers programs with 403); only no answer is none
for err, want in ((ladder.urllib.error.HTTPError("u", 403, "Forbidden", {}, None), True),
                  (ladder.urllib.error.URLError("no route"), False), (TimeoutError(), False)):
    with patch.object(ladder.urllib.request, "urlopen", side_effect=err):
        assert ladder.TunnelLink._online() is want, err
print("PASS internet check", flush=True)
print("ALL PASS", flush=True)
