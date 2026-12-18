"""Phone page module: the picture-quality check right after the camera returns.

What it does: the picture the camera gave is shrunk to a grey copy of at most 512 px on the long side, five numbers are
measured on it, and one verdict comes out. The picture is never thrown away by the check. The surveyor is asked only when
the lens looks covered; every other verdict stores the picture at once and, for blurred / dark / bright, shows a bar with
Retake and Keep for a few seconds (a retake is another picture, the first stays).

Numbers (pqMetrics): s = variance of the 3x3 Laplacian divided by the variance of the grey picture (so it does not move
with contrast), d = share of pixels that are Canny edges (3x3 Sobel, L1 magnitude, non-maximum suppression, hysteresis
50 / 150), m = mean, p = 99th percentile, c = share of pixels at 253 or more. Verdict order (pqVerdict): cov, dark,
bright, flat, blur, soft, ok. The sharpness threshold T is 0.05 until the surveyor does the sharpness check for this phone
(five pictures of printed text), then 0.35 x the median of the five, kept between 0.02 and 0.15.

Why the numbers can only be trusted as measured here: the browser's downscale filter alone moves s by a large factor, so
every threshold is a number measured through pqGray, the same createImageBitmap / canvas drawImage path that ships, and a
different path or a different phone needs the calibration.

Known limits (so nobody trusts it for more than it does):
- Noise on a smooth scene can pass as sharp: grain makes the Laplacian large even where there is nothing in focus.
- Blur in one direction only (a shake along one axis) can still read as sharp: the edges across the shake stay sharp.
- A plain wall, the sky or a night scene has too little detail to judge: it reads as `flat` or `dark` and is stored
  silently or with the bar, never as a proof of focus.
- A picture that cannot be decoded, or that takes longer than two seconds to measure, gets no verdict at all.

Contract with the capture handler (page seams from package P0, all calls guarded):
- pqGate(blob): awaited before the photo's meta is built. Returns null (no verdict), or {pq, hint, retake}: `pq` the
  record for meta.pq, `hint` a short text for the "kept" toast, `retake` true when the surveyor tapped Retake on the
  covered-lens sheet and the camera was started again with shotAgain(); the handler then stores nothing.
- pqAfter(it, pg, base): called once the item is stored with the same `pg`; `base` is the shot's pending object, which
  shotAgain(base) needs when the surveyor taps Retake after the item is stored.
"""

CSS = (
    ".pqbar{position:fixed;inset-inline:12px;bottom:calc(176px + env(safe-area-inset-bottom));z-index:9;max-width:520px;"
    "margin:0 auto;display:flex;align-items:center;flex-wrap:wrap;gap:10px;padding:10px 12px;border-radius:16px;"
    "background:var(--card);border:1px solid var(--line);border-inline-start:4px solid var(--fair);box-shadow:var(--shadow);"
    "font-size:14px;line-height:1.4}"
    ".pqbar>span{flex:1 1 180px;min-width:0;font-weight:600}"
    ".pqbtn,.panel .pqbtn{display:inline-flex;align-items:center;justify-content:center;width:auto;min-height:46px;"
    "padding:8px 18px;border:1px solid var(--accent);border-radius:13px;background:transparent;color:var(--accent);"
    "font-size:16px;font-weight:600;text-align:center}"
    ".pqbtn.main,.panel .pqbtn.main{background:var(--accent);color:var(--ink)}"
    "#pqSheet{z-index:12}"   # above the other sheets: a covered lens must not wait behind the Drive sheet
    ".pqmsg{margin:6px 12px 16px;font-size:16px;line-height:1.55;color:var(--text)}"
    ".pqacts{display:flex;gap:10px;margin:0 12px}"
    ".pqacts .pqbtn{flex:1}"
    ".pqcal{margin-top:12px;padding-top:10px;border-top:1px solid var(--line)}"
    ".pqnote{margin-top:8px;font-size:13px;line-height:1.5;color:var(--dim)}"
)

HTML = (
    '<div class="pqbar hide" id="pqBar" role="status"><span id="pqMsg"></span>'
    '<button class="pqbtn main" id="pqRetake" type="button"></button>'
    '<button class="pqbtn" id="pqKeep" type="button"></button></div>'
    '<div class="sheet hide" id="pqSheet" role="dialog" aria-modal="true"><div class="panel"><div class="grab"></div>'
    '<p class="pqmsg" id="pqSheetMsg"></p><div class="pqacts">'
    '<button class="pqbtn main" id="pqSheetRe" type="button"></button>'
    '<button class="pqbtn" id="pqSheetKeep" type="button"></button></div></div></div>'
    '<div class="pqcal" id="pqCal"><button class="ghost" id="pqCalBtn" type="button"></button>'
    '<div class="pqnote hide" id="pqCalNote" role="status"></div>'
    '<input id="pqCalFile" type="file" accept="image/*" capture="environment" class="hide"></div>'
)

JS = r"""/* ---- picture quality (see page_quality.py) ---- */
const PQ={th:0.05,cal:0,SIDE:1024,MS:2000,re:0,reAt:0,base:null,barT:0,cals:null,low:false};
(function(){try{const c=JSON.parse(kept('biruni-pq-cal')||'null');
 if(c&&typeof c.T==='number'&&isFinite(c.T)&&c.T>=0.02&&c.T<=0.15){PQ.th=c.T;PQ.cal=1}}catch(e){}})();
function pqR(v,n){const k=Math.pow(10,n);return Math.round(v*k)/k}
function pqWithin(p,ms){let t=0;return Promise.race([Promise.resolve(p).catch(()=>null),
 new Promise(r=>{t=setTimeout(()=>r(null),ms)})]).then(v=>{clearTimeout(t);return v})}
/* the JPEG's own size, read from its first block of header bytes: lets the browser decode straight to the small size */
async function pqSize(blob){try{const u=new Uint8Array(await blob.slice(0,262144).arrayBuffer());
 if(u[0]!==0xff||u[1]!==0xd8)return null;let i=2;
 while(i+9<u.length&&u[i]===0xff){const m=u[i+1];
  if(m>=0xc0&&m<=0xcf&&m!==0xc4&&m!==0xc8&&m!==0xcc){const h=(u[i+5]<<8)|u[i+6],w=(u[i+7]<<8)|u[i+8];return w>0&&h>0?[w,h]:null}
  if(m===0xd9||m===0xda)return null;i+=2+((u[i+2]<<8)|u[i+3])}}catch(e){}return null}
/* a drawable copy of the picture ({src,w,h,done}), or null when it cannot be decoded */
async function pqDraw(blob){
 if(typeof createImageBitmap==='function'){
  try{const sz=await pqSize(blob);let bm=null;
   if(sz&&Math.max(sz[0],sz[1])>PQ.SIDE){const k=PQ.SIDE/Math.max(sz[0],sz[1]);
    try{bm=await createImageBitmap(blob,{imageOrientation:'none',resizeWidth:Math.max(1,Math.round(sz[0]*k)),
     resizeHeight:Math.max(1,Math.round(sz[1]*k)),resizeQuality:'high'})}catch(e){bm=null}}
   if(!bm)bm=await createImageBitmap(blob);
   return {src:bm,w:bm.width,h:bm.height,done:()=>{try{bm.close()}catch(e){}}}}catch(e){}}
 return await new Promise(res=>{let u='';try{u=URL.createObjectURL(blob)}catch(e){res(null);return}
  const im=new Image();im.onload=()=>res({src:im,w:im.naturalWidth,h:im.naturalHeight,done:()=>URL.revokeObjectURL(u)});
  im.onerror=()=>{URL.revokeObjectURL(u);res(null)};im.src=u})}
/* the grey copy: at most 1024 px on the long side through canvas drawImage, then every 2x2 averaged (so 512 at most);
   grey = 0.299 R + 0.587 G + 0.114 B on the encoded values. null when the picture is unreadable or too small to judge */
async function pqGray(blob){const d=await pqDraw(blob);if(!d)return null;
 try{const W=d.w,H=d.h;if(!(W>0&&H>0))return null;const k=Math.min(1,PQ.SIDE/Math.max(W,H));
  let w=Math.max(2,Math.round(W*k)),h=Math.max(2,Math.round(H*k));w-=w%2;h-=h%2;if(Math.min(w,h)<32)return null;
  const c=document.createElement('canvas');c.width=w;c.height=h;
  const g=c.getContext('2d',{willReadFrequently:true});if(!g)return null;
  g.imageSmoothingEnabled=true;g.imageSmoothingQuality='high';g.drawImage(d.src,0,0,w,h);
  const px=g.getImageData(0,0,w,h).data;c.width=c.height=0;
  const gw=w>>1,gh=h>>1,out=new Float32Array(gw*gh);
  for(let y=0;y<gh;y++)for(let x=0;x<gw;x++){let a=0;
   for(let dy=0;dy<2;dy++)for(let dx=0;dx<2;dx++){const i=((2*y+dy)*w+2*x+dx)*4;a+=0.299*px[i]+0.587*px[i+1]+0.114*px[i+2]}
   out[y*gw+x]=a/4}
  return {g:out,w:gw,h:gh}}catch(e){return null}finally{d.done()}}
/* the five numbers of a grey picture (pure: no page, no canvas). g holds w*h values 0-255, row by row */
function pqMetrics(g,w,h){if(!g||!(w>=5)||!(h>=5)||g.length<w*h)return null;
 const n=w*h;let sm=0;for(let i=0;i<n;i++)sm+=g[i];
 const m=sm/n,hist=new Uint32Array(256);let sv=0,cl=0;
 for(let i=0;i<n;i++){const v=g[i],e=v-m;sv+=e*e;if(v>=253)cl++;hist[v<=0?0:v>=255?255:Math.floor(v+0.5)]++}
 const vr=sv/n,need=Math.ceil(0.99*n);let acc=0,p=255;
 for(let k=0;k<256;k++){acc+=hist[k];if(acc>=need){p=k;break}}
 let ls=0,ls2=0;const cnt=(w-2)*(h-2);
 for(let y=1;y<h-1;y++)for(let x=1;x<w-1;x++){const i=y*w+x,L=g[i-w]+g[i+w]+g[i-1]+g[i+1]-4*g[i];ls+=L;ls2+=L*L}
 const lm=ls/cnt,s=vr>1e-9?Math.max(0,ls2/cnt-lm*lm)/vr:0;
 /* edges: Sobel with the L1 magnitude, thinned along the gradient, kept when above 150 or above 50 and joined to one */
 const mag=new Float64Array(n),dir=new Uint8Array(n);
 for(let y=1;y<h-1;y++)for(let x=1;x<w-1;x++){const i=y*w+x,
  a=g[i-w-1],b=g[i-w],c=g[i-w+1],d=g[i-1],f=g[i+1],e=g[i+w-1],q=g[i+w],r=g[i+w+1],
  gx=(c+2*f+r)-(a+2*d+e),gy=(e+2*q+r)-(a+2*b+c),ax=Math.abs(gx),ay=Math.abs(gy);
  mag[i]=ax+ay;dir[i]=ay<=ax*0.41421356237?0:ay>=ax*2.41421356237?1:(gx*gy>0?2:3)}
 const st=new Uint8Array(n),stack=new Int32Array(n);let sp=0;
 for(let y=2;y<h-2;y++)for(let x=2;x<w-2;x++){const i=y*w+x,mg=mag[i];if(!(mg>50))continue;
  const t=dir[i],a1=t===0?i-1:t===1?i-w:t===2?i-w-1:i-w+1,a2=t===0?i+1:t===1?i+w:t===2?i+w+1:i+w-1;
  if(mg>mag[a1]&&mg>=mag[a2]){if(mg>150){st[i]=2;stack[sp++]=i}else st[i]=1}}
 while(sp>0){const i=stack[--sp];
  for(const j of [i-w-1,i-w,i-w+1,i-1,i+1,i+w-1,i+w,i+w+1])if(st[j]===1){st[j]=2;stack[sp++]=j}}
 let ed=0;for(let i=0;i<n;i++)if(st[i]===2)ed++;
 return {s:s,d:ed/n,m:m,p:p,c:cl/n}}
/* the verdict, first rule that fits; th is the sharpness threshold */
function pqVerdict(mt,th){if(!mt)return '';
 if(mt.m<25&&mt.p<60&&mt.d<0.01)return 'cov';
 if(mt.m<45||mt.p<90)return 'dark';
 if(mt.c>0.30)return 'bright';
 if(mt.d<0.05)return 'flat';
 if(mt.s<th)return 'blur';
 if(mt.s<2*th)return 'soft';
 return 'ok'}
async function pqMeasure(blob){const gr=await pqGray(blob);return gr?pqMetrics(gr.g,gr.w,gr.h):null}
function pqRe(){return Date.now()-PQ.reAt<120000?Math.min(9,PQ.re):0}
function pqLabels(){const set=(id,t)=>{const e=$(id);if(e)e.textContent=t};
 set('pqRetake',T.pqRetake||'Retake');set('pqKeep',T.pqKeep||'Keep');
 set('pqSheetRe',T.pqRetake||'Retake');set('pqSheetKeep',T.pqKeepAny||'Keep anyway')}
function pqBarHide(){clearTimeout(PQ.barT);const b=$('pqBar');if(b)b.classList.add('hide')}
function pqBarShow(r,base){const b=$('pqBar');if(!b)return;pqLabels();PQ.base=base||null;
 $('pqMsg').textContent=r==='blur'?(T.pqBlur||'The picture looks blurred. Hold the phone steady and retake.'):
  r==='dark'?(T.pqDark||'The picture is too dark. Use more light or the flash and retake.'):
  (T.pqBright||'The picture is too bright. Turn away from the light and retake.');
 b.classList.remove('hide');clearTimeout(PQ.barT);PQ.barT=setTimeout(pqBarHide,8000)}
/* Retake: another picture for the same shot. Runs inside the surveyor's tap (the camera opens only from one). */
function pqRetakeTap(base){let ok=false;
 try{ok=typeof shotAgain==='function'&&!!shotAgain(base||undefined)}catch(e){ok=false}
 if(ok){PQ.re=Math.min(9,pqRe()+1);PQ.reAt=Date.now()}return ok}
/* the covered-lens sheet: resolves 'retake' or 'keep'. No timer; a page that goes to the background keeps the picture. */
function pqAskCovered(){return new Promise(res=>{const s=$('pqSheet');if(!s){res('keep');return}
 let done=false;
 const fin=v=>{if(done)return;done=true;s.classList.add('hide');document.removeEventListener('visibilitychange',vis);res(v)};
 const vis=()=>{if(document.visibilityState==='hidden')fin('keep')};
 document.addEventListener('visibilitychange',vis);pqLabels();
 $('pqSheetMsg').textContent=T.pqCov||'The picture is almost black. The lens may be covered. Remove the cover or wipe the lens, then retake.';
 $('pqSheetRe').onclick=()=>fin(pqRetakeTap(null)?'retake':'keep');   /* no position for a new shot: the picture stays */
 $('pqSheetKeep').onclick=()=>fin('keep');
 s.classList.remove('hide');try{$('pqSheetRe').focus()}catch(e){}})}
async function pqGate(blob){pqBarHide();
 let mt=null;try{mt=await pqWithin(pqMeasure(blob),PQ.MS)}catch(e){mt=null}
 if(!mt||![mt.s,mt.d,mt.m,mt.p,mt.c].every(Number.isFinite))return null;   /* no verdict, no delay: the picture goes on */
 const th=PQ.th,r=pqVerdict(mt,th);if(!r)return null;
 const pq={v:1,r:r,s:pqR(Math.min(20,mt.s),3),d:pqR(mt.d,4),m:pqR(mt.m,1),p:pqR(mt.p,1),c:pqR(mt.c,4),
  T:pqR(th,3),cal:PQ.cal,re:pqRe()};
 if(r==='cov'){const k=await pqAskCovered();if(k==='retake')return {retake:true};pq.a='k';return {pq:pq}}
 /* a scene with little detail cannot be told from a heavily blurred picture, so it gets a plain reminder, not a verdict on focus */
 return {pq:pq,hint:r==='soft'?(T.pqSoft||'may be slightly blurred'):r==='flat'?(T.pqFlat||'little detail, check that it is sharp'):''}}
function pqAfter(it,pg,base){PQ.re=0;
 if(pg&&pg.pq&&(pg.pq.r==='blur'||pg.pq.r==='dark'||pg.pq.r==='bright'))pqBarShow(pg.pq.r,base)}
/* the sharpness check for this phone: five pictures of small printed text, only measured, never stored or sent */
function pqCalDraw(){pqLabels();const b=$('pqCalBtn'),n=$('pqCalNote');if(!b||!n)return;
 b.textContent=T.pqCalLbl||'Sharpness check for this phone';let t='';
 if(PQ.cals){const num=(T.pqCalNum||'Picture {i} of 5').replace('{i}',String(PQ.cals.length+1));
  t=(PQ.low?(T.pqCalLow||'This picture has too little detail. Aim at printed text.'):
   (T.pqCalHow||'Take 5 pictures of small printed text from about 40 cm.'))+' '+num}
 else if(PQ.cal)t=T.pqCalDone||'Sharpness check is set for this phone.';
 n.textContent=t;n.classList.toggle('hide',!t)}
function pqCalStart(){if(!PQ.cals)PQ.cals=[];PQ.low=false;pqCalDraw();const f=$('pqCalFile');if(f)f.click()}
async function pqCalAdd(f){if(!f||!PQ.cals)return;let mt=null;
 try{mt=await pqWithin(pqMeasure(f),6000)}catch(e){mt=null}
 if(!mt||!Number.isFinite(mt.s)||mt.d<0.05){PQ.low=true;pqCalDraw();return}
 PQ.low=false;PQ.cals.push(Math.min(20,mt.s));
 if(PQ.cals.length>=5){const v=PQ.cals.slice().sort((a,b)=>a-b),med=v[2],t=Math.min(0.15,Math.max(0.02,0.35*med));
  PQ.th=t;PQ.cal=1;PQ.cals=null;keep('biruni-pq-cal',JSON.stringify({T:pqR(t,4),n:5,at:Date.now()}))}
 pqCalDraw()}
(function(){const c=$('pqCal'),x=$('exportCard');if(c&&x)x.appendChild(c);
 if($('pqCalBtn'))$('pqCalBtn').onclick=pqCalStart;
 if($('pqCalFile'))$('pqCalFile').onchange=()=>{const f=$('pqCalFile').files[0];$('pqCalFile').value='';pqCalAdd(f)};
 if($('pqRetake'))$('pqRetake').onclick=()=>{const b=PQ.base;pqBarHide();pqRetakeTap(b)};
 if($('pqKeep'))$('pqKeep').onclick=pqBarHide;
 if(typeof setLang==='function'){const o=setLang;setLang=function(l){const r=o(l);try{pqCalDraw()}catch(e){}return r}}
 pqCalDraw()})();
"""


def texts(tr):
    return {
        "pqBlur": tr("The picture looks blurred. Hold the phone steady and retake."),
        "pqSoft": tr("may be slightly blurred"),
        "pqFlat": tr("little detail, check that it is sharp"),
        "pqDark": tr("The picture is too dark. Use more light or the flash and retake."),
        "pqBright": tr("The picture is too bright. Turn away from the light and retake."),
        "pqCov": tr("The picture is almost black. The lens may be covered. Remove the cover or wipe the lens, "
                    "then retake."),
        "pqRetake": tr("Retake"),
        "pqKeep": tr("Keep"),
        "pqKeepAny": tr("Keep anyway"),
        "pqCalLbl": tr("Sharpness check for this phone"),
        "pqCalHow": tr("Take 5 pictures of small printed text from about 40 cm."),
        "pqCalNum": tr("Picture {i} of 5"),
        "pqCalLow": tr("This picture has too little detail. Aim at printed text."),
        "pqCalDone": tr("Sharpness check is set for this phone."),
    }
