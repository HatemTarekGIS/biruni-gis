"""End-to-end fallback ladder test: Nostr and ntfy dead; MQTT broker and PhotoServer /x/ tunnel
carry signalling, live positions, store-and-forward backlog, late-flagging, CSP, and old-PC compat.

Run:  engine\\bin\\python-qgis.bat tests\\test_bridge_ladder.py
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


from fake_mqtt import FakeMqttBroker  # noqa: E402

broker = FakeMqttBroker(split=True)
SRV_PORT = free_port()
NEXT_PORT = free_port()

os.environ["BIRUNI_BRIDGE_RELAYS"] = "ws://127.0.0.1:9"
os.environ["BIRUNI_BRIDGE_NTFY"] = "https://127.0.0.1:9/"
os.environ["BIRUNI_BRIDGE_MQTT"] = broker.url
os.environ["BIRUNI_BRIDGE_TUNNEL"] = f"https://127.0.0.1:{SRV_PORT}"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox --disable-features=WebRtcHideLocalIpsWithMdns"

from PyQt6.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile  # noqa: E402

app = QGuiApplication(sys.argv[:1])
profile = QWebEngineProfile.defaultProfile()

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
        time.sleep(0.02)
    return False


work = tempfile.mkdtemp(prefix="biruni-bridge-lad-")
texts = {"en": phone_texts(lambda s: s)}
page = bridge.phone_page(texts)
csp_page = bridge.with_csp(page).replace("connect-src ", f"connect-src https://127.0.0.1:{NEXT_PORT} ", 1)

conn_src = csp_page.split("connect-src", 1)[1].split(";", 1)[0]
check(f"ws://127.0.0.1:{broker.port}" in conn_src and f"https://127.0.0.1:{SRV_PORT}" in conn_src,
      f"CSP connect-src includes MQTT and tunnel origins ({conn_src})")

srv = PhotoServer(os.path.join(work, "photos"), os.path.join(work, "cert"), texts,
                  "en", (), SRV_PORT, ["127.0.0.1"], bind="127.0.0.1")
key = bridge.new_key()
srv.set_ladder(key)
_seen_sealed = []
_orig_take = srv.ladder.take


def _spy_take(*a, **k):
    r = _orig_take(*a, **k)
    if srv.ladder.last_info is not None:
        _seen_sealed.append(srv.ladder.last_info.get("sealed"))
    return r


srv.ladder.take = _spy_take
host = bridge.BridgeHost(srv.url("127.0.0.1") + "bridge#" + bridge.host_frag(key))
evs = []


def drain():
    while not srv.events.empty():
        evs.append(srv.events.get_nowait())
    return evs


check(wait(lambda: any(e[0] == "bridge" and e[1].get("type") == "relays"
                       and (e[1].get("kinds") or {}).get("mqtt") == 1 for e in drain()), 60),
      "hidden receiver connected to MQTT broker with Nostr/ntfy dead")

CSP_REFUSED = []


class Phone(QWebEnginePage):
    def __init__(self, prof):
        super().__init__(prof)
        self.certificateError.connect(lambda err: err.acceptCertificate())

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802
        print("phone js:", message, line, flush=True)
        if "Content Security Policy" in message:
            CSP_REFUSED.append(message)


phone = Phone(profile)
phone.setHtml(csp_page, QUrl(f"https://phone.invalid/p/#k={key}&i={bridge.pin(key)}&l=en&m=gps"))
res = {}


def js(expr):
    res.pop("v", None)
    phone.runJavaScript(expr, lambda v: res.update(v=v))
    wait(lambda: "v" in res, 10)
    return res.get("v")


# ---- 1. Signalling and direct channel over MQTT alone ---------------------------------------
check(wait(lambda: js("typeof dc!=='undefined'&&!!(dc&&dc.readyState==='open')") is True, 60),
      "signalling and direct WebRTC channel open over MQTT alone")
check(wait(lambda: js("LAD.cap") is True, 10), "LAD.cap turns true from PC hello lad:1")

# Old PC fallback check (LAD.cap = false sends old {t:'pos'})
drain().clear()
js("LAD.cap=false;fix={lat:24.7001,lon:46.6601,acc:4,t:Date.now()};$('me').value='OldPc';tellPos(true);1")
old_pos = []
check(wait(lambda: bool(old_pos.extend(e[1] for e in drain() if e[0] == "pos" and e[1].get("name") == "OldPc")
                        or old_pos), 10) and "seq" not in old_pos[0] and "via" not in old_pos[0],
      f"with LAD.cap=false, phone sends old pos unchanged ({old_pos[:1]})")
js("LAD.cap=true;1")

# ---- 2. P2P blocked -> positions arrive via=mqtt --------------------------------------------
js("BR.tun='https://127.0.0.1:{h}';1")
srv.set_tunnel(str(SRV_PORT))
drain().clear()
js(r"""(() => {
 BR.ice = []; BR.directMs = 1000;
 window._blockP2P = true;
 const scrubSdp = s => String(s || '').replace(/a=candidate:(\S+) (\d+) udp (\d+) \S+ \d+ typ host/gi,
  'a=candidate:$1 $2 udp $3 192.0.2.1 9 typ host');
 const origSigSend = SIG.send.bind(SIG);
 SIG.send = async (obj, z) => {
  if (window._blockP2P && obj && obj.t === 'offer' && obj.sdp) obj = Object.assign({}, obj, {sdp: scrubSdp(obj.sdp)});
  return await origSigSend(obj, z);
 };
 window._origRTC = window.RTCPeerConnection;
 window.RTCPeerConnection = function() {
  const p = new window._origRTC({iceServers: []});
  const origSetRemote = p.setRemoteDescription.bind(p);
  p.setRemoteDescription = async (desc) => {
   const sdp = window._blockP2P ? scrubSdp(desc.sdp) : desc.sdp;
   return await origSetRemote({type: desc.type, sdp: sdp});
  };
  return p;
 };
 drop(); RELAY = false;
 fix = {lat: 24.7136, lon: 46.6753, acc: 5, t: Date.now()};
 $('me').value = 'Surveyor1';
 tellPos(true);
})();1""")
mqtt_pos = []
check(wait(lambda: bool(mqtt_pos.extend(e[1] for e in drain() if e[0] == "pos" and e[1].get("via") == "mqtt")
                        or mqtt_pos), 20),
      f"with P2P blocked, position arrives via=mqtt ({mqtt_pos[:1]})")

# Wait for RECV_JS 10s bridge-config poll to push signed tun:'test' so phone creates TunnelRelay
check(wait(lambda: (js("SIG.kinds().tunnel||0") or 0) == 1, 20),
      "phone receives signed tun from PC and brings TunnelRelay up")

# ---- 3. Broker stopped -> positions arrive via=tunnel ---------------------------------------
broker.stop()
drain().clear()
js("fix={lat:24.7145,lon:46.6762,acc:4,t:Date.now()};tellPos(true);1")
tun_pos = []
check(wait(lambda: bool(tun_pos.extend(e[1] for e in drain() if e[0] == "pos" and e[1].get("via") == "tunnel")
                        or tun_pos), 20),
      f"with MQTT broker stopped, positions arrive via=tunnel ({tun_pos[:1]})")
check(wait(lambda: "direct address" in (js("$('st').textContent") or ""), 10),
      f"phone banner reports sending through direct address ({js('$(\"st\").textContent')})")

# ---- 4. Everything down -> backlog grows; on recovery every seq arrives once, in order, flagged late
drain().clear()
js(r"""(() => {
 window._realFetch = window.fetch;
 window.fetch = (u, o) => String(u).includes('/x/')
  ? Promise.reject(new Error('net down')) : window._realFetch(u, o);
 const now = Date.now();
 (async () => {
  for (let i = 0; i < 4; i++) {
   await LAD.push({id: DEVID, name: 'Surveyor1', lat: 24.715 + i * 0.001, lon: 46.677,
    acc: 4, t: now - (4 - i) * 1000});
  }
 })();
})();1""")
check(wait(lambda: (js("LAD.backlog") or 0) >= 4, 10),
      f"with everything down, backlog grows (backlog={js('LAD.backlog')})")
check(wait(lambda: "kept on the phone" in (js("$('waitPill').textContent") or ""), 15),
      f"pill shows kept-on-phone status ({js('$(\"waitPill\").textContent')})")

# Recover tunnel and push one newer live position
js(r"""(() => {
 window.fetch = window._realFetch;
 LAD.push({id: DEVID, name: 'Surveyor1', lat: 24.720, lon: 46.677, acc: 4, t: Date.now()});
})();1""")
check(wait(lambda: (js("LAD.backlog") or 0) == 0, 20), "on recovery, backlog drains to 0")
wait(lambda: len([e[1] for e in drain() if e[0] == "pos"]) >= 5, 10)
all_pos = [e[1] for e in drain() if e[0] == "pos"]
all_seqs = [p["seq"] for p in all_pos]
check(all_seqs == sorted(set(all_seqs)), f"nothing arrives twice or out of order ({all_seqs})")
# the page also tells its own position now and then (every 30 s, a change of network): only the five of this test count
rec_pos = [p for p in all_pos if p["lon"] == 46.677]
seqs = [p["seq"] for p in rec_pos]
check(len(rec_pos) == 5 and seqs == sorted(seqs) and len(set(seqs)) == 5,
      f"every seq arrives once, in order ({seqs})")
check(all(p.get("late") is True for p in rec_pos[:-1]) and not rec_pos[-1].get("late"),
      f"earlier backlog positions flagged late, live newest not late ({[p.get('late') for p in rec_pos]})")

# ---- 5. Broker saw no plaintext -------------------------------------------------------------
pub_dump = json.dumps([(t, p.decode("utf-8", "replace")) for t, p in broker.published])
devid = js("DEVID") or ""
check(len(broker.published) > 0 and key not in pub_dump and "24.7136" not in pub_dump
      and "Surveyor1" not in pub_dump and (not devid or devid not in pub_dump),
      f"MQTT broker saw {len(broker.published)} encrypted frames and zero plaintext")

# ---- 6. No CSP violations -------------------------------------------------------------------
check(not CSP_REFUSED, f"no CSP violations logged ({CSP_REFUSED})")

broker = FakeMqttBroker(port=broker.port, split=True)
js("SIG.restart();1")
check(wait(lambda: js("SIG.kinds().mqtt===1&&TP.ok()") is True, 30), "MQTT back up for restart test")
# Map two quick tunnel labels to the two local HTTPS ports, without reloading the phone.
js(r"""window.tpPhoto=async(id,mode)=>{
 const b=new Uint8Array(540000);b.set([255,216,255]);
 const meta={id,lat:24.71,lon:46.67,t:Date.now()},blob=new Blob([b],{type:'image/jpeg'});
 const it=await sealRecord({id,blob,meta,room:ROOM,prevSent:mode==='original'});
 const oldFetch=window.fetch,df=driveFirst,cap=TP.cap;
 window.tpPosts=0;window.tpResult=null;RELAY=true;
 window.fetch=async(u,o)=>{
  if(String(u).endsWith('/p')){if(!DRV.HOLD.has(id))throw Error('missing hold');tpPosts++;drop();await sleep(30)}
  const response=await oldFetch(u,o);
  if(String(u).endsWith('/p')&&tpPosts===1)throw Error('lost answer');
  return response};
 if(mode==='drive')driveFirst=()=>true;
 if(mode==='old')hello({lad:1},'chan');
 try{const r=await sendItem(it);window.tpResult=r.status||r}
 catch(e){window.tpResult=String(e)}
 finally{window.fetch=oldFetch;driveFirst=df;TP.cap=cap}
};1""")


def photo(ident, mode):
    js(f"window.tpResult=null;tpPhoto('{ident}','{mode}');1")
    wait(lambda: js("window.tpResult!=null") is True, 25)
    rec = srv.store.records.get(ident) or {}
    status, posts = js("window.tpResult"), js("window.tpPosts")
    original = mode == "original"
    check(status == (200 if original else 202) and bool(rec) and bool(rec.get("preview")) != original
          and (posts == 4 if original else posts == 0),
          f"{ident} {mode} status={status}, tunnel posts={posts}, preview={rec.get('preview')}")


photo("tp-original1", "original")
photo("tp-drive001", "drive")
photo("tp-legacy01", "old")
host.stop()
wait(lambda: not host.running(), 10)
srv.stop()
srv = PhotoServer(os.path.join(work, "photos"), os.path.join(work, "cert"), texts,
                  "en", (), NEXT_PORT, ["127.0.0.1"], bind="127.0.0.1")
srv.set_ladder(key)
srv.set_tunnel(str(NEXT_PORT))
_orig_take = srv.ladder.take
srv.ladder.take = _spy_take
host = bridge.BridgeHost(srv.url("127.0.0.1") + "bridge#" + bridge.host_frag(key))
drain().clear()
check(wait(lambda: any(e[0] == "bridge" and (e[1].get("kinds") or {}).get("mqtt") for e in drain()), 30),
      "restarted PC connected to local MQTT")
js("probe();1")
check(wait(lambda: js(f"SIG._tun.h==='{NEXT_PORT}'&&TP.ok()") is True, 20), "same phone learns restarted PC address")
photo("tp-original2", "original")

broker.stop()
host.stop()
wait(lambda: not host.running(), 10)
srv.stop()

# ---- 7. Biruni own relay (Nostr + MQTT dead) and 1013 backoff -> tunnel ---------------------
from fake_own import FakeOwnRelay  # noqa: E402

own_srv = FakeOwnRelay()
SRV_PORT2 = free_port()
DEAD_MQTT = f"ws://127.0.0.1:{free_port()}/mqtt"
os.environ["BIRUNI_BRIDGE_MQTT"] = DEAD_MQTT
os.environ["BIRUNI_BRIDGE_TUNNEL"] = f"https://127.0.0.1:{SRV_PORT2}"
os.environ["BIRUNI_BRIDGE_OWN"] = own_srv.url
bridge.MQTT = (DEAD_MQTT,)
bridge.TUNNEL = os.environ["BIRUNI_BRIDGE_TUNNEL"]
bridge.OWN = own_srv.url

csp_page2 = bridge.with_csp(bridge.phone_page(texts))
conn_src2 = csp_page2.split("connect-src", 1)[1].split(";", 1)[0]
check(f"ws://127.0.0.1:{own_srv.port}" in conn_src2,
      f"CSP connect-src includes own relay origin ({conn_src2})")

check(_seen_sealed and all(_seen_sealed), f"every position envelope from the phone was sealed for this computer (lpos v2): {_seen_sealed[:8]}")

srv2 = PhotoServer(os.path.join(work, "photos2"), os.path.join(work, "cert"), texts,
                   "en", (), SRV_PORT2, ["127.0.0.1"], bind="127.0.0.1")
key2 = bridge.new_key()
srv2.set_ladder(key2)
host2 = bridge.BridgeHost(srv2.url("127.0.0.1") + "bridge#" + bridge.host_frag(key2))
evs2 = []


def drain2():
    while not srv2.events.empty():
        evs2.append(srv2.events.get_nowait())
    return evs2


check(wait(lambda: any(e[0] == "bridge" and e[1].get("type") == "relays"
                       and (e[1].get("kinds") or {}).get("own") == 1 for e in drain2()), 60),
      "hidden receiver connected to Biruni own relay with Nostr/MQTT dead")

phone2 = Phone(profile)
phone2.setHtml(csp_page2, QUrl(f"https://phone2.invalid/p/#k={key2}&i={bridge.pin(key2)}&l=en&m=gps"))


def js2(expr):
    res.pop("v", None)
    phone2.runJavaScript(expr, lambda v: res.update(v=v))
    wait(lambda: "v" in res, 10)
    return res.get("v")


check(wait(lambda: js2("typeof dc!=='undefined'&&!!(dc&&dc.readyState==='open')") is True, 60),
      "signalling and direct WebRTC channel open over Biruni own relay alone")

drain2().clear()
js2(r"""(() => {
 BR.ice = []; BR.directMs = 1000;
 window._blockP2P = true;
 const scrubSdp = s => String(s || '').replace(/a=candidate:(\S+) (\d+) udp (\d+) \S+ \d+ typ host/gi,
  'a=candidate:$1 $2 udp $3 192.0.2.1 9 typ host');
 const origSigSend = SIG.send.bind(SIG);
 SIG.send = async (obj, z) => {
  if (window._blockP2P && obj && obj.t === 'offer' && obj.sdp) obj = Object.assign({}, obj, {sdp: scrubSdp(obj.sdp)});
  return await origSigSend(obj, z);
 };
 window._origRTC = window.RTCPeerConnection;
 window.RTCPeerConnection = function() {
  const p = new window._origRTC({iceServers: []});
  const origSetRemote = p.setRemoteDescription.bind(p);
  p.setRemoteDescription = async (desc) => {
   const sdp = window._blockP2P ? scrubSdp(desc.sdp) : desc.sdp;
   return await origSetRemote({type: desc.type, sdp: sdp});
  };
  return p;
 };
 drop(); RELAY = false;
 fix = {lat: 24.7301, lon: 46.6901, acc: 5, t: Date.now()};
 $('me').value = 'SurveyorOwn';
 tellPos(true);
})();1""")
own_pos = []
check(wait(lambda: bool(own_pos.extend(e[1] for e in drain2() if e[0] == "pos" and e[1].get("via") == "own")
                        or own_pos), 20),
      f"with P2P blocked and Nostr/MQTT dead, position arrives via=own ({own_pos[:1]})")
own_dump = json.dumps(own_srv.frames)
check(len(own_srv.frames) > 0 and key2 not in own_dump and "24.7301" not in own_dump
      and "SurveyorOwn" not in own_dump,
      f"Biruni own relay saw {len(own_srv.frames)} encrypted frames and zero plaintext")

srv2.tunnel_host = "test"
check(wait(lambda: (js2("SIG.kinds().tunnel||0") or 0) == 1, 20),
      "phone2 receives signed tun and brings TunnelRelay up")

own_srv.reject_code = 1013
own_srv.kick_all(1013)
check(wait(lambda: js2("(()=>{const r=SIG.relays.find(x=>x.kind==='own');"
                       "return r&&!r.up&&(r.backoffUntil-Date.now())>=55000})()") is True, 15),
      "1013 close gives OwnRelay a backoff of at least 60 s")

drain2().clear()
js2("fix={lat:24.7315,lon:46.6915,acc:4,t:Date.now()};tellPos(true);1")
tun_pos2 = []
check(wait(lambda: bool(tun_pos2.extend(e[1] for e in drain2() if e[0] == "pos" and e[1].get("via") == "tunnel")
                        or tun_pos2), 20),
      f"after 1013 close, positions continue via=tunnel ({tun_pos2[:1]})")

check(not CSP_REFUSED, f"no CSP violations logged ({CSP_REFUSED})")

host2.stop()
wait(lambda: not host2.running(), 10)
srv2.stop()
own_srv.stop()

# ---- 8. Organization relay (org) + MQTT up, lazy own stays closed, signed org message --------
broker3 = FakeMqttBroker(split=True)
org_srv3 = FakeOwnRelay()
own_srv3 = FakeOwnRelay()
SRV_PORT3 = free_port()
os.environ["BIRUNI_BRIDGE_MQTT"] = broker3.url
os.environ["BIRUNI_BRIDGE_TUNNEL"] = ""
os.environ["BIRUNI_BRIDGE_OWN"] = own_srv3.url
os.environ["BIRUNI_BRIDGE_ORG"] = org_srv3.url
bridge.MQTT = (broker3.url,)
bridge.LEGACY_MQTT = (broker3.url,)
bridge.TUNNEL = ""
bridge.OWN = own_srv3.url
bridge.ORG = org_srv3.url

csp_page3 = bridge.with_csp(bridge.phone_page(texts))
conn_src3 = csp_page3.split("connect-src", 1)[1].split(";", 1)[0]
check(f"ws://127.0.0.1:{org_srv3.port}" in conn_src3,
      f"CSP connect-src includes org relay origin ({conn_src3})")

srv3 = PhotoServer(os.path.join(work, "photos3"), os.path.join(work, "cert"), texts,
                   "en", (), SRV_PORT3, ["127.0.0.1"], bind="127.0.0.1")
key3 = bridge.new_key()
srv3.set_ladder(key3)
srv3.org_host = "biruni-relay.acme.workers.dev"
host3 = bridge.BridgeHost(srv3.url("127.0.0.1") + "bridge#" + bridge.host_frag(key3))
evs3 = []


def drain3():
    while not srv3.events.empty():
        evs3.append(srv3.events.get_nowait())
    return evs3


check(wait(lambda: any(e[0] == "bridge" and e[1].get("type") == "relays"
                       and (e[1].get("kinds") or {}).get("mqtt") == 1
                       and (e[1].get("kinds") or {}).get("org") == 1 for e in drain3()), 60),
      "hidden receiver connected to both MQTT and org relay")

phone3 = Phone(profile)
phone3.setHtml(csp_page3, QUrl(
    f"https://phone3.invalid/p/#k={key3}&i={bridge.pin(key3)}&l=en&p=2&o=biruni-relay.acme.workers.dev&m=gps"
))


def js3(expr):
    res.pop("v", None)
    phone3.runJavaScript(expr, lambda v: res.update(v=v))
    wait(lambda: "v" in res, 10)
    return res.get("v")


check(wait(lambda: js3("typeof dc!=='undefined'&&!!(dc&&dc.readyState==='open')") is True, 60),
      "phone3 direct WebRTC opens with org and MQTT up")

drain3().clear()
js3(r"""(() => {
 BR.ice = []; BR.directMs = 1000;
 window._blockP2P = true;
 const scrubSdp = s => String(s || '').replace(/a=candidate:(\S+) (\d+) udp (\d+) \S+ \d+ typ host/gi,
  'a=candidate:$1 $2 udp $3 192.0.2.1 9 typ host');
 const origSigSend = SIG.send.bind(SIG);
 SIG.send = async (obj, z) => {
  if (window._blockP2P && obj && obj.t === 'offer' && obj.sdp) obj = Object.assign({}, obj, {sdp: scrubSdp(obj.sdp)});
  return await origSigSend(obj, z);
 };
 window._origRTC = window.RTCPeerConnection;
 window.RTCPeerConnection = function() {
  const p = new window._origRTC({iceServers: []});
  const origSetRemote = p.setRemoteDescription.bind(p);
  p.setRemoteDescription = async (desc) => {
   const sdp = window._blockP2P ? scrubSdp(desc.sdp) : desc.sdp;
   return await origSetRemote({type: desc.type, sdp: sdp});
  };
  return p;
 };
 drop(); RELAY = false;
 fix = {lat: 24.7401, lon: 46.7001, acc: 5, t: Date.now()};
 $('me').value = 'SurveyorOrg';
 tellPos(true);
})();1""")
org_pos = []
check(wait(lambda: bool(org_pos.extend(e[1] for e in drain3() if e[0] == "pos" and e[1].get("via") == "org")
                        or org_pos), 20) and (js3("SIG.kinds().mqtt||0") or 0) == 1,
      f"position arrives via=org while MQTT is also up ({org_pos[:1]})")

wait(lambda: False, 11.5)
has_own = js3("SIG.relays.some(r=>r.kind==='own')")
prim_id = js3("LAD.primary()&&LAD.primary().id")
with own_srv3.lock:
    own_conns = len(own_srv3.conns)
check(has_own is False and own_conns <= 1,
      f"phone does not open own relay while org is healthy (has_own={has_own}, primary={prim_id}, own_conns={own_conns})")

host3.stop()
wait(lambda: not host3.running(), 10)
srv3.stop()

# Link without &o= gets host from signed org message; wrongly signed one is refused
SRV_PORT4 = free_port()
srv4 = PhotoServer(os.path.join(work, "photos4"), os.path.join(work, "cert"), texts,
                   "en", (), SRV_PORT4, ["127.0.0.1"], bind="127.0.0.1")
key4 = bridge.new_key()
srv4.set_ladder(key4)
host4 = bridge.BridgeHost(srv4.url("127.0.0.1") + "bridge#" + bridge.host_frag(key4))
evs4 = []
def drain4():
    while not srv4.events.empty():
        evs4.append(srv4.events.get_nowait())
    return evs4


check(wait(lambda: any(e[0] == "bridge" and e[1].get("type") == "relays"
                       and (e[1].get("kinds") or {}).get("mqtt") == 1 for e in drain4()), 60),
      "host4 connected to MQTT without org initially set")

phone4 = Phone(profile)
phone4.setHtml(csp_page3, QUrl(f"https://phone4.invalid/p/#k={key4}&i={bridge.pin(key4)}&l=en&p=2&m=gps"))


def js4(expr):
    res.pop("v", None)
    phone4.runJavaScript(expr, lambda v: res.update(v=v))
    wait(lambda: "v" in res, 10)
    return res.get("v")


check(wait(lambda: js4("typeof dc!=='undefined'&&!!(dc&&dc.readyState==='open')") is True, 60),
      "phone4 without &o= connects to host4 over MQTT")

js4(r"""(async()=>{
 const s = await seal({t:'org', h:'biruni-relay.evil.workers.dev', n:'badorg1', ts:Date.now(), ip:'AA', is:'AA'});
 await SIG.arrived(s, 'mqtt');
})();1""")
check(wait(lambda: (js4("SIG.refused||0") or 0) >= 1, 10)
      and js4("SIG.relays.some(r=>r.kind==='org')") is False,
      "wrongly signed org message is refused")

srv4.org_host = "biruni-relay.acme.workers.dev"
check(wait(lambda: js4("SIG.relays.some(r=>r.kind==='org'&&r.h==='biruni-relay.acme.workers.dev'&&r.up)") is True, 20),
      "link without &o= gets org host from PC's signed org message and connects")

check(not CSP_REFUSED, f"no CSP violations logged ({CSP_REFUSED})")

host4.stop()
wait(lambda: not host4.running(), 10)
srv4.stop()
org_srv3.stop()
own_srv3.stop()
broker3.stop()
shutil.rmtree(work, ignore_errors=True)
print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
sys.exit(1 if failures else 0)
