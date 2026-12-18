"""Phone page module: the direction the camera pointed at when a photo was taken.

The old value is the direction of the phone's top edge, which is wrong whenever the phone stands upright to take a
picture (the usual way) and flips by 180 degrees when it leans back past vertical. This module works from the whole
orientation (the three angles of the W3C orientation event, turned into the matrix of the phone's axes) instead:
- method c, the camera's axis (the back of the phone), while it is within 45 degrees of the horizon;
- otherwise the picture's upper edge, method u (the edge of the phone that is highest, or its opposite when the camera
  points up); this equals the camera's azimuth for a level picture and loses nothing when the axis is nearly vertical;
- with the phone lying flat (every edge within 15 degrees of the horizon) the top edge, method t, as before.
The error of an azimuth grows as 1 / cos(elevation of the vector it is taken from); at 45 degrees both candidates are
at most 1.414, which is why the switch is there. The live arrow keeps its method until the angle passes the switch by
3 degrees, so it does not flicker; the value stored with a photo uses no such memory.

Only absolute samples count: an Android "deviceorientationabsolute" event, or an iPhone event with webkitCompassHeading
(its alpha is relative, so the page learns the offset between the two when the phone is not steep, see HDG_IOS_CAM).
The direction is read when the shutter button is pressed, not at the exposure: a page that is in the background gets no
sensor events, so the phone cannot read it later. `lag` (seconds from the press to the file's time) is stored with it.
The office adds the declination (heading.py) and works out the true direction.

Hooks called from server.py, each guarded:
- hdgShow(h): the angle the on-screen arrow shows for the top-edge heading h; returns a number (h when unchanged).
- hdgShot(fallback): the heading to use for this shot (degrees), or the fallback when there is no fresh sample.
- hdgMeta(meta, file): adds `hd` to the photo's meta, and sets meta.compass to the better value; `file` is the camera's file.
"""

CSS = (
    ".hdgNote{margin-top:6px;font-size:13px;line-height:1.5;color:var(--dim)}"
    ".hdgNote .hdgLine{font-weight:600;color:var(--text)}"
    ".hdgNote.lost .hdgLine{color:var(--poor)}"
)

HTML = '<div class="hdgNote hide" id="hdgNote" role="status"><div class="hdgLine" id="hdgLine"></div><div id="hdgKeep"></div></div>'

JS = r"""/* ---- camera direction (see page_heading.py) ---- */
const HDG_IOS_CAM=true;   /* false: an iPhone keeps the compass API's own heading, method t (if a real iPhone disproves the offset) */
const HDG_IN=45,HDG_BAND=3,HDG_FLAT=15,HDG_MAX=32,HDG_WIN=500,HDG_OLD=2000,HDG_R=Math.PI/180;
const HDG={ring:[],snap:null,live:null,off:null,offAt:0,ox:0,oy:0,any:false,noteAt:0,noteKey:''};
function hdgNorm(x){x%=360;if(x<0)x+=360;return x>=360?0:x}   /* a tiny negative must not come out as 360 */
/* the azimuths and the method for the angles (degrees) of one orientation event. prev is the method in use a moment ago
   (live arrow only): the switch moves 3 degrees away from it. Returns {m, az, p, cam, top, edge, e, pitch}:
   m c|u|t; az the azimuth of the chosen axis; p its tilt in degrees (for the accuracy); cam the camera axis azimuth; top the
   top edge azimuth; edge the picture's upper-edge azimuth (null while that edge is nearly vertical); e the camera
   elevation; pitch the top edge's elevation. Axes: East, North, Up. */
function hdgAz(a,b,g,prev){const r=HDG_R,sa=Math.sin(a*r),ca=Math.cos(a*r),sb=Math.sin(b*r),cb=Math.cos(b*r),sg=Math.sin(g*r),cg=Math.cos(g*r),
 cl=v=>Math.max(-1,Math.min(1,v)),neg=v=>[-v[0],-v[1],-v[2]],az=v=>hdgNorm(Math.atan2(v[0],v[1])/r),
 cam=[-(ca*sg+sa*sb*cg),-sa*sg+ca*sb*cg,-cb*cg],top=[-cb*sa,ca*cb,sb],rt=[ca*cg-sa*sb*sg,cg*sa+ca*sb*sg,-cb*sg],
 e=Math.asin(cl(cam[2]))/r,ae=Math.abs(e),pitch=Math.asin(cl(top[2]))/r;
 let u=top;for(const v of [neg(top),rt,neg(rt)])if(v[2]>u[2])u=v;   /* the edge that is highest: the picture's upper edge */
 const up=cl(u[2]),edge=Math.hypot(u[0],u[1])>0.1?az(e<0?u:neg(u)):null,
  o={cam:az(cam),top:az(top),edge:edge,e:e,pitch:pitch};
 /* the camera method holds up to 45 degrees; once in use it holds up to 48, and once left it returns below 42 */
 if(prev==='c'?ae<=HDG_IN+HDG_BAND:prev?ae<HDG_IN-HDG_BAND:ae<=HDG_IN){o.m='c';o.az=o.cam;o.p=ae;return o}
 const fl=prev==='t'?up<Math.sin((HDG_FLAT+HDG_BAND)*r):prev==='u'?up<Math.sin((HDG_FLAT-HDG_BAND)*r):up<Math.sin(HDG_FLAT*r);
 if(fl){o.m='t';o.az=o.top;o.p=Math.abs(pitch)}else{o.m='u';o.az=edge==null?o.cam:edge;o.p=Math.asin(up)/r}
 return o}
/* the heading (magnetic, degrees) of one stored sample: {h, m, e, p, src, ia} */
function hdgRead(s,prev){const r=hdgAz(s.a,s.b,s.g,prev);
 if(s.off!=null)return{h:hdgNorm(r.az+s.off),m:r.m,e:r.e,p:r.p,src:'i',ia:s.ia};
 if(s.ch!=null)return{h:hdgNorm(s.ch),m:'t',e:r.e,p:Math.abs(r.pitch),src:'i',ia:s.ia};
 return{h:r.az,m:r.m,e:r.e,p:r.p,src:'a',ia:null}}
function hdgOn(ev){try{HDG.any=true;
 const ch=typeof ev.webkitCompassHeading==='number'&&isFinite(ev.webkitCompassHeading)?ev.webkitCompassHeading:null,
  abs=ev.type==='deviceorientationabsolute'||ev.absolute===true;
 if(ch==null&&!abs)return;   /* a relative sample has no north */
 const a=ev.alpha,b=ev.beta,g=ev.gamma;if(typeof a!=='number'||typeof b!=='number'||typeof g!=='number'||!isFinite(a+b+g))return;
 const now=Date.now(),s={t:now,a:a,b:b,g:g,ch:null,off:null,ia:null};
 if(ch!=null&&!abs){s.ch=ch;if(typeof ev.webkitCompassAccuracy==='number'&&isFinite(ev.webkitCompassAccuracy))s.ia=ev.webkitCompassAccuracy;
  if(HDG_IOS_CAM){const r=hdgAz(a,b,g,null);   /* alpha is relative on an iPhone: the offset to north is learnt while the top edge is well defined */
   if(Math.abs(r.pitch)<=50){const o=hdgNorm(ch-r.top)*HDG_R;
    if(HDG.off==null||now-HDG.offAt>120000){HDG.ox=Math.cos(o);HDG.oy=Math.sin(o)}else{HDG.ox=.8*HDG.ox+.2*Math.cos(o);HDG.oy=.8*HDG.oy+.2*Math.sin(o)}
    HDG.off=hdgNorm(Math.atan2(HDG.oy,HDG.ox)/HDG_R);HDG.offAt=now}
   if(HDG.off!=null&&now-HDG.offAt<=120000)s.off=HDG.off}}
 HDG.ring.push(s);if(HDG.ring.length>HDG_MAX)HDG.ring.shift()}catch(e){}}
/* the reading at this moment: the circular mean over the samples of the last 500 ms that share the newest one's method
   (or the newest alone when it is up to 2 s old), with its spread and accuracy; null when there is no fresh sample */
function hdgTake(now){now=now||Date.now();const R=HDG.ring;if(!R.length)return null;const last=R[R.length-1];if(now-last.t>HDG_OLD)return null;
 let L=R.filter(s=>now-s.t<=HDG_WIN);if(!L.length)L=[last];
 const rd=L.map(s=>hdgRead(s,null)),m=rd[rd.length-1].m,k=rd.filter(x=>x.m===m);
 let sx=0,sy=0,se=0,spt=0,ia=-1;
 k.forEach(x=>{sx+=Math.cos(x.h*HDG_R);sy+=Math.sin(x.h*HDG_R);se+=x.e;spt+=x.p;if(x.ia!=null&&x.ia>ia)ia=x.ia});
 const n=k.length,res=Math.hypot(sx,sy)/n,sp=res>=1?0:res<1e-6?180:Math.sqrt(-2*Math.log(res))/HDG_R,
  src=k[k.length-1].src,tilt=Math.min(89,spt/n),bb=src==='i'?(ia<0&&k.some(x=>x.ia!=null&&x.ia<0)?30:Math.max(8,ia)):8,
  ac=Math.min(90,Math.max(5,Math.sqrt(bb*bb+sp*sp+Math.pow(3*Math.tan(tilt*HDG_R),2)))),
  r1=v=>Math.round(v*10)/10;
 let mean=r1(hdgNorm(Math.atan2(sy,sx)/HDG_R));if(mean>=360)mean=0;
 const out={m:mean,k:m,src:src,e:Math.max(-90,Math.min(90,r1(se/n))),sp:Math.min(180,r1(sp)),ac:r1(ac),n:n};
 if(ia>=0&&ia<=180)out.ia=r1(ia);
 return out}
/* the camera is about to open: take the reading now (a capture-phase click on the file input covers every way to the camera) */
function hdgSnap(){const s=hdgTake();if(s)s.at=Date.now();HDG.snap=s||false}
function hdgCur(){let s=HDG.snap;if(s===null||s===undefined){s=hdgTake();if(s)s.at=Date.now();HDG.snap=s||false}return s||null}
function hdgShot(fallback){const s=hdgCur();return s?s.m:fallback}
function hdgMeta(meta,file){const s=hdgCur();HDG.snap=null;if(!s)return;
 const hd={v:1,m:s.m,k:s.k,src:s.src,e:s.e,sp:s.sp,ac:s.ac,n:s.n};if(s.ia!=null)hd.ia=s.ia;
 if(file&&typeof file.lastModified==='number'&&isFinite(file.lastModified)){let lag=Math.round((file.lastModified-s.at)/1000);
  if(lag<0&&lag>=-2)lag=0;if(lag>=0&&lag<=3600)hd.lag=lag}   /* the press to the file: the picture is taken later than it is read */
 meta.hd=hd;meta.compass=Math.round(s.m)%360}
/* the arrow shows the camera direction while a fresh sample exists, otherwise what the page had */
function hdgShow(h){const R=HDG.ring,s=R.length?R[R.length-1]:null,now=Date.now();
 if(!s||now-s.t>HDG_OLD){hdgDraw(null);return h}
 const r=hdgRead(s,HDG.live);HDG.live=r.m;
 if(now-HDG.noteAt>400){HDG.noteAt=now;const tk=hdgTake(now);hdgDraw(tk?{h:r.h,m:r.m,ac:tk.ac}:null)}
 return r.h}
function hdgDraw(i){const n=$('hdgNote');if(!n)return;
 const none=!i&&!(HDG.any&&typeof started!=='undefined'&&started);
 let key,line='',keep='';
 if(none)key='';
 else if(!i){key='L';line=T.hdgLost||'Direction unknown. Move the phone in a figure of eight.'}
 else{const iso=s=>'\u2066'+s+'\u2069',d=String(Math.round(i.h)%360),a=String(Math.round(i.ac));key=i.m==='t'?'T':'C';
  /* the sign and the degree mark travel inside the isolate with their number, or a right-to-left line moves them to the wrong side */
  line=(i.m==='t'?(T.hdgTop||'Top of phone {d}° ±{a}°'):(T.hdgCam||'Camera direction {d}° ±{a}°'))
   .replace('{d}° ±{a}°',iso(d+'° ±'+a+'°')).replace('{d}°',iso(d+'°')).replace('±{a}°',iso('±'+a+'°')).replace('{d}',iso(d)).replace('{a}',iso(a));
  keep=T.hdgKeep||'The direction is read when the button is pressed. Keep the phone pointed at the subject until the picture is taken.'}
 const k2=key+'|'+line+'|'+keep;if(k2===HDG.noteKey)return;HDG.noteKey=k2;
 n.classList.toggle('hide',none);n.classList.toggle('lost',key==='L');$('hdgLine').textContent=line;$('hdgKeep').textContent=keep}
function hdgTick(){try{const R=HDG.ring,s=R.length?R[R.length-1]:null;if(!s||Date.now()-s.t>4000)hdgDraw(null)}catch(e){}}
(function(){const n=$('hdgNote'),d=$('deg'),row=d&&d.closest?d.closest('.row'):null;
 if(n&&row&&row.parentNode)row.parentNode.insertBefore(n,row.nextSibling);
 if($('file'))$('file').addEventListener('click',hdgSnap,true);
 window.addEventListener('deviceorientationabsolute',hdgOn);window.addEventListener('deviceorientation',hdgOn);
 setInterval(hdgTick,2000)})();
"""


def texts(tr):
    return {
        "hdgCam": tr("Camera direction {d}° ±{a}°"),
        "hdgTop": tr("Top of phone {d}° ±{a}°"),
        "hdgLost": tr("Direction unknown. Move the phone in a figure of eight."),
        "hdgKeep": tr("The direction is read when the button is pressed. "
                      "Keep the phone pointed at the subject until the picture is taken."),
    }
