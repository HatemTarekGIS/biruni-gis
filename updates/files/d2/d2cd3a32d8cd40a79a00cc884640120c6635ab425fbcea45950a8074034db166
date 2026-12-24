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
    # the period choice, the nested statistics, the bars and the export
    ".dyper{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:8px 0 10px}"
    ".dypb{min-height:48px;padding:6px 8px;border-radius:14px;border:1.5px solid var(--line);background:var(--card);"
    "color:var(--text);font-size:14px;font-weight:700;line-height:1.25}"
    ".dypb.sel{border-color:var(--accent);background:var(--soft);box-shadow:0 0 0 1.5px var(--accent) inset}"
    ".dyrng{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:0 0 10px}"
    ".dyrng label{display:flex;flex-direction:column;gap:4px;min-width:0;font-size:13px;font-weight:600;color:var(--dim)}"
    ".dyrng input{width:100%;min-width:0;box-sizing:border-box;min-height:48px;padding:0 6px;border-radius:12px;"
    "border:1.5px solid var(--line);background:var(--bg);color:var(--text);font-size:14px;font-weight:600}"
    ".dypw{font-size:14px;font-weight:700;line-height:1.5;margin:0 0 4px}"
    ".dypw small{display:block;font-weight:600;color:var(--dim);font-size:13px}"
    ".dyst.lv1{margin-inline-start:12px}"
    ".dyst.lv2,.dyst.lv3{border-top:0;border-inline-start:2px solid var(--line);padding:5px 0;padding-inline-start:10px;"
    "font-size:14px;color:var(--dim)}"
    ".dyst.lv2{margin-inline-start:12px}.dyst.lv3{margin-inline-start:30px}"
    ".dyst.lv2 .k,.dyst.lv3 .k{color:var(--dim)}"
    ".dyst.tot .k,.dyst.tot .v{font-size:16px;font-weight:800}"
    ".dyst.gone{border:1.5px solid var(--poor);border-radius:12px;padding:9px 10px;margin:8px 0}"
    ".dyst.gone .v{color:var(--poor)}"
    "#dyStRes h3{margin:16px 0 4px}"
    ".dyfut{font-size:13px;line-height:1.5;color:var(--dim);margin:6px 0 0}"
    ".dybars{margin-top:6px}"
    ".dylg{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:12px;color:var(--dim);margin:0 0 8px}"
    ".dylg span{display:inline-flex;align-items:center;gap:6px}"
    ".dybr{display:flex;align-items:center;gap:8px;min-height:30px;font-size:13px}"
    ".dybr .dbl{flex:none;width:62px;color:var(--dim);font-variant-numeric:tabular-nums}"
    ".dybr .dbt{flex:1;min-width:0;display:flex;height:14px;border-radius:7px;background:var(--soft);overflow:hidden}"
    ".dybr .dbo{display:block;height:100%;background:var(--good)}.dybr .dbw{display:block;height:100%;background:var(--fair)}"
    ".dybr .dbn{flex:none;min-width:30px;text-align:end;font-weight:800;font-variant-numeric:tabular-nums}"
    ".dybr .dbx{flex:none;min-width:26px;height:22px;padding:0 6px;border-radius:11px;background:var(--fair);color:#1B1300;"
    "font-size:12px;font-weight:800;display:inline-grid;place-items:center;font-variant-numeric:tabular-nums}"
    ".dybr .dbx.none{visibility:hidden}.dybr.z .dbl,.dybr.z .dbn{opacity:.55}"
    ".dyxp{margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}"
    ".dyxb{width:100%;min-height:52px;margin-top:10px;font-size:16px;display:flex;align-items:center;justify-content:center}"
    ".dyxb.ghost{min-height:48px;font-weight:700}.dyxb:disabled{opacity:.45}"
    ".dyxm{min-height:20px;font-weight:600;color:var(--text)}.dyxm:empty{display:none}"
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
    '<div class="dycard" id="dyStats"><h3 id="dyStH"></h3><div class="dyper" id="dyPer" role="group"></div>'
    '<div class="dyrng hide" id="dyRng"><label><span id="dyFromL"></span><input type="date" id="dyFrom"></label>'
    '<label><span id="dyToL"></span><input type="date" id="dyTo"></label></div>'
    '<div class="dypw" id="dyPerW" aria-live="polite"></div><div id="dyStRes"></div>'
    '<div class="dyxp"><div class="dyset"><span id="dyXListL"></span>'
    '<label class="sw"><input type="checkbox" id="dyXList" checked><span></span></label></div>'
    '<div class="dynote" id="dyXPos"></div>'
    '<button type="button" class="primary dyxb" id="dyXls"></button>'
    '<button type="button" class="ghost dyxb" id="dyTxt"></button>'
    '<button type="button" class="primary dyxb hide" id="dyShare"></button>'
    '<div class="dynote dyxm" id="dyXMsg" role="status" aria-live="polite"></div></div></div>'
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
 pts:[],ptr:new Map(),g:null,fit:true,err:false,m:{cx:0,cy:0,z:3,w:0,h:0,dpr:1},prev:null,
 per:{mode:'day',from:'',to:''},prows:null,pP:null,pst:null,ptok:0,wk:null,xf:null,xbusy:false};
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
 const r={id:String(m.id),room:String(room||''),t:t,tu:(m.tu===1||m.tu===true)?1:0,dt:num(m.dt)?m.dt:null,d:'',
  lat:num(m.lat)&&num(m.lon)?m.lat:null,lon:num(m.lat)&&num(m.lon)?m.lon:null,acc:num(m.acc)?Math.round(m.acc*10)/10:null,
  k:String(m.kind||'').slice(0,40),nt:String(m.note||'').slice(0,80),j:'',st:0,pv:0,why:'',at:NOW(),a2:0,bf:0};
 try{const w=m.ws;if(w&&typeof w==='object'&&w.v===1){r.ps=1;r.er=num(w.r)&&w.r>=0?Math.round(w.r*10)/10:null;r.sk=Number.isInteger(w.k)&&w.k>=0&&w.k<=6?w.k:null}}catch(e){}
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
/* the one way a state goes down: what the office refused is sent again (page_notices.py) */
function dayAgain(id){try{if(id==null)return;id=String(id);
 dayQueue(()=>dayTx('readwrite',st=>{const g=st.get(id);g.onsuccess=()=>{const r=g.result;if(!r||r.st!==9)return;
   r.st=0;r.pv=0;r.why='';r.at=NOW();st.put(r)}}).then(dayChanged))}catch(e){}}
function dayChanged(){try{clearTimeout(DAY.ct);DAY.ct=setTimeout(()=>{try{dayEntry();if(DAY.open)dayLoad(DAY.day,true)}catch(e){}},500)}catch(e){}}
/* the keys of the photos still on this phone: a live join, never read from the log's own state */
async function dayHeld(){const s=new Set();s.ok=true;
 try{if(typeof db!=='undefined'&&db){const k=await new Promise(res=>{try{const t=db.transaction('q','readonly'),r=t.objectStore('q').getAllKeys();
   t.oncomplete=()=>res(r.result||[]);t.onerror=t.onabort=()=>res(null)}catch(e){res(null)}});if(k)k.forEach(x=>s.add(String(x)));else s.ok=false}
  else if(!(typeof privMode!=='undefined'&&privMode))s.ok=false}catch(e){s.ok=false}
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
  const r={id:String(k),room:String(x.room||''),t:t,tu:(x.tu||m.tu)?1:0,dt:num(m.dt)?m.dt:null,d:'',lat:num(m.lat)&&num(m.lon)?m.lat:null,lon:num(m.lat)&&num(m.lon)?m.lon:null,
   acc:num(m.acc)?Math.round(m.acc*10)/10:null,k:String(m.kind||'').slice(0,40),nt:String(m.note||'').slice(0,80),j:'',st:st,
   pv:(st===0&&x.prevSent)?1:0,why:String(x.why||'').slice(0,200),at:x.at||NOW(),a2:(st===2||st===3)?(x.at||NOW()):0,bf:1};
  try{const w=m.ws;if(w&&typeof w==='object'&&w.v===1){r.ps=1;r.er=num(w.r)&&w.r>=0?Math.round(w.r*10)/10:null;r.sk=Number.isInteger(w.k)&&w.k>=0&&w.k<=6?w.k:null}}catch(e){}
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
/* ---- the numbers: ONE function computes them all, and the screen and the Excel file read the same result ---- */
function dayPos(r){return r.lat!=null&&r.lon!=null}
function dayPlus(k,n){const d=new Date(dayKeyMs(k));d.setDate(d.getDate()+n);return dayKey(d.getTime())}
function dayToday(){return (DAY.keys&&DAY.keys[0])||dayKey(NOW())}
/* the period: the chosen day, the last 7 or 30 days (up to now, so a photo dated after today still counts), or two dates
   (read as days in the shown time, kept inside what the log keeps, swapped when the first is after the second) */
function dayPeriodNow(today,day){const per=DAY.per,lo=dayPlus(today,-DAY_RET),m=per.mode;
 if(m==='7')return {mode:m,from:dayPlus(today,-6),to:today,open:true,today:today};
 if(m==='30')return {mode:m,from:dayPlus(today,-29),to:today,open:true,today:today};
 if(m==='range'){const cl=k=>/^\d{4}-\d{2}-\d{2}$/.test(k||'')?(k<lo?lo:k>today?today:k):today;let a=cl(per.from),b=cl(per.to);
  if(a>b){const t=a;a=b;b=t}return {mode:m,from:a,to:b,open:false,today:today}}
 const d=day||today;return {mode:'day',from:d,to:d,open:false,today:today}}
function dayPct(a,n){if(!(n>0))return null;let p=Math.round(a*100/n);if(a<n&&p>=100)p=99;if(a>0&&p<=0)p=1;return p}
/* a refusal text from the office: the known ones are shown in the phone's language (the office may use another one) */
function dayWhyKnown(){if(DAY.wk)return DAY.wk;const m=new Map(),keys=['dayR1','dayR2','dayR3','dayR4','dayR5','blocked'];
 try{for(const l of Object.keys(ALL||{})){const t=ALL[l]||{};for(const k of keys)if(typeof t[k]==='string'&&t[k])m.set(t[k],k)}}catch(e){}
 m.set('device blocked','blocked');m.set('403','blocked');DAY.wk=m;return m}
function dayWhyId(raw){const w=String(raw==null?'':raw).trim();if(!w)return 'none';const k=dayWhyKnown().get(w);if(k)return 'k:'+k;
 const h=/^HTTP (\d{3})$/.exec(w);if(h)return 'h:'+h[1];return 't:'+w}
function dayWhyText(id){if(id==='none')return T.dayNoReason||'No reason was given';
 if(id.indexOf('k:')===0){const k=id.slice(2);return T[k]||(ALL.en&&ALL.en[k])||k}
 if(id.indexOf('h:')===0)return (T.dayWhyHttp||'The office did not accept the photo (code {n})').replace('{n}',id.slice(2));
 return id.slice(2)}
function dayStats(rows,P,held){const s={n:0,ok:0,ok2:0,cloud:0,wait:0,prev:0,ref:0,left:0,nopos:0,pos:0,nokind:0,future:0,gone:null,first:0,last:0,
  pctOk:null,pctLeft:null,kinds:[],reasons:[],days:[],from:P?P.from:'',to:P?P.to:''};
 const dm=new Map(),km=new Map(),wm=new Map(),today=P?P.today:'',chk=!!(held&&held.ok===true);let gone=0;
 const day=k=>{let d=dm.get(k);if(!d){d={d:k,n:0,ok:0,ok2:0,cloud:0,wait:0,prev:0,ref:0,left:0};dm.set(k,d)}return d};
 if(P)for(let k=P.from,i=0;k<=P.to&&i<400;k=dayPlus(k,1),i++)day(k);
 for(const r of rows){const c=daySet(r),D=P?day(r.d):null;s.n++;if(D)D.n++;
  if(c==='ok'){s.ok++;if(D)D.ok++;if(r.st===3){s.ok2++;if(D)D.ok2++}}
  else{s.left++;if(D)D.left++;
   if(c==='cloud'){s.cloud++;if(D)D.cloud++;if(chk&&!held.has(r.id))gone++}
   else if(c==='ref'){s.ref++;if(D)D.ref++;const id=dayWhyId(r.why);wm.set(id,(wm.get(id)||0)+1)}
   else{s.wait++;if(D)D.wait++;if(r.pv){s.prev++;if(D)D.prev++}if(chk&&!held.has(r.id))gone++}}
  if(dayPos(r))s.pos++;else s.nopos++;
  const k=r.k||'';if(k)km.set(k,(km.get(k)||0)+1);else s.nokind++;
  const t=dayShown(r);if(!s.first||t<s.first)s.first=t;if(t>s.last)s.last=t;
  if(today&&r.d>today)s.future++}
 s.gone=chk?gone:null;
 s.kinds=[...km].map(x=>({k:x[0],n:x[1]})).sort((a,b)=>b.n-a.n||(a.k<b.k?-1:a.k>b.k?1:0));
 s.reasons=[...wm].map(x=>({id:x[0],n:x[1]})).sort((a,b)=>b.n-a.n||(a.id<b.id?-1:a.id>b.id?1:0));
 s.days=[...dm.values()].sort((a,b)=>a.d<b.d?-1:a.d>b.d?1:0);
 if(s.days.length){s.from=s.days[0].d;s.to=s.days[s.days.length-1].d}
 s.pctOk=dayPct(s.ok,s.n);s.pctLeft=s.pctOk==null?null:100-s.pctOk;return s}
function dayTally(rows){return dayStats(rows,null,null)}
/* the invariants of a result: an empty list means every number agrees with every other */
function dayCheck(s){const bad=[],sum=a=>a.reduce((x,y)=>x+y.n,0);
 if(s.n!==s.ok+s.cloud+s.wait+s.ref)bad.push('total');if(s.left!==s.cloud+s.wait+s.ref)bad.push('left');
 if(s.ok2>s.ok)bad.push('two');if(s.prev>s.wait)bad.push('prev');
 if(sum(s.kinds)+s.nokind!==s.n)bad.push('kinds');if(sum(s.reasons)!==s.ref)bad.push('why');
 if(s.pos+s.nopos!==s.n)bad.push('pos');if(s.gone!=null&&s.gone>s.cloud+s.wait)bad.push('gone');
 if(s.days.length){for(const f of ['n','ok','ok2','cloud','wait','prev','ref','left'])if(s.days.reduce((x,d)=>x+d[f],0)!==s[f])bad.push('days.'+f);
  for(const d of s.days)if(d.n!==d.ok+d.cloud+d.wait+d.ref||d.ok2>d.ok||d.prev>d.wait||d.left!==d.cloud+d.wait+d.ref)bad.push('day '+d.d)}
 return bad}
async function dayLoad(day,again){const tok=++DAY.tok;if(!again||day!==DAY.day){DAY.fit=true}DAY.day=day;
 const keys=dayLastDays();let rng=await dayRange(keys[keys.length-1],keys[0]);if(!Array.isArray(rng))rng=[];
 const by={};for(const r of rng)(by[r.d]||(by[r.d]=[])).push(r);
 let cur=by[day];if(!cur)cur=keys.includes(day)?[]:await dayOne(day);
 const P=dayPeriodNow(keys[0],day);let pr=null;if(P.mode!=='day')pr=await dayRange(P.from,P.open?'9999-12-31':P.to);
 const held=await dayHeld(),d=await dayDb();if(tok!==DAY.tok)return;
 DAY.err=!d;DAY.strip=by;DAY.keys=keys;DAY.held=held;DAY.rows=cur.slice().sort((a,b)=>dayShown(b)-dayShown(a));
 DAY.ptok++;DAY.pP=P;DAY.prows=pr||DAY.rows;if(P.mode==='range'){DAY.per.from=P.from;DAY.per.to=P.to}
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
 $('dySw').checked=DAY.tiles;$('dyPrivW').classList.toggle('hide',typeof privMode==='undefined'||!privMode);dayPerDraw();dayStatTexts()}catch(e){}}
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
/* ---- the statistics card: the period, the numbers nested under their parents, the bars, the export ---- */
function dayPerWords(s){const f=k=>dayFmt({year:'numeric',month:'long',day:'numeric'}).format(new Date(dayKeyMs(k)));
 if(!s.from)return {a:'',b:''};
 if(s.from===s.to)return {a:dayLong(dayKeyMs(s.from)),b:''};
 const w=(T.dayFromTo||'From {a} to {b}').replace('{a}',f(s.from)).replace('{b}',f(s.to));
 return {a:DAY.per.mode==='7'?(T.dayPer7||'Last 7 days'):DAY.per.mode==='30'?(T.dayPer30||'Last 30 days'):'',b:w}}
function dayPerDraw(){const box=$('dyPer');if(!box)return;box.textContent='';
 for(const [m,t] of [['day',T.dayPerDay||'Chosen day'],['7',T.dayPer7||'Last 7 days'],['30',T.dayPer30||'Last 30 days'],['range',T.dayPerRng||'Between two dates']]){
  const b=dayEl('button','dypb',t);b.type='button';b.dataset.m=m;b.addEventListener('click',()=>dayPerSet(m));box.appendChild(b)}
 dayPerMark()}
function dayPerMark(){try{document.querySelectorAll('#dyPer .dypb').forEach(b=>{const on=b.dataset.m===DAY.per.mode;b.classList.toggle('sel',on);b.setAttribute('aria-pressed',on?'true':'false')});
 $('dyRng').classList.toggle('hide',DAY.per.mode!=='range');
 if(DAY.per.mode==='range'){const P=DAY.pP||dayPeriodNow(dayToday(),DAY.day),t=dayToday();
  for(const [id,v] of [['dyFrom',P.from],['dyTo',P.to]]){const e=$(id);e.min=dayPlus(t,-DAY_RET);e.max=t;if(e.value!==v)e.value=v}}}catch(e){}}
function dayPerSet(m){if(DAY.per.mode===m)return;
 if(m==='range'&&!/^\d{4}-\d{2}-\d{2}$/.test(DAY.per.from||'')){DAY.per.from=DAY.day;DAY.per.to=dayToday()}
 DAY.per.mode=m;dayPerReload()}
function dayRangeChange(){const a=$('dyFrom').value,b=$('dyTo').value,ok=/^\d{4}-\d{2}-\d{2}$/;
 if(!ok.test(a)||!ok.test(b))return;DAY.per.from=a;DAY.per.to=b;dayPerReload()}
/* the rows of the period are read again (not the whole screen): the map and the list stay as they are */
async function dayPerReload(){const tok=++DAY.ptok;const P=dayPeriodNow(dayToday(),DAY.day);let pr=DAY.rows;
 if(P.mode!=='day')pr=await dayRange(P.from,P.open?'9999-12-31':P.to);
 if(tok!==DAY.ptok)return;if(P.mode==='range'){DAY.per.from=P.from;DAY.per.to=P.to}
 DAY.prows=pr;DAY.pP=P;dayXMsg('');$('dyShare').classList.add('hide');dayPaintStats()}
function dayTop(list,max){if(list.length<=max+1)return {top:list,rest:0};return {top:list.slice(0,max),rest:list.slice(max).reduce((x,y)=>x+y.n,0)}}
function dayStatTexts(){const s=(i,v)=>{const e=$(i);if(e)e.textContent=v};
 s('dyStH',DAY.per.mode==='day'?(T.dayStats||'Statistics of the day'):(T.dayStat2||'Statistics of the period'));
 s('dyFromL',T.dayFrom||'From');s('dyToL',T.dayTo||'To');s('dyXListL',T.dayXList||'Include the photo list and positions');
 s('dyXPos',T.dayXPos||'');s('dyXls',T.dayXls||'Export to Excel');s('dyTxt',T.dayTxt||'Send as text');s('dyShare',T.dayShareBtn||'Share the file');
 const e=$('dyXPos');if(e)e.classList.toggle('hide',!$('dyXList').checked)}
function dayShort(ms){return dayFmt({month:'short',day:'numeric'}).format(new Date(ms))}
function dayPaintStats(){try{dayStatTexts();dayPerMark();const box=$('dyStRes'),P=DAY.pP||dayPeriodNow(dayToday(),DAY.day),
  s=DAY.pst=dayStats(DAY.prows||DAY.rows,P,DAY.held),pw=$('dyPerW'),w=dayPerWords(s),multi=s.from!==s.to;
 box.textContent='';pw.textContent='';
 if(w.a&&w.b){pw.appendChild(document.createTextNode(w.a));pw.appendChild(dayEl('small',null,w.b))}else pw.textContent=w.a||w.b;
 $('dyXls').disabled=$('dyTxt').disabled=!s.n;
 if(!s.n){box.appendChild(dayEl('div','dyempty',multi?(T.dayNonePer||'No photos were recorded in this period.'):(T.dayNone||'No photos were recorded on this day.')));return}
 const pc=p=>p==null?null:(T.dayPct||'{p}% of the photos taken').replace('{p}',p),
  R=(k,v,cls,sub,lv)=>box.appendChild(dayRow2(k,v,(cls||'')+(lv?' lv'+lv:''),sub));
 R(T.dayTotal||'Photos taken',s.n,'tot');
 R(T.dayOffice||'Reached the office',s.ok,'okv',pc(s.pctOk),1);
 if(s.ok2)R(T.dayOf2||'of which with two copies',s.ok2,'okv',null,2);
 R(T.dayLeft||'Photos not at the office yet',s.left,s.left?'left':'',pc(s.pctLeft),1);
 if(s.left){R(T.dayCloud||'In the cloud, on the way to the office',s.cloud,'',null,2);
  R(T.dayWait||'Not sent yet',s.wait,s.wait?'left':'',null,2);if(s.prev)R(T.dayOfPrev||'of which a preview reached the office',s.prev,'',null,3);
  R(T.dayRefused||'Refused by the office',s.ref,s.ref?'refv':'',null,2);
  if(s.ref){const t=dayTop(s.reasons,5);for(const x of t.top)R(dayWhyText(x.id),x.n,'',null,3);if(t.rest)R(T.dayOthR||'Other reasons',t.rest,'',null,3)}}
 if(s.gone>0)box.appendChild(dayRow2(T.dayGone||'Not at the office and no longer on this phone',s.gone,'gone',T.dayGoneSub||''));
 if(s.nopos)R(T.dayNoPos||'Without a position',s.nopos);
 const tm=ms=>multi?dayShort(ms)+' '+dayTime(ms):dayTime(ms);
 R(T.dayFirst||'First photo',tm(s.first));R(T.dayLast||'Last photo',tm(s.last));
 if(s.future)box.appendChild(dayEl('p','dyfut',(T.dayFuture||'{n} photos are dated after today: the phone clock may have been wrong when they were taken.').replace('{n}',s.future)));
 if(s.kinds.length){box.appendChild(dayEl('h3',null,T.dayByKind||'By kind'));const t=dayTop(s.kinds,5);
  for(const x of t.top)R(x.k,x.n);if(t.rest)R(T.dayOthK||'Other kinds',t.rest);if(s.nokind)R(T.dayNoKind||'No kind',s.nokind)}
 if(s.days.length>1){const wr=dayEl('div','dybars'),mx=Math.max(1,...s.days.map(d=>d.n));wr.appendChild(dayEl('h3',null,T.dayPerDays||'Photos per day'));
  const lg=dayEl('div','dylg');
  for(const [c,t] of [['ok',T.dayOffice||'Reached the office'],['wait',T.dayLeft||'Photos not at the office yet']]){const sp=dayEl('span');sp.appendChild(dayEl('i','dyc '+c));sp.appendChild(dayEl('span',null,t));lg.appendChild(sp)}
  wr.appendChild(lg);
  for(const d of s.days){const row=dayEl('div','dybr'+(d.n?'':' z')),l=dayEl('span','dbl'),bd=document.createElement('bdi');bd.textContent=dayShort(dayKeyMs(d.d));l.appendChild(bd);row.appendChild(l);
   const tr=dayEl('span','dbt'),a=dayEl('i','dbo'),b=dayEl('i','dbw');a.style.width=(d.ok*100/mx)+'%';b.style.width=(d.left*100/mx)+'%';
   if(d.ok)a.style.minWidth='3px';if(d.left)b.style.minWidth='3px';tr.appendChild(a);tr.appendChild(b);row.appendChild(tr);
   const nn=dayEl('b','dbn'),b2=document.createElement('bdi');b2.textContent=String(d.n);nn.appendChild(b2);row.appendChild(nn);
   row.appendChild(dayEl('span','dbx'+(d.left?'':' none'),String(d.left)));
   row.setAttribute('aria-label',dayShort(dayKeyMs(d.d))+': '+d.n+' · '+(T.dayOffice||'Reached the office')+' '+d.ok+' · '+(T.dayLeft||'Photos not at the office yet')+' '+d.left);
   wr.appendChild(row)}
  box.appendChild(wr)}}catch(e){}}
/* ---- the Excel file: written here with no library. An .xlsx is a zip of small XML files; the entries are stored, not
   compressed (CRC-32 and UTF-8 names). Text goes in as plain strings, never as formulas; dates and times are real Excel
   dates, numbers are real numbers. The file holds no picture, no key, no link and no room code. ---- */
const DAY_MIME='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
const DAY_CRCT=(function(){const t=new Uint32Array(256);for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=(c&1)?(0xEDB88320^(c>>>1)):(c>>>1);t[n]=c>>>0}return t})();
function dayCrc(u){let c=0xFFFFFFFF;for(let i=0;i<u.length;i++)c=DAY_CRCT[(c^u[i])&255]^(c>>>8);return (c^0xFFFFFFFF)>>>0}
function dayZip(files){const enc=new TextEncoder(),nw=new Date(),yr=Math.max(1980,nw.getFullYear()),
  dd=((yr-1980)<<9)|((nw.getMonth()+1)<<5)|nw.getDate(),tt=(nw.getHours()<<11)|(nw.getMinutes()<<5)|(nw.getSeconds()>>1),L=[];let total=22;
 for(const f of files){const nm=enc.encode(f.n);L.push({nm:nm,d:f.d,crc:dayCrc(f.d),off:0});total+=30+nm.length+f.d.length+46+nm.length}
 const out=new Uint8Array(total),v=new DataView(out.buffer);let p=0;
 for(const e of L){e.off=p;v.setUint32(p,0x04034b50,true);v.setUint16(p+4,20,true);v.setUint16(p+6,0x0800,true);v.setUint16(p+8,0,true);
  v.setUint16(p+10,tt,true);v.setUint16(p+12,dd,true);v.setUint32(p+14,e.crc,true);v.setUint32(p+18,e.d.length,true);v.setUint32(p+22,e.d.length,true);
  v.setUint16(p+26,e.nm.length,true);v.setUint16(p+28,0,true);out.set(e.nm,p+30);out.set(e.d,p+30+e.nm.length);p+=30+e.nm.length+e.d.length}
 const cd=p;
 for(const e of L){v.setUint32(p,0x02014b50,true);v.setUint16(p+4,20,true);v.setUint16(p+6,20,true);v.setUint16(p+8,0x0800,true);v.setUint16(p+10,0,true);
  v.setUint16(p+12,tt,true);v.setUint16(p+14,dd,true);v.setUint32(p+16,e.crc,true);v.setUint32(p+20,e.d.length,true);v.setUint32(p+24,e.d.length,true);
  v.setUint16(p+28,e.nm.length,true);v.setUint16(p+30,0,true);v.setUint16(p+32,0,true);v.setUint16(p+34,0,true);v.setUint16(p+36,0,true);
  v.setUint32(p+38,0,true);v.setUint32(p+42,e.off,true);out.set(e.nm,p+46);p+=46+e.nm.length}
 v.setUint32(p,0x06054b50,true);v.setUint16(p+4,0,true);v.setUint16(p+6,0,true);v.setUint16(p+8,L.length,true);v.setUint16(p+10,L.length,true);
 v.setUint32(p+12,p-cd,true);v.setUint32(p+16,cd,true);v.setUint16(p+20,0,true);return out}
/* text for an XML file: characters XML 1.0 forbids are dropped (control characters, lone surrogates, U+FFFE/U+FFFF) and the five
   special ones are escaped; the rest of Unicode, emoji included, stays */
function dayXclean(v){const s=String(v==null?'':v);let o='';
 for(let i=0;i<s.length;i++){const c=s.charCodeAt(i);
  if(c>=0xD800&&c<=0xDBFF){const d=s.charCodeAt(i+1);if(d>=0xDC00&&d<=0xDFFF){o+=s.charAt(i)+s.charAt(i+1);i++}continue}
  if(c>=0xDC00&&c<=0xDFFF)continue;
  if(c===9||c===10||c===13||(c>=0x20&&c<0x7F)||(c>=0xA0&&c<=0xD7FF)||(c>=0xE000&&c<=0xFFFD))o+=s.charAt(i)}
 return o}
function dayXs(v){return dayXclean(v).replace(/[&<>"]/g,m=>m==='&'?'&amp;':m==='<'?'&lt;':m==='>'?'&gt;':'&quot;')}
function dayXcol(i){let s='';for(i++;i>0;i=Math.floor((i-1)/26))s=String.fromCharCode(65+(i-1)%26)+s;return s}
/* styles (see DAY_STYLES): 1 header, 2 date, 3 time, 4 date and time, 5 coordinate, 6 metres, 7 title, 8 bold, 9 text that starts with
   = + - @ (kept as text even if the cell is edited), 10 percent, 11 and 12 totals, 13 section heading */
function dayXtext(v,st){const s=String(v==null?'':v);if(s===''&&st==null)return null;
 return {t:'s',v:s,st:st!=null?st:(/^[=+\-@\t\r]/.test(s)?9:0)}}
function dayXnum(v,st){return (typeof v==='number'&&isFinite(v))?{t:'n',v:v,st:st||0}:null}
function dayXser(ms){const d=new Date(ms);return Date.UTC(d.getFullYear(),d.getMonth(),d.getDate(),d.getHours(),d.getMinutes(),d.getSeconds())/864e5+25569}
function dayXday(ms){const d=new Date(ms);return Date.UTC(d.getFullYear(),d.getMonth(),d.getDate())/864e5+25569}
function dayXtime(ms){const d=new Date(ms);return (d.getHours()*3600+d.getMinutes()*60+d.getSeconds())/86400}
function dayXkey(k){const p=String(k).split('-');return Date.UTC(+p[0],+p[1]-1,+p[2])/864e5+25569}
function dayXsheet(rows,o){const x=[],last=rows.reduce((m,r)=>Math.max(m,r.length),1);
 x.push('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">');
 x.push('<dimension ref="A1:'+dayXcol(last-1)+Math.max(1,rows.length)+'"/>');
 x.push('<sheetViews><sheetView workbookViewId="0"'+(o.rtl?' rightToLeft="1"':'')+(o.sel?' tabSelected="1"':'')+'>'+
  (o.freeze?'<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft" activeCell="A2" sqref="A2"/>':'')+'</sheetView></sheetViews>');
 x.push('<sheetFormatPr defaultRowHeight="15"/>');
 if(o.w&&o.w.length){x.push('<cols>');o.w.forEach((w,i)=>x.push('<col min="'+(i+1)+'" max="'+(i+1)+'" width="'+w+'" customWidth="1"/>'));x.push('</cols>')}
 x.push('<sheetData>');
 for(let ri=0;ri<rows.length;ri++){const r=rows[ri],n=ri+1;x.push('<row r="'+n+'"'+(ri===0&&o.head?' ht="34" customHeight="1"':'')+'>');
  for(let ci=0;ci<r.length;ci++){const c=r[ci];if(!c)continue;const ref=dayXcol(ci)+n,st=c.st?' s="'+c.st+'"':'';
   if(c.t==='n')x.push('<c r="'+ref+'"'+st+'><v>'+c.v+'</v></c>');
   else x.push('<c r="'+ref+'"'+st+' t="inlineStr"><is><t xml:space="preserve">'+dayXs(c.v.slice(0,32000))+'</t></is></c>')}
  x.push('</row>')}
 x.push('</sheetData>');
 if(o.filter&&rows.length>1)x.push('<autoFilter ref="A1:'+dayXcol(last-1)+rows.length+'"/>');
 x.push('<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/></worksheet>');
 return x.join('')}
const DAY_STYLES='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'+
 '<numFmts count="6"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/><numFmt numFmtId="165" formatCode="hh:mm:ss"/><numFmt numFmtId="166" formatCode="yyyy-mm-dd hh:mm:ss"/>'+
 '<numFmt numFmtId="167" formatCode="0.000000"/><numFmt numFmtId="168" formatCode="0.0"/><numFmt numFmtId="169" formatCode="0.0%"/></numFmts>'+
 '<fonts count="4"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font>'+
 '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="15"/><name val="Calibri"/><family val="2"/></font></fonts>'+
 '<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'+
 '<fill><patternFill patternType="solid"><fgColor rgb="FF1F6F68"/><bgColor indexed="64"/></patternFill></fill>'+
 '<fill><patternFill patternType="solid"><fgColor rgb="FFE3EFEE"/><bgColor indexed="64"/></patternFill></fill></fills>'+
 '<borders count="3"><border><left/><right/><top/><bottom/><diagonal/></border>'+
 '<border><left style="thin"><color rgb="FFBFBFBF"/></left><right style="thin"><color rgb="FFBFBFBF"/></right><top style="thin"><color rgb="FFBFBFBF"/></top><bottom style="thin"><color rgb="FFBFBFBF"/></bottom><diagonal/></border>'+
 '<border><left/><right/><top style="thin"><color rgb="FF7F7F7F"/></top><bottom/><diagonal/></border></borders>'+
 '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'+
 '<cellXfs count="14"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'+
 '<xf numFmtId="0" fontId="2" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'+
 '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'+
 '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'+
 '<xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'+
 '<xf numFmtId="167" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'+
 '<xf numFmtId="168" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'+
 '<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1"/>'+
 '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'+
 '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" quotePrefix="1"/>'+
 '<xf numFmtId="169" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'+
 '<xf numFmtId="0" fontId="1" fillId="0" borderId="2" xfId="0" applyFont="1" applyBorder="1"/>'+
 '<xf numFmtId="0" fontId="1" fillId="0" borderId="2" xfId="0" applyFont="1" applyBorder="1"/>'+
 '<xf numFmtId="0" fontId="1" fillId="3" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'+
 '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles><dxfs count="0"/></styleSheet>';
/* a sheet name: at most 31 characters, none of []:*?/\ , no apostrophe at the ends, and not the same as another one */
function dayXname(n,fb,used){let s=String(n||'').replace(/[\[\]:*?\/\\]/g,' ').replace(/\s+/g,' ').trim().replace(/^'+|'+$/g,'').trim();
 s=dayXclean(dayXclean(s).slice(0,31)).trim();
 if(!s)s=fb;let u=s,i=2;while(used.includes(u.toLowerCase())){const sx=' '+i++;u=s.slice(0,31-sx.length)+sx}used.push(u.toLowerCase());return u}
function daySurv(){try{return String((typeof SURVNAME==='string'&&SURVNAME)||($('me')&&$('me').value)||kept('biruni-me')||'').trim().slice(0,40)}catch(e){return ''}}
function dayXlsName(s){const f=k=>/^\d{4}-\d{2}-\d{2}$/.test(k||'')?k:'0000-00-00';return ('Biruni-photo-log_'+f(s.from)+'_'+f(s.to)+'.xlsx').slice(0,80)}
function dayXlsBlob(s,rows,withList){const rtl=typeof LANG==='string'&&(LANG==='ar'||LANG==='fa'),t=(k,d)=>T[k]||d,me=daySurv(),used=[],
  L=v=>dayXtext(v,0),H=v=>dayXtext(v,1),B=v=>dayXtext(v,8),U=v=>dayXtext(v),N=(v,st)=>dayXnum(v,st),S=[],
  n1=dayXname(t('daySh1','Summary'),'Summary',used),n2=withList?dayXname(t('daySh2','Photos'),'Photos',used):'';
 S.push([dayXtext(t('dayBtn','Photo log'),7)]);
 if(me)S.push([B(t('daySurv','Surveyor')),U(me)]);
 const jobs=[...new Set(rows.map(r=>r.j).filter(Boolean))].slice(0,8);
 if(jobs.length)S.push([B(t('dayJob','Job')),U(jobs.join(' | '))]);
 S.push([B(t('dayFrom','From')),N(dayXkey(s.from),2)]);S.push([B(t('dayTo','To')),N(dayXkey(s.to),2)]);
 S.push([B(t('dayExported','Exported')),N(dayXser(NOW()),4)]);S.push([]);
 S.push([dayXtext(t('dayStat2','Statistics of the period'),13),dayXtext('',13)]);
 const row=(k,v,st)=>S.push([L(k),N(v,st)]);
 row(t('dayTotal','Photos taken'),s.n);row(t('dayOffice','Reached the office'),s.ok);row(t('dayOf2','of which with two copies'),s.ok2);
 row(t('dayLeft','Photos not at the office yet'),s.left);row(t('dayCloud','In the cloud'),s.cloud);row(t('dayWait','Not sent yet'),s.wait);
 row(t('dayOfPrev','of which a preview reached the office'),s.prev);row(t('dayRefused','Refused by the office'),s.ref);
 if(s.n)S.push([L(t('dayXPct','Share that reached the office')),N(s.ok/s.n,10)]);
 row(t('dayWithPos','With a position'),s.pos);row(t('dayNoPos','Without a position'),s.nopos);
 if(s.gone!=null)row(t('dayGone','Not at the office and no longer on this phone'),s.gone);
 if(s.n){S.push([L(t('dayFirst','First photo')),N(dayXser(s.first),4)]);S.push([L(t('dayLast','Last photo')),N(dayXser(s.last),4)])}
 S.push([]);S.push([dayXtext(t('dayPerDays','Photos per day'),13),dayXtext('',13)]);
 S.push([H(t('dayXDate','Date')),H(t('dayTotal','Photos taken')),H(t('dayOffice','Reached the office')),H(t('dayOffice2','Reached the office (two copies)')),
  H(t('dayCloud','In the cloud')),H(t('dayWait','Not sent yet')),H(t('dayRefused','Refused by the office')),H(t('dayLeft','Photos not at the office yet'))]);
 for(const d of s.days)S.push([N(dayXkey(d.d),2),N(d.n),N(d.ok),N(d.ok2),N(d.cloud),N(d.wait),N(d.ref),N(d.left)]);
 S.push([dayXtext(t('dayXTotal','Total'),11),N(s.n,12),N(s.ok,12),N(s.ok2,12),N(s.cloud,12),N(s.wait,12),N(s.ref,12),N(s.left,12)]);
 if(s.kinds.length||s.nokind){S.push([]);S.push([dayXtext(t('dayByKind','By kind'),13),dayXtext('',13)]);
  S.push([H(t('dayXKind','Kind')),H(t('dayTotal','Photos taken'))]);
  for(const k of s.kinds)S.push([U(k.k),N(k.n)]);if(s.nokind)S.push([L(t('dayNoKind','No kind')),N(s.nokind)]);
  S.push([dayXtext(t('dayXTotal','Total'),11),N(s.n,12)])}
 if(s.ref){S.push([]);S.push([dayXtext(t('dayReasons','Reasons for refusal'),13),dayXtext('',13)]);
  S.push([H(t('dayXReason','Reason')),H(t('dayTotal','Photos taken'))]);
  for(const x of s.reasons)S.push([U(dayWhyText(x.id)),N(x.n)]);
  S.push([dayXtext(t('dayXTotal','Total'),11),N(s.ref,12)])}
 const sheets=[{name:n1,xml:dayXsheet(S,{rtl:rtl,sel:true,w:[40,16,16,16,16,16,16,18]})}];
 if(withList){const P=[[H(t('dayXNum','Number')),H(t('dayXFile','File name')),H(t('dayXDate','Date')),H(t('dayXTime','Time')),H(t('dayState','State')),
   H(t('dayXAt','Reached the office at')),H(t('dayXLat','Latitude')),H(t('dayXLon','Longitude')),H((t('dayXAcc','Accuracy'))+' (m)'),H(t('dayXKind','Kind')),
   H(t('dayJob','Job')),H(t('dayXNote','Note')),H(t('dayXReason','Reason'))]],stp=rows.some(r=>r&&r.ps===1);
  if(stp)P[0].push(H(t('dayXPosSrc','Position source')),H(t('dayXEstR','Estimated error radius (m)')));
  const srt=rows.slice().sort((a,b)=>dayShown(a)-dayShown(b)||(a.id<b.id?-1:a.id>b.id?1:0));
  srt.forEach((r,i)=>{const ms=dayShown(r),ok=daySet(r)==='ok';
   P.push([N(i+1),dayXtext(dayNameOf(r),0),N(dayXday(ms),2),N(dayXtime(ms),3),L(dayStateText(r)),ok&&r.a2>0?N(dayXser(r.a2),4):null,
    dayPos(r)?N(r.lat,5):null,dayPos(r)?N(r.lon,5):null,N(r.acc,6),U(r.k),U(r.j),U(r.nt),r.st===9?U(dayWhyText(dayWhyId(r.why))):null]);
   if(stp){const row=P[P.length-1],ip=r.ps===1&&typeof r.sk==='number'&&(r.sk<3||typeof r.er!=='number');
    /* three wordings by the fixes behind the estimate (as the office's own report): 4 or more the radius, 3 rough, fewer interpolated; no count = an older phone */
    row.push(r.ps===1?L(ip?(T.walkInterp||'Steps (interpolated)'):(r.sk===3?(T.walkRough||'Steps (rough estimate)'):t('dayXSteps','Steps (estimated)'))):null,
    r.ps===1?(ip?null:(typeof r.er==='number'?N(r.er,6):L(t('dayXNoCal','not calibrated')))):null)}});
  sheets.push({name:n2,xml:dayXsheet(P,{rtl:rtl,freeze:true,filter:true,head:true,w:[8,30,12,10,36,20,12,12,12,16,22,28,34].concat(stp?[24,26]:[])}),filter:(stp?'A1:O':'A1:M')+P.length})}
 const enc=new TextEncoder(),hd='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n',rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships',
  files=[];
 files.push({n:'[Content_Types].xml',d:enc.encode(hd+'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'+
  sheets.map((x,i)=>'<Override PartName="/xl/worksheets/sheet'+(i+1)+'.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>').join('')+
  '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>')});
 files.push({n:'_rels/.rels',d:enc.encode(hd+'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="'+rel+'/officeDocument" Target="xl/workbook.xml"/></Relationships>')});
 files.push({n:'xl/workbook.xml',d:enc.encode(hd+'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="'+rel+'"><bookViews><workbookView activeTab="0"/></bookViews><sheets>'+
  sheets.map((x,i)=>'<sheet name="'+dayXs(x.name)+'" sheetId="'+(i+1)+'" r:id="rId'+(i+1)+'"/>').join('')+'</sheets>'+
  (sheets.some(x=>x.filter)?'<definedNames>'+sheets.map((x,i)=>x.filter?'<definedName name="_xlnm._FilterDatabase" localSheetId="'+i+'" hidden="1">\''+dayXs(x.name)+'\'!$A$1:$M$'+x.filter.slice(4)+'</definedName>':'').join('')+'</definedNames>':'')+'</workbook>')});
 files.push({n:'xl/_rels/workbook.xml.rels',d:enc.encode(hd+'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+
  sheets.map((x,i)=>'<Relationship Id="rId'+(i+1)+'" Type="'+rel+'/worksheet" Target="worksheets/sheet'+(i+1)+'.xml"/>').join('')+
  '<Relationship Id="rId'+(sheets.length+1)+'" Type="'+rel+'/styles" Target="styles.xml"/></Relationships>')});
 files.push({n:'xl/styles.xml',d:enc.encode(DAY_STYLES)});
 sheets.forEach((x,i)=>files.push({n:'xl/worksheets/sheet'+(i+1)+'.xml',d:enc.encode(x.xml)}));
 return new Blob([dayZip(files)],{type:DAY_MIME})}
/* the short message: the statistics only (no positions, no names of photos) */
function dayStatsText(s){const t=(k,d)=>T[k]||d,w=dayPerWords(s),L=[t('dayBtn','Photo log'),w.a&&w.b?w.a+' - '+w.b:(w.a||w.b)],me=daySurv();
 if(me)L.push(t('daySurv','Surveyor')+': '+me);L.push('');
 L.push(t('dayTotal','Photos taken')+': '+s.n);
 L.push(t('dayOffice','Reached the office')+': '+s.ok+(s.pctOk!=null?' ('+s.pctOk+'%)':''));
 L.push(t('dayLeft','Photos not at the office yet')+': '+s.left);
 if(s.left){L.push('  '+t('dayCloud','In the cloud')+': '+s.cloud);L.push('  '+t('dayWait','Not sent yet')+': '+s.wait);L.push('  '+t('dayRefused','Refused by the office')+': '+s.ref)}
 if(s.gone>0)L.push(t('dayGone','Not at the office and no longer on this phone')+': '+s.gone);
 return L.join('\n')}
/* ---- sending: the app (cap xlsx1), else the browser's share sheet, else a download ---- */
function dayXMsg(m){const e=$('dyXMsg');if(e)e.textContent=m||''}
function dayAppMsg(r){if(r&&r.ok&&!r.saved&&r.why==='quota')return T.fileQuota||'The limit for copies saved on this phone is reached, so no copy was kept. You can still send the file now: choose an app.';
 if(r&&r.ok&&r.saved)return r.where==='app'?(T.fileSavedApp||'Kept inside the app on this phone. Send it now to keep a copy outside the app.'):(T.fileSavedDl||'Saved on this phone in Downloads/Biruni. Choose an app to send it.');
 if(r&&r.err==='space')return T.dayXSpace||'Not enough free space on this phone to save the file.';
 return T.dayXFail||'The file could not be made or sent. Try again.'}
function dayDownload(blob,name){const a=document.createElement('a'),u=URL.createObjectURL(blob);a.href=u;a.download=name;a.rel='noopener';a.className='hide';
 document.body.appendChild(a);a.click();setTimeout(()=>{try{a.remove();URL.revokeObjectURL(u)}catch(e){}},60000)}
async function dayCopy(txt){try{if(navigator.clipboard&&navigator.clipboard.writeText){await navigator.clipboard.writeText(txt);return 'copied'}}catch(e){}return 'fail'}
/* 'shared' | 'copied' | 'cancel' | 'fail' */
async function dayTextSend(){const s=DAY.pst;if(!s||!s.n)return 'fail';const txt=dayStatsText(s),title=T.dayBtn||'Photo log';
 if(APP.ok){if(APP.caps.includes('share1')){const r=await appCall('shareText',{title:title,text:txt.slice(0,19000)});if(r&&r.ok)return 'shared'}return await dayCopy(txt)}
 if(navigator.share){try{await navigator.share({title:title,text:txt});return 'shared'}catch(e){if(e&&e.name==='AbortError')return 'cancel'}}
 return await dayCopy(txt)}
async function dayTxtGo(){if(DAY.xbusy)return;DAY.xbusy=true;try{const r=await dayTextSend();dayXMsg(r==='copied'?(T.dayXCopied||'The statistics text was copied. Paste it in WhatsApp or any message.'):r==='fail'?(T.dayXFail||'The file could not be made or sent. Try again.'):'')}
 catch(e){dayXMsg(T.dayXFail||'The file could not be made or sent. Try again.')}finally{DAY.xbusy=false}}
async function daySendFile(blob,name,again){
 if(APP.ok){
  if(appFileOk()&&APP.caps.includes('xlsx1')){const r=await appShareFiles([{blob:blob,name:name}],T.dayXls||'Export to Excel',null);
   if(r&&r.err==='busy')return;dayXMsg(dayAppMsg(r));return}
  /* an app without the Excel capability refuses the name: the statistics go as text, and the person is told why */
  const r=await dayTextSend();dayXMsg((T.dayXOld||'The Excel file needs the new version of the Biruni app. Update the app to send it.')+(r==='copied'?' '+(T.dayXCopied||''):''));return}
 let file=null;try{file=new File([blob],name,{type:DAY_MIME})}catch(e){}
 if(file&&navigator.share&&navigator.canShare){let can=false;try{can=navigator.canShare({files:[file]})}catch(e){}
  if(can){try{await navigator.share({files:[file],title:T.dayBtn||'Photo log'});dayXMsg('');$('dyShare').classList.add('hide');return}
   catch(e){const n=e&&e.name;
    if(n==='AbortError'){dayXMsg('');return}
    /* the page's permission to share ran out while the file was being made: a second press is a fresh permission */
    if(n==='NotAllowedError'&&!again&&navigator.userActivation&&navigator.userActivation.isActive===false){$('dyShare').classList.remove('hide');
     dayXMsg(T.dayXAgain||'Press Share to choose an app.');return}
    /* any other failure (Chrome on Android refuses an Excel file in its share sheet): the file goes to Downloads */}}}
 dayDownload(blob,name);$('dyShare').classList.add('hide');dayXMsg(T.dayXDown||'The file is in Downloads on this phone. Open WhatsApp and attach it from there.')}
/* the button: the file is made at once and without waiting (the browser's share needs the press to be recent) */
async function dayXlsGo(){if(DAY.xbusy)return;const s=DAY.pst;if(!s||!s.n)return;DAY.xbusy=true;
 try{dayXMsg('');const rows=DAY.prows||DAY.rows,blob=dayXlsBlob(s,rows,$('dyXList').checked),name=dayXlsName(s);DAY.xf={blob:blob,name:name};
  await daySendFile(blob,name,false)}
 catch(e){dayXMsg(T.dayXFail||'The file could not be made or sent. Try again.')}finally{DAY.xbusy=false}}
async function dayShareGo(){if(DAY.xbusy||!DAY.xf)return;DAY.xbusy=true;$('dyShare').classList.add('hide');
 try{await daySendFile(DAY.xf.blob,DAY.xf.name,true)}catch(e){dayXMsg(T.dayXFail||'The file could not be made or sent. Try again.')}finally{DAY.xbusy=false}}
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
 if(r.st===9)box.appendChild(dayEl('div','dyiw why',(T.dayWhy||'Reason: {why}').replace('{why}',dayWhyText(dayWhyId(r.why)))));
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
 DAY.fit=true;DAY.sel='';DAY.grp=[];DAY.filter='all';const today=dayKey(NOW());DAY.day=today;DAY.per={mode:'day',from:'',to:''};dayXMsg('');$('dyShare').classList.add('hide');dayPerMark();
 await dayLoad(today,false);dayFixClock();daySchedule()}catch(e){}}
function dayHide(){try{if(!DAY.open)return;DAY.open=false;DAY.tok++;clearTimeout(DAY.tt);clearTimeout(DAY.rt);DAY.rt=0;dayTileClear();
 $('dyClearSheet').classList.add('hide');$('dayScreen').classList.add('hide');document.body.style.overflow='';DAY.ptr.clear();DAY.g=null;
 try{if(DAY.prev&&DAY.prev.focus)DAY.prev.focus()}catch(e){}}catch(e){}}
function dayClose(){try{if(!DAY.open)return;if(DAY.pushed){DAY.pushed=false;DAY.back=true;history.back();setTimeout(()=>{if(DAY.open)dayHide()},450)}else dayHide()}catch(e){dayHide()}}
window.addEventListener('popstate',()=>{if(DAY.open){DAY.pushed=false;dayHide()}DAY.back=false});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&DAY.open&&$('dyClearSheet').classList.contains('hide'))dayClose()});
document.addEventListener('securitypolicyviolation',e=>{try{if(DAY.open&&/^img-src/.test(e.violatedDirective||'')&&String(e.blockedURI||'').indexOf('tile.openstreetmap.org')>=0)dayTilesFail()}catch(x){}});
try{window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change',()=>{if(DAY.open)dayDraw()})}catch(e){}
(function(){try{const need=['dayScreen','dyClose','dyDate','dySw','dyClr','dyClearYes','dyClearNo','dyClearSheet','dyPer','dyRng','dyFrom','dyTo','dyStRes','dyXList','dyXls','dyTxt','dyShare','dyXMsg','dyXPos'];if(need.some(i=>!$(i)))return;
 $('dyClose').addEventListener('click',dayClose);
 $('dyFrom').addEventListener('change',dayRangeChange);$('dyTo').addEventListener('change',dayRangeChange);
 $('dyXList').addEventListener('change',()=>$('dyXPos').classList.toggle('hide',!$('dyXList').checked));
 $('dyXls').addEventListener('click',dayXlsGo);$('dyTxt').addEventListener('click',dayTxtGo);$('dyShare').addEventListener('click',dayShareGo);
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
        "dayPrivacy": tr("This log is kept on this phone and is never sent by itself. Only you can send a file that "
                         "you export from it. Entries older than {n} days are removed."),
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
        # ---- statistics of a period ----
        "dayStat2": tr("Statistics of the period"),
        "dayPerDay": tr("Chosen day"),
        "dayPer7": tr("Last 7 days"),
        "dayPer30": tr("Last 30 days"),
        "dayPerRng": tr("Between two dates"),
        "dayFrom": tr("From"),
        "dayTo": tr("To"),
        "dayFromTo": tr("From {a} to {b}"),
        "dayPct": tr("{p}% of the photos taken"),
        "dayOf2": tr("of which with two copies"),
        "dayOfPrev": tr("of which a preview reached the office"),
        "dayOthR": tr("Other reasons"),
        "dayOthK": tr("Other kinds"),
        "dayNoKind": tr("No kind"),
        "dayNoReason": tr("No reason was given"),
        "dayWhyHttp": tr("The office did not accept the photo (code {n})"),
        "dayReasons": tr("Reasons for refusal"),
        "dayPerDays": tr("Photos per day"),
        "dayGone": tr("Not at the office and no longer on this phone"),
        "dayGoneSub": tr("These photos are not waiting to be sent from this phone. Ask the office whether they "
                         "arrived."),
        "dayNonePer": tr("No photos were recorded in this period."),
        "dayFuture": tr("{n} photos are dated after today: the phone clock may have been wrong when they were "
                        "taken."),
        # the refusal texts the office sends (already translated in the office's language; they are matched in every language)
        "dayR1": tr("Blocked by the computer"),
        "dayR2": tr("New device for this member: approve it in the team list"),
        "dayR3": tr("Invalid or replaced field member QR code"),
        "dayR4": tr("Field member QR code revoked"),
        "dayR5": tr("Each field member must use their own personal QR code"),
        # ---- Excel and the short message ----
        "dayXls": tr("Export to Excel"),
        "dayXList": tr("Include the photo list and positions"),
        "dayXPos": tr("The file lists every photo with its position (latitude and longitude). It is not sent "
                      "anywhere unless you send it."),
        "dayTxt": tr("Send as text"),
        "dayShareBtn": tr("Share the file"),
        "dayXFail": tr("The file could not be made or sent. Try again."),
        "dayXSpace": tr("Not enough free space on this phone to save the file."),
        "dayXOld": tr("The Excel file needs the new version of the Biruni app. Update the app to send it."),
        "dayXCopied": tr("The statistics text was copied. Paste it in WhatsApp or any message."),
        "dayXAgain": tr("Press Share to choose an app."),
        "dayXDown": tr("The file is in Downloads on this phone. Open WhatsApp and attach it from there."),
        "dayWithPos": tr("With a position"),
        "dayXPct": tr("Share that reached the office"),
        "dayXAt": tr("Reached the office at"),
        "daySurv": tr("Surveyor"),
        "dayJob": tr("Job"),
        "dayExported": tr("Exported"),
        "daySh1": tr("Summary"),
        "daySh2": tr("Photos"),
        "dayXDate": tr("Date"),
        "dayXTime": tr("Time"),
        "dayXFile": tr("File name"),
        "dayXLat": tr("Latitude"),
        "dayXLon": tr("Longitude"),
        "dayXAcc": tr("Accuracy"),
        "dayXKind": tr("Kind"),
        "dayXNote": tr("Note"),
        "dayXReason": tr("Reason"),
        "dayXPosSrc": tr("Position source"),
        "dayXEstR": tr("Estimated error radius (m)"),
        "dayXSteps": tr("Steps (estimated)"),
        "dayXNoCal": tr("not calibrated"),
        "dayXTotal": tr("Total"),
        "dayXNum": tr("Number"),
    }
