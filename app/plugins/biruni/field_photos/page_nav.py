"""Phone page module: guide card, compass arrow, and distance (navigation)."""

CSS = (
    "#navCard .navrow{display:flex;align-items:center;justify-content:space-between;gap:10px}"
    "#navCard .navto{font-weight:600;overflow-wrap:anywhere}"
    "#navCard .navtext{margin-top:6px;font-variant-numeric:tabular-nums}"
    "#navCard .navarr{margin-top:6px;font-weight:700;color:var(--good)}"
    "#navCard .navcal{margin-top:6px;font-size:13px;color:var(--dim)}"
    "#navCard .navbtns{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}"
    "#navCard .navbtns button{flex:1 1 140px}"
    "#navCard .navlinks{display:flex;flex-direction:column;gap:8px;margin-top:10px}"
    "#navCard .navlinks a{display:block;padding:10px 12px;border:1px solid var(--line);border-radius:10px;"
    "text-align:center;text-decoration:none;color:var(--text);font-weight:600}"
    "#navCard .navnote{font-size:13px;color:var(--dim)}"
)

HTML = (
    '<div class="card hide" id="navCard">'
    '<div class="navrow"><span class="lbl" id="navLbl"></span>'
    '<span class="dir hide"><svg id="navArrow" viewBox="0 0 24 24" fill="currentColor">'
    '<path d="M12 2l7.5 19L12 16.8 4.5 21z"/></svg></span></div>'
    '<div class="navto" id="navTo"></div>'
    '<div class="navtext" id="navText"></div>'
    '<div class="navarr hide" id="navArr"></div>'
    '<div class="navcal hide" id="navCal"></div>'
    '<div class="navbtns"><button class="ghost" id="navPin" type="button"></button>'
    '<button class="ghost" id="navOpen" type="button"></button></div>'
    '<div class="navlinks hide" id="navLinks"></div>'
    '</div>'
)

JS = r"""function segDist(p,a,b){const dx=b[0]-a[0],dy=b[1]-a[1],l=dx*dx+dy*dy;let t=l?((p[0]-a[0])*dx+(p[1]-a[1])*dy)/l:0;
 t=Math.max(0,Math.min(1,t));const x=a[0]+t*dx,y=a[1]+t*dy;return [Math.hypot(p[0]-x,p[1]-y),x,y]}
function inRing(p,r){let c=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];
 if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])c=!c}return c}
/* the nearest thing to the phone: {d metres, x/y of the nearest place, item, inside} */
function nearest(P){let best=null;const me=[0,0];
 for(const it of GUIDE.items){let d=Infinity,x=0,y=0,ins=false;
  if(it.k==='pt'){[x,y]=P(it.c[0],it.c[1]);d=Math.hypot(x,y)}
  else{const parts=it.c.map(part=>part.map(c=>P(c[0],c[1])));
   for(const part of parts){const n=part.length,closed=it.k==='poly';
    for(let i=0;i<n-1+(closed?1:0);i++){const r=segDist(me,part[i],part[(i+1)%n]);if(r[0]<d)[d,x,y]=r}}
   if(it.k==='poly')ins=parts.reduce((c,r)=>c!==inRing(me,r),false)}
  const rank=ins?-1e9+d:d;if(!best||rank<best.rank)best={d:d,x:x,y:y,it:it,inside:ins,rank:rank}}
 return best}
function drawGuide(){const cv=$('gmap');if($('guideCard').classList.contains('hide'))return;
 const W=cv.clientWidth||300,H=cv.clientHeight||190,dpr=window.devicePixelRatio||1;
 if(cv.width!==Math.round(W*dpr)){cv.width=Math.round(W*dpr);cv.height=Math.round(H*dpr)}
 const g=cv.getContext('2d'),css=getComputedStyle(document.documentElement),col=n=>css.getPropertyValue(n).trim();
 g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,W,H);
 const c0=fix||(()=>{const it=GUIDE.items[0],c=it.k==='pt'?it.c:it.c[0][0];return {lat:c[1],lon:c[0]}})();
 const P=proj(c0.lat,c0.lon),shapes=GUIDE.items.map(it=>({it:it,xy:it.k==='pt'?[[P(it.c[0],it.c[1])]]:
  it.c.map(part=>part.map(c=>P(c[0],c[1])))}));
 let x0=0,y0=0,x1=0,y1=0;shapes.forEach(s=>s.xy.forEach(part=>part.forEach(([x,y])=>{x0=Math.min(x0,x);x1=Math.max(x1,x);
  y0=Math.min(y0,y);y1=Math.max(y1,y)})));
 if(!fix){x0=x1=y0=y1=NaN;shapes.forEach(s=>s.xy.forEach(part=>part.forEach(([x,y])=>{x0=isNaN(x0)?x:Math.min(x0,x);
  x1=isNaN(x1)?x:Math.max(x1,x);y0=isNaN(y0)?y:Math.min(y0,y);y1=isNaN(y1)?y:Math.max(y1,y)})))}
 const pad=18,span=Math.max(x1-x0,y1-y0,20),k=Math.min((W-2*pad)/Math.max(x1-x0,span*.2),(H-2*pad)/Math.max(y1-y0,span*.2));
 const ox=W/2-k*(x0+x1)/2,oy=H/2+k*(y0+y1)/2,S=([x,y])=>[ox+k*x,oy-k*y];
 const acc=col('--accent');g.lineJoin='round';g.lineCap='round';
 shapes.forEach(s=>{if(s.it.k==='poly'){g.beginPath();s.xy.forEach(r=>r.forEach((p,i)=>{const[a,b]=S(p);i?g.lineTo(a,b):g.moveTo(a,b)}));
   g.closePath();g.globalAlpha=.16;g.fillStyle=acc;g.fill('evenodd');g.globalAlpha=1;g.strokeStyle=acc;g.lineWidth=2;g.stroke()}
  else if(s.it.k==='line'){g.strokeStyle=acc;g.lineWidth=3;s.xy.forEach(part=>{g.beginPath();
   part.forEach((p,i)=>{const[a,b]=S(p);i?g.lineTo(a,b):g.moveTo(a,b)});g.stroke()})}
  else{const[a,b]=S(s.xy[0][0]);g.fillStyle=acc;g.beginPath();g.arc(a,b,6,0,7);g.fill();
   if(s.it.n){g.fillStyle=col('--text');g.font='600 12px system-ui,sans-serif';g.textAlign='center';g.fillText(s.it.n,a,b-10)}}});
 const t=$('gtext');if(!fix){t.textContent=ntWaitText();t.className='gtext';return}
 const n=nearest(P);if(!n){t.textContent='—';return}
 const[mx,my]=S([0,0]),[nx,ny]=S([n.x,n.y]);g.setLineDash([5,5]);g.strokeStyle=col('--dim');g.lineWidth=1.5;g.beginPath();
 g.moveTo(mx,my);g.lineTo(nx,ny);g.stroke();g.setLineDash([]);
 g.fillStyle='rgba(43,127,255,.18)';g.beginPath();g.arc(mx,my,Math.max(8,Math.min(60,k*(fix.acc||0))),0,7);g.fill();
 g.fillStyle='#2B7FFF';g.strokeStyle='#fff';g.lineWidth=3;g.beginPath();g.arc(mx,my,7,0,7);g.fill();g.stroke();
 const name=n.it.n||T.point,d=fmtD(n.d);
 t.textContent=n.it.k==='poly'?(n.it.n?n.it.n+': ':'')+(n.inside?T.inside:T.outside).replace('{d}',d):
  n.it.k==='line'?(n.it.n?n.it.n+': ':'')+T.near.replace('{d}',d):T.target.replace('{d}',d).replace('{name}',name);
 t.className='gtext'+(n.it.k==='poly'?(n.inside?' in':' out'):'');
 const brg=Math.atan2(n.x,n.y)*180/Math.PI,heading=navHeading();
 /* no compass and not moving: do not pretend the phone faces north - give the bearing as text instead */
 if(heading==null){if(n.d>=1)t.textContent+=' · '+Math.round((brg+360)%360)+'°';$('garrow').parentNode.classList.add('hide')}
 else{$('garrow').style.transform='rotate('+Math.round(brg-heading)+'deg)';$('garrow').parentNode.classList.toggle('hide',n.d<1)}}
window.addEventListener('resize',()=>drawGuide());
/* ---- directions: a target (the job's place, a guide point, or a pinned one), its distance and direction,
   arrival, and links to the phone's maps app (opened only when tapped; only the coordinates leave) ---- */
const NAV={job:null,pin:null,pinRoom:null,arrived:{},cal:false,linksKey:''};
function navOk(){return !(typeof GUIDE==='object'&&GUIDE&&GUIDE.opt&&GUIDE.opt.nav===false)}
function navRad(d){return d*Math.PI/180}
function navValid(t){return !!t&&isFinite(t.lat)&&isFinite(t.lon)&&Math.abs(t.lat)<=90&&Math.abs(t.lon)<=180}
function navDist(a,b){const f1=navRad(a.lat),f2=navRad(b.lat),df=f2-f1,dl=navRad(b.lon-a.lon);
 const h=Math.sin(df/2)**2+Math.cos(f1)*Math.cos(f2)*Math.sin(dl/2)**2;return 2*6371008.8*Math.asin(Math.min(1,Math.sqrt(h)))}
function navBrg(a,b){const f1=navRad(a.lat),f2=navRad(b.lat),dl=navRad(b.lon-a.lon);
 const y=Math.sin(dl)*Math.cos(f2),x=Math.cos(f1)*Math.sin(f2)-Math.sin(f1)*Math.cos(f2)*Math.cos(dl);
 return (Math.atan2(y,x)*180/Math.PI+360)%360}
function navScreenAngle(){try{if(screen.orientation&&typeof screen.orientation.angle==='number')return screen.orientation.angle}catch(e){}
 return typeof window.orientation==='number'?window.orientation:0}
/* where the top of the screen points: the compass (corrected for a turned screen), else the GPS course while
   walking, else null (unknown) */
function navHeading(){if(typeof compass!=='undefined'&&compass!=null)return ((compass+navScreenAngle())%360+360)%360;
 if(typeof fix!=='undefined'&&fix&&fix.speed!=null&&fix.speed>0.7&&fix.heading!=null&&!isNaN(fix.heading))return (fix.heading%360+360)%360;
 return null}
function navJob(j){const l=j&&j.loc;navLoadPin();
 /* a pin made for another job (or a map point) gives way when a different job is opened */
 if(j&&NAV.pin&&NAV.pin.job!==String(j.id||'')){NAV.pin=null;navSave()}
 NAV.jobId=j?String(j.id||''):'';
 NAV.job=Array.isArray(l)&&l.length===2&&isFinite(l[0])&&isFinite(l[1])?{lat:+l[1],lon:+l[0],name:String(j.title||j.id||'').slice(0,120)}:null;
 if(NAV.job&&!navValid(NAV.job))NAV.job=null;navDraw()}
function navActive(){return false}
function navGuidePt(){if(typeof GUIDE!=='object'||!GUIDE||!Array.isArray(GUIDE.items)||typeof fix==='undefined'||!fix)return null;
 let best=null,bd=Infinity;
 for(const it of GUIDE.items){if(!it||it.k!=='pt'||!Array.isArray(it.c))continue;
  const p={lat:+it.c[1],lon:+it.c[0],name:String(it.n||'').slice(0,120)};if(!navValid(p))continue;
  const d=navDist(fix,p);if(d<bd){bd=d;best=p}}
 return best}
function navCand(){return NAV.job||navGuidePt()}
function navTarget(){navLoadPin();return NAV.pin||navCand()}
function navName(t){return t.name||T.point||'the point'}
/* the pin is kept per link (room), so a pin from one office link never guides work for another */
function navPinKey(){return 'biruni-nav-pin-'+(typeof ROOM==='string'?ROOM:'')}
function navSave(){NAV.pinRoom=typeof ROOM==='string'?ROOM:'';keep(navPinKey(),NAV.pin?JSON.stringify(NAV.pin):'')}
function navLoadPin(){const r=typeof ROOM==='string'?ROOM:'';if(NAV.pinRoom===r)return;NAV.pinRoom=r;NAV.pin=null;
 try{const s=kept(navPinKey());if(s){const p=JSON.parse(s),q={lat:+p.lat,lon:+p.lon,name:String(p.name||'').slice(0,120),
  job:String(p.job||'').slice(0,120)};if(navValid(q))NAV.pin=q}}catch(e){}}
function navIOS(){return /iPad|iPhone|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)}
function navLinksFor(t){const ll=t.lat.toFixed(6)+','+t.lon.toFixed(6),out=[];
 if(/Android/i.test(navigator.userAgent))out.push(['geo:'+ll+'?q='+ll,T.navOpen||'Open in the maps app']);
 if(navIOS())out.push(['https://maps.apple.com/?daddr='+ll+'&dirflg=d','Apple Maps']);
 out.push(['https://www.google.com/maps/dir/?api=1&destination='+ll,'Google Maps']);
 return out}
function navTKey(t){return t?t.lat.toFixed(6)+','+t.lon.toFixed(6):''}
function navShowLinks(){const box=$('navLinks'),t=navTarget();if(!box)return;
 if(!box.classList.contains('hide')||!t||!navOk()){box.classList.add('hide');return}
 navFillLinks(box,t);box.classList.remove('hide')}
function navFillLinks(box,t){NAV.linksKey=navTKey(t);
 box.textContent='';
 if(!kept('biruni-nav-note')){const n=document.createElement('div');n.className='navnote';
  n.textContent=T.navNote||'Opening a maps app shares the destination with that app. Biruni sends nothing else.';box.appendChild(n)}
 for(const [href,label] of navLinksFor(t)){const a=document.createElement('a');a.href=href;a.textContent=label;
  a.rel='noopener noreferrer';if(href.indexOf('https:')===0)a.target='_blank';
  a.addEventListener('click',()=>{keep('biruni-nav-note','1');setTimeout(()=>box.classList.add('hide'),300)});box.appendChild(a)}}
function navDraw(){const card=$('navCard');if(!card)return;const t=navTarget();
 if(!t){card.classList.add('hide');if($('navLinks'))$('navLinks').classList.add('hide');return}
 card.classList.remove('hide');
 $('navLbl').textContent=T.navDir||'Getting there';
 $('navTo').textContent=(T.navTarget||'Target: {name}').replace('{name}',()=>navName(t));
 /* open links always point at the current target */
 const lb=$('navLinks');if(lb&&!lb.classList.contains('hide')&&NAV.linksKey!==navTKey(t))navFillLinks(lb,t);
 $('navPin').textContent=NAV.pin?(T.navUnpin||'Stop guiding'):(T.navPin||'Guide me here');
 $('navOpen').textContent=T.navOpen||'Open in the maps app';$('navOpen').classList.toggle('hide',!navOk());
 if(!navOk())$('navLinks').classList.add('hide');
 $('navCal').textContent=T.navCal||'Move the phone in a figure of eight to calibrate the compass';
 $('navArr').textContent=T.navArrived||'You have arrived';
 const txt=$('navText'),arw=$('navArrow');
 if(typeof fix==='undefined'||!fix){txt.textContent=ntWaitText()||'';arw.parentNode.classList.add('hide');
  $('navArr').classList.add('hide');$('navCal').classList.add('hide');return}
 const d=navDist(fix,t),b=navBrg(fix,t),h=navHeading(),fd=typeof fmtD==='function'?fmtD(d):Math.round(d)+' m';
 let s=(T.target||'{d} to {name}').replace('{d}',()=>fd).replace('{name}',()=>navName(t));
 if(h==null&&d>=1)s+=' · '+Math.round(b)+'°';
 txt.textContent=s;
 arw.parentNode.classList.toggle('hide',h==null||d<1);if(h!=null)arw.style.transform='rotate('+Math.round(b-h)+'deg)';
 /* arrival: within the GPS accuracy (10 to 30 m); a fix worse than 50 m never counts as arrived.
    Each target announces once, and again only after the phone has gone well away from it */
 const acc=+fix.acc||0,near=Math.min(30,Math.max(10,acc)),key=navTKey(t),here=d<=near&&acc<=50;
 if(here){if(!NAV.arrived[key]){NAV.arrived[key]=1;if(navigator.vibrate)navigator.vibrate([120,60,120]);
   if(typeof toast==='function')toast(T.navArrived||'You have arrived')}}
 else if(d>Math.max(60,near*3)&&NAV.arrived[key])delete NAV.arrived[key];
 $('navArr').classList.toggle('hide',!here);
 $('navCal').classList.toggle('hide',!NAV.cal||h==null&&typeof compass!=='undefined'&&compass==null)}
(function(){const nc=$('navCard'),cc=$('capCard');if(!nc)return;
 if(cc&&cc.parentNode)cc.parentNode.insertBefore(nc,cc.nextSibling);
 $('navPin').addEventListener('click',()=>{if(NAV.pin)NAV.pin=null;else{const c=navCand();if(c)NAV.pin={lat:c.lat,lon:c.lon,name:c.name,job:c===NAV.job?NAV.jobId:''}}
  navSave();navDraw()});
 $('navOpen').addEventListener('click',navShowLinks);
 /* iOS tells how good the compass is; Android may ask for a calibration */
 window.addEventListener('deviceorientation',e=>{if(typeof e.webkitCompassAccuracy==='number'){const a=e.webkitCompassAccuracy;NAV.cal=a<0||a>=30}},{passive:true});
 window.addEventListener('compassneedscalibration',()=>{NAV.cal=true;setTimeout(()=>{NAV.cal=false},20000)});
 setInterval(navDraw,700);navDraw()})();"""


def texts(tr):
    return {
        "guide": tr("Guide from the computer"),
        "inside": tr("Inside - {d} from the edge"),
        "outside": tr("Outside - {d} to the edge"),
        "near": tr("{d} from the line"),
        "target": tr("{d} to {name}"),
        "point": tr("the point"),
        "navDir": tr("Getting there"),
        "navOpen": tr("Open in the maps app"),
        "navPin": tr("Guide me here"),
        "navUnpin": tr("Stop guiding"),
        "navTarget": tr("Target: {name}"),
        "navArrived": tr("You have arrived"),
        "navNote": tr("Opening a maps app shares the destination with that app. Biruni sends nothing else."),
        "navCal": tr("Move the phone in a figure of eight to calibrate the compass"),
    }
