r"""The internet is lost and comes back, on the phone or on the computer: the two sides find each other again by
themselves, and everything made in between arrives - the real phone page and the real hidden receiver, on this PC.

Eight relays and the tunnel are stood in for by local servers that can cut one side off in two ways: "close" (the
connections break, new ones are refused) and "black" (they stay open and nothing passes: what a changed network does).
The direct channel between the two is switched off, as on mobile data.

Run:  engine\bin\python-qgis.bat tests\test_outage_e2e.py            (30 s without internet each)
      set BIRUNI_OUTAGE=pc:black:3600 to run one long case: side (phone|pc) : how (close|black) : seconds
"""
import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


PORTS = [free_port() for _ in range(8)]
SRV_PORT, TUN_PORT = free_port(), free_port()
os.environ["BIRUNI_BRIDGE_RELAYS"] = " ".join(f"ws://127.0.0.1:{p}" for p in PORTS)
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
os.environ["BIRUNI_BRIDGE_MQTT"] = ""
os.environ["BIRUNI_BRIDGE_TUNNEL"] = "https://127.0.0.1:{h}"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = ("--disable-gpu --no-sandbox --disable-background-timer-throttling "
                                            "--disable-renderer-backgrounding")

from PyQt6.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript  # noqa: E402

app = QGuiApplication(sys.argv[:1])
from biruni.field_photos import bridge  # noqa: E402
from biruni.field_photos.server import PhotoServer, phone_texts  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(cond, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.03)
    return False


CUT = {"phone": "", "pc": ""}     # side -> "" | "close" | "black"


class Relay:
    """A Nostr relay that knows which side a socket belongs to (by its Origin) and can cut that side off."""

    def __init__(self, port):
        self.port, self.lock, self.conns = port, threading.Lock(), {}
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(32)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            c, _ = self.sock.accept()
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        try:
            f = c.makefile("rb")
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                b = f.read(1)
                if not b:
                    return
                head += b
            low = head.decode("latin1").lower()
            side = "phone" if "phone.invalid" in low else "pc"
            if CUT[side]:
                c.close()
                return
            k = [ln.split(b":", 1)[1].strip() for ln in head.split(b"\r\n")
                 if ln.lower().startswith(b"sec-websocket-key")][0]
            acc = base64.b64encode(hashlib.sha1(k + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
            c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      b"Sec-WebSocket-Accept: " + acc + b"\r\n\r\n")
            with self.lock:
                self.conns[c] = {"side": side, "subs": [], "dead": False}
            while True:
                b0, b1 = f.read(2)
                n = b1 & 127
                if n == 126:
                    n = struct.unpack(">H", f.read(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", f.read(8))[0]
                mask = f.read(4) if b1 & 128 else bytes(4)
                raw = f.read(n)
                data = bytes(x ^ mask[i % 4] for i, x in enumerate(raw))
                me = self.conns[c]
                if me["dead"]:
                    continue              # a socket the changed network left open: deaf for good, also afterwards
                if b0 & 15 == 8:
                    break
                if b0 & 15 == 1:
                    self._msg(c, me, json.loads(data.decode("utf-8")))
        except (OSError, ValueError, KeyError, IndexError):
            pass
        finally:
            with self.lock:
                self.conns.pop(c, None)
            try:
                c.close()
            except OSError:
                pass

    def cut(self, side, how):
        with self.lock:
            mine = [(c, v) for c, v in self.conns.items() if v["side"] == side]
        for c, v in mine:
            v["dead"] = True
            if how == "close":
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def _send(self, c, obj):
        d = json.dumps(obj).encode("utf-8")
        h = bytes([0x81]) + (bytes([len(d)]) if len(d) < 126 else bytes([126]) + struct.pack(">H", len(d))
                             if len(d) < 65536 else bytes([127]) + struct.pack(">Q", len(d)))
        try:
            c.sendall(h + d)
        except OSError:
            pass

    def _msg(self, c, me, msg):
        if msg[0] == "REQ":
            if msg[2].get("limit") != 0:
                me["subs"].append((msg[1], set(msg[2].get("#t", []))))
            self._send(c, ["EOSE", msg[1]])
        elif msg[0] == "EVENT":
            ev = msg[1]
            self._send(c, ["OK", ev["id"], True, ""])
            topics = {t[1] for t in ev["tags"] if t[0] == "t"}
            with self.lock:
                to = [(o, s) for o, v in self.conns.items() if not v["dead"] for s, w in v["subs"] if w & topics]
            for o, s in to:
                self._send(o, ["EVENT", s, ev])


class TunnelGate:
    """The quick tunnel: a TCP way to the photo server that is shut while either side has no internet."""

    def __init__(self, port, to):
        self.to, self.open = to, set()
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(32)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            c, _ = self.sock.accept()
            if CUT["phone"] or CUT["pc"]:
                c.close()
                continue
            try:
                s = socket.create_connection(("127.0.0.1", self.to), 5)
            except OSError:
                c.close()
                continue
            self.open |= {c, s}
            for a, b in ((c, s), (s, c)):
                threading.Thread(target=self._pipe, args=(a, b), daemon=True).start()

    def _pipe(self, a, b):
        try:
            while True:
                d = a.recv(65536)
                if not d:
                    break
                b.sendall(d)
        except OSError:
            pass
        for x in (a, b):
            self.open.discard(x)
            try:
                x.close()
            except OSError:
                pass

    def cut(self):
        for x in list(self.open):
            try:
                x.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def cut(side, how):
    CUT[side] = how
    for r in relays:
        r.cut(side, how)
    gate.cut()


work = tempfile.mkdtemp(prefix="biruni-outage-")
relays = [Relay(p) for p in PORTS]
gate = TunnelGate(TUN_PORT, SRV_PORT)
texts = {"en": phone_texts(lambda s: s)}
srv = PhotoServer(os.path.join(work, "photos"), os.path.join(work, "cert"), texts, "en", (), SRV_PORT, ["127.0.0.1"],
                  bind="127.0.0.1")
key = bridge.new_key()
srv.set_ladder(key)
srv.set_tunnel(str(TUN_PORT))
host = bridge.BridgeHost(srv.url("127.0.0.1") + "bridge#" + bridge.host_frag(key))
got_pos, last_up = {}, [0]


def drain():
    while not srv.events.empty():
        e = srv.events.get_nowait()
        if e[0] == "pos" and e[1].get("seq"):
            got_pos[e[1]["seq"]] = got_pos.get(e[1]["seq"], 0) + 1
        if e[0] == "bridge" and e[1].get("type") == "relays":
            last_up[0] = max(last_up[0], (e[1].get("kinds") or {}).get("nostr") or 0)


def relays_up():
    drain()
    return last_up[0] >= 5


check(wait(relays_up, 60), f"the computer is on its relays ({last_up[0]})")


class Phone(QWebEnginePage):
    def __init__(self, prof):
        super().__init__(prof)
        self.certificateError.connect(lambda err: err.acceptCertificate())

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        print("phone js:", message, line, flush=True)


profile = QWebEngineProfile.defaultProfile()
phone = Phone(profile)
nortc = QWebEngineScript()     # mobile data: no direct channel can be opened
nortc.setSourceCode("{const R=window.RTCPeerConnection;window.RTCPeerConnection=class extends R{"
                    "constructor(c){super(Object.assign({},c,{iceServers:[],iceTransportPolicy:'relay'}))}}}")
nortc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
nortc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
phone.scripts().insert(nortc)
phone.setHtml(bridge.phone_page(texts), QUrl(f"https://phone.invalid/p/#k={key}&i={bridge.pin(key)}&l=en&p=2"))
res = {}


def js(expr):
    res.pop("v", None)
    phone.runJavaScript(expr, lambda v: res.update(v=v))
    wait(lambda: "v" in res, 10)
    return res.get("v")


check(wait(lambda: js("typeof LAD!=='undefined'&&LAD.cap&&ID.pin?1:0") == 1, 60), "the phone met the computer")
check(wait(lambda: js("TP.ok()") is True, 60), "the phone learned the tunnel")
js(r"""window.mkPos=async()=>{await LAD.push({id:DEVID,name:'S',sh:'shiftE2E1',lat:24.7+Math.random()/100,lon:46.6,acc:4,t:Date.now()});return LAD.seq};
window.mkPhoto=async id=>{const b=new Uint8Array(300000);for(let i=0;i<b.length;i+=65536)crypto.getRandomValues(b.subarray(i,Math.min(b.length,i+65536)));b.set([255,216,255]);
 const blob=new Blob([b],{type:'image/jpeg'}),meta={id,lat:24.71,lon:46.67,t:Date.now()};
 await put(await sealRecord({id,blob,prev:blob.slice(0,30000),meta,room:ROOM}))};1""")
seen = {"n": 0}


def original(ident):
    r = srv.store.records.get(ident) or {}
    return bool(r) and not r.get("preview") and os.path.isfile(r.get("photo") or "")


def all_positions():
    drain()
    return js("LAD.backlog") == 0


def case(side, how, secs, limit):
    seen["n"] += 1
    tag = f"{side} {how} {secs} s"
    before = f"ph{seen['n']:02d}-before1"
    js(f"mkPhoto('{before}');mkPos();1")
    check(wait(lambda: original(before) and all_positions(), 90), f"{tag}: before, a photo and a position arrive")
    cut(side, how)
    ids, end, i = [], time.monotonic() + secs, 0
    step = max(3.0, secs / 12)
    while time.monotonic() < end:
        if i < 12:
            ident = f"ph{seen['n']:02d}-inside{i:02d}"
            ids.append(ident)
            js(f"mkPhoto('{ident}');1")
        for _ in range(8):
            js("mkPos();1")
        i += 1
        wait(lambda: False, min(step, max(0.1, end - time.monotonic())))
    drain()
    check(not any(original(x) for x in ids) and (js("LAD.backlog") or 0) >= 8 * (i - 1),
          f"{tag}: cut off, {len(ids)} photos and {js('LAD.backlog')} positions wait on the phone")
    CUT[side] = ""
    t0 = time.monotonic()
    ok_pos = wait(all_positions, limit)
    t_pos = time.monotonic() - t0
    ok_ph = wait(lambda: all(original(x) for x in ids), limit)
    t_ph = time.monotonic() - t0
    info = js("JSON.stringify({up:SIG.kinds(),tun:TP.ok(),until:TP.until-Date.now(),st:lastState,left:LAD.backlog})")
    check(ok_pos, f"{tag}: all positions arrived {t_pos:.0f} s after the internet came back {'' if ok_pos else info}")
    check(ok_ph, f"{tag}: all {len(ids)} photos arrived whole {t_ph:.0f} s after it came back "
                 f"{'' if ok_ph else info + str([x for x in ids if not original(x)])}")
    n = js("LAD.seq") or 0
    wait(lambda: len(got_pos) >= n, 5)
    drain()
    check(sorted(got_pos) == list(range(1, n + 1)) and set(got_pos.values()) == {1},
          f"{tag}: every position once, none lost ({len(got_pos)} of {n})")
    js("mkPos();1")
    check(wait(all_positions, 30), f"{tag}: and the work goes on at once")


one = os.environ.get("BIRUNI_OUTAGE", "")
if one:
    s, h, n = one.split(":")
    case(s, h, int(n), 300)
else:
    for s in ("phone", "pc"):
        for h in ("close", "black"):
            case(s, h, 30, 150)

host.stop()
wait(lambda: not host.running(), 10)
srv.stop()
shutil.rmtree(work, ignore_errors=True)
print("\nALL PASS" if not failures else f"\n{len(failures)} FAILED: " + "; ".join(failures), flush=True)
os._exit(1 if failures else 0)
