"""Biruni bridge: the phone and this PC find each other through public relays, then talk
directly (WebRTC) - no tunnel, no program to download, no account, no server of ours.

How it works
  * Biruni keeps a random 32-byte key for this Windows user. The QR code holds the phone
    page's address (PAGE_URL, https://photos.biruni-gis.com/p/) with the key after "#" - the
    part of an address a browser never sends to any server.
  * Both sides derive a meeting name from the key and publish small encrypted messages
    (AES-GCM with the key) on several independent public relays at once: Nostr relays
    (ephemeral events, not kept) and ntfy.sh (sent with caching off). The relays see only
    the meeting name and unreadable bytes. A relay that is down does not matter.
  * The messages carry a WebRTC offer and answer; then phone and PC open a direct,
    encrypted channel (as browser video calls do) and the photos go over it, phone to PC.
    Nothing is stored anywhere on the way.
  * On the PC the receiving side is a hidden Chromium page (the QtWebEngine of the engine)
    in a separate process (bridge_host.py), so a browser fault never takes Biruni down. It
    hands every photo to the local photo server (server.py), which saves it as before.

Some mobile networks do not allow a direct channel to the PC. Such a phone asks the team for
help through the relays, and a teammate's phone that does reach the PC carries its messages
(a channel phone to phone, then that phone's own channel to the PC). The phone and the PC
first agree on a key of their own (ECDH), so the phone that carries cannot read what it
carries. No server of ours, and none of anyone's, is in the way: where others rent a relay
server, the team is its own relay.
"""
import base64
import hashlib
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse

from . import page_day, relay_pool

PAGE_URL = "https://photos.biruni-gis.com/p/"
RELAYS = relay_pool.NOSTR
LEGACY_RELAYS = relay_pool.LEGACY_NOSTR
NTFY = "https://ntfy.sh/"
MQTT = relay_pool.MQTT
LEGACY_MQTT = relay_pool.LEGACY_MQTT
TUNNEL = "https://{h}.trycloudflare.com"
OWN = "wss://relay.biruni-gis.com/r/"   # Biruni's own relay (relay/, deployed 2026-11-18)
ORG = "wss://{h}/r/"
ORG_KEY = "biruni/bridge/own-relay"
ORG_RE = re.compile(r"^[a-z0-9-]{1,63}\.[a-z0-9-]{1,63}\.workers\.dev$")
if os.environ.get("BIRUNI_BRIDGE_RELAYS"):  # tests: a relay on this PC
    RELAYS = LEGACY_RELAYS = tuple(os.environ["BIRUNI_BRIDGE_RELAYS"].split())
    NTFY = os.environ.get("BIRUNI_BRIDGE_NTFY", NTFY)
    MQTT = LEGACY_MQTT = tuple(os.environ.get("BIRUNI_BRIDGE_MQTT", "").split())
    TUNNEL = os.environ.get("BIRUNI_BRIDGE_TUNNEL", "")
    OWN = os.environ.get("BIRUNI_BRIDGE_OWN", "")
    ORG = os.environ.get("BIRUNI_BRIDGE_ORG", "")
elif "BIRUNI_BRIDGE_ORG" in os.environ:
    ORG = os.environ["BIRUNI_BRIDGE_ORG"]
MB = os.environ.get("BIRUNI_MB_BASE") or "https://{h}"
KEY = "biruni/field-photos/bridge-key"


# ---- the key and the address in the QR code ----------------------------------------------
def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def new_key():
    return b64u(secrets.token_bytes(32))


def load_key(settings, fresh=False, name=KEY):
    """This user's bridge key (kept encrypted with DPAPI); made the first time or when fresh.
    Each use of the bridge has its own key (name): two of them running at once must never answer each
    other's phones - Phone GPS once received Field Photos' pictures because both used one key."""
    from .tunnel import protect, unprotect

    k = "" if fresh else unprotect(settings.value(name, ""))
    if len(k) != 43:
        k = new_key()
        settings.setValue(name, protect(k))
        settings.setValue(name + "-made", int(time.time()))
    return k


KEY_OLD_DAYS = 90   # a code this old is offered a replacement (a QR code that was photographed, a member who left)


def key_age_days(settings, name=KEY):
    """How many days old this bridge key is; a key from before the date was kept starts counting now. None: no key."""
    try:
        if not settings.value(name, ""):
            return None
        made = int(settings.value(name + "-made", 0) or 0)
        if made <= 0:
            made = int(time.time())
            settings.setValue(name + "-made", made)
        return max(0, int((time.time() - made) // 86400))
    except (TypeError, ValueError):
        return None


# ---- the PC's identity: phones know whom they talk to --------------------------------------
# Every phone holds the bridge key k (it is in the QR code), so k alone cannot tell the PC from another phone that
# answers in its place. The PC also has an ECDSA P-256 key pair: its answers (and the hello it sends a phone carried
# by a teammate) are signed, and a link carries a short pin of the public key (&i=). A phone whose link has the pin
# refuses an answer the PC did not sign; a link without it (QR codes printed before 2026-11) works as before.
# The private key stays on this PC (DPAPI) and reaches only the hidden receiver page, in its own address (&s=).
ID_STORE = "biruni/bridge/identities"
ID_KEEP = 24
# the keys that phones and printed papers keep for long: their identities are never dropped to make room
ID_LASTING = (KEY, "biruni/gps/bridge-key", "biruni/dashboard/paper-bridge-key")
_IDS = {}
_PASSING = {}      # identities of throwaway keys (a live share): for this run only, never stored


def _id_new():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    sk = ec.generate_private_key(ec.SECP256R1())
    return b64u(sk.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()))


def id_pin(pkcs8_b64u):
    """The short pin of an identity's public key (what a link carries as &i=)."""
    import hashlib

    from cryptography.hazmat.primitives import serialization

    der = base64.urlsafe_b64decode(pkcs8_b64u + "=" * (-len(pkcs8_b64u) % 4))
    sk = serialization.load_der_private_key(der, None)
    raw = sk.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return b64u(hashlib.sha256(raw).digest())[:22]


def identity_slot(key):
    """Where a key's identity is kept in ID_STORE."""
    import hashlib

    return hashlib.sha256(("biruni-bridge-id:" + key).encode("ascii")).hexdigest()[:24]


def identity(key, settings=None):
    """This PC's identity for one bridge key: (private key as PKCS#8 b64u, pin). Kept (DPAPI) as long as the key, so
    a QR code that stays the same (Field Photos, Phone GPS, printed live papers) keeps its pin; a new key gets a new
    identity. The ID_KEEP used last are kept, and always those of the ID_LASTING keys (trim_identities).
    settings: another settings store (a key backup's tests); not cached."""
    import json as _json

    h = identity_slot(key)
    if h in _PASSING:
        return _PASSING[h]
    if settings is None and h in _IDS:
        return _IDS[h]
    sk = None
    try:
        from .tunnel import protect, unprotect

        if settings is None:
            from qgis.core import QgsSettings

            st = QgsSettings()
        else:
            st = settings
        try:
            d = _json.loads(st.value(ID_STORE, "") or "{}")
        except ValueError:
            d = {}
        if not isinstance(d, dict):
            d = {}
        if h in d:
            sk = unprotect(d[h]) or None
        if not sk:
            sk = _id_new()
            d.pop(h, None)
            d[h] = protect(sk)
            trim_identities(d, st, keep=h)
            st.setValue(ID_STORE, _json.dumps(d))
        elif next(reversed(d)) != h:       # used now: the last to go
            d[h] = d.pop(h)
            st.setValue(ID_STORE, _json.dumps(d))
    except Exception:  # noqa: BLE001 - no settings (a test, a script): an identity for this run only
        sk = sk or _id_new()
    if settings is not None:
        return (sk, id_pin(sk))
    _IDS[h] = (sk, id_pin(sk))
    return _IDS[h]


def trim_identities(stored, settings, keep=""):
    """Drops from `stored` (slot -> protected key, the one used last at the end) what is over ID_KEEP, the longest
    unused first. The identities of the keys in use for long (ID_LASTING) and `keep` always stay."""
    from .tunnel import unprotect

    if len(stored) <= ID_KEEP:
        return
    stay = {keep}
    for name in ID_LASTING:
        k = unprotect(settings.value(name, "") or "")
        if k:
            stay.add(identity_slot(k))
    for h in [h for h in stored if h not in stay][:len(stored) - ID_KEEP]:
        del stored[h]


def passing_key():
    """A new key for a link that dies with this run (a live share). Its identity is never stored, so it cannot push
    out the identity of a link that phones keep."""
    k = new_key()
    sk = _id_new()
    _PASSING[identity_slot(k)] = (sk, id_pin(sk))
    return k


def forget_cached_identities():
    """After a key backup is restored: read the identities from the settings again."""
    _IDS.clear()


def forget_identity(key):
    """Drop the identity of a key (a new paper address)."""
    import hashlib
    import json as _json

    h = hashlib.sha256(("biruni-bridge-id:" + key).encode("ascii")).hexdigest()[:24]
    if _PASSING.pop(h, None):
        return
    _IDS.pop(h, None)
    try:
        from qgis.core import QgsSettings

        st = QgsSettings()
        d = _json.loads(st.value(ID_STORE, "") or "{}")
        if d.pop(h, None) is not None:
            st.setValue(ID_STORE, _json.dumps(d))
    except Exception:  # noqa: BLE001
        pass


def host_frag(key):
    """The fragment of the hidden receiver page's address: the key and the identity's private key (this PC only)."""
    return f"k={key}&s={identity(key)[0]}"


def pin(key):
    return identity(key)[1]


def org_host():
    """Validated workers.dev hostname of this organization's Biruni relay, or '' on any error."""
    try:
        from qgis.core import QgsSettings

        h = str(QgsSettings().value(ORG_KEY, "") or "").strip().lower()
        return h if ORG_RE.fullmatch(h) else ""
    except Exception:  # noqa: BLE001
        return ""


def set_org_host(h):
    """Store (or clear when empty) the organization's relay hostname in QgsSettings."""
    from qgis.core import QgsSettings

    val = str(h or "").strip().lower()
    if val and not ORG_RE.fullmatch(val):
        raise ValueError("invalid organization relay host")
    QgsSettings().setValue(ORG_KEY, val)
    return val


def phone_url(key, lang="en", drive_pk=None):
    """The phone page's address (everything after # stays on the phone). drive_pk: this computer's handover public
    key when the project takes photos through Google Drive - the page then offers Drive and seals each photo for it
    (&d=1&pk=, see drive.py) even before it has ever reached this computer."""
    url = f"{PAGE_URL}#k={key}&i={pin(key)}&l={lang}&p=2&c=2"
    oh = org_host()
    if oh:
        url += f"&o={oh}"
    from . import brand

    url += brand.fragment()
    return url + f"&d=1&pk={drive_pk}" if drive_pk else url


# ---- the shared script: encryption, Nostr signatures, relays ------------------------------
CORE_JS = r"""
/* ---- Biruni bridge core: shared by the phone page and the PC's hidden receiver ---- */
const BR={relays:__RELAYS__,legacyRelays:__LEGACY_RELAYS__,ntfy:'__NTFY__',mqtt:__MQTT__,legacyMqtt:__LEGACY_MQTT__,
 poolK:__POOL_K__,tun:'__TUN__',own:'__OWN__',org:'__ORG__',ownLazyMs:10000,kind:25050,
 ice:[{urls:['stun:stun.l.google.com:19302','stun:stun.cloudflare.com:3478']}]};
const HASHP=typeof location!=='undefined'?new URLSearchParams((location.hash||'').slice(1)):new URLSearchParams('');
/* the computer's own page is the host side of the relays (5 + 3 relays and our own at once) - except a member's room link
   (team/link.py, &side=m), which is a phone's side in every way: a phone's set of relays, ours only when they fail */
const HOSTSIDE=typeof location!=='undefined'&&location.hostname==='127.0.0.1'&&HASHP.get('side')!=='m';
const NONTFY=HASHP.get('nt')==='0';   /* the room link does not use ntfy as a relay (team/link.py opens it as a last step) */
const POOLV=typeof location!=='undefined'&&new URLSearchParams((location.hash||'').slice(1)).get('p')==='2';
const enc=new TextEncoder(),dec=new TextDecoder();
const b64u={enc:b=>{let s='';const a=new Uint8Array(b);for(let i=0;i<a.length;i++)s+=String.fromCharCode(a[i]);
  return btoa(s).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')},
 dec:s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')+'==='.slice((s.length+3)%4)),c=>c.charCodeAt(0))};
const hex=b=>[...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,'0')).join('');
const unhex=h=>Uint8Array.from(h.match(/../g),x=>parseInt(x,16));
const cat=(...a)=>{const o=new Uint8Array(a.reduce((n,x)=>n+x.length,0));let i=0;for(const x of a){o.set(x,i);i+=x.length}return o};
const sha=async b=>new Uint8Array(await crypto.subtle.digest('SHA-256',b));
const rid=()=>b64u.enc(crypto.getRandomValues(new Uint8Array(9)));
var SKEW=typeof SKEW==='number'?SKEW:0,SKEW_OK=typeof SKEW_OK==='boolean'?SKEW_OK:false;
function NOW(){return Date.now()+SKEW}
/* The clock policy. Time moves the phone's clock only from a source that earns it: 'anchor' (the HTTPS Date header
   of the page's own site), 'signed' (a v2 signature covers the time), 'chan' (said over the pinned direct channel
   or the LAN) are taken; anything else is weak (a legacy ltime, an unsigned now, the mailbox clock): it is taken only
   within 15 minutes of the anchor - with no anchor, only when not earlier than the highest time ever taken (minus 15
   minutes), so a replayed old message cannot throw the clock back. */
var CLK=typeof CLK==='object'?CLK:{anchor:null,at:0};
function clkAnchor(){return CLK.anchor==null?null:CLK.anchor+(Date.now()-CLK.at)}
function clkMax(){try{return Number(localStorage.getItem('biruni-tmax')||0)||0}catch(e){return 0}}
function noteTime(ms,src){if(!(typeof ms==='number'&&isFinite(ms)&&ms>1700000000000))return false;
 src=src||'weak';
 if(src==='anchor'){CLK.anchor=ms;CLK.at=Date.now()}
 else if(src==='weak'){const a=clkAnchor();
  if(a!=null){if(Math.abs(ms-a)>15*60000)return false}
  else{const tm=clkMax();if(tm&&ms<tm-15*60000)return false}}
 SKEW=Math.round(ms-Date.now());SKEW_OK=true;
 try{if(ms>clkMax())localStorage.setItem('biruni-tmax',String(Math.round(ms)))}catch(e){}
 return true}
/* the PC's identity (see bridge.py): the receiver signs with &s=, a phone checks against the pin &i= (kept per key,
   so a page that rebuilds its address keeps it). No pin: no check (older QR codes). */
const ID={sk:null,pub:null,pin:null,tofu:false,k16:'',k12:'',cv2link:false,ip:''};   /* ip: the full 65-byte key whose hash is the pin, once a signature of it verified */
/* A pin stored for this key is never replaced by a link (a link with another one goes through the page's
   confirmation, which stores it); a stored pin that was only learnt from the first signer (tofu) yields to a link's. */
async function idInit(k){const hs=String(typeof HASHX==='string'?HASHX:(typeof location!=='undefined'?location.hash:'')).replace(/^#/,''),
  h=new URLSearchParams(hs),s=h.get('s'),i=h.get('i'),slot='biruni-pin-'+String(k).slice(0,16),tslot='biruni-tofu-'+String(k).slice(0,16);
 const iOk=!!(i&&/^[A-Za-z0-9_-]{22}$/.test(i));let st=null,tofu=false;ID.k16=String(k).slice(0,16);ID.k12=String(k).slice(0,12);
 try{const v=localStorage.getItem(slot);if(v&&/^[A-Za-z0-9_-]{22}$/.test(v)){st=v;tofu=localStorage.getItem(tslot)==='1'}}catch(e){}
 if(st&&!(tofu&&iOk&&i!==st)){ID.pin=st;ID.tofu=tofu}
 else if(iOk){ID.pin=i;ID.tofu=false;try{localStorage.setItem(slot,i);localStorage.removeItem(tslot)}catch(e){}}
 ID.cv2link=!!(iOk&&h.get('c')==='2');
 try{const v=localStorage.getItem('biruni-ip-'+ID.k16);if(v&&ID.pin&&/^[A-Za-z0-9_-]{87}$/.test(v)&&b64u.enc(await sha(b64u.dec(v))).slice(0,22)===ID.pin)ID.ip=v}catch(e){}
 if(s){try{ID.sk=await crypto.subtle.importKey('pkcs8',b64u.dec(s),{name:'ECDSA',namedCurve:'P-256'},true,['sign']);
   const j=await crypto.subtle.exportKey('jwk',ID.sk);ID.pub=b64u.enc(cat(new Uint8Array([4]),b64u.dec(j.x),b64u.dec(j.y)))}
  catch(e){ID.sk=null}}}
async function IDSIGN(text){if(!ID.sk)return null;
 return {pub:ID.pub,sig:b64u.enc(await crypto.subtle.sign({name:'ECDSA',hash:'SHA-256'},ID.sk,enc.encode(text)))}}
async function IDOK(pub,sig,text){if(!ID.pin)return true;
 try{if(typeof pub!=='string'||typeof sig!=='string')return false;const raw=b64u.dec(pub);
  if(raw.length!==65||b64u.enc(await sha(raw)).slice(0,22)!==ID.pin)return false;
  const k=await crypto.subtle.importKey('raw',raw,{name:'ECDSA',namedCurve:'P-256'},false,['verify']);
  const ok=await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},k,b64u.dec(sig),enc.encode(text));
  if(ok&&ID.ip!==pub){ID.ip=pub;try{localStorage.setItem('biruni-ip-'+ID.k16,pub)}catch(e){}}
  return ok}catch(e){return false}}
/* a link without a pin: the first computer that signs a message of this phone's own conversation becomes the pin
   (marked tofu: it is only the first signer, the page says "not verified" until a link brings the real pin) */
async function IDTOFU(pub,sig,text){if(ID.pin||!ID.k16||typeof pub!=='string'||typeof sig!=='string')return false;
 try{const raw=b64u.dec(pub);if(raw.length!==65)return false;
  const k=await crypto.subtle.importKey('raw',raw,{name:'ECDSA',namedCurve:'P-256'},false,['verify']);
  if(!await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},k,b64u.dec(sig),enc.encode(text)))return false;
  ID.pin=b64u.enc(await sha(raw)).slice(0,22);ID.tofu=true;
  try{localStorage.setItem('biruni-pin-'+ID.k16,ID.pin);localStorage.setItem('biruni-tofu-'+ID.k16,'1')}catch(e){}
  return true}catch(e){return false}}
const shx=async s=>hex(await sha(enc.encode(String(s))));
/* strict mode (protocol v2): both sides know a v2 signature always exists, so a stripped one is a downgrade attack */
function strictOn(){if(!ID.pin)return false;
 try{if(ID.k12&&localStorage.getItem('biruni-cv-'+ID.k12)==='2')return true}catch(e){}
 return !!ID.cv2link}
function strictSet(){try{if(ID.k12)localStorage.setItem('biruni-cv-'+ID.k12,'2')}catch(e){}}
/* the body a v2 signature covers: the object as received, without the listed keys (insertion order is kept) */
function sigBody(o,drop){const c=Object.assign({},o);for(const x of drop)delete c[x];return JSON.stringify(c)}
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
/* BIP340 Schnorr signatures on secp256k1 - Nostr relays only take signed events.
   A new throwaway identity per page; the content is what the key protects. */
const SP=0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2Fn,
 SN=0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141n,
 SG=[0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798n,
     0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8n];
const md=(a,m=SP)=>{const r=a%m;return r<0n?r+m:r};
function minv(a,m=SP){let r0=md(a,m),r1=m,s0=1n,s1=0n;while(r1){const q=r0/r1;[r0,r1]=[r1,r0-q*r1];[s0,s1]=[s1,s0-q*s1]}
 return md(s0,m)}
function padd(p,q){if(!p)return q;if(!q)return p;let l;
 if(p[0]===q[0]){if(md(p[1]+q[1])===0n)return null;l=md(3n*p[0]*p[0]*minv(2n*p[1]))}
 else l=md((q[1]-p[1])*minv(q[0]-p[0]));
 const x=md(l*l-p[0]-q[0]);return [x,md(l*(p[0]-x)-p[1])]}
function pmul(k,p=SG){let r=null;while(k>0n){if(k&1n)r=padd(r,p);p=padd(p,p);k>>=1n}return r}
const big=b=>BigInt('0x'+(hex(b)||'0')),b32=n=>unhex(n.toString(16).padStart(64,'0'));
async function thash(tag,...parts){const t=await sha(enc.encode(tag));return sha(cat(t,t,...parts))}
async function schnorr(sk,msg,aux){const P=pmul(sk),d=(P[1]&1n)?SN-sk:sk;
 const ah=await thash('BIP0340/aux',aux),db=b32(d),t=db.map((x,i)=>x^ah[i]);
 const k0=md(big(await thash('BIP0340/nonce',t,b32(P[0]),msg)),SN);if(!k0)throw new Error('nonce');
 const R=pmul(k0),k=(R[1]&1n)?SN-k0:k0;
 const e=md(big(await thash('BIP0340/challenge',b32(R[0]),b32(P[0]),msg)),SN);
 return cat(b32(R[0]),b32(md(k+e*d,SN)))}
let NID=null;
async function nostrEvent(content,topic){if(!NID){let sk=0n;
  while(!sk||sk>=SN)sk=big(crypto.getRandomValues(new Uint8Array(32)));NID={sk:sk,pk:hex(b32(pmul(sk)[0]))}}
 const ev={pubkey:NID.pk,created_at:Math.floor(NOW()/1000),kind:BR.kind,tags:[['t',topic]],content:content};
 const id=await sha(enc.encode(JSON.stringify([0,ev.pubkey,ev.created_at,ev.kind,ev.tags,ev.content])));
 ev.id=hex(id);ev.sig=hex(await schnorr(NID.sk,id,crypto.getRandomValues(new Uint8Array(32))));return ev}
/* the key: AES-GCM for every message, and the meeting name the relays see */
let BK=null;
async function rankUrls(topic,urls){
 const pairs=await Promise.all((urls||[]).map(async u=>({u:u,h:hex(await sha(enc.encode(topic+'|'+u)))})));
 pairs.sort((a,b)=>(b.h>a.h?1:b.h<a.h?-1:0));return pairs.map(x=>x.u)}
async function bridgeKey(k){const raw=b64u.dec(k);
 const topic='biruni'+hex(await sha(cat(enc.encode('biruni-bridge-1:'),raw))).slice(0,40);
 const order={nostr:await rankUrls(topic,BR.relays),mqtt:await rankUrls(topic,BR.mqtt||[])};
 BK={k:await crypto.subtle.importKey('raw',raw,'AES-GCM',false,['encrypt','decrypt']),
  topic:topic,order:order};await idInit(k);return BK}
const canZ=typeof CompressionStream!=='undefined'&&typeof DecompressionStream!=='undefined';
const ZMAX=2*1024*1024;   /* nothing a message inflates to is bigger: a small valid message cannot fill the memory */
async function zz(d,pack){const s=new Blob([d]).stream().pipeThrough(pack?new CompressionStream('deflate-raw'):
 new DecompressionStream('deflate-raw'));
 if(pack)return new Uint8Array(await new Response(s).arrayBuffer());
 const rd=s.getReader(),parts=[];let n=0;
 for(;;){const r=await rd.read();if(r.done)break;n+=r.value.length;
  if(n>ZMAX){try{await rd.cancel()}catch(e){}throw new Error('big')}parts.push(r.value)}
 return cat(...parts)}
async function readCapped(r,max){const rd=r.body&&r.body.getReader?r.body.getReader():null;
 if(!rd){const t=await r.text();return t.length>max?'':t}
 const parts=[];let n=0;
 for(;;){const x=await rd.read();if(x.done)break;n+=x.value.length;
  if(n>max){try{await rd.cancel()}catch(e){}return ''}parts.push(x.value)}
 return dec.decode(cat(...parts))}
async function sealBin(hdr,data){
 const j=enc.encode(JSON.stringify(hdr)),n=new Uint8Array(4),iv=crypto.getRandomValues(new Uint8Array(12));
 new DataView(n.buffer).setUint32(0,j.length);
 const ct=await crypto.subtle.encrypt({name:'AES-GCM',iv},BK.k,cat(enc.encode('BTP1'),n,j,data));
 return cat(iv,new Uint8Array(ct))}
async function seal(obj,z){let d=enc.encode(JSON.stringify(obj)),f=0;
 if(z&&canZ){const c=await zz(d,true);if(c.length<d.length){d=c;f=1}}
 const iv=crypto.getRandomValues(new Uint8Array(12));
 const ct=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv:iv},BK.k,cat(new Uint8Array([f]),d)));
 return b64u.enc(cat(iv,ct))}
async function unseal(s){try{const b=b64u.dec(s);
  const p=new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:b.slice(0,12)},BK.k,b.slice(12)));
  const d=p[0]===1?await zz(p.slice(1),false):p.slice(1);return JSON.parse(dec.decode(d))}catch(e){return null}}
/* MQTT 3.1.1 wire helpers */
const MQ={
 len(n){const o=[];do{let d=n&127;n>>>=7;if(n>0)d|=128;o.push(d)}while(n>0);return o},
 str(s){const b=enc.encode(s);return cat(new Uint8Array([b.length>>8,b.length&255]),b)},
 connect(id){const b=cat(this.str('MQTT'),new Uint8Array([4,2,0,60]),this.str(id));
  return cat(new Uint8Array([0x10,...this.len(b.length)]),b)},
 subscribe(pid,topic){const b=cat(new Uint8Array([(pid>>8)&255,pid&255]),this.str(topic),new Uint8Array([0]));
  return cat(new Uint8Array([0x82,...this.len(b.length)]),b)},
 publish(topic,bytes,qos=0,pid=0){
  const p=typeof bytes==='string'?enc.encode(bytes):new Uint8Array(bytes);
  const vh=qos>0?cat(this.str(topic),new Uint8Array([(pid>>8)&255,pid&255])):this.str(topic);
  const b=cat(vh,p);return cat(new Uint8Array([0x30|((qos&3)<<1),...this.len(b.length)]),b)},
 ping(){return new Uint8Array([0xC0,0x00])},
 parse(buf){const b=buf instanceof Uint8Array?buf:new Uint8Array(buf),pk=[];let i=0;
  while(i+1<b.length){const h=b[i],type=h>>4,flags=h&15;let j=i+1,mul=1,len=0,ok=false;
   for(let k=0;k<4;k++){if(j>=b.length)break;const c=b[j++];len+=(c&127)*mul;
    if(!(c&128)){ok=true;break}mul*=128}
   if(!ok||j+len>b.length)break;
   pk.push({type:type,flags:flags,body:b.slice(j,j+len)});i=j+len}
  return {pk:pk,rest:b.slice(i)}}
};
/* the relays: control messages go to all; preview chunks go to at most 2 healthy relays with rate limiting */
class NostrRelay{constructor(url,sig){this.kind='nostr';this.url=url;this.sig=sig;this.up=false;this.wait=3000;
  this.fails=0;this.backoffUntil=0;this.oks=new Map();this.notices=[];this.closed=false;this._tm=null;
  this.openedAt=Date.now();this.lastRx=Date.now();this._eoseTm=null;this._eoseId='';this.open()}
 open(){if(this.closed)return;this.openedAt=Date.now();let ws;
  try{ws=new WebSocket(this.url)}catch(e){return this.later()}this.ws=ws;
  ws.onopen=()=>{this.up=true;this.wait=3000;this.lastRx=Date.now();ws.send(JSON.stringify(['REQ','b'+rid(),
   {kinds:[BR.kind],'#t':[BK.topic],since:Math.floor(Date.now()/1000)-60}]));this.sig.changed()};
  ws.onmessage=e=>{this.lastRx=Date.now();if(this._eoseTm){clearTimeout(this._eoseTm);this._eoseTm=null}   /* any answer, even a refusal: alive */
   try{const m=JSON.parse(e.data);
   if(m[0]==='EVENT'&&m[2]&&typeof m[2].content==='string')this.sig.arrived(m[2].content,'nostr',this);
   else if(m[0]==='EOSE'&&typeof m[1]==='string'&&m[1]===this._eoseId){clearTimeout(this._eoseTm);
    this._eoseTm=null;this._eoseId='';try{ws.send(JSON.stringify(['CLOSE',m[1]]))}catch(x){}}
   else if(m[0]==='OK'&&typeof m[1]==='string'){const ok=!!m[2];
    if(!ok){this.fails++;this.backoffUntil=Date.now()+Math.min(60000,4000*Math.pow(2,this.fails-1))}
    else{this.fails=0;this.backoffUntil=0}
    const cb=this.oks.get(m[1]);if(cb){this.oks.delete(m[1]);cb(ok)}}
   else if(m[0]==='NOTICE'){const w=String(m[1]||'');this.notices.push(w);
    if(/rate|limit|slow|quota|ban|block|too/i.test(w)){this.fails++;this.backoffUntil=Date.now()+15000}}}catch(x){}};
  ws.onclose=()=>{clearTimeout(this._eoseTm);this._eoseTm=null;this._eoseId='';const was=this.up;this.up=false;
   for(const [,cb] of this.oks)cb(false);this.oks.clear();
   if(was)this.sig.changed();if(!this.closed){this.openedAt=Date.now();this.later()}};
  ws.onerror=()=>{try{ws.close()}catch(x){}}}
 checkAlive(){if(!this.up||this.closed||!this.ws||this._eoseTm)return false;
  const id='p'+rid(),ws=this.ws;this._eoseId=id;
  this._eoseTm=setTimeout(()=>{this._eoseTm=null;this._eoseId='';
   if(this.ws===ws&&!this.closed)try{ws.close()}catch(x){}},4000);
  try{ws.send(JSON.stringify(['REQ',id,{kinds:[BR.kind],'#t':[BK.topic],limit:0}]))}
  catch(x){clearTimeout(this._eoseTm);this._eoseTm=null;this._eoseId='';try{ws.close()}catch(y){}return false}
  return true}
 later(){if(this.closed)return;clearTimeout(this._tm);
  this._tm=setTimeout(()=>this.open(),this.wait+Math.random()*1000);this.wait=Math.min(this.wait*2,60000)}
 close(){this.closed=true;clearTimeout(this._tm);clearTimeout(this._eoseTm);this._eoseTm=null;this._eoseId='';
  const was=this.up;this.up=false;
  for(const [,cb] of this.oks)cb(false);this.oks.clear();
  try{if(this.ws)this.ws.close()}catch(x){}if(was)this.sig.changed()}
 send(s,ev){if(this.up&&ev&&Date.now()>=this.backoffUntil)try{this.ws.send(JSON.stringify(['EVENT',ev]))}catch(e){}}
 sendWait(ev,_s,ms=3500){if(typeof _s==='number')ms=_s;
  if(!this.up||!ev||Date.now()<this.backoffUntil)return Promise.resolve(false);
  return new Promise(r=>{const t=setTimeout(()=>{if(this.oks.delete(ev.id))r(false)},ms);
   this.oks.set(ev.id,ok=>{clearTimeout(t);r(ok)});
   try{this.ws.send(JSON.stringify(['EVENT',ev]))}catch(e){clearTimeout(t);this.oks.delete(ev.id);r(false)}})}}
NostrRelay.prototype.kind='nostr';
class NtfyRelay{constructor(sig){this.kind='ntfy';this.url=BR.ntfy;this.sig=sig;this.up=false;this.wait=3000;
  this.closed=false;this._tm=null;this.backoffUntil=0;this.lastRx=Date.now();this.open()}
 /* ntfy says something at least every 45 s */
 checkAlive(){if(this.up&&!this.closed&&Date.now()-this.lastRx>=130000){this.lastRx=Date.now();try{this.ws.close()}catch(x){}}}
 _said(r){if(r&&r.status===429)this.backoffUntil=Date.now()+600000;return r}
 open(){if(this.closed)return;let ws;try{ws=new WebSocket(BR.ntfy.replace(/^http/,'ws')+BK.topic+'/ws')}catch(e){return this.later()}this.ws=ws;
  ws.onopen=()=>{this.up=true;this.wait=3000;this.lastRx=Date.now();this.sig.changed()};
  ws.onmessage=e=>{this.lastRx=Date.now();try{const m=JSON.parse(e.data);if(m.event==='message'){
   if(m.attachment&&m.attachment.url){
    if(typeof m.attachment.size==='number'&&m.attachment.size>0&&m.attachment.size<=131072)
     fetch(m.attachment.url).then(r=>r.ok?readCapped(r,131072):'').then(t=>{if(t)this.sig.arrived(t,'ntfy',this)}).catch(()=>{})}
   else if(m.message)this.sig.arrived(m.message,'ntfy',this)}}catch(x){}};
  ws.onclose=()=>{const was=this.up;this.up=false;if(was)this.sig.changed();if(!this.closed)this.later()};ws.onerror=()=>{try{ws.close()}catch(x){}}}
 later(){if(this.closed)return;clearTimeout(this._tm);
  this._tm=setTimeout(()=>this.open(),this.wait+Math.random()*1000);this.wait=Math.min(this.wait*2,60000)}
 close(){this.closed=true;clearTimeout(this._tm);const was=this.up;this.up=false;
  try{if(this.ws)this.ws.close()}catch(x){}if(was)this.sig.changed()}
 send(s){if(!this.closed&&s.length<=4000&&Date.now()>=this.backoffUntil)fetch(BR.ntfy+BK.topic+'?cache=no&firebase=no',{method:'POST',body:s}).then(r=>this._said(r)).catch(()=>{})}
 async sendChunk(s){if(this.closed)return false;try{const u=BR.ntfy+BK.topic+(s.length<=4000?'?cache=no&firebase=no':'?firebase=no'),
   h=s.length>4000?{'Filename':'p.bin'}:{};return this._said(await fetch(u,{method:'POST',body:s,headers:h})).ok}catch(e){return false}}}
class MqttRelay{
 constructor(url,sig){this.kind='mqtt';this.url=url;this.sig=sig;this.up=false;this.wait=3000;this.fails=0;
  this.backoffUntil=0;this.oks=new Map();this.notices=[];this.pid=1;this.buf=new Uint8Array(0);
  this._ping=null;this._dead=null;this.closed=false;this._tm=null;this.openedAt=Date.now();this.open()}
 _cid(){let id='b';const r=crypto.getRandomValues(new Uint8Array(16));
  for(const x of r)id+=(x%36).toString(36);return id}
 _fail(){this.fails++;this.backoffUntil=Date.now()+Math.min(60000,4000*Math.pow(2,this.fails-1))}
 _touch(ws){clearTimeout(this._dead);this._dead=setTimeout(()=>{if(this.ws===ws)try{ws.close()}catch(x){}},60000)}
 open(){if(this.closed)return;this.openedAt=Date.now();let ws;
  try{ws=new WebSocket(this.url,'mqtt')}catch(e){return this.later()}
  ws.binaryType='arraybuffer';this.ws=ws;this.buf=new Uint8Array(0);
  ws.onopen=()=>{this._touch(ws);try{ws.send(MQ.connect(this._cid()))}catch(x){try{ws.close()}catch(y){}}};
  ws.onmessage=e=>{this._touch(ws);
   const chunk=e.data instanceof ArrayBuffer?new Uint8Array(e.data):enc.encode(String(e.data||''));
   if(this.buf.length+chunk.length>262144){this.buf=new Uint8Array(0);this._fail();try{ws.close()}catch(x){}return}
   this.buf=cat(this.buf,chunk);const {pk,rest}=MQ.parse(this.buf);this.buf=rest;
   for(const p of pk){
    if(p.type===2){if(p.body.length>=2&&p.body[1]===0){
      this.pid=(this.pid%65535)+1;ws.send(MQ.subscribe(this.pid,'biruni/1/'+BK.topic))}
     else{this._fail();try{ws.close()}catch(x){}}}
    else if(p.type===9){if(p.body.length>=3&&p.body[2]!==0x80){
      this.up=true;this.wait=3000;this.fails=0;this.backoffUntil=0;
      clearInterval(this._ping);
      this._ping=setInterval(()=>{if(this.ws===ws&&ws.readyState===1)try{ws.send(MQ.ping())}catch(x){}},25000);
      this.sig.changed()}
     else{this._fail();try{ws.close()}catch(x){}}}
    else if(p.type===3&&p.body.length>=2){
     const tl=(p.body[0]<<8)|p.body[1],qos=(p.flags>>1)&3,off=2+tl+(qos>0?2:0);
     if(qos===1&&p.body.length>=4+tl)try{ws.send(new Uint8Array([0x40,2,p.body[2+tl],p.body[3+tl]]))}catch(x){}
     if(off<=p.body.length)this.sig.arrived(dec.decode(p.body.subarray(off)),'mqtt',this)}
    else if(p.type===4&&p.body.length>=2){
     const pid=(p.body[0]<<8)|p.body[1],cb=this.oks.get(pid);if(cb){this.oks.delete(pid);cb(true)}}}};
  ws.onclose=()=>{clearInterval(this._ping);clearTimeout(this._dead);const was=this.up;this.up=false;
   for(const [,cb] of this.oks)cb(false);this.oks.clear();if(was)this.sig.changed();
   if(!this.closed){this.openedAt=Date.now();this.later()}};
  ws.onerror=()=>{try{ws.close()}catch(x){}}}
 later(){if(this.closed)return;clearTimeout(this._tm);
  this._tm=setTimeout(()=>this.open(),this.wait+Math.random()*1000);this.wait=Math.min(this.wait*2,60000)}
 close(){this.closed=true;clearTimeout(this._tm);clearInterval(this._ping);clearTimeout(this._dead);
  const was=this.up;this.up=false;for(const [,cb] of this.oks)cb(false);this.oks.clear();
  try{if(this.ws)this.ws.close()}catch(x){}if(was)this.sig.changed()}
 send(s){if(!this.up||Date.now()<this.backoffUntil||typeof s!=='string'||s.length>90000)return;
  try{this.ws.send(MQ.publish('biruni/1/'+BK.topic,s,0,0))}catch(e){}}
 sendWait(ev,s,ms=3500){if(typeof ev==='string'&&typeof s!=='string'){ms=typeof s==='number'?s:3500;s=ev}
  if(!this.up||Date.now()<this.backoffUntil||typeof s!=='string'||s.length>90000)return Promise.resolve(false);
  const pid=this.pid=(this.pid%65535)+1;
  return new Promise(r=>{const t=setTimeout(()=>{if(this.oks.delete(pid))r(false)},ms);
   this.oks.set(pid,ok=>{clearTimeout(t);r(ok)});
   try{this.ws.send(MQ.publish('biruni/1/'+BK.topic,s,1,pid))}
   catch(e){clearTimeout(t);this.oks.delete(pid);r(false)}})}}
class TunnelRelay{
 constructor(h,sig){this.kind='tunnel';this.h=h;this.sig=sig;this.base=BR.tun.replace('{h}',h).replace(/\/+$/,'');
  this.up=false;this.fails=0;this.backoffUntil=0;this.cur=0;this.closed=false;this.lastPost=0;this._inflight=0;
  this.post('');this._timer=setInterval(()=>{const n=Date.now();
   if(!this.closed&&!this._inflight&&n>=this.backoffUntil&&n-this.lastPost>=4000)this.post('')},1000)}
 async post(s){if(this.closed)return false;this.lastPost=Date.now();this._inflight++;
  const c=new AbortController(),t=setTimeout(()=>c.abort(),8000);
  try{const r=await fetch(this.base+'/x/'+BK.topic+'?a='+this.cur,{method:'POST',body:s,
    headers:{'Content-Type':'text/plain'},signal:c.signal});
   clearTimeout(t);
   if(r.status!==200)throw new Error(String(r.status));
   const j=await r.json();if(typeof j.a==='number'&&j.a>this.cur)this.cur=j.a;
   if(Array.isArray(j.m))for(const m of j.m)if(typeof m==='string')this.sig.arrived(m,'tunnel',this);
   const was=this.up;this.up=true;this.fails=0;this.backoffUntil=0;
   if(!was){if(!HOSTSIDE&&typeof TP==='object')TP.fresh();this.sig.changed()}return true}
  catch(e){clearTimeout(t);this.fails++;
   if(this.fails>=3){this.backoffUntil=Date.now()+Math.min(60000,5000*Math.pow(2,this.fails-3));
    if(this.up){this.up=false;this.sig.changed()}}
   if(this.fails===3&&!this.up&&this===this.sig._tun&&typeof QRH==='string'&&QRH&&QRH!==this.h&&this.h===TUNH)
    this.sig.tunnel(QRH);   /* try the scan only after the saved address failed; don't overwrite it */
   return false}
  finally{this._inflight--}}
 send(s){if(!this.closed&&Date.now()>=this.backoffUntil)this.post(s).catch(()=>{})}
 sendWait(ev,s){if(typeof ev==='string'&&typeof s!=='string')s=ev;
  if(this.closed||Date.now()<this.backoffUntil||typeof s!=='string')return Promise.resolve(false);
  return this.post(s)}
 close(){this.closed=true;clearInterval(this._timer);const was=this.up;this.up=false;if(was)this.sig.changed()}}
class OwnRelay{
 constructor(sig,url=BR.own,kind='own'){this.kind=kind;this.url=url;this.sig=sig;this.up=false;this.wait=3000;
  this.fails=0;this._bo=0;this.backoffUntil=0;this._ping=null;this._opened=false;this._tm=0;this.closed=false;
  this._missed=0;this.lastQ=0;this.open()}
 _backoff(){this._bo=this._bo?Math.min(600000,this._bo*2):60000;this.backoffUntil=Date.now()+this._bo}
 open(){if(this.closed||!this.url)return;const left=this.backoffUntil-Date.now();
  if(left>0){clearTimeout(this._tm);this._tm=setTimeout(()=>this.open(),left);return}
  const base=this.url.endsWith('/')?this.url:this.url+'/';
  let ws;try{ws=new WebSocket(base+BK.topic)}catch(e){this.fails++;
   if(this.fails>=3)this._backoff();return this.later()}
  this.ws=ws;this._opened=false;
  ws.onopen=()=>{this._opened=true;this.up=true;this.wait=3000;this.fails=0;this._bo=0;this.backoffUntil=0;this._missed=0;
   clearInterval(this._ping);const pingMs=this.kind==='own'?55000:25000;
   this._ping=setInterval(()=>{if(this.ws===ws&&ws.readyState===1){
     if(this._missed>=2){try{ws.close()}catch(x){}return}
     this._missed++;
     try{ws.send('p')}catch(x){}}},pingMs);
   this.sig.changed()};
  ws.onmessage=e=>{this._missed=0;if(e.data==='q'){this.lastQ=Date.now();return}
   if(typeof e.data==='string')this.sig.arrived(e.data,this.kind,this)};
  ws.onclose=e=>{clearInterval(this._ping);const was=this.up;this.up=false;if(was)this.sig.changed();
   if(this.closed)return;
   this.full=!!(e&&e.code===1013);
   if(this.full)this._backoff();
   else if(!this._opened){this.fails++;if(this.fails>=3)this._backoff()}
   this.later()};
  ws.onerror=()=>{try{ws.close()}catch(x){}}}
 later(){if(this.closed)return;const ms=Math.max(this.wait+Math.random()*1000,this.backoffUntil-Date.now());
  clearTimeout(this._tm);this._tm=setTimeout(()=>this.open(),ms);this.wait=Math.min(this.wait*2,60000)}
 close(){this.closed=true;clearTimeout(this._tm);clearInterval(this._ping);const was=this.up;this.up=false;
  try{if(this.ws)this.ws.close()}catch(x){}if(was)this.sig.changed()}
 send(s){if(this.up&&Date.now()>=this.backoffUntil&&typeof s==='string'&&s.length<=90000)
  try{this.ws.send(s)}catch(e){}}
 sendWait(ev,s){if(typeof ev==='string'&&typeof s!=='string')s=ev;
  if(!this.up||Date.now()<this.backoffUntil||typeof s!=='string'||s.length>90000)return Promise.resolve(false);
  try{this.ws.send(s);return Promise.resolve(this.up)}catch(e){return Promise.resolve(false)}}}
/* Local-only per-network memory (phone side, never sent): relays that delivered, direct verdict, own relay need. */
const NETM={srflx:'',_slot(){const r=typeof ROOM==='string'&&ROOM?ROOM:'';return r?'biruni-net-'+r:''},
 key(){const ct=(typeof navigator!=='undefined'&&navigator.connection&&navigator.connection.type)||'unknown';
  return ct+'|'+(this.srflx||'')},
 _load(){if(HOSTSIDE)return {};const k=this._slot();if(!k)return {};
  try{const raw=localStorage.getItem(k),d=raw?JSON.parse(raw):{};
   if(!d||typeof d!=='object'||Array.isArray(d))return {};
   const cut=Date.now()-7*86400000,out={};
   for(const [ek,v] of Object.entries(d))if(v&&typeof v==='object'&&(v.at||0)>=cut)out[ek]=v;
   return out}catch(e){return {}}},
 _save(d){if(HOSTSIDE)return;const k=this._slot();if(!k)return;
  const cut=Date.now()-7*86400000;
  const ents=Object.entries(d).filter(([,v])=>v&&typeof v==='object'&&(v.at||0)>=cut)
   .sort((a,b)=>(b[1].at||0)-(a[1].at||0)).slice(0,8);
  const out={};for(const [ek,v] of ents)out[ek]=v;
  try{localStorage.setItem(k,JSON.stringify(out))}catch(e){}},
 get(){if(HOSTSIDE)return null;const d=this._load();return d[this.key()]||null},
 _upd(fn){if(HOSTSIDE)return;const d=this._load(),ek=this.key();
  const e=d[ek]||{at:0,df:0,do:false,own:false,relays:{nostr:[],mqtt:[]}};
  if(!e.relays||typeof e.relays!=='object')e.relays={nostr:[],mqtt:[]};
  fn(e);e.at=Date.now();d[ek]=e;this._save(d)},
 noteSrflx(sdp){if(HOSTSIDE||!sdp)return false;
  const m=String(sdp).match(/candidate:\S+ \d+ \S+ \d+ (\S+) \d+ typ srflx/i);if(!m)return false;
  const ip=m[1];let p='';
  if(/^\d{1,3}(\.\d{1,3}){3}$/.test(ip))p=ip.split('.').slice(0,2).join('.');
  else if(ip.includes(':'))p=ip.split(':').slice(0,2).join(':');
  if(!p||p===this.srflx)return false;this.srflx=p;return true},
 noteDirect(ok){this._upd(e=>{if(ok){e.do=true;e.df=0}else e.df=(e.df||0)+1})},
 noteRelay(r){if(!r)return;
  if(r.kind==='own')this._upd(e=>{e.own=true});
  else if((r.kind==='nostr'||r.kind==='mqtt')&&r.url)this._upd(e=>{
   const a=(e.relays[r.kind]||[]).filter(u=>u!==r.url);a.unshift(r.url);e.relays[r.kind]=a.slice(0,5)})},
 fastRelay(){const e=this.get();return !!(e&&!e.do&&(e.df||0)>=2)},
 ownNeeded(){const e=this.get();return !!(e&&e.own)},
 relays(kind){const e=this.get();return (e&&e.relays&&Array.isArray(e.relays[kind]))?e.relays[kind]:[]}};
const SIG={relays:[],seen:new Set(),loose:new Set(),on:null,onchange:null,_lastChunk:0,_tun:null,_org:null,_own:null,
 _hc:null,_lazyTm:null,_startedAt:0,_lastPcAt:0,_pcHeard:false,_goodSince:0,_tried:null,_lastRestart:0,_heardOther:false,
 notePc(relay){this._pcHeard=true;this._lastPcAt=Date.now();if(HOSTSIDE||!relay)return;
  /* our own relay is remembered as needed only where no other one brought the PC's word (free quota) */
  if(relay.kind==='own'){if(!this._heardOther)NETM.noteRelay(relay)}else{this._heardOther=true;NETM.noteRelay(relay)}},
 _hostSet(kind){
  const pool=(BK&&BK.order&&BK.order[kind])||(kind==='nostr'?BR.relays:BR.mqtt)||[];
  const leg=(kind==='nostr'?BR.legacyRelays:BR.legacyMqtt)||[];
  const cfg=(BR.poolK&&BR.poolK[kind])||{phone:3,host:5,scan:8};
  const top=pool.slice(0,cfg.host),ls=new Set(leg),anc=pool.find(u=>ls.has(u))||leg[0];
  if(anc&&!top.includes(anc))top.push(anc);return top},
 _pick(kind){
  const pool=(BK&&BK.order&&BK.order[kind])||(kind==='nostr'?BR.relays:BR.mqtt)||[];
  const leg=(kind==='nostr'?BR.legacyRelays:BR.legacyMqtt)||[];
  const cfg=(BR.poolK&&BR.poolK[kind])||{phone:3,host:5,scan:8};
  if(HOSTSIDE)return this._hostSet(kind);
  const base=POOLV?pool.slice(0,cfg.phone):leg.slice();
  const allow=new Set(POOLV?this._hostSet(kind):leg);
  const pref=NETM.relays(kind).filter(u=>allow.has(u));
  if(!pref.length)return base;
  const out=pref.slice();for(const u of base)if(!out.includes(u))out.push(u);
  return out.slice(0,base.length)},
 _ownDelay(){return (!HOSTSIDE&&NETM.ownNeeded())?0:(BR.ownLazyMs!=null?BR.ownLazyMs:10000)},
 _checkOwn(){if(HOSTSIDE||!BR.own)return;const now=Date.now();
  const p=typeof LAD==='object'&&LAD.primary?LAD.primary(now):null;
  const good=!!(p&&(p.id==='direct'||p.id==='tunnel'||p.id==='org'))||(typeof LINKGOOD==='function'&&LINKGOOD());
  if(good){if(!this._goodSince)this._goodSince=now;
   if(this._own&&(now-this._goodSince)>=60000){this._own.close();this.relays=this.relays.filter(r=>r!==this._own);this._own=null}
   return}
  this._goodSince=0;if(this._own)return;
  const lm=this._ownDelay();
  if(typeof lineOpen==='function'&&lineOpen())return;
  if((!this._pcHeard&&(now-this._startedAt)>=lm)||(typeof LAD==='object'&&(now-this._lastPcAt)>=lm)){
   this._own=new OwnRelay(this,BR.own,'own');this.relays.push(this._own)}},
 /* The computer stays on the relays its phones choose: a phone only knows the first of the same list, so replacing
    one here after a short loss of internet would leave the two sides on different relays. A relay that stays away
    gets one more beside it; the sockets are asked whether they still live (a changed network leaves them open and deaf). */
 _hostHealth(now){
  for(const r of this.relays.slice()){
   if(r.kind==='nostr'&&r.up&&!r._eoseTm&&now-(r.lastRx||0)>=55000)r.checkAlive();
   if((r.kind!=='nostr'&&r.kind!=='mqtt')||r._more||r._extra)continue;
   if(!((!r.up&&now-(r.downAt||(r.downAt=now))>=60000)||(r.fails||0)>=4)){if(r.up)r.downAt=0;continue}
   const pool=(BK&&BK.order&&BK.order[r.kind])||(r.kind==='nostr'?BR.relays:BR.mqtt)||[];
   const scan=((BR.poolK&&BR.poolK[r.kind])||{}).scan||pool.length;
   const u=pool.slice(0,scan).find(x=>!this._tried[r.kind].has(x));if(!u)continue;
   this._tried[r.kind].add(u);r._more=true;
   const n=r.kind==='nostr'?new NostrRelay(u,this):new MqttRelay(u,this);n._extra=true;this.relays.push(n)}},
 _health(){const now=Date.now();
  for(const r of this.relays)if(r.kind==='ntfy'&&typeof r.checkAlive==='function')r.checkAlive();
  if(HOSTSIDE)return this._hostHealth(now);
  for(let i=0;i<this.relays.length;i++){const r=this.relays[i];
   if(r.kind!=='nostr'&&r.kind!=='mqtt')continue;
   if(!HOSTSIDE&&r.kind==='nostr'&&r.up&&!r._eoseTm&&(now-(r.lastRx||0))>=55000
    &&!(typeof lineOpen==='function'&&lineOpen())
    &&!(typeof document!=='undefined'&&document.hidden&&!(typeof shiftActive==='function'&&shiftActive())))r.checkAlive();
   if(!((!r.up&&(now-(r.openedAt||0))>=8000)||(r.fails||0)>=2))continue;
   if(!this.relays.some(x=>x.up))continue;   /* no internet at all: the relays are not at fault, they are kept */
   const pool=(BK&&BK.order&&BK.order[r.kind])||(r.kind==='nostr'?BR.relays:BR.mqtt)||[];
   const scan=((BR.poolK&&BR.poolK[r.kind])||{}).scan||pool.length;
   const tried=this._tried[r.kind]||(this._tried[r.kind]=new Set());
   const nextUrl=pool.slice(0,scan).find(u=>!tried.has(u));
   if(!nextUrl){   /* every one was tried: round again, at most once a minute */
    if(now-(this._round||0)>=60000){this._round=now;this._tried[r.kind]=new Set(this.relays.filter(x=>x.kind===r.kind).map(x=>x.url))}
    continue}
   tried.add(nextUrl);r.close();
   this.relays[i]=r.kind==='nostr'?new NostrRelay(nextUrl,this):new MqttRelay(nextUrl,this)}
  this._checkOwn()},
 _closeAll(keepLocal){
  clearInterval(this._hc);clearTimeout(this._lazyTm);
  const kept=[];
  for(const r of this.relays){
   if(keepLocal&&typeof LocalRelay==='function'&&r instanceof LocalRelay){kept.push(r);continue}
   try{if(r&&typeof r.close==='function')r.close()}catch(e){}}
  if(this._own){try{this._own.close()}catch(e){}this._own=null}
  if(this._org){try{this._org.close()}catch(e){}this._org=null}
  if(this._tun){try{this._tun.close()}catch(e){}this._tun=null}
  this.relays=kept},
 start(onMsg,onChange){this.on=onMsg;this.onchange=onChange;this._lastRestart=0;this._closeAll(false);
  this._startedAt=Date.now();this._lastPcAt=this._startedAt;this._pcHeard=false;this._heardOther=false;this._goodSince=0;
  const nUrls=this._pick('nostr'),mUrls=this._pick('mqtt');
  this._tried={nostr:new Set(nUrls),mqtt:new Set(mUrls)};
  this.relays=nUrls.map(u=>new NostrRelay(u,this)).concat(NONTFY?[]:[new NtfyRelay(this)])
   .concat(mUrls.map(u=>new MqttRelay(u,this)));
  if(HOSTSIDE&&BR.own){this._own=new OwnRelay(this,BR.own,'own');this.relays.push(this._own)}
  else if(!HOSTSIDE&&BR.own){const lm=this._ownDelay();
   this._lazyTm=setTimeout(()=>this._checkOwn(),lm)}
  this._hc=setInterval(()=>this._health(),4000)},
 restart(){const now=Date.now();
  if(this._lastRestart&&(now-this._lastRestart)<20000)return false;
  if(!this.on&&!this.onchange)return false;
  this._lastRestart=now;
  const orgH=this._org&&!this._org.closed?this._org.h:'',tunH=this._tun&&!this._tun.closed?this._tun.h:'';
  this._closeAll(true);const kept=this.relays;
  this._startedAt=now;this._lastPcAt=now;this._pcHeard=false;this._heardOther=false;this._goodSince=0;
  const nUrls=this._pick('nostr'),mUrls=this._pick('mqtt');
  this._tried={nostr:new Set(nUrls),mqtt:new Set(mUrls)};
  this.relays=nUrls.map(u=>new NostrRelay(u,this)).concat(NONTFY?[]:[new NtfyRelay(this)])
   .concat(mUrls.map(u=>new MqttRelay(u,this))).concat(kept);
  if(orgH)this.org(orgH);
  if(tunH)this.tunnel(tunH);
  if(HOSTSIDE&&BR.own){this._own=new OwnRelay(this,BR.own,'own');this.relays.push(this._own)}
  else if(!HOSTSIDE&&BR.own){const lm=this._ownDelay();
   this._lazyTm=setTimeout(()=>this._checkOwn(),lm)}
  this._hc=setInterval(()=>this._health(),4000);
  this.changed();return true},
 tunnel(h){if(!BR.tun||!/^[a-z0-9-]{3,80}$/.test(String(h||'')))return null;
  if(this._tun&&this._tun.h===h&&!this._tun.closed)return this._tun;
  if(this._tun){this._tun.close();this.relays=this.relays.filter(r=>r!==this._tun)}
  const r=new TunnelRelay(h,this);this._tun=r;this.relays.push(r);return r},
 org(h){const v=String(h||'').trim().toLowerCase();
  if(!BR.org||!/^[a-z0-9-]{1,63}\.[a-z0-9-]{1,63}\.workers\.dev$/.test(v))return null;
  if(this._org&&this._org.h===v&&!this._org.closed)return this._org;
  if(this._org){this._org.close();this.relays=this.relays.filter(r=>r!==this._org)}
  const r=new OwnRelay(this,BR.org.replace('{h}',v),'org');r.h=v;this._org=r;this.relays.push(r);return r},
 up(){return this.relays.filter(r=>r.up).length},
 hosts(){const out=[];for(const r of this.relays)if(r.up&&r.url){try{
   const h=new URL(r.url).hostname;if(h&&!out.includes(h))out.push(h)}catch(e){}}return out},
 kinds(){const k={};for(const r of this.relays){const n=r.kind||'nostr';k[n]=(k[n]||0)+(r.up?1:0)}return k},
 healthyAck(){const ord={org:0,mqtt:1,nostr:2,own:3};
  return this.relays.filter(r=>r.up&&typeof r.sendWait==='function'&&Date.now()>=(r.backoffUntil||0))
   .sort((a,b)=>((ord[a.kind]??9)-(ord[b.kind]??9))||((a.fails||0)-(b.fails||0)))},
 healthyNostr(){return this.healthyAck()},
 /* the internet is back after none at all: nothing waits out the long pauses that were meant for a dead relay */
 _net:0,
 regained(){for(const r of this.relays){if(r.closed)continue;
   if(r.full&&r.backoffUntil>Date.now())continue;   /* our own relay said it is full: that pause stands */
   r.backoffUntil=0;r.fails=0;r._bo=0;r.wait=3000;
   if(!r.up&&r._tm&&typeof r.open==='function'&&!(r.ws&&r.ws.readyState<2)){clearTimeout(r._tm);r._tm=null;r.openedAt=Date.now();r.downAt=0;r.open()}}
  if(HOSTSIDE){if(typeof signedTun==='function')signedTun().then(t=>{if(t)return this.send(t,true)}).catch(()=>{});return}
  if(typeof netBack==='function')netBack()},
 changed(){const n=this.relays.filter(r=>r.up&&r.kind!=='tunnel').length,was=this._net;this._net=n;
  if(n&&!was)setTimeout(()=>this.regained(),0);
  if(this.onchange)this.onchange(this.up())},
 async _sign(obj){
  if(obj.t==='answer'&&ID.sk){const g=await IDSIGN('BRA1|'+obj.sid+'|'+obj.sdp);obj.ip=g.pub;obj.is=g.sig}
  else if(obj.t==='rhello'&&ID.sk){const g=await IDSIGN('BRH0|'+obj.sid+'|'+(obj.pk||''));obj.ip=g.pub;obj.is=g.sig;
   /* v2 (cv:2): one signature over every field, so a relay cannot change the form, the kinds, the tunnel host... */
   if(obj.cv===2){const g2=await IDSIGN('BRH2|'+obj.sid+'|'+await shx(sigBody(obj,['n','ts','ip','is','is2'])));obj.is2=g2.sig}}
  else if(obj.t==='rack'&&ID.sk){
   const g=await IDSIGN('BRAK1|'+obj.id+'|'+obj.kind+'|'+obj.nonce);obj.ip=g.pub;obj.is=g.sig;
   if(obj.h!=null||obj.c!=null||obj.rt!=null){
    const g2=await IDSIGN('BRAK2|'+obj.id+'|'+obj.kind+'|'+obj.nonce+'|'+(obj.h||'')+'|'+(obj.c??0)+'|'+(obj.rt??0));
    if(g2)obj.is2=g2.sig}
   const g3=await IDSIGN(await ackText3(obj));if(g3)obj.is3=g3.sig}
  else if(obj.t==='rguide'&&ID.sk){obj.gt=Math.max(Date.now(),(this._gt||0)+1);this._gt=obj.gt;
   const g=await IDSIGN('BRGD1|'+obj.gt+'|'+await shx(JSON.stringify(obj.g)));obj.ip=g.pub;obj.is=g.sig}
  else if(obj.t==='rcgot'&&ID.sk){
   const s=(obj.items||[]).map(x=>x[0]+':'+x[1]+':'+(x[2]||'')).join(',');
   const g=await IDSIGN('BRCP1|'+obj.nonce+'|'+(obj.rt||0)+'|'+s);obj.ip=g.pub;obj.is=g.sig}
  else if(obj.t==='tun'&&ID.sk){const g=await IDSIGN('BRTN1|'+obj.h);obj.ip=g.pub;obj.is=g.sig;
   if(obj.tt)obj.is2=(await IDSIGN('BRTN2|'+obj.h+'|'+obj.tt)).sig}
  else if(obj.t==='org'&&ID.sk){const g=await IDSIGN('BROR1|'+obj.h);obj.ip=g.pub;obj.is=g.sig}},
 async send(obj,z){obj.n=rid();obj.ts=NOW();this.seen.add(obj.n);await this._sign(obj);
  const s=await seal(obj,z);let ev=null;
  try{ev=await nostrEvent(s,BK.topic)}catch(e){}for(const r of this.relays)r.send(s,ev)},
 async sendRaw(s,kind){if(typeof s!=='string')return false;
  const list=this.relays.filter(r=>(r.kind||'nostr')===kind&&r.up&&Date.now()>=(r.backoffUntil||0))
   .sort((a,b)=>(a.fails||0)-(b.fails||0)).slice(0,1);
  if(!list.length)return false;let ev=null;
  if(kind==='nostr')try{ev=await nostrEvent(s,BK.topic)}catch(e){return false}
  for(const r of list)r.send(s,ev);return true},
 async sendAll(s){if(typeof s!=='string')return;let ev=null;try{ev=await nostrEvent(s,BK.topic)}catch(e){}
  for(const r of this.relays)r.send(s,ev)},
 async sendOn(relay,s){
  if(!relay||typeof s!=='string'||!relay.up||Date.now()<(relay.backoffUntil||0))return false;
  let ev=null;
  if((relay.kind||'nostr')==='nostr')try{ev=await nostrEvent(s,BK.topic)}catch(e){return false}
  relay.send(s,ev);return true},
 async sendChunk(obj){
  const pace=BR.paceMs!=null?BR.paceMs:180,wait=Math.max(0,this._lastChunk+pace-Date.now());
  if(wait)await sleep(wait);this._lastChunk=Date.now();
  obj.n=rid();obj.ts=NOW();this.seen.add(obj.n);const s=await seal(obj,true);
  let ev=null;try{ev=await nostrEvent(s,BK.topic)}catch(e){}
  const tried=new Set();
  while(true){const pair=this.healthyAck().filter(r=>!tried.has(r)&&(ev||(r.kind||'nostr')!=='nostr')).slice(0,2);
   if(!pair.length)break;
   pair.forEach(r=>tried.add(r));const res=await Promise.all(pair.map(r=>r.sendWait(ev,s)));
   if(res.some(Boolean))return true}
  const nr=this.relays.find(r=>r.kind==='ntfy');return nr?await nr.sendChunk(s):false},
 async arrived(s,kind,relay){
  if(typeof s!=='string'||s.length>140000)return;   /* no relay frame is bigger: dropped before it is opened */
  const o=await unseal(s);if(!o||typeof o!=='object'||!o.n||typeof o.n!=='string'||this.seen.has(o.n))return;this.seen.add(o.n);
  delete o.v2;delete o.v3;delete o.signed;   /* what this function finds out; never what a message says of itself */
  if(this.seen.size>4000)this.seen.delete(this.seen.values().next().value);
  const bad=()=>{this.refused=(this.refused||0)+1};
  if(o.t==='ltime'){
   const st=strictOn(),a=clkAnchor();let src='weak';
   /* v2: signed, and bound to an envelope this page sent in the last 2 minutes: an answer kept and read later is refused */
   if(o.is2!=null&&o.rn!=null&&typeof SENTN!=='undefined'&&sentRecent(o.rn)&&await IDOK(o.ip,o.is2,'BRLT2|'+o.now+'|'+o.rn))
    src='signed';
   else if(st){bad();return}
   else{
    /* an old office (no rn): only while no v2 answer was ever seen in this room (not strict), only as the answer to an
       envelope sent in the last 2 minutes, and only when it says what a refusal can explain: this phone's clock is
       more than 15 minutes ahead, or more than 10 days behind. "Your clock is hours behind" is never an answer to
       an envelope the office took, so it is ignored. */
    if(ID.pin&&!await IDOK(o.ip,o.is,'BRLT1|'+o.now)){bad();return}
    if(o.rn!=null||!anySentRecent())return;   /* a v2 answer that failed its binding is never taken as an old one */
    if(typeof o.now!=='number'||!isFinite(o.now))return;
    const df=o.now-NOW();if(df>15*60000&&df<=10*24*3600*1000)return;
    if(typeof o.ts==='number'&&a!=null&&Math.abs(o.ts-a)>15*60000)return}
   if(!noteTime(o.now,src))return;
   this.notePc(relay);if(this.on)this.on(o,kind,s,relay);return}
  if(Math.abs(NOW()-(o.ts||0))>15*60000)return;
  /* the first computer that signs the answer to this phone's own offer (or its relay hello) is the pin of a link with none */
  if(!ID.pin&&o.t==='answer'&&typeof sid!=='undefined'&&o.sid===sid)await IDTOFU(o.ip,o.is,'BRA1|'+o.sid+'|'+o.sdp);
  else if(!ID.pin&&o.t==='rhello'&&typeof rsid!=='undefined'&&o.sid===rsid)await IDTOFU(o.ip,o.is,'BRH0|'+o.sid+'|'+(o.pk||''));
  const st=strictOn();
  /* answers and receipts to this phone must come from the PC (signed) */
  if(o.t==='answer'&&ID.pin&&!this.loose.has(o.sid)&&!await IDOK(o.ip,o.is,'BRA1|'+o.sid+'|'+o.sdp)){bad();return}
  if(o.t==='rhello'&&ID.pin){
   if(!await IDOK(o.ip,o.is,'BRH0|'+o.sid+'|'+(o.pk||''))){bad();return}
   if(o.is2!=null){
    if(!await IDOK(o.ip,o.is2,'BRH2|'+o.sid+'|'+await shx(sigBody(o,['n','ts','ip','is','is2'])))){bad();return}
    o.v2=true;strictSet();this._v2At=Date.now()}
   else if(st){bad();this._legacyAt=this._legacyAt||Date.now();return}}
  if(o.t==='rack'&&ID.pin){
   if(!await IDOK(o.ip,o.is,'BRAK1|'+o.id+'|'+o.kind+'|'+o.nonce)){bad();return}
   if(o.is3!=null){if(!await IDOK(o.ip,o.is3,await ackText3(o))){bad();return}o.v3=true}
   else if(st){bad();this._legacyAt=this._legacyAt||Date.now();return}}
  if(o.t==='rguide'&&ID.pin){
   if(o.is!=null||o.gt!=null||st){
    if(typeof o.gt!=='number'||!await IDOK(o.ip,o.is,'BRGD1|'+o.gt+'|'+await shx(JSON.stringify(o.g)))){bad();return}
    const key='biruni-ggt-'+(ID.k12||''),prev=(()=>{try{return Number(localStorage.getItem(key)||0)||0}catch(e){return 0}})();
    if(o.gt<=prev)return;   /* an older guide than one already taken: ignored */
    try{localStorage.setItem(key,String(o.gt))}catch(e){}
    o.signed=true}}
  if(o.t==='rcgot'&&ID.pin){
   const cs=(Array.isArray(o.items)?o.items:[]).map(x=>x[0]+':'+x[1]+':'+(x[2]||'')).join(',');
   if(!await IDOK(o.ip,o.is,'BRCP1|'+o.nonce+'|'+(o.rt||0)+'|'+cs)){bad();return}}
  if(o.t==='lack'&&ID.pin){
   if(!await IDOK(o.ip,o.is,'BRLA1|'+o.d+'|'+o.e+'|'+o.upto)){bad();return}
   if(o.is2!=null&&!await IDOK(o.ip,o.is2,'BRLA2|'+o.d+'|'+o.e+'|'+o.upto+'|'+(o.u2||0))){bad();return}}
  if(o.t==='tun'&&!await tunOK(o)){bad();return}
  if(o.t==='org'&&ID.pin&&!await IDOK(o.ip,o.is,'BROR1|'+o.h)){bad();return}
  if(o.t==='answer'||o.t==='rhello'||o.t==='rguide'||o.t==='rack'||o.t==='rcgot'||o.t==='lack'||o.t==='tun'||o.t==='org'
   ||(typeof o.t==='string'&&o.t.startsWith('mesh_')))this.notePc(relay);
  if(this.on)this.on(o,kind,s,relay)}};
async function tunOK(m){
 if(!ID.pin)return true;
 if(m.is2!=null||m.tt)return Number.isSafeInteger(m.tt)&&m.tt>0&&await IDOK(m.ip,m.is2,'BRTN2|'+m.h+'|'+m.tt);
 return await IDOK(m.ip,m.is,'BRTN1|'+m.h)}
/* what a v3 acknowledgement signs: every field the phone acts on (reason by its hash) */
async function ackText3(o){return 'BRAK3|'+o.id+'|'+(o.kind||'original')+'|'+(o.nonce||'')+'|'+(o.status??'')+'|'+(o.c??0)+'|'+(o.h||'')+'|'+(o.rt??0)+'|'+await shx(o.reason||'')}
/* the nonces of the last envelopes this page sent: a v2 ltime must name one of them */
const SENTN=[],SENTAT={};
const monoNow=()=>typeof performance==='object'&&performance&&typeof performance.now==='function'?performance.now():Date.now();
function noteSentN(n){if(typeof n==='string'){SENTN.push(n);SENTAT[n]=[monoNow(),Date.now()];while(SENTN.length>64)delete SENTAT[SENTN.shift()]}}
/* when each nonce was sent, on the monotonic clock AND the wall clock (a frozen page stops the first, a clock change
   moves the second): an answer to it counts for 2 minutes only while both agree */
function sentRecent(n){const t=SENTAT[n];if(!Array.isArray(t))return false;const a=monoNow()-t[0],b=Date.now()-t[1];return a>=0&&a<=120000&&b>=0&&b<=120000}
function anySentRecent(){for(const k of SENTN)if(sentRecent(k))return true;return false}
/* a private line through a teammate's phone: the phone and the PC agree on a key of their own (ECDH on P-256),
   so the phone that carries the messages cannot read them. Every frame after the first is sealed; its first
   byte says what it is (0 a message, 1 a piece of a photo). */
const E2E={async pair(){const kp=await crypto.subtle.generateKey({name:'ECDH',namedCurve:'P-256'},false,['deriveBits']);
  return {kp:kp,pub:b64u.enc(await crypto.subtle.exportKey('raw',kp.publicKey))}},
 async key(kp,pub){const pk=await crypto.subtle.importKey('raw',b64u.dec(pub),{name:'ECDH',namedCurve:'P-256'},false,[]);
  const bits=await crypto.subtle.deriveBits({name:'ECDH',public:pk},kp.privateKey,256);
  return crypto.subtle.importKey('raw',await sha(new Uint8Array(bits)),'AES-GCM',false,['encrypt','decrypt'])},
 async seal(k,kind,bytes){const iv=crypto.getRandomValues(new Uint8Array(12));
  return cat(iv,new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv:iv},k,cat(new Uint8Array([kind]),bytes))))},
 async open(k,bytes){const b=new Uint8Array(bytes);
  return new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:b.slice(0,12)},k,b.slice(12)))}};
function gathered(pc,ms){return new Promise(r=>{if(pc.iceGatheringState==='complete')return r();
 const t=setTimeout(r,ms);pc.addEventListener('icegatheringstatechange',()=>{if(pc.iceGatheringState==='complete'){
 clearTimeout(t);r()}})})}
"""

# ---- the phone: the photo page of server.py, sending over the bridge ------------------------
BOOT_JS = r"""
/* HASH0: the address as it arrived (it is stripped from the address bar once the key is read, so everything that
   needs it reads this copy). HASHX: the fragment this boot works from - the address, or the stored link. A link for
   another room or another office computer is not adopted: the phone boots from the stored link and asks (NEWLINK). */
const HASH0=location.hash;var HASHX=HASH0;
/* Trusted Types (the page's CSP asks for them): only the offline worker and the barcode worker may be started */
var TTP=null;try{if(window.trustedTypes&&trustedTypes.createPolicy)TTP=trustedTypes.createPolicy('biruni',{createScriptURL:function(u){
 const p=new URL(u,location.href);if(p.origin===location.origin&&/\/(sw|scan)\.js$/.test(p.pathname))return p.href;throw new TypeError('script url')}})}catch(e){}
function ttUrl(u){try{return TTP?TTP.createScriptURL(u):u}catch(e){return u}}
const LK_RE=/^[A-Za-z0-9_-]{43}$/;
function linkFrag(raw){const s=String(raw||''),i=s.indexOf('#');return i>=0?s.slice(i+1):s}
/* same | room (another k) | office (the same k, another i / pk / o). np, sp: URLSearchParams of the new and the stored link */
function linkDiff(np,sp){const k1=np.get('k')||'',k0=sp.get('k')||'';if(!k0||!k1)return 'same';if(k1!==k0)return 'room';
 let i0=sp.get('i')||'',o0=sp.get('o')||'';
 try{if(!i0&&localStorage.getItem('biruni-tofu-'+k0.slice(0,16))!=='1')i0=localStorage.getItem('biruni-pin-'+k0.slice(0,16))||'';
  if(!o0)o0=localStorage.getItem('biruni-org-'+k0.slice(0,12))||''}catch(e){}
 const i1=np.get('i')||'',o1=(np.get('o')||'').trim().toLowerCase(),p1=np.get('pk')||'',p0=sp.get('pk')||'';
 if(i1&&i0&&i1!==i0)return 'office';if(p1&&p0&&p1!==p0)return 'office';if(o1&&o1!==String(o0).toLowerCase())return 'office';
 return 'same'}
let HP=new URLSearchParams(HASH0.slice(1)),KEYB=HP.get('k')||'',NEWLINK=null;
{const _kl=kept('biruni-last-link')||'';let _sp=null;
 if(_kl){const _p=new URLSearchParams(linkFrag(_kl));if(LK_RE.test(_p.get('k')||''))_sp=_p}
 if(!KEYB){if(_sp){HP=_sp;KEYB=_sp.get('k');HASHX='#'+linkFrag(_kl)}}
 else if(LK_RE.test(KEYB)&&_sp){const d=linkDiff(HP,_sp);
  if(d!=='same'){NEWLINK={url:location.origin+location.pathname+HASH0,diff:d};HP=_sp;KEYB=_sp.get('k');HASHX='#'+linkFrag(_kl)}}}
HASHL=HP.get('l');ROOM=KEYB.slice(0,12);
const BRAND_N=HP.get('bn')||'',BRAND_C=HP.get('bc')||'';
if(KEYB&&LK_RE.test(KEYB)&&HASH0&&!NEWLINK)keep('biruni-last-link',location.origin+location.pathname+HASH0);
const _TH=HP.get('t')||'';
const TUNKEY='biruni-tun-'+ROOM,QRH=/^[a-z0-9-]{3,80}$/.test(_TH)?_TH:'';
const savedTT=Number(kept('biruni-tunt-'+ROOM))||0;
const TUNH=(savedTT&&kept(TUNKEY))||QRH||kept(TUNKEY)||'';
if(QRH&&!savedTT)keep(TUNKEY,QRH);
const _ORG_RE=/^[a-z0-9-]{1,63}\.[a-z0-9-]{1,63}\.workers\.dev$/;
const _OH=(HP.get('o')||'').trim().toLowerCase();
const _OK=_ORG_RE.test(_OH)?(keep('biruni-org-'+ROOM,_OH),_OH):(kept('biruni-org-'+ROOM)||'');
const ORGH=_ORG_RE.test(_OK)?_OK:'';
GPSMODE=HP.get('m')==='gps';const VIAONLY=HP.get('v')==='1',GDRIVE=GPSMODE&&HP.get('g')==='1',DRFULL=HP.get('f')==='1';
/* d=1&pk=: this project takes photos through Google Drive; pk is the computer's key, so photos are sealed for it
   before the phone ever reaches the computer (drive_page.py) */
const DPK=HP.get('pk')||'',PK_RE=/^[\w-]{81,99}$/;
let DRIVE_ON=HP.get('d')==='1'&&PK_RE.test(DPK)&&!GPSMODE;if(DRIVE_ON){PCKEY=DPK;keep('biruni-dr-'+ROOM,'1');keep('biruni-pckey-'+ROOM,DPK)}
/* a phone whose code has no d=1 (an older code): the office said so itself before, over its pinned line (driveOffer) */
else if(!GPSMODE&&kept('biruni-dr-'+ROOM)==='1'&&PK_RE.test(kept('biruni-pckey-'+ROOM)||'')){DRIVE_ON=true;PCKEY=kept('biruni-pckey-'+ROOM)}
if('serviceWorker' in navigator&&location.protocol==='https:'&&/(^|\.)biruni-gis\.com$|\.github\.io$/.test(location.hostname))
 navigator.serviceWorker.register(ttUrl('sw.js')).catch(()=>{});   /* opens again in the field without internet *//* v=1: never direct, always through a teammate (to try it) */
try{const c=JSON.parse(kept('biruni-hello-'+ROOM)||'null');if(c&&Array.isArray(c.kinds))KINDS=c.kinds.map(x=>String(x).slice(0,60)).slice(0,24);
 if(c&&Array.isArray(c.form))FORM=cleanForm(c.form)}catch(e){}
"""

PHONE_JS = r"""
/* the phone sends over the bridge: relays to meet, then a direct channel to the PC - or, where the network
   allows none, a channel to a teammate's phone that carries the messages to the PC */
let pc=null,dc=null,sid=null,linking=false,retry=null,backoff=4000,lastState='',acks=new Map();
let VIA=null,RELAY=false,rsid=rid();   /* VIA: through a teammate; RELAY: encrypted previews over relays when P2P blocked */
const carried=new Map();      /* teammates this phone carries to the PC: their request's id -> their channel */
const TUNT='biruni-tunt-'+ROOM;
let tunTime=Number(kept(TUNT))||0;
function takeTun(h,tt){
 if(typeof h!=='string'||!/^[a-z0-9-]{3,80}$/.test(h)||typeof LAD!=='object')return;
 if(ID.pin){
  tunTime=Math.max(tunTime,Number(kept(TUNT))||0);
  if((tt||0)<tunTime)return;
  if(Number.isSafeInteger(tt)&&tt>0){tunTime=tt;keep(TUNT,String(tt))}}
 if(!SIG._tun||SIG._tun.h!==h)TP.fresh();
 LAD.onTun(h)}
function say(on,key){lastState=key;status(on,key)}
const direct=()=>!!(dc&&dc.readyState==='open');
const lineOpen=()=>direct()||!!(VIA&&VIA.ready);
const relayOnly=()=>!lineOpen()&&RELAY;
function lineText(s){if(direct())return dc.send(s);const v=VIA;if(!v||!v.ready)throw new Error('closed');
 v.q=v.q.then(async()=>v.ch.send(await E2E.seal(v.key,0,enc.encode(s)))).catch(()=>{})}
function lineBin(u8){if(direct())return dc.send(u8);const v=VIA;if(!v||!v.ready)throw new Error('closed');
 v.pend+=u8.length;v.q=v.q.then(async()=>{v.ch.send(await E2E.seal(v.key,1,u8));v.pend-=u8.length}).catch(()=>{})}
const lineBuffered=()=>direct()?dc.bufferedAmount:VIA?VIA.ch.bufferedAmount+VIA.pend:0;
async function sendPos(p,force){
 /* shift markers carry no position: they skip dead reckoning, which would take them as the last fix */
 const thin=(GPSMODE||(typeof shiftActive==='function'&&shiftActive()))&&!DRFULL&&typeof DR==='object'&&!p.g;
 const pts=thin?DR.offer(p,force):[p];
 for(const pt of pts){if(typeof LAD==='object'&&LAD.cap)await LAD.push(pt);
  else if(lineOpen())lineText(JSON.stringify({t:'pos',p:pt}));
  else if(RELAY&&SIG.up()&&!(typeof LAD==='object'&&LAD.cap&&PE_CAP))SIG.send({t:'rpos',p:pt},true)}}
async function sendHs(h){
 if(!h)return;
 if(lineOpen()){try{lineText(JSON.stringify({t:'hs',h:h}));return}catch(e){}}
 /* a computer that opens sealed positions (pe) takes the status inside the sealed ladder envelope: nothing in clear */
 if(SIG.up()&&!(typeof LAD==='object'&&LAD.cap&&PE_CAP)){try{await SIG.send({t:'rhs',h:h},true)}catch(e){}}}
function pollGuide(){}
/* how: 'chan' (said over the pinned direct channel), 'signed' (a v2/v3 signature covers it), or nothing (a legacy,
   partly signed message). With a pin, only what is authenticated is kept for the next start. */
function sqStore(sq){try{const cur=JSON.parse(kept('biruni-sq-'+ROOM)||'{}')||{},o={};
 for(const f of ['rl','pl','mb','br']){const v=Number(sq[f]);o[f]=Math.max(Number(cur[f])||0,Number.isInteger(v)&&v>0?v:0)}
 keep('biruni-sq-'+ROOM,JSON.stringify(o))}catch(e){}}
/* dr: whether this project takes photos through Google Drive (1) or not (0); no dr: an older computer, nothing changes.
   Believed only from the pinned computer, over its own channel or under its signature. It only offers the link of
   Google Drive: nothing goes there before the surveyor signs in and chooses the folder, and then sealed for PCKEY. */
function driveOffer(dr,how){if((dr!==0&&dr!==1)||GPSMODE||!ID.pin||(how!=='chan'&&how!=='signed'))return;
 const off=dr===0;if(typeof DRV==='object')DRV.off=off;
 if(off){if(HP.get('d')!=='1')keep('biruni-dr-'+ROOM,null)}
 else if(PK_RE.test(PCKEY||'')){keep('biruni-dr-'+ROOM,'1');if(!DRIVE_ON){DRIVE_ON=true;sealWaiting()}
  if(typeof driveStart==='function')driveStart()}
 if(typeof driveGuide==='function')driveGuide()}
function hello(m,how){if(!m||typeof m!=='object')return;const trusted=!ID.pin||!!how;
 if(how==='signed'&&m.sq&&typeof m.sq==='object')sqStore(m.sq);
 if(Array.isArray(m.kinds))KINDS=m.kinds.map(x=>String(x).slice(0,60)).slice(0,24);drawKinds();
 if(typeof m.pk==='string'&&m.pk.length>80&&m.pk.length<100){const npk=m.pk;
  /* with a signed list kept, an unsigned hello cannot move the office key: only a list naming the new key can */
  (typeof rlPk==='function'?rlPk(npk,m.rl||null):Promise.resolve(true)).then(ok=>{
   if(!ok){if(typeof SIG==='object'&&SIG)SIG.refused=(SIG.refused||0)+1;return}
   PCKEY=npk;keep('biruni-pckey-'+ROOM,npk);sealWaiting();driveOffer(m.dr,how)})}
 else if(m.rl&&typeof rlTake==='function')rlTake(m.rl).then(ok=>{if(ok)sealWaiting()});
 if(m&&m.pl&&typeof plTake==='function')plTake(m.pl);
 if(m&&m.mb&&typeof mbTake==='function')mbTake(m.mb);
 if(Array.isArray(m.form)){FORM=typeof cleanForm==='function'?cleanForm(m.form):m.form.filter(f=>f&&f.name&&f.label).slice(0,30);drawForm()}
 if(m&&m.nl===1&&typeof setNl==='function')setNl(true);
 if(m&&m.hs===1&&typeof setHsCap==='function')setHsCap(true);
 if(m&&m.pe===1&&typeof setPeCap==='function')setPeCap(true);
 if(m&&m.sm===1&&typeof setSmCap==='function')setSmCap(true);
 if(m&&m.vt===1&&typeof setVtCap==='function')setVtCap(true);
 if(m&&m.wk===1&&typeof setWkCap==='function')setWkCap(true);
 if(m&&m.xm===1&&typeof setXmCap==='function')setXmCap(true);
 if(trusted&&typeof refAp==='function')refAp(m.ap);
 if(m&&typeof m.now==='number')noteTime(m.now,how==='signed'?'signed':how==='chan'?'chan':'weak');
 if(m&&typeof m.eod==='number'&&typeof setEodHour==='function')setEodHour(m.eod);
 /* the tunnel and relay hosts the PC names are signed on their own: an unauthenticated hello cannot send the phone elsewhere */
 if(ID.pin&&(how==='signed'||how==='chan')&&(m.lad!=null||m.tp!=null))TP.cap=m.tp===1;
 if(typeof LAD==='object'){
  LAD.onCap(trusted?{lad:m.lad,org:m.org}:{lad:m.lad});
  if(trusted&&m.tun)takeTun(m.tun,m.tt)}
 if(!kept('biruni-lang')&&!HASHL&&pick(m.lang))setLang(pick(m.lang));
 if(trusted){try{const j=JSON.stringify({kinds:KINDS,form:FORM});if(j.length<30000)keep('biruni-hello-'+ROOM,j)}catch(e){}}}
let COPY_REQ=null,PC_PROOF_AT=0,PC_PROOF_N=0,_lastProbeAt=0,_lastUp=0,_bootAt=Date.now(),_checking=false,_lastCheckAt=Date.now(),_wantProbe=false,_chkWake=null,connRhello=false;
const PROBES=new Map(),_probeTms=[];
function clearProbes(){for(const t of _probeTms)clearTimeout(t);_probeTms.length=0}
function pcProof(at){
 const t=typeof at==='number'?at:Date.now();
 if(t>PC_PROOF_AT)PC_PROOF_AT=t;PC_PROOF_N++;
 SIG.notePc();if(_chkWake)_chkWake();
 if(lineOpen()){if(lastState==='connecting')say(true,'connected');return}
 if(RELAY){if(lastState==='connecting'||lastState==='pcoff'||lastState==='lost')say(false,'relayMode')}
 else if(lastState!=='ladVia'&&lastState!=='driveMode')say(false,'relayUp')}
async function probe(){
 const now=Date.now();
 for(const [k,t] of PROBES)if(now-t>60000)PROBES.delete(k);
 while(PROBES.size>=32)PROBES.delete(PROBES.keys().next().value);
 if(lineOpen()){const nonce=rid();PROBES.set(nonce,now);_lastProbeAt=now;
  try{lineText(JSON.stringify({t:'chave',nonce:nonce,ids:[]}));return true}catch(e){return false}}
 if(SIG.up()){const nonce=rid();PROBES.set(nonce,now);_lastProbeAt=now;
  try{await SIG.send({t:'rchave',nonce:nonce,ids:[]},true);return true}catch(e){return false}}
 return false}
/* the phone has internet again after none: every way starts afresh, and what waits goes at once */
function netBack(){TP.fresh();NETM.srflx='';backoff=4000;
 if(typeof LAD==='object'&&LAD.channels)for(const c of LAD.channels){c.until=0;c.waitMs=0;c.unacked=0}
 if(typeof DRV==='object'&&DRV.on&&typeof dsoon==='function'){dsoon();if(typeof drivePump==='function')drivePump()}
 if(!lineOpen()&&!linking){clearTimeout(retry);connect()}
 if(typeof flush==='function')flush()}
async function copyPoll(){
 const a=(await all()).filter(x=>{const s=typeof itemSt==='function'?itemSt(x):(x.st||0);return s===1||s===2}).slice(0,100);
 if(!a.length)return;
 const ids=a.map(x=>x.id),nonce=rid();COPY_REQ={nonce:nonce,ids:new Set(ids)};
 if(lineOpen()){try{lineText(JSON.stringify({t:'chave',nonce:nonce,ids:ids}))}catch(e){}}
 else if(SIG.up()){try{await SIG.send({t:'rchave',nonce:nonce,ids:ids},true)}catch(e){}}}
async function copyRows(items,ids){
 for(const row of items){if(!Array.isArray(row)||row.length<2)continue;
  const id=String(row[0]||''),c=+row[1]||0,h8=String(row[2]||'');
  if(ids&&!ids.has(id))continue;
  const it=typeof getItem==='function'?await getItem(id):(await all()).find(x=>x.id===id);
  if(!it)continue;
  if(it.h&&h8&&!it.h.startsWith(h8)){SIG.refused=(SIG.refused||0)+1;continue}
  if(c>=2&&typeof setState==='function')await setState(id,3,c);
  else if(c===1&&typeof setState==='function'&&(typeof itemSt==='function'?itemSt(it)<2:(it.st||0)<2))await setState(id,2,1)}}
async function handleCopyGot(m){
 if(!m||typeof m.nonce!=='string'||!Array.isArray(m.items))return;
 const isP=PROBES.has(m.nonce),q=COPY_REQ&&m.nonce===COPY_REQ.nonce?COPY_REQ:null;
 if(!isP&&!q)return;
 const cs=m.items.map(x=>Array.isArray(x)?(x[0]+':'+x[1]+':'+(x[2]||'')):'').join(',');
 if(ID.pin&&!await IDOK(m.ip,m.is,'BRCP1|'+m.nonce+'|'+(m.rt||0)+'|'+cs)){SIG.refused=(SIG.refused||0)+1;return}
 if(typeof refAp==='function')refAp(m.ap);
 if(m.tun&&await tunOK(m.tun))takeTun(m.tun.h,m.tun.tt);
 if(isP&&PROBES.has(m.nonce)){const t=PROBES.get(m.nonce);PROBES.delete(m.nonce);if(Date.now()-t<=60000)pcProof()}
 if(q&&COPY_REQ===q){COPY_REQ=null;pcProof();if(typeof m.rt==='number')noteTime(m.rt);await copyRows(m.items,q.ids)}
 else if(typeof m.rt==='number')noteTime(m.rt)}
/* line: the acknowledgement came over a line the PC authenticated (the direct channel, a teammate's phone, the LAN);
   otherwise it came over a relay, where only a v3 signature says it is the PC's (and what it says). Without that, a
   refusal is only a hint: the photo is kept, never deleted on it. */
async function handleAck(m,line){const f=m&&typeof m==='object'&&typeof m.id==='string'?acks.get(m.id):null;if(!f)return;
 const k=m.kind||'original',n=m.nonce||'';
 if(k!==f.kind||n!==f.nonce){SIG.refused=(SIG.refused||0)+1;return}   /* an answer to something else: never acted on, whatever its status */
 const bad=()=>{SIG.refused=(SIG.refused||0)+1};
 if(!await IDOK(m.ip,m.is,'BRAK1|'+m.id+'|'+k+'|'+n)){bad();return}
 let v3=false;
 if(m.is3!=null){if(!await IDOK(m.ip,m.is3,await ackText3(m))){bad();return}v3=!!ID.pin}
 else if(strictOn()){bad();return}
 if(f.tun){
  if(!ID.pin||ID.tofu||!v3||m.kind!=='original'){bad();return}
  /* the office itself refused this photo: the copy stays on the phone, marked, and is not sent again and again */
  if(m.status===400||m.status===403){pcProof();acks.delete(m.id);f.resolve({status:m.status,reason:String(m.reason||'').slice(0,200),auth:false,sg:1});return}   /* sg: verified as the office's own answer */
  if(m.status!==200||!m.is2||!f.h||m.h!==f.h){bad();return}}
 if(m.status===200){
  if(k==='original'&&(m.is2!=null||m.h!=null||m.c!=null)){
   if(m.is2!=null&&!await IDOK(m.ip,m.is2,'BRAK2|'+m.id+'|'+k+'|'+n+'|'+(m.h||'')+'|'+(m.c??0)+'|'+(m.rt??0))){bad();return}
   if(f.h&&m.h&&f.h!==m.h){bad();return}
   pcProof();
   if(typeof m.rt==='number')noteTime(m.rt,(ID.pin&&m.is2!=null)||v3?'signed':line&&ID.pin?'chan':'weak');
   acks.delete(m.id);f.resolve({status:200,c:typeof m.c==='number'?m.c:1,h:m.h||'',rt:m.rt||0,nl:true});return}}
 pcProof();
 acks.delete(m.id);
 const au=v3||!!line,why=m.reason?String(m.reason).slice(0,200):'';
 if(m.status!==200&&(why||!au))f.resolve(au?{status:m.status,reason:why}:{status:m.status,reason:why,auth:false});
 else{const st=m.status===200&&f.kind==='preview'?202:m.status;f.resolve(au?st:{status:st,auth:false})}}
/* what the PC says, however it comes */
function fromPc(m){if(!m||typeof m!=='object')return;SIG.notePc();if(m.t==='hello')hello(m,'chan');else if(m.t==='guide')setGuide(m.g);
 else if(m.t==='brl'&&typeof brLogoTake==='function')brLogoTake(m.h,m.d);
 else if(m.t==='ack')handleAck(m,true);else if(m.t==='cgot')handleCopyGot(m);
 else if(m.t==='dgot'&&typeof driveGot==='function')driveGot(m);
 else if(m.t==='la'&&typeof m.s==='string')SIG.arrived(m.s,'direct');
 else if(m.t==='tun')tunOK(m).then(ok=>{if(ok)takeTun(m.h,m.tt);else SIG.refused=(SIG.refused||0)+1})
 else if(m.t==='org'&&typeof LAD==='object'){
  if(!ID.pin)LAD.onOrg(m.h);
  else IDOK(m.ip,m.is,'BROR1|'+m.h).then(ok=>{if(ok)LAD.onOrg(m.h);else SIG.refused=(SIG.refused||0)+1})}}
function failAcks(){for(const [id,f] of acks)if(f.line){acks.delete(id);f.reject(new Error('closed'))}}
function drop(){clearProbes();const p=pc;pc=null;dc=null;linking=false;if(p&&p._wake)p._wake();if(p)try{p.close()}catch(e){}
 for(const [k,c] of carried){try{if(c)c.close()}catch(e){}}carried.clear();if(!lineOpen())failAcks()}
function dropVia(){const v=VIA;VIA=null;if(v&&v.pc)try{v.pc.close()}catch(e){}if(!lineOpen())failAcks()}
function later(){clearTimeout(retry);retry=setTimeout(connect,backoff);
 const cap=typeof LAD==='object'&&LAD.primary()?300000:60000;backoff=Math.min(backoff*2,cap)}
let _rhiTm=null;
/* asked again twice at most (the PC answers each with the whole guide), and only while nothing came back */
function startRelay(again=0){clearTimeout(_rhiTm);if(lineOpen()||!SIG.up())return;SIG.send({t:'rhi',sid:rsid,ua:dev},true);
 if(again<2)_rhiTm=setTimeout(()=>{if(!RELAY&&!connRhello&&!lineOpen())startRelay(again+1)},3000)}
async function connect(){if(!BK||linking||lineOpen())return;
 if(!SIG.up()){say(false,'connecting');return later()}
 if(VIAONLY){say(false,'connecting');help();return later()}
 linking=true;connRhello=false;clearProbes();
 const fresh=!!(PC_PROOF_AT&&(Date.now()-PC_PROOF_AT)<=30000);
 const noKey=!kept('biruni-pckey-'+ROOM),fastR=NETM.fastRelay();
 if(fastR&&backoff<60000)backoff=60000;
 if(!RELAY)say(false,fresh?'relayUp':'connecting');
 const my=sid=rid(),p0=PC_PROOF_N;let sentRhi=false;
 if(!fresh){
  if(noKey){sentRhi=true;startRelay()}
  else{probe();if(fastR){sentRhi=true;startRelay()}}
  _probeTms.push(setTimeout(()=>{if(sid===my&&linking&&!lineOpen()&&PC_PROOF_N===p0)probe()},1500));
  _probeTms.push(setTimeout(()=>{if(sid===my&&linking&&!lineOpen()&&PC_PROOF_N===p0){sentRhi=true;startRelay()}},4000));
 }else if(noKey){sentRhi=true;startRelay()}
 try{pc=new RTCPeerConnection({iceServers:BR.ice});const ch=dc=pc.createDataChannel('photos',{ordered:true});
  ch.binaryType='arraybuffer';const me=pc;let opened=false,capTm=null,ansTm=null,doneWait=null;
  const finishWait=()=>{clearTimeout(capTm);clearTimeout(ansTm);if(doneWait){const r=doneWait;doneWait=null;r()}};
  me._ansAt=0;me._wake=finishWait;
  me._onAns=()=>{me._ansAt=Date.now();if(!ansTm&&doneWait)ansTm=setTimeout(finishWait,5000)};
  me.onicecandidate=e=>{if(e&&e.candidate&&e.candidate.candidate&&NETM.noteSrflx(e.candidate.candidate)){
   SIG._checkOwn();
   if(NETM.fastRelay()){if(backoff<60000)backoff=60000;if(pc===me&&!direct()&&!sentRhi){sentRhi=true;startRelay()}}}};
  ch.onopen=()=>{opened=true;linking=false;RELAY=false;backoff=4000;clearProbes();finishWait();NETM.noteDirect(true);
   dropVia();ch.send(JSON.stringify({t:'hi',ua:dev}));pcProof();say(true,'connected');
   lineFresh();flush();if(typeof drivePump==='function')drivePump();tellPos(true)};
  ch.onclose=()=>{if(pc===me){drop();say(false,RELAY?'relayMode':'lost');later()}};
  ch.onmessage=e=>{if(typeof e.data!=='string')return;let m;try{m=JSON.parse(e.data)}catch(x){return}
   if(m.t==='fwd'&&m.to){const c=carried.get(m.to);   /* the PC answers a teammate this phone carries */
    if(c&&c.readyState==='open')try{c.send(m.b?b64u.dec(m.b):m.m)}catch(x){}}
   else fromPc(m)};
  pc.oniceconnectionstatechange=()=>{if(pc!==me)return;const s=me.iceConnectionState;
   if(s==='failed'||s==='disconnected'){if(!opened){NETM.noteDirect(false);if(NETM.fastRelay()&&backoff<60000)backoff=60000}
    drop();
    if(connRhello){RELAY=true;say(false,'relayMode');flush();tellPos(true);help()}
    else{say(false,RELAY?'relayMode':'p2pfail');startRelay();help()}
    later()}};
  await me.setLocalDescription(await me.createOffer());await gathered(me,3000);
  if(pc!==me)return;
  if(me.localDescription&&NETM.noteSrflx(me.localDescription.sdp)){
   SIG._checkOwn();if(NETM.fastRelay()&&backoff<60000)backoff=60000}
  await SIG.send({t:'offer',sid:my,sdp:me.localDescription.sdp,z:canZ},true);
  if(pc!==me)return;
  await new Promise(r=>{if(pc!==me||direct())return r();doneWait=r;
   capTm=setTimeout(finishWait,BR.directMs||10000);
   if(me._ansAt){const left=Math.max(0,5000-(Date.now()-me._ansAt));ansTm=setTimeout(finishWait,left)}});
  if(pc===me&&!direct()){const gotAns=me.signalingState!=='have-local-offer';
   if(gotAns){NETM.noteDirect(false);if(NETM.fastRelay()&&backoff<60000)backoff=60000}
   drop();
   if(connRhello){RELAY=true;say(false,'relayMode');flush();tellPos(true);if(gotAns)help()}
   else if(gotAns){say(false,'relayMode');startRelay();help()}
   else if(PC_PROOF_AT&&(Date.now()-PC_PROOF_AT)<=30000){say(false,'relayUp');startRelay();help()}
   else{say(false,RELAY?'relayMode':'pcoff');startRelay()}
   later()}
 }catch(e){drop();say(false,RELAY?'relayMode':'lost');startRelay();later()}}
/* no direct channel to the PC: ask the team. A teammate's phone that reaches the PC answers and carries. */
async function help(){if(VIA||direct()||!SIG.up())return;
 const v=VIA={ready:false,q:Promise.resolve(),rq:Promise.resolve(),sid:rid(),pend:0,key:null};SIG.loose.add(v.sid);
 try{v.kp=await E2E.pair();v.pc=new RTCPeerConnection({iceServers:BR.ice});
  const ch=v.ch=v.pc.createDataChannel('via',{ordered:true});ch.binaryType='arraybuffer';
  ch.onopen=()=>ch.send(JSON.stringify({t:'hi',ua:dev,e:v.kp.pub}));   /* the one clear message: the public key */
  ch.onclose=()=>{if(VIA===v){dropVia();if(!direct()){say(false,'lost');later()}}};
  ch.onmessage=e=>{v.rq=v.rq.then(async()=>{
    if(typeof e.data==='string'){let m;try{m=JSON.parse(e.data)}catch(x){return}
     if(m.t==='hello'&&m.e&&!v.key){if(!await IDOK(m.ip,m.is,'BRH1|'+v.kp.pub+'|'+m.e)){SIG.refused=(SIG.refused||0)+1;
       if(VIA===v)dropVia();return}   /* the teammate swapped the PC's key: refused */
      let how;
      if(m.is3!=null){if(!await IDOK(m.ip,m.is3,'BRH3|'+v.kp.pub+'|'+m.e+'|'+await shx(sigBody(m,['ip','is','is3'])))){
        SIG.refused=(SIG.refused||0)+1;if(VIA===v)dropVia();return}
       if(ID.pin){how='signed';strictSet()}}
      else if(strictOn()){SIG.refused=(SIG.refused||0)+1;SIG._legacyAt=SIG._legacyAt||Date.now();if(VIA===v)dropVia();return}
      v.key=await E2E.key(v.kp.kp,m.e);v.ready=true;backoff=4000;hello(m,how);pcProof();
      say(true,'connected');if(T.via)toast(T.via);lineFresh();flush();if(typeof drivePump==='function')drivePump();
      tellPos(true)}return}
    if(!v.key)return;const p=await E2E.open(v.key,e.data);if(p[0]===0)fromPc(JSON.parse(dec.decode(p.slice(1))))}).catch(()=>{})};
  v.pc.oniceconnectionstatechange=()=>{if(VIA===v&&v.pc.iceConnectionState==='failed')dropVia()};
  await v.pc.setLocalDescription(await v.pc.createOffer());await gathered(v.pc,3000);
  if(VIA!==v)return;
  await SIG.send({t:'help',sid:v.sid,sdp:v.pc.localDescription.sdp,z:canZ},true);
  await sleep(30000);if(VIA===v&&!v.ready)dropVia()
 }catch(e){if(VIA===v)dropVia()}}
/* a teammate asks: this phone reaches the PC, so it carries. What it carries is sealed for the PC alone. */
const CARRYLOG=[];
async function carry(o){if(typeof o.sid!=='string'||!/^[A-Za-z0-9_-]{1,64}$/.test(o.sid)||typeof o.sdp!=='string'||o.sdp.length>8192)return;
 if(carried.has(o.sid)||!direct()||carried.size>=4||(VIA&&VIA.sid===o.sid))return;
 const t0=Date.now();while(CARRYLOG.length&&t0-CARRYLOG[0]>600000)CARRYLOG.shift();
 if(CARRYLOG.length>=4)return;CARRYLOG.push(t0);   /* at most 4 teammates carried in 10 minutes */
 const p=new RTCPeerConnection({iceServers:BR.ice});carried.set(o.sid,null);
 const end=()=>{if(!carried.has(o.sid))return;carried.delete(o.sid);try{p.close()}catch(e){}
  if(direct())try{dc.send(JSON.stringify({t:'fwdx',from:o.sid}))}catch(e){}};
 p.ondatachannel=e=>{const ch=e.channel;ch.binaryType='arraybuffer';carried.set(o.sid,ch);
  ch.onmessage=m=>{if(!direct())return end();
   if(typeof m.data==='string')dc.send(JSON.stringify({t:'fwd',from:o.sid,m:m.data}));
   else{dc.send(JSON.stringify({t:'fwdb',from:o.sid}));dc.send(m.data)}};   /* the two together: nothing between */
  ch.onclose=end};
 p.oniceconnectionstatechange=()=>{const s=p.iceConnectionState;if(s==='failed'||s==='closed')end()};
 setTimeout(()=>{if(carried.has(o.sid)&&!carried.get(o.sid))end()},45000);
 try{await p.setRemoteDescription({type:'offer',sdp:o.sdp});await p.setLocalDescription(await p.createAnswer());
  await gathered(p,3000);await SIG.send({t:'answer',sid:o.sid,sdp:p.localDescription.sdp},!!o.z)}catch(e){end()}}
async function onSignal(o,kind){
 if(o.t==='answer'&&o.sid===sid&&pc&&pc.signalingState==='have-local-offer'){
  const target=pc;
  try{await target.setRemoteDescription({type:'answer',sdp:o.sdp});if(pc===target&&target._onAns)target._onAns()}
  catch(e){drop();later()}}
 else if(o.t==='answer'&&VIA&&o.sid===VIA.sid&&VIA.pc&&VIA.pc.signalingState==='have-local-offer'){
  try{await VIA.pc.setRemoteDescription({type:'answer',sdp:o.sdp})}catch(e){dropVia()}}   /* the first teammate to answer */
 else if(o.t==='help')carry(o);
 else if(o.t==='rhello'&&(!o.sid||o.sid===rsid)){hello(o,o.v2&&ID.pin?'signed':undefined);
  if(o.sid===rsid)pcProof();
  if(!lineOpen()){if(linking&&!NETM.fastRelay()){if(o.sid===rsid)connRhello=true}   /* a network known to block direct: previews go at once */
   else{RELAY=true;say(false,'relayMode');flush();tellPos(true)}}}
 else if(o.t==='rguide')setGuide(o.g);
 else if(o.t==='rack')handleAck(o,false);
 else if(o.t==='rcgot')handleCopyGot(o);
 else if(o.t==='ltime'){if(typeof LAD==='object')LAD.tick()}
 else if(o.t==='lack'&&typeof LAD==='object')LAD.onAck(o,kind);
 else if(o.t==='lacks'&&Array.isArray(o.s)&&typeof LAD==='object'){   /* each one is signed: onAck checks it */
  for(const x of o.s.slice(0,60)){const a=typeof x==='string'?await unseal(x):null;
   if(a&&a.t==='lack')await LAD.onAck(a,kind)}}
 else if(o.t==='tun')takeTun(o.h,o.tt);
 else if(o.t==='org'&&typeof LAD==='object')LAD.onOrg(o.h)}
async function sendRelayPreview(it){
 if(!PCKEY)throw new Error('nokey');
 if(!it.prev&&it.meta&&!it.meta.sealed)it=await put(it);
 if(!(it.meta&&it.meta.sealed))throw new Error('nokey');   /* only a photo sealed for the office goes over a relay */
 const pblob=it.prev||it.blob;if(!pblob)throw new Error('noprev');
 const buf=new Uint8Array(await pblob.arrayBuffer()),cs=BR.chunkSize||24576,k=Math.max(1,Math.ceil(buf.length/cs)),nonce=rid();
 const pmeta={id:it.id,sealed:1,preview:true,t:(it.meta&&it.meta.t)||NOW()};   /* nothing else in clear: the rest is inside the seal */
 const done=new Promise((resolve,reject)=>{acks.set(it.id,{kind:'preview',nonce:nonce,resolve:resolve,reject:reject});
  setTimeout(()=>{const f=acks.get(it.id);if(f&&f.nonce===nonce){acks.delete(it.id);reject(new Error('timeout'))}},60000)});
 for(let i=0;i<k;i++){const slice=buf.slice(i*cs,(i+1)*cs);
  const ok=await SIG.sendChunk({t:'rchunk',id:it.id,nonce:nonce,i:i,k:k,meta:pmeta,d:b64u.enc(slice)});
  if(!ok){acks.delete(it.id);throw new Error('relay-down')}}
 return await done}
/* With Google Drive linked and the office folder chosen, Drive carries every original: the line sends only the
   small preview, so the photo shows on the computer at once (202, then Drive's copy replaces it). Otherwise the line
   sends the original, unless Drive is sending it (0: skipped); one this line is sending is held from Drive. */
const NOPREV=new Set();
function lineFresh(){if(typeof DRV==='object')DRV.bad=0;NOPREV.clear();
 if(typeof dreceipts==='function')setTimeout(dreceipts,3000);
 if(typeof copyPoll==='function')setTimeout(copyPoll,1000)}
/* The page retries every 5 s: whole photos would go again and again on the surveyor's mobile data. So a photo the office
   cannot take rests (10 min, doubled up to 6 h), and when the way itself fails every photo waits (30 s, doubled up to 16 min;
   a new address starts afresh). */
const TP={cap:false,rest:new Map(),until:0,step:0,
 fresh(){this.until=0;this.step=0},
 slow(){this.until=Date.now()+30000*Math.pow(2,Math.min(5,this.step++))},
 hold(id){const n=(this.rest.get(id)||[0])[0]+1;this.rest.set(id,[n,Date.now()+Math.min(21600000,600000*Math.pow(2,n-1))])},
 fits(it){return !!((this.rest.get(it.id)||[0,0])[1]<Date.now()&&it.meta&&JSON.stringify(it.meta).length<12000&&(it.meta.sealed===1||it.meta.sealed===true)&&it.blob&&it.blob.size>0&&it.blob.size<=40*1024*1024)},
 can(){return !!(ID.pin&&!ID.tofu&&this.cap&&SIG._tun&&SIG._tun.up&&!SIG._tun.closed)},
 ok(){return this.until<Date.now()&&this.can()}};
async function sendTunnel(it){
 if(!TP.ok()||!TP.fits(it)||lineOpen())return 0;
 const id=it.id,nonce=rid(),h=it.h||await blobSha(it.blob),size=it.blob.size,cs=262144,k=Math.ceil(size/cs);
 const meta={...it.meta};if((it.tu||meta.tu)&&SKEW_OK&&typeof meta.dt!=='number')meta.dt=Math.max(-2592000000,Math.min(2592000000,SKEW));
 let result=0,i=0,own=false;const tries=new Uint8Array(k);
 const f={kind:'original',nonce,h,tun:true,resolve:r=>{result=r}};
 acks.set(id,f);
 try{while(!result&&TP.ok()&&!lineOpen()&&++tries[i]<=3){
   if(tries[i]>1)await sleep(1000*tries[i]);
   const data=new Uint8Array(await it.blob.slice(i*cs,(i+1)*cs).arrayBuffer());
   const body=await sealBin({id,nonce,i,k,size,h,kind:'original',ts:NOW(),meta},data);
   if(lineOpen()||!TP.ok())break;
   const c=new AbortController(),timer=setTimeout(()=>c.abort(),30000);
   try{const r=await fetch(SIG._tun.base+'/x/'+BK.topic+'/p',{method:'POST',headers:{'Content-Type':'text/plain'},body,signal:c.signal});
    if(r.status!==200)continue;
    const m=await unseal(await readCapped(r,16384));if(!m||m.id!==id)continue;
    if(m.t==='rack'){await handleAck(m,false);own=true;break}
    if(m.t==='tp'&&m.e==='full'){if(typeof ntOfficeFull==='function')ntOfficeFull();own=true;break}   /* no room at the office */
    if(m.t!=='tp'||m.e||!Array.isArray(m.need)){own=m.e==='hash'||m.e==='clear';break}
    const j=m.need[0];if(!Number.isInteger(j)||j<0||j>=k)break;i=j}
   catch(e){}finally{clearTimeout(timer)}}
  return result}
 finally{if(acks.get(id)===f)acks.delete(id);
  if(result){TP.rest.delete(id);TP.fresh()}else if(own)TP.hold(id);else if(!lineOpen())TP.slow()}}
async function sendItem(it){
 if(lineOpen()&&typeof driveFirst==='function'&&driveFirst(it)){
  if(it.prevSent||!it.prev||NOPREV.has(it.id))return 0;
  let st=0;try{st=await sendLine(it,it.prev,'preview')}catch(e){if(!lineOpen())throw e}
  if(st===202)return 202;NOPREV.add(it.id);
  if((st&&st.status||st)===403&&typeof refBlk==='function')refBlk(true);return 0}   /* a refused preview never deletes the photo Drive will carry */
 if(DRV.holds(it.id))return 0;const own=(lineOpen()||TP.ok()&&TP.fits(it)&&!driveFirst(it))&&!DRV.HOLD.has(it.id);
 if(own)DRV.HOLD.set(it.id,'line');try{return await sendItem1(it)}finally{if(own)DRV.HOLD.delete(it.id)}}
async function sendLine(it,blob,kind){
 const buf=new Uint8Array(await blob.arrayBuffer()),nonce=rid();
 const baseMeta=Object.assign({},it.meta);
 if((it.tu||(it.meta&&it.meta.tu))&&SKEW_OK&&typeof baseMeta.dt!=='number')baseMeta.dt=Math.max(-2592000000,Math.min(2592000000,SKEW));
 const meta=kind==='preview'?Object.assign(baseMeta,{preview:true}):baseMeta;
 const h=kind==='original'?(it.h||(typeof blobSha==='function'?await blobSha(blob):'')):'';
 const done=new Promise((resolve,reject)=>{acks.set(it.id,{kind:kind,nonce:nonce,h:h,line:true,resolve:resolve,reject:reject});
  setTimeout(()=>{const f=acks.get(it.id);if(f&&f.nonce===nonce){acks.delete(it.id);reject(new Error('timeout'))}},
   kind==='preview'?60000:180000)});
 lineText(JSON.stringify({t:'photo',id:it.id,kind:kind,nonce:nonce,meta:meta,size:buf.length,type:blob.type||'image/jpeg'}));
 for(let o=0;o<buf.length;o+=16384){while(lineBuffered()>1048576){if(!lineOpen())throw new Error('closed');
   await sleep(25)}lineBin(buf.slice(o,o+16384))}
 lineText(JSON.stringify({t:'end',id:it.id}));return await done}
async function sendItem1(it){
 if(lineOpen())return await sendLine(it,it.blob,'original');
 if(TP.ok()&&TP.fits(it)&&!driveFirst(it)){
  try{const r=await sendTunnel(it);if(r)return r}catch(e){}
  if(lineOpen())return 0}
 if(it.prevSent||it.carried||it.np)return 0;
 if(RELAY&&SIG.up())return await sendRelayPreview(it);
 throw new Error('closed')}
async function alive(){if(lineOpen())return true;if(RELAY&&SIG.up())return true;connect();return false}
async function linkCheck(){
 if(!BK||_checking)return;
 /* a photo is on the open line: the PC answers after it, so silence proves nothing (ICE itself notices a dead line) */
 if(lineOpen()&&(lineBuffered()>0||[...acks.values()].some(f=>f.line))){probe();return}
 _checking=true;_lastCheckAt=Date.now();
 const p0=PC_PROOF_N,old=!PC_PROOF_AT||(Date.now()-PC_PROOF_AT)>30000;
 const waitProof=ms=>new Promise(r=>{const t=setTimeout(()=>{_chkWake=null;r()},ms);
  _chkWake=()=>{clearTimeout(t);_chkWake=null;r()}});
 try{
  if(old)say(false,'connecting');
  probe();
  await waitProof(3000);
  if(PC_PROOF_N!==p0){if(!lineOpen()&&!linking&&!RELAY)connect();return}
  _wantProbe=true;
  const restarted=SIG.restart();
  if(!restarted||SIG.up()){_wantProbe=false;probe()}
  await waitProof(3000);
  _wantProbe=false;
  if(PC_PROOF_N!==p0){if(!lineOpen()&&!linking&&!RELAY)connect();return}
  RELAY=false;PC_PROOF_AT=0;   /* two questions unanswered: an older answer no longer counts as "reached" */
  if(pc||dc)drop();
  if(VIA)dropVia();
  say(false,'pcoff');
  backoff=4000;clearTimeout(retry);retry=setTimeout(connect,backoff);
 }finally{_checking=false;_wantProbe=false;_chkWake=null}}
function offline(){if(lineOpen())return;drivePump();
 if(typeof LAD==='object'&&LAD.statusText()){say(false,'ladVia');return}
 if(DRV.on&&DRV.go()&&(typeof GDRIVE==='undefined'||!GDRIVE)){say(false,'driveMode');connect();return}
 if(RELAY&&SIG.up()){say(false,'relayMode');return}
 if(PC_PROOF_AT&&(Date.now()-PC_PROOF_AT)<=30000&&SIG.up()){say(false,'relayUp');connect();return}
 if(lastState==='connected'||!lastState||lastState==='driveMode'||lastState==='relayUp')say(false,'connecting');else say(false,lastState);connect()}
async function startBridge(k){
 if(k&&k!==KEYB){KEYB=k;ROOM=KEYB.slice(0,12)}
 if(!KEYB||KEYB.length!==43||!window.isSecureContext||!window.RTCPeerConnection){
  $('go').disabled=true;status(false,!KEYB?'nokey':'insecure');
  if(!KEYB&&typeof checkIosGate==='function')checkIosGate();return false}
 if(typeof checkIosGate==='function')checkIosGate();
  await bridgeKey(KEYB);
 /* the key is read: it leaves the address bar (history, tab sync, screenshots); a reload boots from the stored link */
 try{if(location.hash)history.replaceState(null,'',location.pathname+location.search)}catch(e){}
 if(typeof brBoot==='function')await brBoot();
 _bootAt=Date.now();_lastCheckAt=_bootAt;_lastUp=0;
 SIG.start(onSignal,n=>{
  const rose=n>_lastUp;_lastUp=n;
  if(lastState==='relayMode')status(false,'relayMode');   /* the tunnel came or went: the text says which */
  if(!n)return;
  if(_checking){if(_wantProbe&&rose){_wantProbe=false;probe()}return}
  if(!linking&&!lineOpen()){backoff=NETM.fastRelay()?60000:4000;connect()}
  else if(rose&&!lineOpen()&&!(typeof document!=='undefined'&&document.hidden)
   &&(!PC_PROOF_AT||Date.now()-PC_PROOF_AT>30000)&&Date.now()-_lastProbeAt>=1000)probe()});
 if(typeof LAD==='object')LAD.init();
 return true}
(async()=>{await startBridge(KEYB);
 const vis=()=>!(typeof document!=='undefined'&&document.hidden);
 if(typeof window!=='undefined'){
  window.addEventListener('online',()=>{SIG.regained();if(vis())linkCheck()});
  window.addEventListener('pageshow',e=>{if(vis()&&((e&&e.persisted)||Date.now()-_bootAt>2000))linkCheck()})}
 if(typeof document!=='undefined')document.addEventListener('visibilitychange',()=>{if(vis())linkCheck()});
 if(typeof navigator!=='undefined'&&navigator.connection&&navigator.connection.addEventListener)
  navigator.connection.addEventListener('change',()=>{NETM.srflx='';if(vis())linkCheck()});
 setInterval(()=>{
  if(!BK||_checking||linking||lineOpen()||!vis())return;
  const now=Date.now();
  if((!PC_PROOF_AT||(now-PC_PROOF_AT)>60000)&&(now-Math.max(_lastCheckAt,_lastProbeAt))>=60000)linkCheck()},5000)})();
"""

# ---- the PC: a hidden page that answers phones and hands their photos to the photo server ----
RECV_JS = r"""
const HP=new URLSearchParams(location.hash.slice(1)),peers=new Map(),rphotos=new Map();let CFG={kinds:[],lang:'en',form:[]};
function tell(ev){fetch('bridge-event',{method:'POST',body:JSON.stringify(ev)}).catch(()=>{})}
const IDRE=/^[A-Za-z0-9_-]{1,64}$/;   /* a photo's id and an acknowledgement's nonce: nothing else is stored or signed */
const OFFERS=[];   /* when offers arrived: at most 30 a minute are looked at */
function seqOf(x){try{const d=JSON.parse(x&&x.l);return Number.isInteger(d.seq)&&d.seq>0?d.seq:0}catch(e){return 0}}
/* the v2 fields of a hello: it says it is signed over everything (cv) and the newest seq of every signed list (sq) */
function v2Fields(){let br=0;try{br=seqOf(JSON.parse(GUIDE_TXT).br)}catch(e){}
 return {cv:2,sq:{rl:seqOf(CFG.rl),pl:seqOf(CFG.pl),mb:seqOf(CFG.mb),br:br}}}
/* Google Drive on or off for the open project; nothing until the panel has said which (drive_on is None) */
const drOf=()=>CFG.dr===1||CFG.dr===0?{dr:CFG.dr}:{};
async function signedTun(){
 if(!CFG.tun)return null;
 const m={t:'tun',h:CFG.tun,tt:CFG.tt||0};await SIG._sign(m);return m}
function rhelloObj(sid){const v=v2Fields();
 return {t:'rhello',sid:sid,kinds:CFG.kinds,lang:CFG.lang,form:CFG.form||[],pk:CFG.pk||'',rl:CFG.rl||null,
  pl:CFG.pl||null,mb:CFG.mb||null,lad:CFG.lad?1:0,tun:CFG.tun||'',tt:CFG.tt||0,tp:CFG.tp||0,org:CFG.org||'',nl:1,hs:1,pe:1,sm:1,vt:1,wk:1,xm:1,...drOf(),now:Date.now(),ap:CFG.ap||0,eod:CFG.eod??18,cv:v.cv,sq:v.sq}}
const ports=new Set();let GUIDE_TXT='{"v":0,"items":[]}',GV=0,BRL_MSG='';   /* every phone: on its own channel, or carried */
async function brandLogo(g){let h='';try{const b=g&&g.br&&JSON.parse(g.br.l);h=b&&b.lg&&b.lg.h||''}catch(e){}
 if(!h){BRL_MSG='';return}if(BRL_MSG){try{if(JSON.parse(BRL_MSG).h===h)return}catch(e){}}
 try{const r=await fetch('brand.png',{cache:'no-store'});if(!r.ok)return;const a=new Uint8Array(await r.arrayBuffer());let s='';for(let i=0;i<a.length;i+=8192)s+=String.fromCharCode(...a.subarray(i,i+8192));
  BRL_MSG=JSON.stringify({t:'brl',h:h,d:btoa(s)});for(const p of ports)try{p.send(BRL_MSG)}catch(e){}}catch(e){}}
setInterval(async()=>{try{const txt=await (await fetch('guide',{cache:'no-store'})).text(),g=JSON.parse(txt);
 if(g.v!==GV){GV=g.v;GUIDE_TXT=txt;for(const p of ports)try{p.send('{"t":"guide","g":'+txt+'}')}catch(e){}
   brandLogo(g);SIG.send({t:'rguide',g:g},true)}}catch(e){}},3000);
async function onOffer(o){if(o.t!=='offer'||typeof o.sid!=='string'||!IDRE.test(o.sid)||peers.has(o.sid)||typeof o.sdp!=='string'||o.sdp.length>16384)return;
 const tn=Date.now();while(OFFERS.length&&tn-OFFERS[0]>60000)OFFERS.shift();if(OFFERS.length>=30)return;OFFERS.push(tn);
 if(peers.size>=64){for(const [k,p] of peers){if(p.iceConnectionState==='new'||p.iceConnectionState==='checking'){try{p.close()}catch(e){}peers.delete(k);break}}
  if(peers.size>=64)return}   /* the oldest one still connecting makes room; a full house of live phones refuses more */
 const pc=new RTCPeerConnection({iceServers:BR.ice});peers.set(o.sid,pc);
 const end=()=>{peers.delete(o.sid);try{pc.close()}catch(e){}};
 pc.ondatachannel=e=>serve(e.channel,end,pc);
 pc.oniceconnectionstatechange=()=>{const s=pc.iceConnectionState;if(s==='failed'){tell({type:'p2pfail'});end()}
  else if(s==='closed')end()};
 setTimeout(()=>{if(pc.iceConnectionState==='new'||pc.iceConnectionState==='checking')end()},45000);
 try{await pc.setRemoteDescription({type:'offer',sdp:o.sdp});await pc.setLocalDescription(await pc.createAnswer());
  await gathered(pc,3000);await SIG.send({t:'answer',sid:o.sid,sdp:pc.localDescription.sdp},!!o.z)}catch(e){end()}}
/* our own relays close an office that answers every envelope, so there the answers go together. An answer covers all
   before it: only the newest of each phone is kept, and only for phones that said they read a bundle (lk) */
const LACKS={own:new Map(),org:new Map()};
async function sendLacks(){
 for(const kind of ['own','org']){const m=LACKS[kind];if(!m.size)continue;
  const s=[...m.values()].slice(0,60);for(const k of [...m.keys()].slice(0,60))m.delete(k);
  const o={t:'lacks',s:s,n:rid(),ts:NOW()};SIG.seen.add(o.n);
  try{const z=await seal(o,true);if(!(await SIG.sendRaw(z,kind)))await SIG.sendAll(z)}catch(e){}}}
setInterval(sendLacks,BR.lackMs||30000);
/* a phone that sends from the same first position again did not get the acknowledgement of the last time */
const LPOS=new Map();
function ackLost(o){const d=String(o.d||'').slice(0,64),lo=+o.lo||0,now=Date.now(),p=LPOS.get(d);
 if(!d||!lo)return false;
 LPOS.delete(d);LPOS.set(d,{e:o.e,lo:lo,at:now});while(LPOS.size>500)LPOS.delete(LPOS.keys().next().value);
 return !!(p&&p.e===o.e&&p.lo===lo&&now-p.at>=1500)}
async function onRelay(o,kind,s,relay){
 if(o.t==='lpos'&&typeof s==='string'){
  const via=kind==='nostr'||kind==='ntfy'?'relay':(kind||'relay'),lost=ackLost(o);
  try{const r=await fetch('lpos?via='+encodeURIComponent(via),{method:'POST',body:s});
   if(r.status===200){const ack=await r.text();
    const a=ack&&LACKS[kind]?await unseal(ack):null;
    if(a&&a.t==='lack'&&a.lk===1){LACKS[kind].set(a.d+'|'+a.e,ack);return}
    if(ack&&lost)await SIG.sendAll(ack);
    else if(ack&&!(await SIG.sendOn(relay,ack))&&!(await SIG.sendRaw(ack,kind)))await SIG.sendAll(ack)}}catch(x){}return}
 if(o.t==='offer')return onOffer(o);
 if(o.t==='rhi'){tell({type:'phone',ua:String(o.ua||'').slice(0,160),relay:true});
  await SIG.send(rhelloObj(String(o.sid||'').slice(0,64)),true);
  if(GV)try{await SIG.send({t:'rguide',g:JSON.parse(GUIDE_TXT)},true)}catch(e){}return}
 if(o.t==='rchave'&&Array.isArray(o.ids)&&typeof o.nonce==='string'&&o.nonce.length<80){
  const ids=o.ids.filter(x=>typeof x==='string'&&x.length<80).slice(0,100);let r={};
  try{r=await (await fetch('copy-status',{method:'POST',body:JSON.stringify({ids:ids})})).json()}catch(x){}
  const items=Array.isArray(r.items)?r.items:[],rt=typeof r.rt==='number'?r.rt:Date.now();
  await SIG.send({t:'rcgot',ap:CFG.ap||0,tun:await signedTun(),nonce:o.nonce,rt:rt,items:items},true);return}
 if(o.t==='rpos'){const p=Object.assign({},o.p||{},{route:(kind==='own'||kind==='org')?kind:'relay'});
  fetch('pos',{method:'POST',body:JSON.stringify(p)}).catch(()=>{});return}
 if(o.t==='rhs'&&o.h&&typeof o.h==='object'){const h=Object.assign({},o.h,{route:(kind==='own'||kind==='org')?kind:'relay'});
  fetch('hs',{method:'POST',body:JSON.stringify(h)}).catch(()=>{});return}
 if(o.t==='rchunk'&&typeof o.id==='string'&&IDRE.test(o.id)&&typeof o.nonce==='string'&&IDRE.test(o.nonce)&&+o.k>0&&+o.k<=128&&+o.i>=0&&+o.i<+o.k&&typeof o.d==='string'){
  const key=o.id+':'+o.nonce;let e=rphotos.get(key);
  if(!e){e={id:o.id,nonce:o.nonce,meta:(o.meta&&typeof o.meta==='object'&&!Array.isArray(o.meta))?o.meta:{id:o.id,sealed:1,preview:true},k:+o.k,parts:new Array(+o.k),got:0,st:null,ts:Date.now(),bytes:0};
   rphotos.set(key,e);
   /* at most 16 photos and 64 MB are collected at once; the oldest give way */
   const tot=()=>{let n=0;for(const x of rphotos.values())n+=x.bytes;return n};
   while(rphotos.size>16||(rphotos.size>1&&tot()>67108864))rphotos.delete(rphotos.keys().next().value)}
  if(e.st!=null){await SIG.send({t:'rack',id:e.id,kind:'preview',nonce:e.nonce,status:e.st},true);return}
  if(!e.parts[+o.i]){let b;try{b=b64u.dec(o.d)}catch(x){return}if(b.length>65536)return;e.parts[+o.i]=b;e.got++;e.bytes+=b.length;
   if(e.bytes>8388608){rphotos.delete(key);return}}
  if(e.got===e.k){const whole=cat(...e.parts);let st=400;
   try{st=(await fetch('photo?m='+encodeURIComponent(JSON.stringify(e.meta)),{method:'POST',
    body:new Blob([whole],{type:'application/octet-stream'}),headers:{'Content-Type':'application/octet-stream'}})).status}catch(x){st=503}
   e.st=st;e.parts=null;await SIG.send({t:'rack',id:e.id,kind:'preview',nonce:e.nonce,status:st},true)}}}
/* the phone's link as this PC sees it, for the team list: the time to the phone and back, and the way it goes
   (the same network, directly over the internet, through a relay - or carried by a teammate's phone) */
async function link(pc){if(!pc)return {route:'peer'};try{const s=await pc.getStats();let pair=null;
 s.forEach(r=>{if(r.type==='transport'&&r.selectedCandidatePairId)pair=s.get(r.selectedCandidatePairId)});
 if(!pair)s.forEach(r=>{if(r.type==='candidate-pair'&&r.nominated&&r.state==='succeeded')pair=r});
 if(!pair)return {};const ty=[s.get(pair.localCandidateId),s.get(pair.remoteCandidateId)].map(c=>c&&c.candidateType);
 const out={route:ty.includes('relay')?'relay':ty.every(t=>t==='host')?'lan':'direct'};
 if(pair.currentRoundTripTime!=null)out.ping=Math.round(pair.currentRoundTripTime*1000);return out}catch(e){return {}}}
/* one phone's messages, on its own channel or carried: P={send(text),pc,cur} */
async function handle(P,data){
 if(typeof data!=='string'){const cur=P.cur;if(cur){cur.parts.push(data);cur.got+=data.byteLength;
   if(cur.got>cur.size||cur.got>41943040){P.send(JSON.stringify({t:'ack',id:cur.id,kind:cur.kind,nonce:cur.nonce,status:413}));P.cur=null}}return}
 let m;try{m=JSON.parse(data)}catch(x){return}
 if(m.t==='hi')tell({type:'phone',ua:String(m.ua||'').slice(0,160)});
 else if(m.t==='lp'&&typeof m.s==='string'){const lk=await link(P.pc),route=lk.route||'direct';
  try{const r=await fetch('lpos?via='+encodeURIComponent(route),{method:'POST',body:m.s});
   if(r.status===200){const ack=await r.text();if(ack)P.send(JSON.stringify({t:'la',s:ack}))}}catch(x){}}
 else if(m.t==='pos'){const p=Object.assign({},m.p||{},await link(P.pc));
  fetch('pos',{method:'POST',body:JSON.stringify(p)}).catch(()=>{})}
 else if(m.t==='hs'&&m.h&&typeof m.h==='object'){const h=Object.assign({},m.h,await link(P.pc));
  fetch('hs',{method:'POST',body:JSON.stringify(h)}).catch(()=>{})}
 else if(m.t==='photo'){if(typeof m.id==='string'&&IDRE.test(m.id)&&typeof m.nonce==='string'&&IDRE.test(m.nonce))
  P.cur={id:m.id,kind:m.kind==='preview'?'preview':'original',nonce:m.nonce,
   meta:m.meta,size:+m.size||0,type:String(m.type||'image/jpeg'),parts:[],got:0}}
 else if(m.t==='chave'&&Array.isArray(m.ids)&&typeof m.nonce==='string'&&m.nonce.length<80){
  const ids=m.ids.filter(x=>typeof x==='string'&&x.length<80).slice(0,100);let r={};
  try{r=await (await fetch('copy-status',{method:'POST',body:JSON.stringify({ids:ids})})).json()}catch(x){}
  const items=Array.isArray(r.items)?r.items:[],rt=typeof r.rt==='number'?r.rt:Date.now();
  const cs=items.map(x=>x[0]+':'+x[1]+':'+(x[2]||'')).join(',');
  const g=await IDSIGN('BRCP1|'+m.nonce+'|'+rt+'|'+cs)||{};
  try{P.send(JSON.stringify({t:'cgot',ap:CFG.ap||0,tun:await signedTun(),nonce:m.nonce,rt:rt,items:items,ip:g.pub,is:g.sig}))}catch(x){}}
 else if(m.t==='dhave'&&Array.isArray(m.ids)&&typeof m.nonce==='string'&&m.nonce.length<80){
  /* which of these photos does this PC hold as full originals (receipts: the phone may free its Drive copies) */
  const ids=m.ids.filter(x=>typeof x==='string'&&x.length<80).slice(0,200);let r={};
  try{r=await (await fetch('drive-got',{method:'POST',body:JSON.stringify({ids:ids,for_clean:!!m.nl})})).json()}catch(x){}
  const got=(Array.isArray(r.ids)?r.ids:[]).filter(x=>ids.includes(x)),
   cl=['auto','manual','keep'].includes(r.clean)?r.clean:'keep';
  const g=await IDSIGN('BRDG1|'+m.nonce+'|'+cl+'|'+got.join(','))||{};
  try{P.send(JSON.stringify({t:'dgot',nonce:m.nonce,clean:cl,ids:got,ip:g.pub,is:g.sig}))}catch(x){}}
 else if(m.t==='end'&&P.cur&&P.cur.id===m.id){const c=P.cur;P.cur=null;let st=400,j=null;
  if(c.got===c.size){try{const res=await fetch('photo?m='+encodeURIComponent(JSON.stringify(c.meta)),{method:'POST',
    body:new Blob(c.parts,{type:c.type}),headers:{'Content-Type':c.type}});st=res.status;
    try{j=await res.json()}catch(e){}}catch(x){st=503}}
  const cnt=(j&&typeof j.c==='number')?j.c:(st===200?1:0),h=(j&&j.h)||'',rt=(j&&j.rt)||Date.now(),reason=(j&&j.reason)||'';
  const g=await IDSIGN('BRAK1|'+c.id+'|'+c.kind+'|'+c.nonce)||{};
  const g2=await IDSIGN('BRAK2|'+c.id+'|'+c.kind+'|'+c.nonce+'|'+h+'|'+cnt+'|'+rt)||{};
  const ao={t:'ack',id:c.id,kind:c.kind,nonce:c.nonce,status:st,c:cnt,h:h,rt:rt,reason:reason};
  const g3=await IDSIGN(await ackText3(ao))||{};
  try{P.send(JSON.stringify(Object.assign(ao,{ip:g.pub,is:g.sig,is2:g2.sig,is3:g3.sig})))}catch(x){}}}
function serve(ch,end,pc){ch.binaryType='arraybuffer';const P={send:s=>ch.send(s),pc:pc,cur:null},carried=new Map();
 let nextBin=null,q=Promise.resolve();
 /* a phone this phone carries: its messages are sealed for this PC; the first, in clear, brings its public key */
 const guest=id=>{let v=carried.get(id);if(!v){if(carried.size>=8||typeof id!=='string'||!IDRE.test(id))return null;
   v={id:id,key:null,q:Promise.resolve()};
   v.P={pc:null,cur:null,send:s=>{v.q=v.q.then(async()=>{if(!v.key)return;
     ch.send(JSON.stringify({t:'fwd',to:id,b:b64u.enc(await E2E.seal(v.key,0,enc.encode(s)))}))}).catch(()=>{})}};
   carried.set(id,v)}return v};
 const fromGuest=(v,data)=>{v.q=v.q.then(async()=>{
   if(typeof data==='string'){let m;try{m=JSON.parse(data)}catch(x){return}
    if(m.t==='hi'&&typeof m.e==='string'&&m.e.length<200&&!v.key){const kp=await E2E.pair();v.key=await E2E.key(kp.kp,m.e);ports.add(v.P);
     const g=await IDSIGN('BRH1|'+m.e+'|'+kp.pub)||{};
     const v2=v2Fields(),ho={t:'hello',kinds:CFG.kinds,lang:CFG.lang,
      form:CFG.form||[],pk:CFG.pk||'',rl:CFG.rl||null,pl:CFG.pl||null,mb:CFG.mb||null,lad:CFG.lad?1:0,tun:CFG.tun||'',tt:CFG.tt||0,tp:CFG.tp||0,org:CFG.org||'',nl:1,hs:1,pe:1,sm:1,vt:1,wk:1,xm:1,...drOf(),now:Date.now(),ap:CFG.ap||0,eod:CFG.eod??18,cv:v2.cv,sq:v2.sq,e:kp.pub};
     const g3=await IDSIGN('BRH3|'+m.e+'|'+kp.pub+'|'+await shx(JSON.stringify(ho)))||{};
     ch.send(JSON.stringify({t:'fwd',to:v.id,m:JSON.stringify(Object.assign(ho,{ip:g.pub,is:g.sig,is3:g3.sig}))}));
      tell({type:'phone',ua:String(m.ua||'').slice(0,160),via:true});if(GV)v.P.send('{"t":"guide","g":'+GUIDE_TXT+'}');if(BRL_MSG)v.P.send(BRL_MSG)}
    return}
   if(!v.key)return;const p=await E2E.open(v.key,data);
   if(p[0]===0)await handle(v.P,dec.decode(p.slice(1)));else await handle(v.P,p.slice(1).buffer)}).catch(()=>{})};
 const gone=id=>{const v=carried.get(id);if(v){ports.delete(v.P);carried.delete(id)}};
 ch.onopen=()=>{ports.add(P);ch.send(JSON.stringify({t:'hello',kinds:CFG.kinds,lang:CFG.lang,form:CFG.form||[],
  pk:CFG.pk||'',rl:CFG.rl||null,pl:CFG.pl||null,mb:CFG.mb||null,lad:CFG.lad?1:0,tun:CFG.tun||'',tt:CFG.tt||0,tp:CFG.tp||0,org:CFG.org||'',nl:1,hs:1,pe:1,sm:1,vt:1,wk:1,xm:1,...drOf(),now:Date.now(),ap:CFG.ap||0,eod:CFG.eod??18}));
   if(GV)ch.send('{"t":"guide","g":'+GUIDE_TXT+'}');if(BRL_MSG)ch.send(BRL_MSG)};
 ch.onclose=()=>{ports.delete(P);for(const id of [...carried.keys()])gone(id);end()};
 ch.onmessage=e=>{
  if(typeof e.data!=='string'){const v=nextBin;nextBin=null;
   if(v)fromGuest(v,e.data);else{const d=e.data;q=q.then(()=>handle(P,d)).catch(()=>{})}return}
  let m=null;if(e.data.length<4096&&e.data.includes('"fwd'))try{m=JSON.parse(e.data)}catch(x){}
  if(m&&m.t==='fwd'&&m.from){const g=guest(m.from);if(g)fromGuest(g,String(m.m||''))}
  else if(m&&m.t==='fwdb'&&m.from)nextBin=guest(m.from);
  else if(m&&m.t==='fwdx'&&m.from)gone(m.from);
  else{const d=e.data;q=q.then(()=>handle(P,d)).catch(()=>{})}}}
class LocalRelay{
 constructor(sig){this.sig=sig;this.kind='tunnel';this.up=!!CFG.lad;this.loop()}
 async loop(){while(true){try{
   const r=await fetch('x-pull',{cache:'no-store'});
   if(r.status===404){if(this.up){this.up=false;this.sig.changed()}await sleep(30000);continue}
   if(!r.ok){if(this.up){this.up=false;this.sig.changed()}await sleep(3000);continue}
   if(!this.up){this.up=true;this.sig.changed()}
   const a=await r.json();if(Array.isArray(a))for(const m of a)if(typeof m==='string')this.sig.arrived(m,'tunnel',this)}
  catch(e){if(this.up){this.up=false;this.sig.changed()}await sleep(3000)}}}
 send(s){if(this.up&&typeof s==='string')fetch('x-push',{method:'POST',body:s}).catch(()=>{})}}
let LAST_TUN='',LAST_ORG='';
setInterval(async()=>{try{
 const c=await (await fetch('bridge-config',{cache:'no-store'})).json();
 if(c&&typeof c==='object'){const dr0=CFG.dr,ap0=CFG.ap||0;CFG=c;
  /* turned on or off while phones are connected: they hear it now, not at their next visit */
  const ap1=!!CFG.ap&&CFG.ap!==ap0;   /* a phone was let in again: what the office refused is sent again */
  if((CFG.dr!==dr0&&drOf().dr!==undefined||ap1)&&CFG.pk)for(const p of ports)try{p.send(JSON.stringify({t:'hello',pk:CFG.pk,rl:CFG.rl||null,...drOf(),ap:CFG.ap||0}))}catch(e){}
  if(ap1)SIG.send(rhelloObj(''),true);
  if(!CFG.tun)LAST_TUN='';
  if(CFG.tun&&CFG.tun!==LAST_TUN){LAST_TUN=CFG.tun;
   const tun=await signedTun(),msg=JSON.stringify(tun);
   await SIG.send(tun,true);
   for(const p of ports)try{p.send(msg)}catch(e){}}
  if(CFG.org&&CFG.org!==LAST_ORG){LAST_ORG=CFG.org;SIG.org(CFG.org);
   await SIG.send({t:'org',h:CFG.org},true);
   const g=await IDSIGN('BROR1|'+CFG.org)||{};
   const msg=JSON.stringify({t:'org',h:CFG.org,ip:g.pub,is:g.sig});
   for(const p of ports)try{p.send(msg)}catch(e){}}}}catch(e){}},10000);
(async()=>{try{CFG=await (await fetch('bridge-config',{cache:'no-store'})).json()}catch(e){}
 LAST_TUN=CFG.tun||'';LAST_ORG=CFG.org||'';
 await bridgeKey(HP.get('k')||'');
 SIG.start(onRelay,n=>tell({type:'relays',up:n,of:SIG.relays.length,kinds:SIG.kinds(),hosts:SIG.hosts()}));
 if(CFG.org)SIG.org(CFG.org);
 SIG.relays.push(new LocalRelay(SIG));if(CFG.lad)SIG.changed();
 tell({type:'started'})})();
"""


# ---- the phone page opens without internet once it was opened with it ---------------------------------------
SW_TEMPLATE = r"""/* Biruni phone page: kept on the phone, so it opens in the field without internet (the network first, this
   copy when there is none). Only the page and its own files are kept; every release has its own cache, and the
   older ones are dropped when the new worker takes over. */
const C='biruni-p-@BUILD@';
const BASE=new URL('./',self.location.href).pathname;
const OK=['','index.html','scan.js','zxing_reader.wasm','manifest.webmanifest','icon.png','icon-512.png'].map(n=>BASE+n);
if(BASE.length>1)OK.push(BASE.slice(0,-1));
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(
 caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith('biruni-p-')&&k!==C).map(k=>caches.delete(k))))
  .then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{const r=e.request;if(r.method!=='GET')return;
 const u=new URL(r.url);if(u.origin!==location.origin||OK.indexOf(u.pathname)<0)return;   /* the Drive return page etc.: never kept */
 const nav=r.mode==='navigate';
 e.respondWith(fetch(r).then(res=>{if(res.ok&&res.type==='basic'){const c=res.clone();caches.open(C).then(x=>x.put(r,c))}return res})
  .catch(()=>caches.match(r,{ignoreSearch:nav})))});
"""


def sw_js(build_id="dev"):
    """The offline worker for one release: `build_id` is the first 12 hex digits of the page's SHA-256, so its bytes
    (and the cache name inside) change with every release and the browser installs it again."""
    assert re.fullmatch(r"[0-9a-f]{1,12}|dev", build_id), "build id"
    return SW_TEMPLATE.replace("@BUILD@", build_id)


def sw_build_id(page):
    return hashlib.sha256(page.encode("utf-8")).hexdigest()[:12]


SW_JS = sw_js()

SW_GONE_JS = r"""/* Old service worker left behind on biruni-gis.com/p/: drops its cache and unregisters itself. */
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(
 caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith('biruni-p-')).map(k=>caches.delete(k))))
  .then(()=>self.registration.unregister())
));
"""

# ---- barcode scanner worker (zxing-wasm reader glue + message loop) -----------------------------------------
ZXING_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor", "zxing")
SCAN_WASM_NAME = "zxing_reader.wasm"
SCAN_GLUE_NAME = "zxing_reader.iife.js"
SCAN_WORKER_JS = r"""/* Biruni GIS barcode worker loop (generated from vendored zxing-wasm glue). */
(function(){
'use strict';
const FORMATS=['QRCode','DataMatrix','Code128','Code39','EAN13','EAN8','UPCA','UPCE','ITF'];
const FMAP={qr_code:'QRCode',data_matrix:'DataMatrix',code_128:'Code128',code_39:'Code39',
 ean_13:'EAN13',ean_8:'EAN8',upc_a:'UPCA',upc_e:'UPCE',itf:'ITF',
 'EAN-13':'EAN13','EAN-8':'EAN8','UPC-A':'UPCA','UPC-E':'UPCE'};
let ready=null,busy=false;
self.onmessage=async function(e){
 const d=e&&e.data;
 if(!d||typeof d!=='object')return;
 if(d.wasm!==undefined){
  if(ready)return;
  if(!(d.wasm instanceof ArrayBuffer)&&!ArrayBuffer.isView(d.wasm))return;
  const wasmBinary=ArrayBuffer.isView(d.wasm)
   ?new Uint8Array(d.wasm.buffer,d.wasm.byteOffset,d.wasm.byteLength)
   :d.wasm;
  ready=ZXingWASM.prepareZXingModule({overrides:{wasmBinary},fireImmediately:true});
  /* tell the page whether the reader started: it gives up (and offers typing) instead of scanning forever */
  Promise.resolve(ready).then(function(){self.postMessage({ready:true})},function(){self.postMessage({error:'init'})});
  return;
 }
 const fid=d.fid;
 if(!d.image||!ready){self.postMessage({none:true,fid:fid});return}
 if(busy){self.postMessage({none:true,fid:fid});return}
 busy=true;
 try{
  await ready;
  const fmts=Array.isArray(d.formats)&&d.formats.length
   ?d.formats.map(function(f){return FMAP[f]||f})
   :FORMATS;
  const res=await ZXingWASM.readBarcodes(d.image,{formats:fmts,tryHarder:true,maxNumberOfSymbols:1});
  if(res&&res.length&&res[0]&&res[0].isValid!==false&&typeof res[0].text==='string'&&res[0].text.length){
   self.postMessage({text:res[0].text,format:res[0].format||'',fid:fid});
  }else{
   self.postMessage({none:true,fid:fid});
  }
 }catch(err){
  self.postMessage({none:true,fid:fid});
 }finally{
  busy=false;
 }
};
})();
"""


def scan_wasm_path():
    return os.path.join(ZXING_DIR, SCAN_WASM_NAME)


def scan_glue_path():
    return os.path.join(ZXING_DIR, SCAN_GLUE_NAME)


def scan_wasm_sha():
    """SHA-256 hex digest of the vendored zxing_reader.wasm (verified against VERSION.json), or '' if absent."""
    path = scan_wasm_path()
    if not os.path.isfile(path):
        return ""
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    ver_path = os.path.join(ZXING_DIR, "VERSION.json")
    if os.path.isfile(ver_path):
        with open(ver_path, "r", encoding="utf-8") as vf:
            meta = json.load(vf)
        want = (meta.get("files") or {}).get(SCAN_WASM_NAME, {}).get("sha256")
        if want and want != digest:
            raise ValueError(f"{SCAN_WASM_NAME} sha256 mismatch: got {digest}, expected {want}")
    return digest


def scan_worker_js():
    """Build scan.js from the unmodified vendored IIFE glue plus the worker message loop."""
    with open(scan_glue_path(), "r", encoding="utf-8") as f:
        glue = f.read()
    return glue.replace("\r\n", "\n").rstrip("\n") + "\n" + SCAN_WORKER_JS


def moved_page(target):
    """Tiny forwarding HTML page left at an old URL; preserves query and #fragment."""
    t = json.dumps(target).replace("</", "<\\/").replace("<!--", "<\\u0021--")
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="robots" content="noindex">'
        '<meta name="referrer" content="no-referrer">'
        "<title>Biruni GIS</title>"
        f"<script>location.replace({t}+location.search+location.hash)</script>"
        "</head><body></body></html>"
    )


def _core():
    relays = list(RELAYS)
    mqtt = list(MQTT)
    rset, mset = set(relays), set(mqtt)
    leg_relays = [u for u in LEGACY_RELAYS if u in rset] or relays
    leg_mqtt = [u for u in LEGACY_MQTT if u in mset] or mqtt
    return (CORE_JS.replace("__RELAYS__", json.dumps(relays))
            .replace("__LEGACY_RELAYS__", json.dumps(leg_relays))
            .replace("__NTFY__", NTFY)
            .replace("__MQTT__", json.dumps(mqtt))
            .replace("__LEGACY_MQTT__", json.dumps(leg_mqtt))
            .replace("__POOL_K__", json.dumps(relay_pool.K))
            .replace("__TUN__", TUNNEL)
            .replace("__OWN__", OWN)
            .replace("__ORG__", ORG))


def receiver_page():
    return ("<!doctype html><html><head><meta charset='utf-8'><title>Biruni bridge</title></head><body><script>"
            + _core() + RECV_JS + "</script></body></html>").encode("utf-8")


def phone_page(all_texts):
    """The page published at PAGE_URL: the photo page of server.py with every language
    in it, sending over the bridge."""
    from .server import PAGE

    head, rest = PAGE.split("/*SEND{*/", 1)
    _, tail = rest.split("/*}SEND*/", 1)
    from . import drive, drive_page, ladder_page, mailbox_page

    page = (head + _core() + drive.BFP_JS + drive_page.drive_js() + mailbox_page.mailbox_js()
            + ladder_page.DR_JS + ladder_page.LADDER_JS + PHONE_JS + tail)
    page = page.replace("/*BOOT*/", BOOT_JS)
    return (page.replace("__LANG__", "en").replace("__DEFLANG__", "").replace("__DIR__", "ltr")
            .replace("__TEXTS__", json.dumps(all_texts, ensure_ascii=False, sort_keys=True).replace("</", "<\\/").replace("<!--", "<\\u0021--"))
            .replace("__KINDS__", "[]").replace("__FORM__", "[]").replace("__PCKEY__", "")
            .replace("__PLAINPA__", "").replace("__PLAINON__", "")
            .replace("__BRAND__", "").replace("__SCAN_WASM_SHA__", scan_wasm_sha()))


def _origin(url):
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def connect_sources(tunnel=False, org=False):
    """Unique connect-src origins for public bridge pages."""
    sources = [_origin(u) for u in RELAYS if u]
    if NTFY:
        nt = _origin(NTFY)
        sources.extend([nt, re.sub(r"^http", "ws", nt)])
    sources.extend(_origin(u) for u in MQTT if u)
    if OWN:
        sources.append(_origin(OWN))
    if tunnel and TUNNEL:
        sources.append(_origin(TUNNEL.replace("{h}", "*")))
    if org and ORG:
        sources.append(_origin(ORG.replace("{h}", "*.workers.dev")))
    if org and MB:
        sources.append(_origin(MB.replace("{h}", "*.workers.dev")))
    return list(dict.fromkeys(sources))


def with_csp(page, connect=(), frames=()):
    """The phone page with a Content-Security-Policy in a <meta>: only its own inline script and style run (by their
    SHA-256), and it talks only to the relays and ntfy (plus `connect`, and may frame only `frames`). The key is in
    the page's memory, so nothing else - an injected script, a stray site - may load or receive anything."""
    def sha(tag):
        body = page.split(f"<{tag}>", 1)[1].split(f"</{tag}>", 1)[0]
        return "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'"

    assert page.count("<script>") == 1 and page.count("<style>") == 1 and "<script " not in page, "one inline script"
    conn = list(dict.fromkeys([*connect_sources(True, org=True), *map(_origin, connect)]))
    frame = " ".join(map(_origin, frames)) or "'none'"
    csp = "; ".join([
        "default-src 'none'", f"script-src {sha('script')}", f"style-src {sha('style')}",
        # the photo log's map background: tiles of OpenStreetMap, and nothing else may be drawn from another site
        f"img-src 'self' blob: {page_day.DAY_TILE_HOST}", "media-src blob:", f"connect-src 'self' {' '.join(conn)}", "worker-src 'self'",
        "manifest-src 'self'", f"frame-src {frame}",
        "base-uri 'none'", "form-action 'none'",
        # nothing may turn text into a script address except the page's own policy (the two workers)
        "require-trusted-types-for 'script'", "trusted-types biruni"])
    meta = f'<meta http-equiv="Content-Security-Policy" content="{csp}">'
    return page.replace('<meta charset="utf-8">', '<meta charset="utf-8">' + meta, 1)


# ---- the hidden receiver process ---------------------------------------------------------
def python_exe():
    for p in (os.path.join(sys.base_prefix, "python.exe"), os.path.join(sys.exec_prefix, "python.exe"),
              sys.executable):
        if p and os.path.isfile(p) and os.path.basename(p).lower().startswith("python"):
            return p
    return None


SANDBOX_DLLS = ("brotlicommon.dll", "brotlidec.dll", "freetype.dll", "libpng16.dll", "zlib.dll", "zstd.dll")


def sandbox_ready(exe):
    """True when Chromium's sandbox can start: the libraries QtWebEngineProcess.exe needs lie beside it
    (scripts/patch_engine.py puts them there; a sandboxed process does not search PATH)."""
    try:
        here = os.path.join(os.path.dirname(os.path.abspath(exe)), "..", "qt6", "bin")
        return (os.path.isfile(os.path.join(here, "QtWebEngineProcess.exe"))
                and all(os.path.isfile(os.path.join(here, n)) for n in SANDBOX_DLLS))
    except Exception:  # noqa: BLE001 - unknown layout: the old way
        return False


class BridgeHost:
    """Runs bridge_host.py (hidden Chromium) on the receiver page. Events: ("ended", code)."""

    def __init__(self, url):
        from .tunnel import NO_WINDOW, _Job
        from . import tunnel

        exe = python_exe()
        if exe is None:
            raise OSError("python.exe not found")
        # Real local addresses (not mDNS names) let a phone on the same Wi-Fi link up directly.
        flags = "--disable-gpu --disable-features=WebRtcHideLocalIpsWithMdns"
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS=flags, BIRUNI_BRIDGE_URL=url)
        env.pop("QTWEBENGINE_DISABLE_SANDBOX", None)
        self.sandboxed = sandbox_ready(exe)
        try:    # for the notice at the next start (support.engine_notice)
            from qgis.core import QgsSettings

            QgsSettings().setValue("biruni/browser-without-sandbox", not self.sandboxed)
        except ImportError:
            pass
        if not self.sandboxed:
            # an engine installed before scripts/patch_engine.py placed the sandbox's libraries: without them the
            # sandboxed page dies at start, so it runs as before (our own page only, no other site is opened)
            env["QTWEBENGINE_CHROMIUM_FLAGS"] = flags + " --no-sandbox"
            env["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bridge_host.py")
        self.events = queue.Queue()
        self.proc = subprocess.Popen([exe, "-I", script], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, creationflags=NO_WINDOW, env=env)
        try:
            if tunnel._JOB is None:
                tunnel._JOB = _Job()
            tunnel._JOB.add(self.proc)
        except Exception:  # noqa: BLE001 - a safety net; stop() still ends it
            pass
        self.log = []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in iter(self.proc.stderr.readline, b""):
            self.log = (self.log + [raw.decode("utf-8", "replace").rstrip()])[-40:]
        self.events.put(("ended", self.proc.wait()))

    def running(self):
        return self.proc.poll() is None

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
