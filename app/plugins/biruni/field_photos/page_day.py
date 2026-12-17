"""Phone page module: the photo log (Arabic: «سجل الصور»).

A history kept on the phone itself, never sent anywhere: one row per photo taken (no picture, no sealed bytes), with
its time, its position, and how far it got (not sent, in the cloud, at the office, refused). The screen shows a chosen
day: a count per day, the number that has not reached the office, statistics, a map with only the photographed points
(an OpenStreetMap background that can be switched off), and the list.

The log must never disturb taking or sending a photo. The core calls three guarded seams (`dayAdd`, `dayNote`,
`dayLabel`); every function here catches its own errors and nothing is awaited by the core.
"""

DAY_RETENTION_DAYS = 30
DAY_MAX_ROWS = 10000
DAY_TILE_HOST = "https://tile.openstreetmap.org"
DAY_TILES = DAY_TILE_HOST + "/{z}/{x}/{y}.png"

_ICON_LIST = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" '
              'stroke-linejoin="round" aria-hidden="true"><path d="M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01"/></svg>')
_ICON_X = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" '
           'stroke-linejoin="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>')
_ICON_CAL = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="15" rx="3"/>'
             '<path d="M4 10h16M9 3v4M15 3v4"/></svg>')
_ICON_PLUS = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" '
              'aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>')
_ICON_MINUS = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" '
               'aria-hidden="true"><path d="M5 12h14"/></svg>')
_ICON_FIT = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>')

CSS = (
    # ---- the entry button (on the work page and the start page) ----
    ".dybtn{display:flex;align-items:center;justify-content:center;gap:10px;width:100%;min-height:52px;margin:0 0 12px;"
    "padding:10px 16px;border-radius:16px;border:1.5px solid var(--accent);background:var(--card);color:var(--accent);"
    "font-size:16px;font-weight:700}"
    ".dybtn svg{font-size:22px}#intro .dybtn{margin:12px 0 0}"
    ".dybn{min-width:26px;height:26px;padding:0 8px;border-radius:13px;background:var(--fair);color:#1B1300;"
    "font-size:14px;font-weight:800;display:inline-grid;place-items:center;font-variant-numeric:tabular-nums}"
    # ---- the screen ----
    ".dayscr{position:fixed;inset:0;z-index:7;background:var(--bg);color:var(--text);display:flex;flex-direction:column}"
    ".dyhead{flex:none;display:flex;align-items:center;gap:6px;padding:calc(8px + env(safe-area-inset-top)) 10px 8px;"
    "border-bottom:1px solid var(--line);background:var(--bg)}"
    ".dyhead h2{margin:0;flex:1;min-width:0;font-size:19px;line-height:1.3;font-weight:700}"
    ".dyx{flex:none;width:48px;height:48px;border:0;border-radius:14px;background:transparent;color:var(--text);"
    "display:grid;place-items:center;font-size:26px}.dyx:active{background:var(--soft)}"
    ".dybody{flex:1;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;"
    "padding:12px 14px calc(28px + env(safe-area-inset-bottom));width:100%;max-width:520px;margin:0 auto}"
    ".dyerr{padding:12px 14px;margin-bottom:12px;border-radius:14px;border:1px solid var(--poor);color:var(--poor);"
    "font-weight:700;font-size:14px}"
    # the day strip
    ".dystrip{display:flex;gap:8px;overflow-x:auto;margin:0 -14px;padding:2px 14px 8px;scrollbar-width:none}"
    ".dystrip::-webkit-scrollbar{display:none}"
    ".dyd{flex:none;width:68px;min-height:96px;padding:6px 4px;border-radius:16px;border:1.5px solid var(--line);"
    "background:var(--card);color:var(--text);display:flex;flex-direction:column;align-items:center;justify-content:center;"
    "gap:1px;position:relative;overflow:hidden}"
    ".dyd .w{font-size:12px;font-weight:600;color:var(--dim)}"
    ".dyd .n{font-size:23px;font-weight:800;line-height:1.1;font-variant-numeric:tabular-nums}"
    ".dyd .c{font-size:12px;color:var(--dim);font-weight:600;font-variant-numeric:tabular-nums;min-height:16px}"
    ".dyd .m{margin-top:3px;min-width:26px;height:24px;padding:0 7px;border-radius:12px;display:inline-grid;"
    "place-items:center;font-size:13px;font-weight:800;font-variant-numeric:tabular-nums}"
    ".dyd .m svg{font-size:16px}.dyd .m.ok{color:var(--good)}"
    ".dyd .m.bad{background:var(--fair);color:#1B1300}.dyd .m.none{visibility:hidden}"
    ".dyd.sel{border-color:var(--accent);background:var(--soft);box-shadow:0 0 0 1.5px var(--accent) inset}"
    ".dyd.z .n,.dyd.z .w{opacity:.55}"
    ".dykey{font-size:12px;line-height:1.45;color:var(--dim);margin:0 0 12px}"
    # the hero: the number that has not reached the office
    ".dyhero{border:1px solid var(--line);border-inline-start-width:7px;border-radius:18px;background:var(--card);"
    "padding:12px 14px 14px;margin-bottom:12px;box-shadow:var(--shadow)}"
    ".dyhero.warn{border-color:var(--fair);background:color-mix(in srgb,var(--fair) 13%,var(--card))}"
    ".dyhero.bad{border-color:var(--poor);background:color-mix(in srgb,var(--poor) 11%,var(--card))}"
    ".dyhero.ok{border-color:var(--good);background:color-mix(in srgb,var(--good) 12%,var(--card))}"
    ".dyhd{display:flex;align-items:center;justify-content:space-between;gap:10px}"
    ".dyhd b{font-size:16px;min-width:0}"
    ".dypk{position:relative;flex:none;display:inline-flex;align-items:center;gap:8px;min-height:48px;padding:0 14px;"
    "border-radius:13px;border:1.5px solid var(--accent);color:var(--accent);font-size:14px;font-weight:700;overflow:hidden}"
    ".dypk svg{font-size:20px}"
    ".dydate{position:absolute;inset:0;width:100%;height:100%;opacity:0;font-size:16px;border:0;padding:0;cursor:pointer}"
    ".dyhm{display:flex;align-items:center;gap:14px;margin-top:8px}"
    ".dyhm .big{flex:none;min-width:58px;font-size:50px;font-weight:800;line-height:1;font-variant-numeric:tabular-nums;"
    "color:var(--fair);text-align:center}"
    ".dyhero.bad .big{color:var(--poor)}.dyhero.ok .big{color:var(--good)}.dyhero.none .big{color:var(--dim)}"
    ".dyhm .lab{font-size:17px;font-weight:700;line-height:1.35;min-width:0}"
    ".dyhero.ok .big svg{font-size:50px}"
    ".dyhs{display:grid;grid-template-columns:1fr 1fr;gap:6px 12px;margin-top:10px;font-size:13px;font-weight:600;line-height:1.35}"
    ".dyhs>span{display:flex;align-items:flex-start;gap:6px;min-width:0}.dyhs .dyc{margin-top:4px}.dyhs>span>span{min-width:0}"
    ".dyhs b{font-variant-numeric:tabular-nums}"
    # a state dot and pill
    ".dyc{flex:none;width:10px;height:10px;border-radius:50%;background:var(--dim)}"
    ".dyc.ok{background:var(--good)}.dyc.wait{background:var(--fair)}.dyc.cloud{background:var(--accent)}"
    ".dyc.ref{background:var(--poor)}"
    ".dyp{display:inline-flex;align-items:center;gap:6px;max-width:100%;padding:3px 10px;border-radius:999px;"
    "border:1.5px solid var(--dim);font-size:13px;font-weight:700;line-height:1.35;color:var(--text)}"
    ".dyp.ok{border-color:var(--good)}.dyp.wait{border-color:var(--fair)}.dyp.cloud{border-color:var(--accent)}"
    ".dyp.ref{border-color:var(--poor)}"
    # the map
    ".dymapc{border:1px solid var(--line);border-radius:20px;overflow:hidden;background:var(--card);"
    "box-shadow:var(--shadow);margin-bottom:12px}"
    ".dymap{position:relative;height:min(40vh,300px);min-height:220px;background:var(--line);overflow:hidden;"
    "touch-action:none;direction:ltr;-webkit-user-select:none;user-select:none}"
    "#dyTiles{position:absolute;inset:0;overflow:hidden}"
    ".dyt{position:absolute;left:0;top:0;max-width:none;pointer-events:none;opacity:0;transition:opacity .2s}"
    ".dyt.ld{opacity:1}"
    "#dyCv{position:absolute;inset:0;width:100%;height:100%;display:block}"
    ".dyctl{position:absolute;right:8px;width:48px;height:48px;padding:0;border:1px solid rgba(0,0,0,.28);"
    "border-radius:14px;background:rgba(255,255,255,.94);color:#14181D;display:grid;place-items:center;font-size:24px;"
    "box-shadow:0 1px 4px rgba(0,0,0,.25)}"
    ".dyctl:active{background:#E1F4F1}.dyz1{top:8px}.dyz2{top:64px}.dyz3{top:120px}"
    ".dyat{position:absolute;right:0;bottom:0;padding:3px 8px;font-size:11px;line-height:1.3;color:#333;"
    "background:rgba(255,255,255,.85);border-top-left-radius:8px}"
    ".dyat a{color:#0A4FA0;text-decoration:underline}"
    ".dymsg{position:absolute;left:8px;top:8px;right:64px;padding:6px 10px;border-radius:10px;font-size:12px;"
    "line-height:1.4;font-weight:600;color:#14181D;background:rgba(255,255,255,.92);border:1px solid rgba(0,0,0,.2)}"
    ".dymsg:empty{display:none}"
    ".dyinfo{padding:10px 14px;border-top:1px solid var(--line);font-size:14px;line-height:1.5}"
    ".dyinfo .dyhint{color:var(--dim)}"
    ".dyin{direction:ltr;text-align:start;unicode-bidi:isolate;font:700 17px/1.35 ui-monospace,Menlo,Consolas,monospace;"
    "overflow-wrap:anywhere}"
    ".dyir{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 8px;margin-top:6px}"
    ".dyir .k{color:var(--dim);font-weight:600;font-size:13px}.dyir .v{font-weight:700;font-variant-numeric:tabular-nums}"
    ".dyiw{margin-top:6px;font-size:13px;color:var(--dim)}"
    ".dyiw.why{color:var(--text);font-weight:600}"
    ".dynx{margin-top:10px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}"
    ".dynx button{min-height:48px;padding:0 16px;font-size:15px}"
    # the filter and the list
    ".dyfilt{display:flex;gap:8px;margin:0 0 10px}"
    ".dyfilt button{flex:1 1 0;min-width:0;min-height:48px;padding:6px 8px;border-radius:14px;border:1.5px solid var(--line);"
    "background:var(--card);color:var(--text);font-size:14px;font-weight:700;line-height:1.25;display:flex;flex-direction:column;"
    "align-items:center;justify-content:center;gap:1px}"
    ".dyfilt button b{font-size:17px;font-variant-numeric:tabular-nums}"
    ".dyfilt button.sel{border-color:var(--accent);background:var(--soft);box-shadow:0 0 0 1.5px var(--accent) inset}"
    ".dyfilt button.left b{color:var(--fair)}.dyfilt button.okf b{color:var(--good)}"
    ".dyltitle{font-size:13px;font-weight:700;color:var(--dim);margin:4px 2px 8px}"
    ".dylist{display:flex;flex-direction:column;gap:8px;margin-bottom:14px}"
    ".dyrow{display:grid;grid-template-columns:1fr auto;align-items:center;gap:3px 10px;width:100%;min-height:62px;"
    "padding:9px 12px;border-radius:14px;border:1.5px solid var(--line);background:var(--card);color:var(--text);"
    "text-align:start}"
    ".dyrow.sel{border-color:var(--accent);background:var(--soft);box-shadow:0 0 0 1.5px var(--accent) inset}"
    ".dyrow .a{display:contents}"
    ".dyrow .t{grid-column:1;grid-row:1;font-size:18px;font-weight:800;font-variant-numeric:tabular-nums}"
    ".dyrow .dyp{grid-column:2;grid-row:1;max-width:100%;text-align:start}"
    ".dyrow .nm{grid-column:1/-1;grid-row:2;direction:ltr;text-align:start;unicode-bidi:isolate;"
    "font:600 12.5px/1.3 ui-monospace,Menlo,Consolas,monospace;color:var(--dim);overflow-wrap:anywhere}"
    ".dyrow .tg{grid-column:1/-1;grid-row:3;font-size:12px;color:var(--dim);font-weight:600}"
    ".dyempty{padding:18px 10px;text-align:center;color:var(--dim);font-size:15px}"
    # statistics and settings
    ".dycard{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:14px;margin-bottom:12px;"
    "box-shadow:var(--shadow)}"
    ".dycard h3{margin:0 0 6px;font-size:15px;font-weight:700}"
    ".dyst{display:flex;align-items:baseline;justify-content:space-between;gap:12px;padding:9px 0;"
    "border-top:1px solid var(--line);font-size:15px}"
    ".dyst:first-of-type{border-top:0}"
    ".dyst .k{min-width:0;color:var(--text)}.dyst .k small{display:block;color:var(--dim);font-size:12px;margin-top:2px}"
    ".dyst .v{flex:none;font-weight:800;font-variant-numeric:tabular-nums;text-align:end}"
    ".dyst.left .v{color:var(--fair)}.dyst.okv .v{color:var(--good)}.dyst.refv .v{color:var(--poor)}"
    ".dyset{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:48px}"
    ".dyset span{font-weight:600;font-size:15px}"
    ".dynote{font-size:13px;line-height:1.5;color:var(--dim);margin-top:8px}"
    ".dyclr{width:100%;min-height:48px;margin-top:12px;border-radius:14px;border:1.5px solid var(--poor);"
    "background:transparent;color:var(--poor);font-size:15px;font-weight:700}"
    "#dyClearSheet{z-index:11}"
    "#dyClearSheet .panel button{min-height:52px}"
    "#dyClearSheet .dyclr2{justify-content:center;border:1.5px solid var(--poor);color:var(--poor);font-weight:700;margin-bottom:8px}"
    "#dyClearSheet .dyclr3{justify-content:center;font-weight:700}"
)

HTML = (
    '<section class="dayscr hide" id="dayScreen" role="dialog" aria-modal="true" aria-labelledby="dyTitle">'
    '<header class="dyhead"><button type="button" class="dyx" id="dyClose">' + _ICON_X + '</button>'
    '<h2 id="dyTitle"></h2></header>'
    '<div class="dybody" id="dyBody">'
    '<div class="dyerr hide" id="dyErr" role="alert"></div>'
    '<div class="dystrip" id="dyStrip"></div>'
    '<div class="dyhero none" id="dyHero" role="status" aria-live="polite">'
    '<div class="dyhd"><b id="dyDayName"></b>'
    '<label class="dypk" for="dyDate">' + _ICON_CAL + '<span id="dyPickT"></span>'
    '<input type="date" class="dydate" id="dyDate"></label></div>'
    '<div class="dyhm"><span class="big" id="dyBig"></span><span class="lab" id="dyLab"></span></div>'
    '<div class="dyhs" id="dyHs"></div></div>'
    '<div class="dymapc"><div class="dymap" id="dyMap" dir="ltr">'
    '<div id="dyTiles"></div><canvas id="dyCv"></canvas>'
    '<button type="button" class="dyctl dyz1" id="dyZin">' + _ICON_PLUS + '</button>'
    '<button type="button" class="dyctl dyz2" id="dyZout">' + _ICON_MINUS + '</button>'
    '<button type="button" class="dyctl dyz3" id="dyFit">' + _ICON_FIT + '</button>'
    '<div class="dymsg" id="dyMsg" dir="auto"></div>'
    '<div class="dyat" id="dyAt"><a href="https://www.openstreetmap.org/copyright" target="_blank" '
    'rel="noopener noreferrer">© OpenStreetMap contributors</a></div></div>'
    '<div class="dyinfo" id="dyInfo" aria-live="polite"></div></div>'
    '<div class="dyfilt" id="dyFilt" role="group"></div>'
    '<div class="dyltitle" id="dyLT"></div>'
    '<div class="dylist" id="dyList"></div>'
    '<div class="dycard" id="dyStats"></div>'
    '<p class="dykey" id="dyKey"></p>'
    '<div class="dycard"><div class="dyset"><span id="dySwL"></span>'
    '<label class="sw"><input type="checkbox" id="dySw" checked><span></span></label></div>'
    '<div class="dynote" id="dySwN"></div>'
    '<div class="dynote" id="dyPrivN"></div>'
    '<div class="dynote hide" id="dyPrivW"></div>'
    '<button type="button" class="dyclr" id="dyClr"></button></div>'
    '</div></section>'
    '<div class="sheet hide" id="dyClearSheet"><div class="panel"><div class="grab"></div>'
    '<div class="dsheetB" id="dyClearQ"></div>'
    '<button type="button" class="dyclr2" id="dyClearYes"></button>'
    '<button type="button" class="dyclr3" id="dyClearNo"></button></div></div>'
)

_JS = r"""/* ---- the photo log: what was photographed, per day, kept only on this phone ----
   IndexedDB 'biruni-log' holds one small row per photo (no picture). The core calls dayAdd / dayNote / dayLabel and never
   waits for them; every function here catches its own errors, and the log being unavailable changes nothing else. */
var DAY_RET=__RET__,DAY_MAX=__MAX__,DAY_TILES='__TILES__',DAY_ZMIN=2,DAY_ZMAX=18,DAY_STRIP=14,DAY_NS='http://www.w3.org/2000/svg';
var DAY={dbp:null,q:Promise.resolve(),open:false,pushed:false,day:'',rows:[],strip:{},keys:[],filter:'all',sel:'',grp:[],
 held:new Set(),tiles:kept('biruni-day-tiles')!=='0',off:false,tok:0,tl:new Map(),infl:0,okT:0,errT:0,tt:0,rt:0,ct:0,wt:0,
 pts:[],ptr:new Map(),g:null,fit:true,err:false,m:{cx:0,cy:0,z:3,w:0,h:0,dpr:1},prev:null};
function dayEl(tag,cls,txt){const e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e}
function dayIcon(n){const P={check:['M5 12.5l4.5 4.5L19 7.5'],warn:['M12 6v7.5','M12 17.6h.01'],
  up:['M12 18V7','M7.5 11.5L12 7l4.5 4.5']},s=document.createElementNS(DAY_NS,'svg');
 s.setAttribute('viewBox','0 0 24 24');s.setAttribute('fill','none');s.setAttribute('stroke','currentColor');
 s.setAttribute('stroke-width','3');s.setAttribute('stroke-linecap','round');s.setAttribute('stroke-linejoin','round');
 s.setAttribute('aria-hidden','true');
 for(const d of P[n]||[]){const p=document.createElementNS(DAY_NS,'path');p.setAttribute('d',d);s.appendChild(p)}return s}
/* ---- time: the day key, the stamp the office puts in a file name, and the time the office will show ---- */
function dayKey(ms){const d=new Date(ms);return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')}
function dayStamp(ms){const d=new Date(ms),p=n=>String(n).padStart(2,'0');
 return ''+d.getFullYear()+p(d.getMonth()+1)+p(d.getDate())+'_'+p(d.getHours())+p(d.getMinutes())+p(d.getSeconds())}
/* the office adds the correction only when the phone's clock was unchecked at capture (tu), and uses the correction
   fixed at the first send, else (nothing sent yet) the one known now: the log mirrors it so both show the same time */
function dayShown(r){const t=+r.t||0;if(!r.tu)return t;if(typeof r.dt==='number')return t+r.dt;return t+(SKEW_OK?SKEW:0)}
function dayNameOf(r){return dayStamp(dayShown(r))+'_'+String(r.id).slice(0,8)}
function dayLoc(){return String(typeof LANG==='string'?LANG:'en').replace('_','-')+'-u-ca-gregory-nu-latn'}
function dayFmt(o){try{return new Intl.DateTimeFormat(dayLoc(),o)}catch(e){return new Intl.DateTimeFormat('en',o)}}
function dayTime(ms){return dayFmt({hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(new Date(ms))}
function dayLong(ms){return dayFmt({weekday:'long',year:'numeric',month:'long',day:'numeric'}).format(new Date(ms))}
function dayKeyMs(k){const p=k.split('-');return new Date(+p[0],+p[1]-1,+p[2],12,0,0).getTime()}
/* ---- the database ---- */
function dayDb(){if(DAY.dbp)return DAY.dbp;
 DAY.dbp=new Promise(res=>{try{const q=indexedDB.open('biruni-log',1);
  q.onupgradeneeded=()=>{const d=q.result,s=d.createObjectStore('p',{keyPath:'id'});s.createIndex('d','d');s.createIndex('t','t')};
  q.onsuccess=()=>{const d=q.result;d.onversionchange=()=>{try{d.close()}catch(e){}DAY.dbp=null};res(d)};
  q.onerror=()=>res(null);q.onblocked=()=>res(null)}catch(e){res(null)}});
 return DAY.dbp}
/* one transaction; fn gets the store and may return a request (its result is returned); null when the log is unavailable */
function dayTx(mode,fn){return dayDb().then(d=>new Promise(res=>{if(!d){res(null);return}
  let t,out;try{t=d.transaction('p',mode)}catch(e){res(null);return}
  try{out=fn(t.objectStore('p'))}catch(e){try{t.abort()}catch(x){}res(null);return}
  t.oncomplete=()=>{let v;try{v=out&&typeof out==='object'&&'result' in out?out.result:out}catch(e){v=null}res(v===undefined?null:v)};
  t.onerror=()=>res(null);t.onabort=()=>res(null)})).catch(()=>null)}
function dayQueue(fn){DAY.q=DAY.q.then(fn).catch(()=>{});return DAY.q}
/* ---- a photo was kept (the seam in the capture code) ---- */
function dayRow(m,room){const num=v=>typeof v==='number'&&isFinite(v),t=num(+m.t)?+m.t:Date.now();
 const r={id:String(m.id),room:String(room||''),t:t,tu:(m.tu===1||m.tu===true)?1:0,dt:null,d:'',
  lat:num(m.lat)?m.lat:null,lon:num(m.lon)?m.lon:null,acc:num(m.acc)?Math.round(m.acc*10)/10:null,
  k:String(m.kind||'').slice(0,40),nt:String(m.note||'').slice(0,80),j:'',st:0,pv:0,why:'',at:NOW(),a2:0,bf:0};
 try{if(m.cap&&m.cap.j&&typeof CAP==='object'&&CAP&&Array.isArray(CAP.jobs)){const j=CAP.jobs.find(x=>x&&x.id===m.cap.j);
  if(j)r.j=String(j.title||j.id||'').slice(0,60)}}catch(e){}
 r.d=dayKey(dayShown(r));return r}
function dayAdd(meta,room){try{if(!meta||meta.id==null||meta.sealed)return;const row=dayRow(meta,room);
 dayQueue(()=>dayTx('readwrite',s=>{const g=s.get(row.id);g.onsuccess=()=>{if(!g.result)s.put(row)}}).then(dayChanged))}catch(e){}}
/* ---- a photo's state changed (the seam at the top of mark): update-only, states never go down ---- */
function dayBadge(s){s=String(s==null?'':s);
 if(s==='…')return {st:0,pv:0};if(s==='◐')return {st:0,pv:1};if(s.charAt(0)==='↑'||s.charAt(0)==='☁')return {st:1,pv:0};
 if(s==='✓')return {st:2,pv:0};if(s==='✓✓')return {st:3,pv:0};if(s==='✗')return {st:9,pv:0};return null}
function dayRank(st,pv){return st===0?(pv?1:0):st===1?2:st===9?3:st===2?4:5}
function dayFixDt(r){if(r.tu&&typeof r.dt!=='number'&&r.st>=1&&SKEW_OK){r.dt=Math.max(-2592000000,Math.min(2592000000,SKEW));
 r.d=dayKey(dayShown(r));return true}return false}
function dayNote(id,s,why){try{const x=dayBadge(s);if(!x||id==null)return;id=String(id);
 dayQueue(()=>dayTx('readwrite',st=>{const g=st.get(id);g.onsuccess=()=>{const r=g.result;if(!r)return;
   if(dayRank(x.st,x.pv)<=dayRank(r.st,r.pv))return;
   r.st=x.st;r.pv=x.pv;if(x.st===9&&why)r.why=String(why).slice(0,200);r.at=NOW();if((x.st===2||x.st===3)&&!r.a2)r.a2=NOW();
   dayFixDt(r);st.put(r)}}).then(dayChanged))}catch(e){}}
function dayChanged(){try{clearTimeout(DAY.ct);DAY.ct=setTimeout(()=>{try{dayEntry();if(DAY.open)dayLoad(DAY.day,true)}catch(e){}},500)}catch(e){}}
/* the keys of the photos still on this phone: a live join, never read from the log's own state */
async function dayHeld(){const s=new Set();
 try{if(typeof db!=='undefined'&&db){const k=await new Promise(res=>{try{const t=db.transaction('q','readonly'),r=t.objectStore('q').getAllKeys();
   t.oncomplete=()=>res(r.result||[]);t.onerror=t.onabort=()=>res([])}catch(e){res([])}});k.forEach(x=>s.add(String(x)))}}catch(e){}
 try{if(typeof mem!=='undefined'&&mem)mem.forEach(x=>{if(x&&x.id!=null)s.add(String(x.id))})}catch(e){}
 return s}
/* ---- keeping it small: old days and the row cap (photos still waiting are never pruned) ---- */
function dayPrune(){return dayQueue(async()=>{if(!await dayDb())return;const held=await dayHeld(),n0=new Date(NOW());n0.setHours(12,0,0,0);n0.setDate(n0.getDate()-DAY_RET);
 const cut=dayKey(n0.getTime());
 await dayTx('readwrite',s=>{const c=s.index('d').openCursor(IDBKeyRange.upperBound(cut,true));
  c.onsuccess=()=>{const cur=c.result;if(!cur)return;if(!held.has(cur.value.id))cur.delete();cur.continue()}});
 const n=await dayTx('readonly',s=>s.count());
 if(typeof n==='number'&&n>DAY_MAX){let extra=n-DAY_MAX;
  await dayTx('readwrite',s=>{const c=s.index('t').openCursor();c.onsuccess=()=>{const cur=c.result;if(!cur||extra<=0)return;
   if(!held.has(cur.value.id)){cur.delete();extra--}cur.continue()}})}
 keep('biruni-day-prune',String(Date.now()))}).catch(()=>{})}
/* ---- photos that were kept before the log existed (or while it was unavailable): id, time and state only ---- */
async function dayBackfill(){try{if(!await dayDb()||typeof db==='undefined'||!db)return;
 const have=new Set(await dayTx('readonly',s=>s.getAllKeys())||[]),qk=[...await dayHeld()].filter(k=>!have.has(k));
 if(!qk.length)return;const rows=[];
 for(const k of qk.slice(0,3000)){let x=null;
  try{x=await new Promise(res=>{try{const t=db.transaction('q','readonly'),r=t.objectStore('q').get(k);t.oncomplete=()=>res(r.result||null);t.onerror=t.onabort=()=>res(null)}catch(e){res(null)}})}catch(e){}
  if(!x&&typeof mem!=='undefined'&&mem)x=mem.find(y=>y&&String(y.id)===k)||null;
  if(!x||x.carried||x.cap||!x.meta||String(k).indexOf('js')===0&&x.meta.cs)continue;
  const m=x.meta||{},st=typeof x.st==='number'?x.st:0,num=v=>typeof v==='number'&&isFinite(v),t=num(+m.t)?+m.t:(num(x.t0)?x.t0:(x.at||Date.now()));
  const r={id:String(k),room:String(x.room||''),t:t,tu:(x.tu||m.tu)?1:0,dt:null,d:'',lat:num(m.lat)?m.lat:null,lon:num(m.lon)?m.lon:null,
   acc:num(m.acc)?Math.round(m.acc*10)/10:null,k:String(m.kind||'').slice(0,40),nt:String(m.note||'').slice(0,80),j:'',st:st,
   pv:(st===0&&x.prevSent)?1:0,why:String(x.why||'').slice(0,200),at:x.at||NOW(),a2:(st===2||st===3)?(x.at||NOW()):0,bf:1};
  dayFixDt(r);r.d=dayKey(dayShown(r));rows.push(r)}
 if(rows.length)await dayQueue(()=>dayTx('readwrite',s=>{for(const r of rows){const g=s.get(r.id);g.onsuccess=()=>{if(!g.result)s.put(r)}}}))}catch(e){}}
/* a row written before the phone knew the true time: give it the correction, so it falls on the day the office will show */
function dayFixClock(){return dayQueue(async()=>{if(!SKEW_OK)return;
 await dayTx('readwrite',s=>{const c=s.openCursor();c.onsuccess=()=>{const cur=c.result;if(!cur)return;const r=cur.value;
  if(r.tu&&typeof r.dt!=='number'){const ch=dayFixDt(r),d=dayKey(dayShown(r));if(ch||d!==r.d){r.d=d;cur.update(r)}}cur.continue()}})}).catch(()=>{})}
async function dayBoot(){try{await dayBackfill();await dayPrune();setTimeout(dayFixClock,3000);dayEntry();
 setInterval(()=>{const l=+kept('biruni-day-prune')||0;if(Date.now()-l>864e5)dayPrune();dayEntry()},300000)}catch(e){}}
/* ---- reading ---- */
async function dayRange(a,b){const r=await dayTx('readonly',s=>s.index('d').getAll(IDBKeyRange.bound(a,b)));return Array.isArray(r)?r:[]}
async function dayOne(d){const r=await dayTx('readonly',s=>s.index('d').getAll(IDBKeyRange.only(d)));return Array.isArray(r)?r:[]}
function dayLastDays(){const out=[],b=new Date(NOW());b.setHours(12,0,0,0);
 for(let i=0;i<DAY_STRIP;i++){const d=new Date(b.getTime());d.setDate(d.getDate()-i);out.push(dayKey(d.getTime()))}return out}
function daySet(r){return (r.st===2||r.st===3)?'ok':r.st===1?'cloud':r.st===9?'ref':'wait'}
function dayTally(rows){const s={n:rows.length,ok:0,ok2:0,cloud:0,wait:0,prev:0,ref:0,nopos:0,held:0,left:0,kinds:{},why:{},first:0,last:0};
 for(const r of rows){const c=daySet(r);if(c==='ok'){s.ok++;if(r.st===3)s.ok2++}else if(c==='cloud')s.cloud++;else if(c==='ref'){s.ref++;
   const w=r.why||'?';s.why[w]=(s.why[w]||0)+1}else{s.wait++;if(r.pv)s.prev++}
  if(r.lat==null)s.nopos++;if(DAY.held.has(r.id))s.held++;const k=r.k||'';if(k)s.kinds[k]=(s.kinds[k]||0)+1;
  const t=dayShown(r);if(!s.first||t<s.first)s.first=t;if(t>s.last)s.last=t}
 s.left=s.wait+s.cloud+s.ref;return s}
async function dayLoad(day,again){const tok=++DAY.tok;if(!again||day!==DAY.day){DAY.fit=true}DAY.day=day;
 const keys=dayLastDays();let rng=await dayRange(keys[keys.length-1],keys[0]);if(!Array.isArray(rng))rng=[];
 const by={};for(const r of rng)(by[r.d]||(by[r.d]=[])).push(r);
 let cur=by[day];if(!cur)cur=keys.includes(day)?[]:await dayOne(day);
 const held=await dayHeld(),d=await dayDb();if(tok!==DAY.tok)return;
 DAY.err=!d;DAY.strip=by;DAY.keys=keys;DAY.held=held;DAY.rows=cur.slice().sort((a,b)=>dayShown(b)-dayShown(a));
 if(DAY.sel&&!DAY.rows.some(r=>r.id===DAY.sel))DAY.sel='';
 dayPaint()}
/* ---- the entry buttons: the work page and the start page, with the number not at the office ---- */
function dayEntryBtn(id){const b=dayEl('button','dybtn'),ic=dayEl('span','dyi'),s=document.createElementNS(DAY_NS,'svg'),p=document.createElementNS(DAY_NS,'path');
 b.type='button';b.id=id;s.setAttribute('viewBox','0 0 24 24');s.setAttribute('fill','none');s.setAttribute('stroke','currentColor');
 s.setAttribute('stroke-width','2.2');s.setAttribute('stroke-linecap','round');s.setAttribute('aria-hidden','true');
 p.setAttribute('d','M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01');s.appendChild(p);ic.appendChild(s);
 b.appendChild(ic);b.appendChild(dayEl('span','dybl'));b.appendChild(dayEl('span','dybn hide'));b.addEventListener('click',()=>dayOpen());return b}
function dayEntryMake(){try{const st=document.querySelector('#work .stats'),go=$('go');
 for(const [id,host] of [['dayBtn',st],['dayBtn2',go]]){if(!host||!host.parentNode||$(id))continue;host.parentNode.insertBefore(dayEntryBtn(id),host.nextSibling)}}catch(e){}}
async function dayEntry(){try{const keys=dayLastDays(),rng=await dayRange(keys[keys.length-1],keys[0]);let n=0;
 for(const r of rng)if(daySet(r)!=='ok')n++;DAY.left14=n;
 for(const id of ['dayBtn','dayBtn2']){const b=$(id);if(!b)continue;b.querySelector('.dybl').textContent=T.dayBtn||'Photo log';
  const c=b.querySelector('.dybn');c.textContent=n?String(n):'';c.classList.toggle('hide',!n);
  if(n)c.setAttribute('aria-label',(T.dayLeft||'Photos not at the office yet')+': '+n);else c.removeAttribute('aria-label')}}catch(e){}}
/* ---- texts ---- */
function dayText(){try{const s=(i,v)=>{const e=$(i);if(e)e.textContent=v};
 s('dyTitle',T.dayTitle||'Photos taken during the day');s('dyPickT',T.dayPick||'Choose a day');s('dyKey',T.dayStripKey||'');
 s('dySwL',T.dayMapSw||'Map background (OpenStreetMap)');s('dySwN',T.dayMapNote||'');
 s('dyPrivN',(T.dayPrivacy||'').replace('{n}',DAY_RET));s('dyPrivW',T.dayPriv||'');s('dyClr',T.dayClear||'Clear the log');
 s('dyClearQ',T.dayClearAsk||'');s('dyClearYes',T.dayClear||'Clear the log');s('dyClearNo',T.dayClearNo||'Keep the log');
 $('dyClose').setAttribute('aria-label',T.dayClose||'Close');$('dyZin').setAttribute('aria-label',T.dayZoomIn||'Zoom in');
 $('dyZout').setAttribute('aria-label',T.dayZoomOut||'Zoom out');$('dyFit').setAttribute('aria-label',T.dayFit||'Show all points');
 $('dyFit').title=T.dayFit||'';$('dyCv').setAttribute('role','img');$('dyCv').setAttribute('aria-label',(T.dayTitle||'Photos taken during the day')+'. '+(T.dayMapTap||''));$('dyFilt').setAttribute('aria-label',T.dayFilter||'Filter by state');
 $('dySw').checked=DAY.tiles;$('dyPrivW').classList.toggle('hide',typeof privMode==='undefined'||!privMode)}catch(e){}}
function dayLabel(){try{dayEntryMake();dayEntry();dayText();if(DAY.open)dayPaint()}catch(e){}}
/* ---- state words ---- */
function dayStateText(r){return r.st===3?(T.dayOffice2||'Reached the office (two copies)'):r.st===2?(T.dayOffice||'Reached the office'):
 r.st===1?(T.dayCloud||'In the cloud, on the way to the office'):r.st===9?(T.dayRefused||'Refused by the office'):
 r.pv?(T.dayPrev||'Preview at the office, original not sent yet'):(T.dayWait||'Not sent yet')}
function dayPill(r){const p=dayEl('span','dyp '+daySet(r));p.appendChild(dayEl('i','dyc '+daySet(r)));p.appendChild(dayEl('span',null,dayStateText(r)));return p}
function dayVisible(){const f=DAY.filter;return DAY.rows.filter(r=>f==='left'?daySet(r)!=='ok':f==='ok'?daySet(r)==='ok':true)}
/* ---- painting the screen ---- */
function dayPaint(){if(!DAY.open)return;try{dayPaintStrip();dayPaintHero();dayPaintFilter();dayPaintList();dayPaintStats();dayInfo();
 const e=$('dyErr');e.textContent=DAY.err?(T.dayLoadErr||'The log could not be opened on this phone.'):'';e.classList.toggle('hide',!DAY.err);
 $('dyPrivW').classList.toggle('hide',typeof privMode==='undefined'||!privMode);
 if(DAY.fit){DAY.fit=false;dayFit()}else{dayDraw();dayPlace()}}catch(e){}}
function dayPaintStrip(){const box=$('dyStrip'),keys=DAY.keys.slice(),today=DAY.keys[0];box.textContent='';
 if(DAY.day&&!keys.includes(DAY.day))keys.unshift(DAY.day);
 const wk=dayFmt({weekday:'short'}),yest=DAY.keys[1];
 for(const k of keys){const rows=DAY.strip[k]||(k===DAY.day?DAY.rows:[]),s=dayTally(rows),b=dayEl('button','dyd'+(k===DAY.day?' sel':'')+(s.n?'':' z'));
  b.type='button';b.dataset.day=k;b.setAttribute('aria-pressed',k===DAY.day?'true':'false');
  const ms=dayKeyMs(k);
  b.appendChild(dayEl('span','w',k===today?(T.dayToday||'Today'):k===yest?(T.dayYest||'Yesterday'):wk.format(new Date(ms))));
  b.appendChild(dayEl('span','n',String(new Date(ms).getDate())));
  b.appendChild(dayEl('span','c',s.n?String(s.n):'—'));
  const m=dayEl('span','m '+(!s.n?'none':s.left?'bad':'ok'));
  if(s.n&&s.left)m.textContent=String(s.left);else if(s.n)m.appendChild(dayIcon('check'));else m.textContent='0';
  if(s.n)m.setAttribute('aria-label',s.left?(T.dayLeft||'Photos not at the office yet')+': '+s.left:(T.dayAllOk||'Everything reached the office'));
  b.appendChild(m);b.addEventListener('click',()=>dayPick(k));box.appendChild(b)}
 const sel=box.querySelector('.sel');if(sel&&sel.scrollIntoView)try{sel.scrollIntoView({block:'nearest',inline:'nearest'})}catch(e){}}
function dayPick(k){if(!k||k===DAY.day)return;DAY.sel='';DAY.filter='all';dayLoad(k,false)}
function dayPaintHero(){try{$('dyDate').max=DAY.keys[0]||'';$('dyDate').value=DAY.day}catch(e){}
const rows=DAY.rows,s=dayTally(rows),h=$('dyHero'),big=$('dyBig'),lab=$('dyLab'),hs=$('dyHs');
 $('dyDayName').textContent=dayLong(dayKeyMs(DAY.day));
 let cls='none';big.textContent='';
 if(!s.n){big.textContent='0';lab.textContent=T.dayNone||'No photos were recorded on this day.'}
 else if(s.left){cls=s.ref&&!s.wait&&!s.cloud?'bad':'warn';big.textContent=String(s.left);lab.textContent=T.dayLeft||'Photos not at the office yet'}
 else{cls='ok';big.appendChild(dayIcon('check'));lab.textContent=T.dayAllOk||'Everything reached the office'}
 h.className='dyhero '+cls;hs.textContent='';
 if(s.n){const add=(c,t,n)=>{const e=dayEl('span');e.appendChild(dayEl('i','dyc '+c));e.appendChild(dayEl('b',null,String(n)));e.appendChild(dayEl('span',null,t));hs.appendChild(e)};
  if(s.left){if(s.wait)add('wait',T.dayWait||'Not sent yet',s.wait);if(s.cloud)add('cloud',T.dayCloud||'In the cloud',s.cloud);if(s.ref)add('ref',T.dayRefused||'Refused',s.ref);
   add('ok',T.dayOffice||'Reached the office',s.ok)}
  else{const e=dayEl('span');e.appendChild(dayEl('i','dyc ok'));e.appendChild(dayEl('b',null,(T.dayOfAll||'{a} of {b} reached the office').replace('{a}',s.ok).replace('{b}',s.n)));hs.appendChild(e)}}}
function dayPaintFilter(){const box=$('dyFilt'),s=dayTally(DAY.rows);box.textContent='';
 for(const [k,t,n,c] of [['all',T.dayFiltAll||'All',s.n,''],['left',T.dayFiltLeft||'Not at the office',s.left,' left'],['ok',T.dayOffice||'Reached the office',s.ok,' okf']]){
  const b=dayEl('button',(DAY.filter===k?'sel':'')+c);b.type='button';b.setAttribute('aria-pressed',DAY.filter===k?'true':'false');
  b.appendChild(dayEl('b',null,String(n)));b.appendChild(dayEl('span',null,t));
  b.addEventListener('click',()=>{DAY.filter=k;if(DAY.sel&&!dayVisible().some(r=>r.id===DAY.sel))DAY.sel='';DAY.fit=true;dayPaint()});box.appendChild(b)}
 $('dyLT').textContent=T.dayList||'Photos of the day'}
function dayPaintList(){const box=$('dyList'),rows=dayVisible();box.textContent='';
 if(!rows.length){box.appendChild(dayEl('div','dyempty',DAY.rows.length?(T.dayEmptyFilter||'No photos match this filter.'):(T.dayNone||'No photos were recorded on this day.')));return}
 const fr=document.createDocumentFragment();
 for(const r of rows){const b=dayEl('button','dyrow'+(r.id===DAY.sel?' sel':''));b.type='button';b.dataset.id=r.id;
  const a=dayEl('span','a'),t=dayEl('span','t');const bd=document.createElement('bdi');bd.textContent=dayTime(dayShown(r));t.appendChild(bd);a.appendChild(t);
  a.appendChild(dayEl('span','nm',dayNameOf(r)));
  const tg=[];if(r.lat==null)tg.push(T.dayNoPos||'Without a position');if(r.room!==(typeof ROOM==='string'?ROOM:''))tg.push(T.dayOther||'Another work link');
  if(tg.length)a.appendChild(dayEl('span','tg',tg.join(' · ')));
  b.appendChild(a);b.appendChild(dayPill(r));b.addEventListener('click',()=>daySelect(r.id,true));fr.appendChild(b)}
 box.appendChild(fr)}
function dayRow2(k,v,cls,sub){const e=dayEl('div','dyst'+(cls?' '+cls:''));const a=dayEl('span','k',k);if(sub)a.appendChild(dayEl('small',null,sub));
 e.appendChild(a);const b=dayEl('span','v');const bd=document.createElement('bdi');bd.textContent=String(v);b.appendChild(bd);e.appendChild(b);return e}
function dayPaintStats(){const box=$('dyStats'),s=dayTally(DAY.rows);box.textContent='';box.appendChild(dayEl('h3',null,T.dayStats||'Statistics of the day'));
 if(!s.n){box.appendChild(dayEl('div','dyempty',T.dayNone||'No photos were recorded on this day.'));return}
 box.appendChild(dayRow2(T.dayTotal||'Photos taken',s.n));
 box.appendChild(dayRow2(T.dayOffice||'Reached the office',s.ok,'okv'));
 if(s.ok2)box.appendChild(dayRow2(T.dayOffice2||'Reached the office (two copies)',s.ok2,'okv'));
 box.appendChild(dayRow2(T.dayCloud||'In the cloud, on the way to the office',s.cloud));
 box.appendChild(dayRow2(T.dayWait||'Not sent yet',s.wait,s.wait?'left':''));
 if(s.prev)box.appendChild(dayRow2(T.dayPrev||'Preview at the office, original not sent yet',s.prev));
 if(s.ref){box.appendChild(dayRow2(T.dayRefused||'Refused by the office',s.ref,'refv'));
  for(const w of Object.keys(s.why).slice(0,5))box.appendChild(dayRow2((T.dayWhy||'Reason: {why}').replace('{why}',w==='?'?'—':w),s.why[w]))}
 if(s.nopos)box.appendChild(dayRow2(T.dayNoPos||'Without a position',s.nopos));
 box.appendChild(dayRow2(T.dayHeld||'Still kept on this phone',s.held));
 box.appendChild(dayRow2(T.dayFirst||'First photo',dayTime(s.first)));box.appendChild(dayRow2(T.dayLast||'Last photo',dayTime(s.last)));
 const ks=Object.keys(s.kinds).sort((a,b)=>s.kinds[b]-s.kinds[a]).slice(0,5);
 if(ks.length){box.appendChild(dayEl('h3',null,T.dayByKind||'By kind'));ks.forEach(k=>box.appendChild(dayRow2(k,s.kinds[k])))}}
/* ---- the callout under the map ---- */
function dayInfo(){const box=$('dyInfo');box.textContent='';const r=DAY.rows.find(x=>x.id===DAY.sel);
 if(!r){box.appendChild(dayEl('div','dyhint',DAY.rows.some(x=>x.lat!=null)?(T.dayMapTap||'Tap a point on the map to see its photo name.'):
   (DAY.rows.length?(T.dayNoPoints||'No photo in this list has a position to show on the map.'):(T.dayNone||'No photos were recorded on this day.'))));return}
 box.appendChild(dayEl('div','dyin',dayNameOf(r)));
 const row=(k,v,node)=>{const e=dayEl('div','dyir');if(k)e.appendChild(dayEl('span','k',k));const x=dayEl('span','v');if(node)x.appendChild(node);else{const bd=document.createElement('bdi');bd.textContent=v;x.appendChild(bd)}e.appendChild(x);box.appendChild(e)};
 const ms=dayShown(r);row(T.dayTaken||'Taken',dayLong(ms)+' · '+dayTime(ms));
 row(T.dayState||'State','',dayPill(r));
 if(r.at&&(r.st>0||r.pv)&&!r.bf)row(T.dayStateAt||'Last update',dayKey(r.at)===dayKey(ms)?dayTime(r.at):dayLong(r.at)+' · '+dayTime(r.at));
 if(r.acc!=null)row('',(T.dayAcc||'Accuracy ± {m} m').replace('{m}',r.acc));
 if(r.st===9&&r.why)box.appendChild(dayEl('div','dyiw why',(T.dayWhy||'Reason: {why}').replace('{why}',r.why)));
 if(r.k||r.nt||r.j)box.appendChild(dayEl('div','dyiw',[r.j,r.k,r.nt].filter(Boolean).join(' · ')));
 if(r.tu&&typeof r.dt!=='number'&&!SKEW_OK)box.appendChild(dayEl('div','dyiw',T.dayClock||"The phone's clock had not been checked when this photo was taken."));
 if(r.lat==null)box.appendChild(dayEl('div','dyiw',r.bf?(T.dayOld||'Taken before the log was added: its position is not kept.'):(T.dayNoPos||'Without a position')));
 const g=DAY.grp.length>1&&DAY.grp.includes(r.id)?DAY.grp:null;
 if(g){const n=dayEl('div','dynx');n.appendChild(dayEl('span','dyiw',(T.dayHere||'Photo {i} of {n} at this point').replace('{i}',g.indexOf(r.id)+1).replace('{n}',g.length)));
  const b=dayEl('button','ghost',T.dayNext||'Next photo here');b.type='button';b.addEventListener('click',()=>{DAY.sel=g[(g.indexOf(r.id)+1)%g.length];dayAfterSelect(true)});n.appendChild(b);box.appendChild(n)}}
/* ---- selecting ---- */
function daySelMark(){document.querySelectorAll('#dyList .dyrow').forEach(b=>b.classList.toggle('sel',b.dataset.id===DAY.sel))}
function daySelect(id,pan){const r=DAY.rows.find(x=>x.id===id);if(!r)return;DAY.sel=id;DAY.grp=[id];
 const me=DAY.pts.find(q=>q.r.id===id);
 if(me){const near=DAY.pts.filter(p=>Math.hypot(p.x-me.x,p.y-me.y)<=8).sort((a,b)=>dayShown(a.r)-dayShown(b.r));if(near.length>1)DAY.grp=near.map(p=>p.r.id)}
 dayAfterSelect(pan)}
/* pan is true when the choice came from the list: bring the point into view (the zoom is left as it is) */
function dayAfterSelect(pan){const r=DAY.rows.find(x=>x.id===DAY.sel);
 if(r&&r.lat!=null&&pan){const m=DAY.m;dayMapSize();const p=dayProj(r.lat,r.lon,m.z),sx=p[0]-m.cx+m.w/2,sy=p[1]-m.cy+m.h/2;
  if(sx<30||sy<30||sx>m.w-70||sy>m.h-30){dayCenter(r.lat,r.lon,Math.round(m.z));daySchedule()}}
 daySelMark();dayInfo();dayDraw();dayPlace();
 /* a choice from the list brings the map and its callout to the top; a tap on the map only makes sure the callout is in view */
 try{if(pan){const mc=document.querySelector('.dymapc');if(mc)mc.scrollIntoView({block:'start'})}else if(r){$('dyInfo').scrollIntoView({block:'nearest'})}}catch(e){}}
/* ---- the map (no library): web-mercator, a tile layer of plain images, and a canvas of points ---- */
function dayProj(lat,lon,z){const s=256*Math.pow(2,z),sn=Math.sin(Math.max(-85.0511,Math.min(85.0511,lat))*Math.PI/180);
 return [(lon+180)/360*s,(0.5-Math.log((1+sn)/(1-sn))/(4*Math.PI))*s]}
function dayMapSize(){const b=$('dyMap'),m=DAY.m;if(!b)return false;const w=b.clientWidth,h=b.clientHeight,dpr=Math.min(3,window.devicePixelRatio||1);
 if(w&&h&&(m.w!==w||m.h!==h||m.dpr!==dpr)){m.w=w;m.h=h;m.dpr=dpr;const c=$('dyCv');c.width=Math.round(w*dpr);c.height=Math.round(h*dpr)}return !!m.w}
function dayClamp(){const m=DAY.m,S=256*Math.pow(2,m.z);m.cx=Math.max(0,Math.min(S,m.cx));m.cy=Math.max(0,Math.min(S,m.cy))}
function dayCenter(lat,lon,z){const m=DAY.m,p=dayProj(lat,lon,z);m.z=z;m.cx=p[0];m.cy=p[1];dayClamp()}
function dayZoomAt(ax,ay,nz){const m=DAY.m;nz=Math.max(DAY_ZMIN,Math.min(DAY_ZMAX,nz));if(nz===m.z)return;const f=Math.pow(2,nz-m.z),
 wx=m.cx+(ax-m.w/2),wy=m.cy+(ay-m.h/2);m.cx=wx*f-(ax-m.w/2);m.cy=wy*f-(ay-m.h/2);m.z=nz;dayClamp()}
function dayFit(){try{if(!dayMapSize()){setTimeout(()=>{if(DAY.open)dayFit()},60);return}
 const m=DAY.m,pts=dayVisible().filter(r=>r.lat!=null);
 if(!pts.length){let c=null;try{if(typeof fix!=='undefined'&&fix&&isFinite(fix.lat))c=[fix.lat,fix.lon]}catch(e){}
  if(c)dayCenter(c[0],c[1],15);else dayCenter(20,30,3);daySchedule();dayDraw();dayPlace();return}
 let x0=1e18,x1=-1e18,y0=1e18,y1=-1e18;for(const r of pts){const p=dayProj(r.lat,r.lon,0);x0=Math.min(x0,p[0]);x1=Math.max(x1,p[0]);y0=Math.min(y0,p[1]);y1=Math.max(y1,p[1])}
 const sx=Math.max(x1-x0,1e-9),sy=Math.max(y1-y0,1e-9),k=Math.min((m.w-90)/sx,(m.h-90)/sy);
 const z=Math.max(DAY_ZMIN,Math.min(17,Math.floor(Math.log2(Math.max(k,1e-9)))));
 const f=Math.pow(2,z);m.z=z;m.cx=(x0+x1)/2*f;m.cy=(y0+y1)/2*f;dayClamp();daySchedule();dayDraw();dayPlace()}catch(e){}}
function dayRedraw(){if(DAY.rt)return;DAY.rt=setTimeout(()=>{DAY.rt=0;dayDraw();dayPlace()},16)}
function daySchedule(){clearTimeout(DAY.tt);DAY.tt=setTimeout(dayTiles,150)}
function daySnap(){const m=DAY.m;if(!m.w)return;dayZoomAt(m.w/2,m.h/2,Math.round(m.z));dayRedraw();daySchedule()}
function dayGrid(g){const m=DAY.m,st=80,ox=(m.cx-m.w/2)%st,oy=(m.cy-m.h/2)%st;g.strokeStyle='rgba(120,130,140,.28)';g.lineWidth=1;g.beginPath();
 for(let x=-ox;x<m.w;x+=st){g.moveTo(Math.round(x)+.5,0);g.lineTo(Math.round(x)+.5,m.h)}
 for(let y=-oy;y<m.h;y+=st){g.moveTo(0,Math.round(y)+.5);g.lineTo(m.w,Math.round(y)+.5)}g.stroke()}
function dayScale(g){const m=DAY.m,c=(()=>{const n=Math.PI-2*Math.PI*m.cy/(256*Math.pow(2,m.z));return Math.atan(0.5*(Math.exp(n)-Math.exp(-n)))})(),
 mpp=156543.03392*Math.cos(c)/Math.pow(2,m.z);let len=1,px=0;
 for(const L of [1,2,5,10,20,50,100,200,500,1000,2000,5000,10000,20000,50000,100000,200000,500000,1000000,2000000,5000000]){const p=L/mpp;if(p<=100){len=L;px=p}else break}
 if(!px)return;const label=len>=1000?(len/1000)+' km':len+' m',x=10,y=m.h-18;
 g.font='600 12px system-ui,sans-serif';const tw=g.measureText(label).width;
 g.fillStyle='rgba(255,255,255,.85)';g.fillRect(x-6,y-24,Math.max(px,tw)+12,36);
 g.strokeStyle='#14181D';g.lineWidth=2;g.beginPath();g.moveTo(x,y-6);g.lineTo(x,y+4);g.lineTo(x+px,y+4);g.lineTo(x+px,y-6);g.stroke();
 g.fillStyle='#14181D';g.textAlign='left';g.fillText(label,x,y-9)}
function dayGlyph(g,c,x,y){g.save();g.translate(x,y);g.lineCap='round';g.lineJoin='round';g.lineWidth=2.6;g.strokeStyle=c==='wait'?'#1B1300':'#fff';g.fillStyle=g.strokeStyle;g.beginPath();
 if(c==='ok'){g.moveTo(-4.5,0.5);g.lineTo(-1.2,3.8);g.lineTo(4.8,-3.2);g.stroke()}
 else if(c==='wait'){g.moveTo(0,-5);g.lineTo(0,1);g.stroke();g.beginPath();g.arc(0,4.6,1.5,0,7);g.fill()}
 else if(c==='cloud'){g.moveTo(0,5);g.lineTo(0,-4.5);g.moveTo(-4,-0.8);g.lineTo(0,-4.8);g.lineTo(4,-0.8);g.stroke()}
 else{g.moveTo(-4,-4);g.lineTo(4,4);g.moveTo(4,-4);g.lineTo(-4,4);g.stroke()}g.restore()}
function dayDraw(){try{if(!DAY.open||!dayMapSize())return;const m=DAY.m,cv=$('dyCv'),g=cv.getContext('2d');if(!g)return;
 const css=getComputedStyle(document.documentElement),col={ok:css.getPropertyValue('--good').trim()||'#12A36E',wait:css.getPropertyValue('--fair').trim()||'#C98A12',
  cloud:css.getPropertyValue('--accent').trim()||'#12A594',ref:css.getPropertyValue('--poor').trim()||'#D24B4B'};
 g.setTransform(m.dpr,0,0,m.dpr,0,0);g.clearRect(0,0,m.w,m.h);
 if(!DAY.tiles||DAY.off)dayGrid(g);
 const pts=[];for(const r of dayVisible()){if(r.lat==null)continue;const p=dayProj(r.lat,r.lon,m.z),x=p[0]-m.cx+m.w/2,y=p[1]-m.cy+m.h/2;
  if(x<-30||y<-30||x>m.w+30||y>m.h+30)continue;pts.push({r:r,x:x,y:y,c:daySet(r)})}
 pts.sort((a,b)=>dayShown(a.r)-dayShown(b.r));DAY.pts=pts;
 const cells=new Map();
 for(const p of pts){const k=Math.round(p.x/14)+':'+Math.round(p.y/14);(cells.get(k)||cells.set(k,[]).get(k)).push(p)}
 const draw=p=>{g.beginPath();g.arc(p.x,p.y,12,0,7);g.fillStyle='rgba(0,0,0,.38)';g.fill();g.beginPath();g.arc(p.x,p.y,10.5,0,7);g.fillStyle='#fff';g.fill();
  g.beginPath();g.arc(p.x,p.y,8.4,0,7);g.fillStyle=col[p.c];g.fill();dayGlyph(g,p.c,p.x,p.y)};
 for(const p of pts)if(p.r.id!==DAY.sel)draw(p);
 const sp=pts.find(p=>p.r.id===DAY.sel);
 if(sp){g.beginPath();g.arc(sp.x,sp.y,19,0,7);g.lineWidth=3.5;g.strokeStyle='#14181D';g.stroke();g.beginPath();g.arc(sp.x,sp.y,19,0,7);g.lineWidth=1.5;g.strokeStyle='#fff';g.stroke();draw(sp)}
 g.font='800 11px system-ui,sans-serif';g.textAlign='center';g.textBaseline='middle';
 cells.forEach(a=>{if(a.length>1){const p=a[a.length-1],w=a.length>9?18:14;g.beginPath();g.arc(p.x+10,p.y-11,w/2+1,0,7);g.fillStyle='#14181D';g.fill();
   g.fillStyle='#fff';g.fillText(a.length>99?'99+':String(a.length),p.x+10,p.y-10.5)}});
 g.textBaseline='alphabetic';dayScale(g)}catch(e){}}
function dayPlace(){try{const m=DAY.m;DAY.tl.forEach(t=>{const sz=256*Math.pow(2,m.z-t.z);t.el.style.width=(sz+0.6)+'px';t.el.style.height=(sz+0.6)+'px';
  t.el.style.transform='translate('+(t.x*sz-(m.cx-m.w/2))+'px,'+(t.y*sz-(m.cy-m.h/2))+'px)'})}catch(e){}}
function dayTileClear(){DAY.tl.forEach(t=>{try{t.el.onload=t.el.onerror=null;t.el.remove()}catch(e){}});DAY.tl.clear();DAY.infl=0}
function dayTileGc(){const m=DAY.m,zt=Math.max(DAY_ZMIN,Math.min(DAY_ZMAX,Math.round(m.z)));
 DAY.tl.forEach((t,k)=>{const sz=256*Math.pow(2,m.z-t.z),x=t.x*sz-(m.cx-m.w/2),y=t.y*sz-(m.cy-m.h/2);
  if((t.z!==zt&&DAY.infl<=0)||x>m.w+sz||y>m.h+sz||x+sz<-sz||y+sz<-sz){t.el.onload=t.el.onerror=null;t.el.remove();DAY.tl.delete(k)}})}
function dayTileDone(){DAY.infl=Math.max(0,DAY.infl-1);if(DAY.infl<=0)dayTileGc()}
function dayMsg(t){const e=$('dyMsg');if(e)e.textContent=t||''}
function dayTilesFail(){DAY.off=true;dayTileClear();dayMsg(T.dayMapOff||'The map background is not available. The points are shown without it.');dayDraw()}
/* tiles: only while the screen is open, only after a gesture ends (daySchedule), only the viewport, no retry loop */
function dayTiles(){clearTimeout(DAY.tt);try{if(!DAY.open||!DAY.tiles||DAY.off||!dayMapSize())return;
 const m=DAY.m,zt=Math.max(DAY_ZMIN,Math.min(DAY_ZMAX,Math.round(m.z))),f=Math.pow(2,m.z-zt),n=Math.pow(2,zt),hx=m.w/2/f,hy=m.h/2/f,cx=m.cx/f,cy=m.cy/f;
 const x0=Math.floor((cx-hx)/256),x1=Math.floor((cx+hx)/256),y0=Math.max(0,Math.floor((cy-hy)/256)),y1=Math.min(n-1,Math.floor((cy+hy)/256));
 if((x1-x0+1)*(y1-y0+1)>24)return;
 for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){const key=zt+'/'+x+'/'+y;if(DAY.tl.has(key))continue;
  const im=document.createElement('img'),rec={el:im,z:zt,x:x,y:y};im.className='dyt';im.alt='';im.decoding='async';im.draggable=false;
  im.referrerPolicy='strict-origin';   /* OpenStreetMap needs a Referer; the page itself sends none, this image sends only the site's address */
  im.onload=()=>{im.classList.add('ld');DAY.okT++;dayTileDone()};
  im.onerror=()=>{im.style.visibility='hidden';DAY.errT++;dayTileDone();if(DAY.errT>=3&&!DAY.okT)dayTilesFail()};
  DAY.tl.set(key,rec);DAY.infl++;$('dyTiles').appendChild(im);
  im.src=DAY_TILES.replace('{z}',String(zt)).replace('{x}',String(((x%n)+n)%n)).replace('{y}',String(y))}
 dayPlace();if(DAY.infl<=0)dayTileGc()}catch(e){}}
function dayHit(x,y){let best=null,bd=26;for(const p of DAY.pts){const d=Math.hypot(p.x-x,p.y-y);if(d<=bd){bd=d;best=p}}return best}
function dayTapAt(x,y){const b=dayHit(x,y);
 if(!b){if(DAY.sel){DAY.sel='';DAY.grp=[];daySelMark();dayInfo();dayDraw()}return}
 const grp=DAY.pts.filter(p=>Math.hypot(p.x-b.x,p.y-b.y)<=8).sort((p,q)=>dayShown(p.r)-dayShown(q.r));
 const cur=grp.findIndex(p=>p.r.id===DAY.sel),i=cur>=0?(cur+1)%grp.length:0;
 DAY.grp=grp.map(p=>p.r.id);DAY.sel=grp[Math.max(0,i)].r.id;dayAfterSelect(false)}
function dayMapInit(){const b=$('dyMap');if(!b||b.dataset.ready)return;b.dataset.ready='1';
 b.addEventListener('pointerdown',e=>{if(e.target.closest&&e.target.closest('.dyctl,.dyat'))return;try{b.setPointerCapture(e.pointerId)}catch(x){}
  DAY.ptr.set(e.pointerId,{x:e.clientX,y:e.clientY});
  if(DAY.ptr.size===1)DAY.g={mode:'pan',x0:e.clientX,y0:e.clientY,t0:Date.now(),moved:false};
  else if(DAY.ptr.size===2){const a=[...DAY.ptr.values()];DAY.g={mode:'pinch',d0:Math.hypot(a[0].x-a[1].x,a[0].y-a[1].y)||1,z0:DAY.m.z,moved:true}}});
 b.addEventListener('pointermove',e=>{const p=DAY.ptr.get(e.pointerId);if(!p||!DAY.g)return;const dx=e.clientX-p.x,dy=e.clientY-p.y,m=DAY.m;p.x=e.clientX;p.y=e.clientY;
  if(DAY.g.mode==='pan'&&DAY.ptr.size===1){if(!DAY.g.moved&&Math.hypot(e.clientX-DAY.g.x0,e.clientY-DAY.g.y0)<8)return;DAY.g.moved=true;m.cx-=dx;m.cy-=dy;dayClamp();dayRedraw()}
  else if(DAY.g.mode==='pinch'&&DAY.ptr.size===2){const a=[...DAY.ptr.values()],d=Math.hypot(a[0].x-a[1].x,a[0].y-a[1].y)||1,r=b.getBoundingClientRect();
   dayZoomAt((a[0].x+a[1].x)/2-r.left,(a[0].y+a[1].y)/2-r.top,DAY.g.z0+Math.log2(d/DAY.g.d0));dayRedraw()}});
 const end=e=>{if(!DAY.ptr.delete(e.pointerId)||!DAY.g)return;const g=DAY.g;
  if(g.mode==='pan'&&!g.moved&&e.type==='pointerup'&&Date.now()-g.t0<700){const r=b.getBoundingClientRect();dayTapAt(e.clientX-r.left,e.clientY-r.top)}
  if(DAY.ptr.size===0){DAY.g=null;if(g.moved)daySnap()}else if(g.mode==='pinch'){const a=[...DAY.ptr.values()][0];DAY.g={mode:'pan',x0:a.x,y0:a.y,t0:0,moved:true}}};
 b.addEventListener('pointerup',end);b.addEventListener('pointercancel',end);
 b.addEventListener('wheel',e=>{e.preventDefault();const r=b.getBoundingClientRect();dayZoomAt(e.clientX-r.left,e.clientY-r.top,DAY.m.z-e.deltaY/400);dayRedraw();
  clearTimeout(DAY.wt);DAY.wt=setTimeout(daySnap,200)},{passive:false});
 const zb=d=>{dayMapSize();const m=DAY.m;dayZoomAt(m.w/2,m.h/2,Math.round(m.z)+d);dayRedraw();daySchedule()};
 $('dyZin').addEventListener('click',()=>zb(1));$('dyZout').addEventListener('click',()=>zb(-1));$('dyFit').addEventListener('click',()=>dayFit());
 if(typeof ResizeObserver==='function')try{new ResizeObserver(()=>{if(DAY.open){dayMapSize();dayRedraw()}}).observe(b)}catch(e){}}
/* ---- opening and closing: one history entry, so the Back key closes the log and nothing else ---- */
async function dayOpen(){try{if(DAY.open)return;DAY.open=true;DAY.off=false;DAY.errT=0;DAY.okT=0;dayMapInit();dayText();dayMsg('');
 $('dayScreen').classList.remove('hide');document.body.style.overflow='hidden';
 try{history.pushState({day:1},'');DAY.pushed=true}catch(e){DAY.pushed=false}
 DAY.prev=document.activeElement;try{$('dyClose').focus()}catch(e){}
 DAY.fit=true;DAY.sel='';DAY.grp=[];DAY.filter='all';const today=dayKey(NOW());DAY.day=today;
 await dayLoad(today,false);dayFixClock();daySchedule()}catch(e){}}
function dayHide(){try{if(!DAY.open)return;DAY.open=false;DAY.tok++;clearTimeout(DAY.tt);clearTimeout(DAY.rt);DAY.rt=0;dayTileClear();
 $('dyClearSheet').classList.add('hide');$('dayScreen').classList.add('hide');document.body.style.overflow='';DAY.ptr.clear();DAY.g=null;
 try{if(DAY.prev&&DAY.prev.focus)DAY.prev.focus()}catch(e){}}catch(e){}}
function dayClose(){try{if(!DAY.open)return;if(DAY.pushed){DAY.pushed=false;DAY.back=true;history.back();setTimeout(()=>{if(DAY.open)dayHide()},450)}else dayHide()}catch(e){dayHide()}}
window.addEventListener('popstate',()=>{if(DAY.open){DAY.pushed=false;dayHide()}DAY.back=false});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&DAY.open&&$('dyClearSheet').classList.contains('hide'))dayClose()});
document.addEventListener('securitypolicyviolation',e=>{try{if(DAY.open&&/^img-src/.test(e.violatedDirective||'')&&String(e.blockedURI||'').indexOf('tile.openstreetmap.org')>=0)dayTilesFail()}catch(x){}});
try{window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change',()=>{if(DAY.open)dayDraw()})}catch(e){}
(function(){try{const need=['dayScreen','dyClose','dyDate','dySw','dyClr','dyClearYes','dyClearNo','dyClearSheet'];if(need.some(i=>!$(i)))return;
 $('dyClose').addEventListener('click',dayClose);
 $('dyDate').addEventListener('change',()=>{const v=$('dyDate').value;if(/^\d{4}-\d{2}-\d{2}$/.test(v))dayPick(v)});
 $('dySw').addEventListener('change',()=>{DAY.tiles=$('dySw').checked;keep('biruni-day-tiles',DAY.tiles?'1':'0');DAY.off=false;DAY.errT=0;dayMsg('');
  if(!DAY.tiles)dayTileClear();else daySchedule();dayDraw()});
 $('dyClr').addEventListener('click',()=>$('dyClearSheet').classList.remove('hide'));
 $('dyClearNo').addEventListener('click',()=>$('dyClearSheet').classList.add('hide'));
 $('dyClearSheet').addEventListener('click',e=>{if(e.target===$('dyClearSheet'))$('dyClearSheet').classList.add('hide')});
 $('dyClearYes').addEventListener('click',()=>{$('dyClearSheet').classList.add('hide');
  dayQueue(()=>dayTx('readwrite',s=>s.clear()).then(()=>{DAY.sel='';DAY.grp=[];DAY.rows=[];DAY.strip={};if(typeof toast==='function')toast(T.dayCleared||'The log was cleared.');
   dayEntry();if(DAY.open)dayLoad(DAY.day,true)}))});
 dayEntryMake();setTimeout(dayBoot,1500)}catch(e){}})();"""

JS = (_JS.replace("__RET__", str(DAY_RETENTION_DAYS)).replace("__MAX__", str(DAY_MAX_ROWS))
      .replace("__TILES__", DAY_TILES))


def texts(tr):
    return {
        "dayBtn": tr("Photo log"),
        "dayTitle": tr("Photos taken during the day"),
        "dayClose": tr("Close"),
        "dayToday": tr("Today"),
        "dayYest": tr("Yesterday"),
        "dayPick": tr("Choose a day"),
        "dayNone": tr("No photos were recorded on this day."),
        "dayLeft": tr("Photos not at the office yet"),
        "dayAllOk": tr("Everything reached the office"),
        "dayOfAll": tr("{a} of {b} reached the office"),
        "dayTotal": tr("Photos taken"),
        "dayOffice": tr("Reached the office"),
        "dayOffice2": tr("Reached the office (two copies)"),
        "dayCloud": tr("In the cloud, on the way to the office"),
        "dayWait": tr("Not sent yet"),
        "dayPrev": tr("Preview at the office, original not sent yet"),
        "dayRefused": tr("Refused by the office"),
        "dayWhy": tr("Reason: {why}"),
        "dayNoPos": tr("Without a position"),
        "dayHeld": tr("Still kept on this phone"),
        "dayFirst": tr("First photo"),
        "dayLast": tr("Last photo"),
        "dayByKind": tr("By kind"),
        "dayStats": tr("Statistics of the day"),
        "dayList": tr("Photos of the day"),
        "dayTaken": tr("Taken"),
        "dayState": tr("State"),
        "dayStateAt": tr("Last update"),
        "dayAcc": tr("Accuracy ± {m} m"),
        "dayHere": tr("Photo {i} of {n} at this point"),
        "dayNext": tr("Next photo here"),
        "dayClock": tr("The phone's clock had not been checked when this photo was taken."),
        "dayOld": tr("Taken before the log was added: its position is not kept."),
        "dayOther": tr("Another work link"),
        "dayMapSw": tr("Map background (OpenStreetMap)"),
        "dayMapNote": tr("The map background is loaded from OpenStreetMap, which learns the area shown and nothing "
                         "about your photos."),
        "dayMapOff": tr("The map background is not available. The points are shown without it."),
        "dayFit": tr("Show all points"),
        "dayZoomIn": tr("Zoom in"),
        "dayZoomOut": tr("Zoom out"),
        "dayPrivacy": tr("This log is kept on this phone only and is never sent. Entries older than {n} days are "
                         "removed."),
        "dayPriv": tr("Private browsing: this log is erased when the page is closed."),
        "dayClear": tr("Clear the log"),
        "dayClearAsk": tr("Clear the whole log from this phone? Photos waiting to be sent are not affected."),
        "dayClearNo": tr("Keep the log"),
        "dayCleared": tr("The log was cleared."),
        "dayFiltAll": tr("All"),
        "dayFiltLeft": tr("Not at the office"),
        "dayFilter": tr("Filter by state"),
        "dayMapTap": tr("Tap a point on the map to see its photo name."),
        "dayStripKey": tr("The number is the photos of that day. A green tick: all reached the office. An amber "
                          "number: photos not at the office yet."),
        "dayNoPoints": tr("No photo in this list has a position to show on the map."),
        "dayLoadErr": tr("The log could not be opened on this phone."),
        "dayEmptyFilter": tr("No photos match this filter."),
    }
