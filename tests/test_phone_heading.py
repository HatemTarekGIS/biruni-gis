r"""The camera direction on the phone page (page_heading.py) and its record (heading.py).

1. Static: exports, no HTML sinks or style attributes, logical CSS properties, the new texts in all six languages (the
   merged i18n files first, then scripts/i18n_pending/heading.json), placeholders kept, no emoji.
2. The page's own functions run in node (the real code of the module, with a stub for the page and a fake clock):
   hdgAz for a level picture in portrait and both landscapes with the camera swept from -74 to +74 degrees (the camera
   azimuth and the upper-edge azimuth agree within 1e-6 degrees), the plan's formula cases, the 45 degree switch and its
   3 degree memory, the ring (500 ms window, 2 s freshness, circular mean over north), the snapshot at the press, lag,
   an iPhone's offset, hostile events.
3. The real page in QWebEngine: synthetic orientation events, then a shot through `#file`, give meta.hd and the better
   meta.compass; no events (or only relative ones, or stale ones) give no hd; the live arrow and the note; right-to-left.
4. The office: a meta from the page goes through server.clean_meta and gets the az_* fields.

Run:  engine\bin\python-qgis.bat tests\test_phone_heading.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl  # noqa: E402
from qgis.PyQt.QtWebEngineCore import (  # noqa: E402
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInterceptor,
)
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from biruni.field_photos import bridge, drive_page, handover, heading, page_heading, server  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication.instance() or QApplication(sys.argv)

failures = []
SHOTS = os.environ.get("HDG_SHOTS", "")     # a folder: also write pictures of the note (light, dark, right-to-left)


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(pred, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.processEvents()
        v = pred()
        if v:
            return v
        time.sleep(0.03)
    return pred()


LANGS = ("ar", "es", "fa", "fr", "pt_BR", "tr")
print("=== Camera direction: static ===", flush=True)

# ---- 1. static ------------------------------------------------------------------------------------------------------
check(all(isinstance(getattr(page_heading, n), str) for n in ("JS", "CSS", "HTML")) and callable(page_heading.texts)
      and isinstance(page_heading.texts(lambda s: s), dict), "page_heading exports JS, CSS, HTML and texts(tr)")
check(all(callable(getattr(heading, n, None)) for n in ("clean_hd", "fields")) and heading.AZ_KEYS, "heading exports clean_hd and fields")
sinks = re.findall(r"\.innerHTML|\.outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|setAttribute\('style'", page_heading.JS)
check(not sinks, f"the module builds nothing from strings of HTML ({sinks})")
check('style="' not in page_heading.HTML and "style='" not in page_heading.HTML, "the module's markup has no style attribute")
check("margin-left" not in page_heading.CSS and "margin-right" not in page_heading.CSS and "padding-left" not in page_heading.CSS
      and "text-align:left" not in page_heading.CSS, "the module's styles use logical properties only")
check(page_heading.JS.count("function hdgShow(") == 1 and page_heading.JS.count("function hdgShot(") == 1
      and page_heading.JS.count("function hdgMeta(") == 1, "the three hooks of the seam are defined once")
emoji = re.findall("[\U0001F300-\U0001FAFF\u2600-\u27BF]", page_heading.JS + "".join(page_heading.texts(lambda s: s).values()))
check(not emoji, f"no emoji in the module or its texts ({emoji})")

en = page_heading.texts(lambda s: s)
check(en["hdgCam"] == "Camera direction {d}° ±{a}°" and en["hdgTop"] == "Top of phone {d}° ±{a}°"
      and en["hdgLost"] == "Direction unknown. Move the phone in a figure of eight."
      and "when the button is pressed" in en["hdgKeep"] and "until the picture is taken" in en["hdgKeep"],
      "the English texts are the sources, and the keep text says the direction is read at the button press")


def merged_tables():
    """The six tables: the merged i18n files first, then what waits in scripts/i18n_pending (until the coordinator merges)."""
    tables = {}
    for lang in LANGS:
        with open(os.path.join(ROOT, "app", "plugins", "biruni", "i18n", lang + ".json"), encoding="utf-8") as f:
            tables[lang] = json.load(f)
    pend = os.path.join(ROOT, "scripts", "i18n_pending", "heading.json")
    if os.path.isfile(pend):
        with open(pend, encoding="utf-8") as f:
            for lang, add in json.load(f).items():
                for k, v in add.items():
                    tables.setdefault(lang, {}).setdefault(k, v)      # a merged string wins over the pending one
    return tables


tables = merged_tables()
missing = [(lang, v) for lang in LANGS for v in en.values() if not tables[lang].get(v)]
check(not missing, f"every new text has all six translations {missing[:3]}")
bad_ph = [(lang, k) for lang in LANGS for k, v in tables[lang].items()
          if k in en.values() and sorted(re.findall(r"\{\w+\}", k)) != sorted(re.findall(r"\{\w+\}", v))]
check(not bad_ph, f"the placeholders survive translation {bad_ph[:3]}")
same = [(lang, v) for lang in LANGS for v in en.values() if tables[lang].get(v) == v]
check(not same, f"no translation is the English text itself {same[:2]}")
latin_ar = [v for v in (tables["ar"][e] for e in en.values()) if re.search("[\U0001F300-\U0001FAFF\u2600-\u27BF]", v)]
check(not latin_ar, "no emoji in the Arabic")
check(tables["ar"][en["hdgCam"]].startswith("اتجاه الكاميرا") and "{d}" in tables["ar"][en["hdgCam"]],
      "the Arabic camera line is formal Arabic and keeps its placeholders")
pend_ok = os.path.join(ROOT, "scripts", "i18n_pending", "heading.json")
if os.path.isfile(pend_ok):
    with open(pend_ok, encoding="utf-8") as f:
        pj = json.load(f)
    check(sorted(pj) == sorted(LANGS) and all(set(pj[l]) == set(en.values()) for l in LANGS),
          "scripts/i18n_pending/heading.json holds exactly the four texts in exactly the six languages")

# ---- 2. the page's functions in node --------------------------------------------------------------------------------
node = shutil.which("node") or next((p for p in (r"C:\Program Files\nodejs\node.exe",) if os.path.isfile(p)), None)
print("=== Camera direction: the module's functions in node ===", flush=True)

STUB = r"""
const window={addEventListener(){}};const document={};const $=()=>null;const T={};let started=true;
let NOW=1.7e12;Date.now=()=>NOW;const setInterval=()=>0;   /* the page's timer must not keep node alive */
"""
NODE_TEST = r"""
const R=Math.PI/180,OUT=[];
function ok(name,cond,detail){OUT.push([name,!!cond,detail===undefined?'':String(detail)])}
function angd(a,b){let d=(a-b)%360;if(d>180)d-=360;if(d<-180)d+=360;return Math.abs(d)}
function norm(v){const n=Math.hypot(v[0],v[1],v[2]);return v.map(x=>x/n)}
function cross(a,b){return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]}
/* the orientation angles of a phone that points at azimuth az and elevation e with a level picture; mode 0 portrait, 1 and 2
   the two landscapes (the picture's up is the phone's +x or -x edge) */
function pose(az,e,mode){const c=[Math.cos(e*R)*Math.sin(az*R),Math.cos(e*R)*Math.cos(az*R),Math.sin(e*R)],z=[-c[0],-c[1],-c[2]],d=c[2],
 p=norm([-d*c[0],-d*c[1],1-d*d]);let x,y;
 if(mode===0){y=p;x=cross(y,z)}else{x=mode===1?p:[-p[0],-p[1],-p[2]];y=cross(z,x)}
 const b=Math.asin(Math.max(-1,Math.min(1,y[2])))/R;let a,g;
 if(Math.abs(y[2])>1-1e-12){g=0;a=Math.atan2(x[1],x[0])/R}else{g=Math.atan2(-x[2],z[2])/R;a=Math.atan2(-y[0],y[1])/R}
 return [a,b,g]}
function reset(){HDG.ring.length=0;HDG.snap=null;HDG.live=null;HDG.off=null;HDG.offAt=0;HDG.any=false}
function ev(type,a,b,g,extra){return Object.assign({type:type,alpha:a,beta:b,gamma:g,absolute:type==='deviceorientationabsolute'},extra||{})}
function feed(n,a,b,g,step,jit,extra){for(let i=0;i<n;i++){hdgOn(ev('deviceorientationabsolute',a+(jit?(i%2?jit:-jit):0),b,g,extra));NOW+=step||0}}

/* A. a level picture, portrait and both landscapes, camera -74..74 */
{let worstCam=0,worstEdge=0,worstE=0,nEdge=0,badNull=0,badM=0,badE=0,n=0;
 for(const mode of [0,1,2])for(const az of [0,37.5,90,137.2,200,271.3,359.9])for(let e=-74;e<=74;e++){
  const [a,b,g]=pose(az,e,mode),o=hdgAz(a,b,g,null);n++;
  worstCam=Math.max(worstCam,angd(o.cam,az));worstE=Math.abs(o.e-e);if(worstE>1e-6)badE++;
  if(o.edge===null){if(Math.abs(e)>=10)badNull++}else{nEdge++;worstEdge=Math.max(worstEdge,angd(o.edge,o.cam))}
  if(Math.abs(e)!==45&&o.m!==(Math.abs(e)<=45?'c':'u'))badM++;
  if(o.m==='c'&&angd(o.az,az)>1e-6)badM++;
  if(o.m==='u'&&angd(o.az,az)>1e-6)badM++}
 ok('A1 camera azimuth equals the pointing in all '+n+' poses',worstCam<1e-6,worstCam);
 ok('A2 upper-edge azimuth equals the camera azimuth within 1e-6 degrees ('+nEdge+' poses)',worstEdge<1e-6&&nEdge>400,worstEdge);
 ok('A3 the upper edge is defined for every |e| >= 10',badNull===0,badNull);
 ok('A4 method c up to 45 degrees, u above; the stored azimuth is the pointing',badM===0,badM);
 ok('A5 the elevation comes out as swept',badE===0,badE)}

/* B. the plan's formula cases */
{const o=hdgAz(0,90,0,null);ok('B1 a=0 b=90 g=0: azimuth 0, elevation 0, method c',angd(o.cam,0)<1e-9&&Math.abs(o.e)<1e-9&&o.m==='c'&&angd(o.az,0)<1e-9,JSON.stringify(o));
 let flatOk=true;for(const a of [0,30,100,200,359]){const f=hdgAz(a,0,0,null);if(f.m!=='t'||angd(f.az,(360-a)%360)>1e-9||Math.abs(f.e+90)>1e-9)flatOk=false}
 ok('B2 flat (b=0 g=0): method t and heading 360-a',flatOk);
 let tiltOk=true;for(const a of [10,200]){const f=hdgAz(a,8,5,null);if(f.m!=='t')tiltOk=false;const h=hdgAz(a,20,0,null);if(h.m!=='u')tiltOk=false}
 ok('B3 8 degrees off flat is still flat, 20 degrees is the upper edge',tiltOk);
 let flip=true;for(const a of [0,45,100,250,333]){const p=hdgAz(a,60,0,null),q=hdgAz(a,120,0,null);
  if(angd(p.cam,q.cam)>1e-9||angd(q.cam,(360-a)%360)>1e-9||q.m!=='c'||Math.abs(q.e-30)>1e-9)flip=false}
 ok('B4 b=120 has no 180 degree flip: same camera azimuth as b=60, elevation +30',flip);
 ok('B5 landscape g=+-90 points where portrait does',angd(hdgAz(0,0,90,null).cam,270)<1e-9&&angd(hdgAz(0,0,-90,null).cam,90)<1e-9
   &&angd(hdgAz(90,90,0,null).cam,270)<1e-9&&angd(hdgAz(270,90,0,null).cam,90)<1e-9);
 ok('B6 the three angle triples of one pose give one azimuth (gimbal lock)',[[0,90,0],[315,90,45],[-45,90,45]].every(t=>angd(hdgAz(t[0],t[1],t[2],null).cam,0)<1e-9));
 let ang=true;for(const [a,b,g] of [[10,90,0],[250,70,-20],[80,100,15],[181,45,-70]])if(angd(hdgAz(a,b,g,null).cam,hdgAz(a,b,g,'c').cam)>1e-12)ang=false;
 ok('B7 the camera azimuth does not depend on the memory',ang)}

/* C. the switch at 45 degrees and the 3 degree memory */
{for(const sg of [1,-1]){let prev=null,first=null;
  for(let e=40;e<=50;e++){const [a,b,g]=pose(100,sg*e,0),o=hdgAz(a,b,g,prev);prev=o.m;if(o.m==='u'&&first===null)first=e}
  ok('C1'+(sg>0?'a':'b')+' going up the memory holds c until 48: first u at 49',first===49,first);
  let first2=null;for(let e=50;e>=40;e--){const [a,b,g]=pose(100,sg*e,0),o=hdgAz(a,b,g,prev);prev=o.m;if(o.m==='c'&&first2===null)first2=e}
  ok('C2'+(sg>0?'a':'b')+' coming down it holds u until 42: first c at 41',first2===41,first2);
  let nm=null;for(let e=40;e<=50;e++){const [a,b,g]=pose(100,sg*e,0);if(hdgAz(a,b,g,null).m==='u'&&nm===null)nm=e}
  ok('C3'+(sg>0?'a':'b')+' with no memory the switch is 45: first u at 46',nm===46,nm)}
 let wob=0,prev=null,last=null;for(let i=0;i<200;i++){const e=45+2.5*Math.sin(i/3),[a,b,g]=pose(10,e,0),o=hdgAz(a,b,g,prev);prev=o.m;if(last!==null&&o.m!==last)wob++;last=o.m}
 ok('C4 a camera wobbling +-2.5 degrees around 45 does not flicker the live arrow',wob===0,wob);
 let wob2=0;prev=null;last=null;for(let i=0;i<200;i++){const e=45+2.5*Math.sin(i/3),[a,b,g]=pose(10,e,0),o=hdgAz(a,b,g,null);if(last!==null&&o.m!==last)wob2++;last=o.m}
 ok('C5 without the memory the same wobble does switch',wob2>0,wob2)}

/* D. the ring, the snapshot, lag */
{reset();hdgOn(ev('deviceorientation',10,90,0));hdgOn(ev('deviceorientation',10,90,0,{absolute:false}));
 hdgOn(ev('deviceorientationabsolute',null,90,0));hdgOn(ev('deviceorientationabsolute',NaN,90,0));hdgOn(ev('deviceorientationabsolute','10',90,0));
 hdgOn(ev('deviceorientationabsolute',10,undefined,0));hdgOn(ev('deviceorientationabsolute',Infinity,90,0));hdgOn({});hdgOn(null);
 ok('D1 relative, empty, string and non-finite events leave nothing in the ring',HDG.ring.length===0&&hdgTake()===null&&hdgShot(77)===77,HDG.ring.length);
 hdgOn(ev('deviceorientation',10,90,0,{absolute:true}));ok('D2 a deviceorientation event that says absolute counts',HDG.ring.length===1);
 reset();NOW+=10000;feed(10,260,90,0,10,0.5);
 let t=hdgTake();ok('D3 ten samples facing 100: mean 100, n=10, method c, source a, small spread and an accuracy near 8.5',t&&angd(t.m,100)<0.6&&t.n===10&&t.k==='c'&&t.src==='a'&&t.sp<1&&t.ac>=8&&t.ac<9.2&&Math.abs(t.e)<1e-6,JSON.stringify(t));
 NOW+=300;t=hdgTake();ok('D4 300 ms later the same ten are still inside the 500 ms window',t&&t.n===10,t&&t.n);
 NOW+=300;t=hdgTake();ok('D5 600 ms later only the newest, still fresh (2 s): n=1',t&&t.n===1,t&&t.n);
 NOW+=2500;ok('D6 2.5 s later: no reading',hdgTake()===null&&hdgShot(41)===41);
 reset();NOW+=5000;feed(3,0,90,0,10,0);let [pa,pb,pg]=pose(100,60,0);feed(3,pa,pb,pg,10,0);
 t=hdgTake();ok('D7 samples of an older method do not mix in: only the newest method',t&&t.k==='u'&&t.n===3&&t.e>59.9&&t.e<60.1,JSON.stringify(t));
 reset();NOW+=5000;hdgOn(ev('deviceorientationabsolute',1,90,0));NOW+=10;hdgOn(ev('deviceorientationabsolute',359,90,0));
 t=hdgTake();ok('D8 the mean of -1 and +1 degrees from north is north, not south',t&&(t.m<0.1||t.m>359.9)&&t.m!==180,t&&t.m);
 reset();NOW+=5000;feed(40,100,90,0,1,0);ok('D9 the ring keeps 32 samples',HDG.ring.length===32&&hdgTake().n<=32);
 /* a snapshot at the press, then lag at the picture */
 reset();NOW+=5000;feed(8,260,90,0,5,0);hdgSnap();const t0=NOW;NOW+=3000;
 const meta={compass:5};hdgMeta(meta,{lastModified:NOW});
 ok('D10 hd and the better compass: m 100, k c, e 0, lag 3, compass 100, the snapshot is spent',meta.hd&&meta.hd.v===1&&meta.hd.k==='c'&&meta.hd.src==='a'&&angd(meta.hd.m,100)<0.2&&meta.hd.lag===3&&meta.compass===100&&HDG.snap===null,JSON.stringify(meta));
 const keys=Object.keys(meta.hd).sort().join();ok('D11 hd carries exactly v,m,k,src,e,sp,ac,n,lag (no ia on Android)',keys==='ac,e,k,lag,m,n,sp,src,v',keys);
 const m2={compass:5};hdgMeta(m2,{lastModified:NOW});ok('D12 a second shot without a press and no fresh sample gets no hd and keeps its compass',m2.hd===undefined&&m2.compass===5);
 reset();NOW+=5000;feed(5,260,90,0,5,0);hdgSnap();const m3={compass:1},s0=NOW;hdgMeta(m3,{lastModified:s0-6000});
 ok('D13 a file time before the press (clock) gives no lag but keeps hd',m3.hd&&m3.hd.lag===undefined);
 reset();NOW+=5000;feed(5,260,90,0,5,0);hdgSnap();const m4={compass:1};hdgMeta(m4,{lastModified:NOW+4000*1000});
 ok('D14 a lag over an hour gives no lag',m4.hd&&m4.hd.lag===undefined);
 reset();NOW+=5000;feed(5,260,90,0,5,0);hdgSnap();const m5={compass:1};hdgMeta(m5,{lastModified:NOW-1000});
 ok('D15 a file a second before the press clock-wise counts as lag 0',m5.hd&&m5.hd.lag===0);
 reset();NOW+=5000;feed(5,260,90,0,5,0);NOW+=3000;hdgSnap();NOW+=10;const m6={compass:9};hdgMeta(m6,{lastModified:NOW});
 ok('D16 a press with no fresh sample stores nothing, and a later shot cannot borrow one',m6.hd===undefined&&m6.compass===9);
 reset();NOW+=5000;feed(5,260,90,0,5,0);hdgSnap();feed(5,0,90,0,5,0);const m7={compass:1};hdgMeta(m7,null);
 ok('D17 the reading is the one at the press, not a later one',m7.hd&&angd(m7.hd.m,100)<0.2&&m7.hd.lag===undefined,JSON.stringify(m7.hd));
 reset();NOW+=5000;feed(5,260,90,0,5,0);ok('D18 hdgShot returns the number and a retake shot reads again',hdgShot(0)>99.9&&hdgShot(0)<100.1);
 /* bounds of what the page sends */
 reset();NOW+=5000;const wild=[[0,0,0],[359.9,-180,90],[10,180,-90],[123,45,45],[300,-90,0],[5,89.5,2]];
 let bounds=true,why='';for(const w of wild){reset();NOW+=5000;feed(6,w[0],w[1],w[2],5,0.3);const x=hdgTake();
  if(!(x&&x.m>=0&&x.m<360&&x.e>=-90&&x.e<=90&&x.sp>=0&&x.sp<=180&&x.ac>=5&&x.ac<=90&&x.n>=1&&x.n<=32&&(x.k==='c'||x.k==='u'||x.k==='t'))){bounds=false;why=JSON.stringify([w,x])}}
 ok('D19 whatever the angles, the reading is inside the bounds the office accepts',bounds,why);
 reset();NOW+=5000;feed(6,100,89,0,5,0);let near=hdgTake();ok('D20 a steep tilt widens the accuracy only inside 5-90',near&&near.ac>=5&&near.ac<=90)}

/* E. an iPhone: alpha is relative, webkitCompassHeading is the only north */
{reset();NOW+=5000;const top=hdgAz(60,10,0,null).top;
 for(let i=0;i<4;i++){hdgOn(ev('deviceorientation',60,10,0,{webkitCompassHeading:(top+25)%360,webkitCompassAccuracy:12}));NOW+=10}
 ok('E1 the offset to north is learnt while the phone is not steep',HDG.off!==null&&angd(HDG.off,25)<1e-6,HDG.off);
 for(let i=0;i<4;i++){hdgOn(ev('deviceorientation',60,90,0,{webkitCompassHeading:123,webkitCompassAccuracy:12}));NOW+=10}
 const t=hdgTake();ok('E2 upright: the camera azimuth plus the offset (300+25=325), source i, ia 12, accuracy from 12',t&&t.src==='i'&&t.k==='c'&&angd(t.m,325)<1e-6&&t.ia===12&&t.ac>=12&&t.n===4,JSON.stringify(t));
 reset();NOW+=5000;for(let i=0;i<4;i++){hdgOn(ev('deviceorientation',60,90,0,{webkitCompassHeading:123}));NOW+=10}
 const u=hdgTake();ok('E3 no offset known yet: the compass heading itself, method t, source i',u&&u.src==='i'&&u.k==='t'&&angd(u.m,123)<1e-6&&u.ia===undefined,JSON.stringify(u));
 reset();NOW+=5000;for(let i=0;i<4;i++){hdgOn(ev('deviceorientation',60,10,0,{webkitCompassHeading:200,webkitCompassAccuracy:-1}));NOW+=10}
 const w=hdgTake();ok('E4 an iPhone that reports no accuracy (-1) gets a wide one (>=30), and no ia field',w&&w.ac>=30&&w.ia===undefined,JSON.stringify(w));
 reset();NOW+=5000;for(let i=0;i<4;i++){hdgOn(ev('deviceorientation',60,10,0,{webkitCompassHeading:(top+25)%360}));NOW+=10}
 NOW+=130000;hdgOn(ev('deviceorientation',60,90,0,{webkitCompassHeading:123}));
 const v=hdgTake();ok('E5 an offset older than two minutes is not used',v&&v.k==='t'&&angd(v.m,123)<1e-6,JSON.stringify(v));
 reset();hdgOn(ev('deviceorientation',60,10,0,{webkitCompassHeading:NaN}));hdgOn(ev('deviceorientation',60,10,0,{webkitCompassHeading:'90'}));
 ok('E6 a compass heading that is no number is no sample',HDG.ring.length===0)}

/* F. the live arrow */
{reset();NOW+=5000;feed(5,260,90,0,5,0);let h=hdgShow(10);ok('F1 hdgShow returns the camera direction while samples are fresh',h>99.9&&h<100.1&&typeof h==='number',h);
 NOW+=2500;h=hdgShow(10);ok('F2 with no fresh sample the arrow keeps what the page had',h===10);
 reset();NOW+=5000;feed(5,30,0,0,5,0);h=hdgShow(10);ok('F3 flat: the top edge, 360-30',angd(h,330)<1e-6&&HDG.live==='t',h);
 reset();NOW+=5000;feed(5,260,90,0,5,0);hdgShow(0);let p=pose(100,47,0);feed(5,p[0],p[1],p[2],5,0);hdgShow(0);
 ok('F4 47 degrees up: the arrow keeps method c (memory), the stored value does not',HDG.live==='c'&&hdgTake().k==='u',HDG.live)}
console.log(JSON.stringify(OUT));
"""

if not node:
    print("SKIP node is not installed: the module's functions are not run")
else:
    tmp = tempfile.mkdtemp(prefix="biruni_hdg_node_")
    try:
        path = os.path.join(tmp, "hdg.js")
        with open(path, "w", encoding="utf-8") as f:
            f.write(STUB + page_heading.JS + NODE_TEST)
        r = subprocess.run([node, path], capture_output=True, text=True, timeout=120)
        check(r.returncode == 0, f"the module and its test run in node {r.stderr[:300]}")
        rows = []
        try:
            rows = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, f"node printed the results {r.stdout[-200:]}")
        for name, good, detail in rows:
            check(good, f"{name}" + ("" if good else f"  [{detail[:200]}]"))
        check(len(rows) >= 50, f"{len(rows)} node checks ran")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

# ---- 3. the real page ------------------------------------------------------------------------------------------------
print("=== Camera direction: the real page (QWebEngine) ===", flush=True)
work = tempfile.mkdtemp(prefix="biruni_phone_heading_")
metas = []
try:
    key = bridge.new_key()
    sk_b64, pin = bridge.identity(key)
    hk = handover.HandoverKey(os.path.join(work, "cert1"))

    bridge.RELAYS = ()
    bridge.LEGACY_RELAYS = ()
    bridge.MQTT = ()
    bridge.LEGACY_MQTT = ()
    bridge.NTFY = ""
    bridge.OWN = ""

    raw_page = bridge.phone_page(server.all_phone_texts())
    csp_page = bridge.with_csp(raw_page, connect=(drive_page.API,), frames=(drive_page.HELPER,))
    check("function hdgAz(" in raw_page and 'id="hdgNote"' in raw_page and "/*MOD:heading*/" not in raw_page,
          "the composed page carries the module and its note")

    class _OfflineInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            host = info.requestUrl().host().lower()
            if host and host not in ("127.0.0.1", "localhost"):
                info.block(True)

    profile = QWebEngineProfile()
    interceptor = _OfflineInterceptor()
    profile.setUrlRequestInterceptor(interceptor)
    page = QWebEnginePage(profile)
    view = None
    if SHOTS:
        from qgis.PyQt.QtWebEngineWidgets import QWebEngineView
        view = QWebEngineView()
        view.resize(390, 844)
        view.setPage(page)
        view.show()
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    csp_errors, js_errors = [], []

    def _on_console(lv, msg, ln, src):
        print("  js:", msg, ln, flush=True)
        if "Content Security Policy" in msg:
            csp_errors.append(msg)
        if "Uncaught" in msg:
            js_errors.append(msg)

    page.javaScriptConsoleMessage = _on_console

    def load_page(lang):
        link = f"https://photos.biruni-gis.com/p/#k={key}&i={pin}&l={lang}&d=1&pk={hk.public}"
        ready = []
        page.loadFinished.connect(ready.append)
        page.setHtml(csp_page, QUrl(link))
        ok = wait(lambda: bool(ready), 15)
        try:
            page.loadFinished.disconnect(ready.append)
        except Exception:
            pass
        return ok

    def js(code):
        box = []
        page.runJavaScript(code, box.append)
        wait(lambda: bool(box), 10)
        return box[0] if box else None

    def ajs(expr, timeout=20):
        page.runJavaScript(
            "window.__r=undefined;(async()=>{try{window.__r=JSON.stringify(await (%s))}"
            "catch(e){window.__r=JSON.stringify('error '+(e&&e.stack||e))}})()" % expr
        )
        wait(lambda: js("window.__r!==undefined") is True, timeout)
        v = js("window.__r")
        return json.loads(v) if isinstance(v, str) else None

    check(load_page("ar"), "phone page loaded with strict CSP")
    check(js("typeof hdgAz==='function'&&typeof hdgOn==='function'&&typeof hdgSnap==='function'") is True, "the module's functions are in the page")
    check(js("$('hdgNote').previousElementSibling===$('deg').closest('.row')") is True, "the note sits right under the direction row")

    # English texts for the checks below; the Arabic ones are put in later
    en_all = server.phone_texts(lambda s: s)
    js("Object.assign(T,%s)" % json.dumps({k: en_all[k] for k in page_heading.texts(lambda s: s)}))

    ajs(r"""(async()=>{localStorage.clear();window.METAS=[];
     const p0=put;put=async it=>{METAS.push(JSON.parse(JSON.stringify(it.meta)));return p0(it)};
     document.addEventListener('click',e=>{if(e.target&&e.target.id==='file')e.preventDefault()});   /* no file chooser */
     window.fire=(type,a,b,g,extra)=>{const e=new DeviceOrientationEvent(type,{alpha:a,beta:b,gamma:g,absolute:type==='deviceorientationabsolute'});
      if(extra)for(const k in extra)Object.defineProperty(e,k,{value:extra[k]});window.dispatchEvent(e)};
     window.burst=(type,a,b,g,extra,n)=>{for(let i=0;i<(n||10);i++)fire(type,a+(i%2?.4:-.4),b,g,extra)};
     window.shoot=async(lmOff,wait)=>{const c=document.createElement('canvas');c.width=640;c.height=480;const x=c.getContext('2d');
      const G=x.createLinearGradient(0,0,0,480);G.addColorStop(0,'#8fc7e8');G.addColorStop(.55,'#e9dcc0');G.addColorStop(1,'#9c8560');x.fillStyle=G;x.fillRect(0,0,640,480);
      x.fillStyle='#555';x.fillRect(300,120,26,260);
      const b=await new Promise(r=>c.toBlob(r,'image/jpeg',.9));
      requireName=()=>'Ali';pending={fix:{lat:30.0444,lon:31.2357,acc:4,t:Date.now()},at:Date.now(),compass:123,f:{}};
      $('file').click();                                         /* the press: the reading is taken here */
      await new Promise(r=>setTimeout(r,wait||200));            /* the camera app is open for a moment */
      const dt=new DataTransfer();dt.items.add(new File([b],'p.jpg',{type:'image/jpeg',lastModified:Date.now()+(lmOff||0)}));
      Object.defineProperty($('file'),'files',{value:dt.files,configurable:true});
      await $('file').onchange();return METAS[METAS.length-1]};
     return 1})()""")

    def shot(lm=0, wait_ms=200):
        return ajs("shoot(%d,%d)" % (lm, wait_ms))

    def angd(a, b):
        d = (a - b) % 360
        return abs(d - 360) if d > 180 else d

    # no sensor at all: nothing is stored, the old compass value stays
    m = shot()
    check(m and "hd" not in m and m.get("compass") == 123, f"no events: no hd, and meta.compass is what the page had ({m and m.get('compass')})")

    # upright, facing north
    ajs("(()=>{burst('deviceorientationabsolute',0,90,0);return 1})()")
    m = shot(2000)
    hd = m.get("hd") if m else None
    check(hd and hd["k"] == "c" and hd["src"] == "a" and (hd["m"] < 1.0 or hd["m"] > 359.0) and abs(hd["e"]) < 1 and hd["n"] >= 1,
          f"upright facing north: method c, about 0 degrees ({hd})")
    check(hd and m["compass"] == round(hd["m"]) % 360 and m["compass"] in (0, 1, 359), f"meta.compass is the better value ({m and m.get('compass')})")
    check(hd and 1 <= hd.get("lag", -1) <= 4, f"lag is about the time the camera was away ({hd and hd.get('lag')})")
    check(heading.clean_hd(hd) == hd, "the office accepts the record as the page made it, whole")

    ajs("(()=>{burst('deviceorientationabsolute',90,90,0);return 1})()")
    m = shot()
    hd = m.get("hd")
    check(hd and hd["k"] == "c" and angd(hd["m"], 270) < 1.0 and m["compass"] == 270, f"upright, alpha 90: facing west, 270 ({hd and hd['m']})")
    check("lag" in hd and 0 <= hd["lag"] <= 2, f"lag when the file is made at once ({hd.get('lag')})")

    ajs("(()=>{burst('deviceorientationabsolute',30,0,0);return 1})()")
    m = shot()
    hd = m.get("hd")
    check(hd and hd["k"] == "t" and angd(hd["m"], 330) < 1.0 and abs(hd["e"] + 90) < 1, f"flat: method t, the top edge, 360-30 ({hd})")

    ajs("(()=>{burst('deviceorientationabsolute',0,30,0);return 1})()")
    m = shot()
    hd = m.get("hd")
    check(hd and hd["k"] == "u" and angd(hd["m"], 0) < 1.0 and angd(m["compass"], 0) < 1.5 and abs(hd["e"] + 60) < 1,
          f"the camera 60 degrees down: the picture's upper edge, method u ({hd})")

    ajs("(()=>{burst('deviceorientationabsolute',0,0,90);return 1})()")
    m = shot()
    hd = m.get("hd")
    check(hd and hd["k"] == "c" and angd(hd["m"], 270) < 1.0, f"landscape (gamma 90) points west like the upright phone ({hd and hd['m']})")

    # nothing absolute, or too old
    ajs("(()=>{HDG.ring.length=0;burst('deviceorientation',10,90,0);return 1})()")
    m = shot()
    check(m and "hd" not in m, "relative events only: no hd")
    ajs("(()=>{burst('deviceorientationabsolute',10,90,0);return 1})()")
    m = shot(0, 2400)    # no, the reading is taken at the press: this one is fresh even though the camera stays open
    check(m and m.get("hd"), "the reading is the one at the press, even when the camera stays open for 2.4 s")
    ajs("(()=>{burst('deviceorientationabsolute',10,90,0);return 1})()")
    wait(lambda: False, 2.3)
    m = shot()
    check(m and "hd" not in m and m.get("compass") == 123, "samples older than 2 s at the press: no hd")
    ajs("""(()=>{HDG.ring.length=0;fire('deviceorientationabsolute',null,null,null);   /* a real event with no angles */
     for(const a of [NaN,Infinity,'x',undefined])hdgOn({type:'deviceorientationabsolute',absolute:true,alpha:a,beta:90,gamma:0});return 1})()""")
    m = shot()
    check(m and "hd" not in m, "hostile events (NaN, null, text) make no sample")

    # an iPhone: relative alpha, webkitCompassHeading
    ajs("""(()=>{HDG.ring.length=0;HDG.off=null;const top=hdgAz(60,10,0,null).top;
     for(let i=0;i<4;i++)fire('deviceorientation',60,10,0,{webkitCompassHeading:(top+25)%360,webkitCompassAccuracy:12});
     for(let i=0;i<4;i++)fire('deviceorientation',60,90,0,{webkitCompassHeading:123,webkitCompassAccuracy:12});return 1})()""")
    m = shot()
    hd = m.get("hd")
    check(hd and hd["src"] == "i" and hd["k"] == "c" and angd(hd["m"], 325) < 1.0 and hd.get("ia") == 12 and hd["ac"] >= 12,
          f"iPhone upright: camera azimuth plus the learnt offset ({hd})")
    check(heading.clean_hd(hd) == hd, "the office accepts the iPhone record whole")

    # the live arrow and its note
    js("HDG.off=null;HDG.ring.length=0;HDG.noteAt=0;HDG.noteKey=''")
    ajs("(()=>{burst('deviceorientationabsolute',260,90,0);showDir(10);return 1})()")
    deg = js("$('deg').textContent")
    line, keep = js("$('hdgLine').textContent"), js("$('hdgKeep').textContent")
    check(deg == "100°" and js("$('arrow').style.transform") == "rotate(100deg)", f"the arrow shows the camera direction ({deg})")
    check(js("!$('hdgNote').classList.contains('hide')") is True and re.match(r"^Camera direction \u2066100° ±\d+°\u2069$", line or ""), f"the note: {line!r}")
    check("button is pressed" in (keep or ""), f"the note says the direction is read at the button press ({keep!r})")
    js("HDG.ring.length=0;HDG.noteAt=0;HDG.live=null")
    ajs("(()=>{burst('deviceorientationabsolute',30,0,0);showDir(10);return 1})()")
    check((js("$('hdgLine').textContent") or "").startswith("Top of phone \u2066330° ±"), "flat: the note says top of phone")
    js("HDG.ring.length=0;HDG.noteKey='';started=true;hdgTick()")
    check((js("$('hdgLine').textContent") or "").startswith("Direction unknown") and js("$('hdgNote').classList.contains('lost')") is True,
          "no fresh sample while the sensor is known: the figure-of-eight advice")
    check(js("showDir(77);$('deg').textContent") == "77°", "with no fresh sample the page's own value is shown")

    # right-to-left and the Arabic texts
    ar = {k: tables["ar"][v] for k, v in page_heading.texts(lambda s: s).items()}
    js("Object.assign(T,%s)" % json.dumps(ar, ensure_ascii=False))
    js("HDG.ring.length=0;HDG.noteAt=0;HDG.noteKey='';HDG.live=null;started=false")
    ajs("(()=>{burst('deviceorientationabsolute',260,90,0);showDir(10);return 1})()")
    ar_line = js("$('hdgLine').textContent") or ""
    check(js("document.documentElement.dir") == "rtl" and ar_line.startswith("اتجاه الكاميرا") and re.search("\u2066100° ±\\d+°\u2069$", ar_line),
          f"Arabic page: right-to-left, the line in Arabic with its numbers isolated ({ar_line!r})")
    check(js("getComputedStyle($('hdgNote')).direction") == "rtl", "the note follows the page direction")
    if SHOTS and view is not None:
        js("document.querySelectorAll('main>section').forEach(s=>s.classList.toggle('hide',s.id!=='work'));$('bar').classList.remove('hide');$('hdgNote').scrollIntoView({block:'center'})")
        for name, dark in (("rtl_light", 0), ("rtl_dark", 1)):
            js("document.documentElement.style.colorScheme='%s'" % ("dark" if dark else "light"))
            wait(lambda: False, 1.5)
            view.grab().save(os.path.join(SHOTS, f"heading_{name}.png"))

    # the office takes what the page made
    good = [x for x in (ajs("METAS") or []) if x.get("hd")]
    check(len(good) >= 5, f"{len(good)} shots with hd reached the office-side test")
    recs = [server.clean_meta(dict(x, id=x["id"])) for x in good]
    check(all(r.get("hd") == x["hd"] and r["compass"] == x["compass"] and r.get("az_true") is not None for r, x in zip(recs, good)),
          "clean_meta keeps hd and gives az_true to every one")
    r0 = recs[0]
    check(r0["az_method"] == "camera" and abs(((r0["az_true"] - r0["az_mag"] - r0["az_decl"]) + 180) % 360 - 180) < 0.06
          and 3.5 < r0["az_decl"] < 6.0 and r0["az_model"] == "WMM2025",
          f"true = magnetic + declination at Cairo ({r0.get('az_mag')}, {r0.get('az_decl')}, {r0.get('az_true')})")
    hostile = [dict(good[0]["hd"], m=361), dict(good[0]["hd"], k="x"), dict(good[0]["hd"], n=0), "x", [], {"v": 1}]
    check(all("hd" not in server.clean_meta(dict(good[0], hd=h)) and "az_true" not in server.clean_meta(dict(good[0], hd=h)) for h in hostile),
          "an over-bound or malformed hd is dropped whole, with no az_* fields")
    check(not csp_errors, f"no policy violation ({csp_errors[:2]})")
    check(not js_errors, f"no uncaught error ({js_errors[:2]})")
finally:
    shutil.rmtree(work, ignore_errors=True)

# ---- 4. nothing else was touched --------------------------------------------------------------------------------------
print("ALL PASS" if not failures else f"{len(failures)} FAILED", flush=True)
for f in failures:
    print(" -", f)
os._exit(1 if failures else 0)
