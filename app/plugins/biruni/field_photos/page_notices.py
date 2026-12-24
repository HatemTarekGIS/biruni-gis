"""Phone page module: one notice per problem, and asking again for what the office refused.

The page used one line (`#st`) for everything, so the state of the link wiped the reason a phone could not work. Here
every problem has a banner of its own, and only its own success takes it away:
- `#locWarn`: the location (refused, switched off, no position yet). Cleared by a position.
- `#refWarn`: the office did not accept something from this phone. Cleared when the office took it.
- `#fullWarn`: the office computer cannot store photos. Cleared when it stored one.
- `#st` stays the line about the link alone. A page without its link says so until it has one (`ntLink`), and the chip
  in the header never says "Connected" while the office refuses this phone (`ntBlocked`).
The phone's own storage has its banners in page_safe.py.

Refused items (state 9) carry why they were refused, beside the office's text in `why`:
- `rk`: 'ask' = the office has not accepted this phone (403), 'soft' = an answer nobody signed, or one that may change;
  both are sent again. 'perm' = the office can never take it (too large, bad data): it stays, for the backup file.
- `rs` the code, `rn` how often it was refused. An item refused by an older page has none of them and is asked again.
Asking again costs the surveyor's mobile data, so one item goes (the smallest of those refused least often) at start,
then after 1, 2, 5, 10, 15... minutes; once the office takes it, all the others
follow. "Send again" and the office's word
that something changed (`ap`, see refAp) send them all at once.
"""

CSS = (
    ".ntcol{flex:1;min-width:0;overflow-wrap:anywhere}"
    ".banner.row.nt{flex-wrap:wrap}.banner.row.nt .ntcol{flex:1 1 220px}"
    ".banner.red.nt .ghost{border-color:var(--poor);color:var(--poor);flex:none;min-height:44px}"
    ".banner.amber.nt .ghost{border-color:var(--fair);color:var(--fair);flex:none;min-height:44px}"
)

HTML = (
    '<div class="banner red row nt hide" id="locWarn" role="alert"><div class="ntcol" id="locText"></div>'
    '<button class="ghost" id="locBtn" type="button"></button></div>'
    '<div class="banner red row nt hide" id="refWarn" role="status"><div class="ntcol" id="refText"></div>'
    '<button class="ghost" id="refBtn" type="button"></button></div>'
    '<div class="banner amber hide" id="fullWarn" role="status"></div>'
    '<div class="banner amber hide" id="clockWarn" role="status"></div>'
    '<div class="sheet hide" id="capRmSheet"><div class="panel"><div class="grab"></div>'
    '<div class="cpath" id="capRmTitle"></div><div class="dstate" id="capRmBody"></div>'
    '<button class="primary cfin" id="capRmKeep" type="button"></button>'
    '<button type="button" id="capRmGo"></button></div></div>'
)

JS = r"""/* ---- one notice per problem, and refused items asked again (see page_notices.py) ---- */
var NT={loc:0,fixAt:0,watch:null,perm:false,full:false,fullN:0,fullUntil:0,blk:false,nRef:0,nPerm:0,why:'',refRoom:null,refBusy:false};
(function ntPlace(){let after=$('st');if(!after)return;
 for(const id of ['locWarn','refWarn','fullWarn','clockWarn']){const e=$(id);if(e){after.parentNode.insertBefore(e,after.nextSibling);after=e}}})();
/* a text of the office inside a sentence of this page keeps its own direction */
function ntIso(s){return '\u2068'+s+'\u2069'}

/* ---- the link: a page opened without its link has nothing to connect to, whatever the sending loop says ---- */
function ntLink(){if(typeof KEYB==='undefined'||window.__pv)return '';   /* the office's own page, or its preview in Biruni */
 if(typeof hasBridgeKey==='function'&&!hasBridgeKey())return 'nokey';
 return window.isSecureContext&&window.RTCPeerConnection?'':'insecure'}
function ntBlocked(){refLoad();return NT.blk}

/* ---- the clock: photos are corrected (server.py, putItem); the surveyor is told so it gets set right ---- */
function ntClock(){const e=$('clockWarn');if(!e)return;
 const off=typeof SKEW_OK==='boolean'&&SKEW_OK&&Math.abs(SKEW)>300000,t=off?(T.clockOff||''):'';
 if(e.textContent!==t)e.textContent=t;e.classList.toggle('hide',!off)}
setInterval(ntClock,5000);

/* ---- the location ---- */
function ntLocText(c){
 if(c==='insecure')return T.insecure||'This browser blocks the location here.';
 if(c===1)return (T.locNo||'This phone does not give its location to the page, so no photo can be placed.')+' '+
  ((typeof APP==='object'&&APP.ok)?(T.locHowApp||'Open the phone settings, then Apps, Biruni, Permissions, Location, and allow it. Then tap Try again.')
   :(typeof isIos==='function'&&isIos())?(T.locHowIos||'Open Settings, Privacy and Security, Location Services, Safari Websites, and choose While Using. Then tap Try again.')
   :(T.locHow||'Tap the sign beside the page address, choose Permissions, and allow Location. Then tap Try again.'));
 if(c===2)return T.locOff||'The phone cannot find its position. Check that Location is switched on in the phone settings.';
 return T.locSlow||'No position yet. Stand in the open, away from walls and roofs, and wait a little.'}
function ntLoc(){const b=$('locWarn');if(!b)return;const c=NT.loc;b.classList.toggle('hide',!c);
 if(c){$('locText').textContent=ntLocText(c);$('locBtn').textContent=T.tryAgain||'Try again';
  b.classList.toggle('red',c!==3);b.classList.toggle('amber',c===3);$('locBtn').classList.toggle('hide',c==='insecure')}
 if($('shotHint')&&!shotFix())$('shotHint').textContent=ntWaitText()}
/* the line under the camera button while there is no position */
function ntWaitText(){return NT.loc&&NT.loc!==3?(T.locNone||'No location'):T.waiting}
/* codes of the browser: 1 refused, 2 no position to be had, 3 none in time. A receiver that pauses between two positions
   is not a problem: 2 and 3 count once there was no position for a minute */
function ntLocFail(e){const c=e&&e.code===1?1:e&&e.code===2?2:3;
 if(c!==1&&NT.fixAt&&Date.now()-NT.fixAt<60000)return;
 if(c===3&&NT.loc===2)return;   /* switched off says more than "none in time" */
 NT.loc=c;ntLoc()}
function ntLocOk(){NT.fixAt=Date.now();if(NT.loc){NT.loc=0;ntLoc()}}
function ntWatch(){try{if(NT.watch!=null)navigator.geolocation.clearWatch(NT.watch)}catch(e){}
 NT.watch=navigator.geolocation.watchPosition(onFix,ntLocFail,{enableHighAccuracy:true,maximumAge:0,timeout:30000});
 if(NT.perm)return;NT.perm=true;   /* allowed again in the browser's own settings: the page goes on by itself */
 try{navigator.permissions.query({name:'geolocation'}).then(p=>{p.onchange=()=>{
  if(p.state==='granted'){if(started)ntWatch()}else if(p.state==='denied')ntLocFail({code:1})}}).catch(()=>{})}catch(e){}}
if($('locBtn'))$('locBtn').onclick=()=>{toast(T.locAsk||'Asking for the position…');ntWatch()};
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible'&&started&&NT.loc===1)ntWatch()});

/* ---- the office computer has no room (507): photos wait, the phone does not send them again and again ---- */
function ntFull(){const b=$('fullWarn');if(!b)return;b.classList.toggle('hide',!NT.full);
 b.textContent=NT.full?(T.officeFull||'The office computer cannot store photos now: its disk is full or its folder cannot be written. Your photos stay on this phone and are sent when there is room. Tell the office.'):''}
function ntOfficeFull(){NT.full=true;NT.fullN++;NT.fullUntil=Date.now()+Math.min(600000,30000*Math.pow(2,Math.min(5,NT.fullN-1)));ntFull()}
function ntOfficeRoom(){if(!NT.full)return;NT.full=false;NT.fullN=0;NT.fullUntil=0;ntFull()}
function ntFullWait(){return NT.full&&Date.now()<NT.fullUntil}

/* ---- what the office refused ---- */
const REF_STEP=[1,2,5,10,15,15,15,30,60];   /* minutes between two tries */
let REF={n:0,at:0,blk:0,bt:0,ap:null,apAt:0};
function refLoad(){if(NT.refRoom===ROOM)return REF;NT.refRoom=ROOM;REF={n:0,at:0,blk:0,bt:0,ap:null,apAt:0};
 try{const o=JSON.parse(kept('biruni-ref-'+ROOM)||'null');if(o&&typeof o==='object')for(const k of ['n','at','blk','bt','ap'])if(typeof o[k]==='number'&&isFinite(o[k]))REF[k]=o[k]}catch(e){}
 NT.blk=REF.blk===1&&Date.now()-REF.bt<86400000;return REF}   /* a refusal of yesterday says nothing about today */
function refSave(){REF.blk=NT.blk?1:0;if(ROOM)keep('biruni-ref-'+ROOM,JSON.stringify({n:REF.n,at:REF.at,blk:REF.blk,bt:REF.bt,ap:REF.ap}))}
function refWait(){REF.at=Date.now()+60000*REF_STEP[Math.min(REF.n,REF_STEP.length-1)]}
/* au: the answer is the office's own for sure; without it a refusal is only a hint and is asked again */
function refKind(st,au){return st===403?'ask':(au&&(st===400||st===413||st===415||st===422))?'perm':'soft'}
function refAgain(x){return !!(x&&itemSt(x)===9&&x.rk!=='perm')}
function refBlk(on){on=!!on;refLoad();if(on)REF.bt=Date.now();if(NT.blk===on)return;NT.blk=on;refSave();if(lastSt)status(lastSt[0],lastSt[1])}
/* the sending loop: the office refused this item */
function refNoted(it,st,au){refLoad();const again=(+it.rn||0)>0,k=refKind(st,au);
 if(k==='perm')REF.at=again?0:REF.at;   /* that one stays; the next one may be asked for now */
 else{if(again)REF.n++;if(again||!(REF.at>Date.now()))refWait()}
 if(st===403)refBlk(true);refSave()}
/* the sending loop: the office took this item, so it accepts this phone */
function refTaken(it){refLoad();const was=(+it.rn||0)>0;refBlk(false);REF.n=0;
 if(was){const why=String(it.why||'');setTimeout(()=>refSend(x=>String(x.why||'')===why||x.rk===undefined),0)}
 if(NT.nRef>NT.nPerm&&REF.at-Date.now()>5000)REF.at=Date.now()+5000;   /* refused for another reason: asked soon, one of them */
 refSave()}
/* back to the queue. An item an older page refused lost its small preview, and a sealed one cannot make another: a big one
   then waits for a way that carries originals (np) instead of going piece by piece over a relay */
async function refFree(x){const old=x.rk===undefined&&!x.prev,big=!!(x.blob&&x.blob.size>409600);
 await setState(x.id,0,0,null,old?{prevSent:false,np:big?1:0,rn:+x.rn||1}:{});
 if(typeof dayAgain==='function')dayAgain(x.id)}
async function refSend(which){let n=0;
 for(const x of (await all()).filter(refAgain))if(!which||which(x)){await refFree(x);n++}
 if(n){await count();flush();if(typeof drivePump==='function')drivePump();if(typeof mbPump==='function')mbPump()}
 return n}
/* how: 'start' (one now), 'all' (every one now), nothing (one, when its time has come) */
async function refTick(how){if(NT.refBusy)return 0;NT.refBusy=true;
 try{refLoad();const a=await all(),w=a.filter(refAgain);
  if(!w.length)return 0;
  if(how!=='all'){
   if(a.some(x=>itemSt(x)===0&&+x.rn>0))return 0;   /* one is on its way already */
   if(how!=='start'&&Date.now()<REF.at&&REF.at-Date.now()<=3600000)return 0}
  if(how==='start')REF.n=0;
  refWait();refSave();
  if(how==='all'||drvLinked())return await refSend();   /* Google Drive keeps them for the office: no need to ask first */
  const sz=x=>(x.blob&&x.blob.size)||0;
  w.sort((p,q)=>((+p.rn||0)-(+q.rn||0))||(sz(p)-sz(q)));
  const id=w[0].id;return await refSend(x=>x.id===id)}
 catch(e){return 0}finally{NT.refBusy=false}}
/* `ap`: a number the office changes when it lets a phone in again (approved, unblocked, a new code). It only starts another
   try, so it needs no signature of its own; at most once a minute. An older office never says it. */
function refAp(v){if(typeof v!=='number'||!isFinite(v)||v<=0)return;refLoad();
 if(REF.ap===v||Date.now()-REF.apAt<60000)return;
 REF.apAt=Date.now();REF.ap=v;refSave();refTick('all')}
/* called by count() with everything of this room, the answers and the consent record too */
function ntRefused(a){refLoad();const r=a.filter(x=>itemSt(x)===9),p=r.filter(x=>x.rk==='perm'),
  back=NT.blk?a.filter(x=>itemSt(x)===0&&+x.rn>0):[],n=r.length+back.length,b=$('refWarn');
 NT.nRef=r.length;NT.nPerm=p.length;
 if(NT.full&&!a.some(x=>itemSt(x)===0))ntOfficeRoom();
 if(!b)return;b.classList.toggle('hide',!n);if(!n){$('refText').textContent='';return}
 const ask=n-p.length,src=(ask?back.concat(r.filter(x=>x.rk!=='perm')):p).find(x=>x.why),
  why=src?(typeof dayWhyText==='function'?dayWhyText(dayWhyId(src.why)):String(src.why)):'';
 const main=ask?(NT.blk?(T.refAsk||'The office does not accept this phone now. Kept on the phone: {n}. Everything is sent by itself once it does.')
   :(T.refSoft||'The office did not take everything. Kept on the phone: {n}. It is sent again by itself.')).replace('{n}',ask)
  :(T.refPerm||'The office cannot take some items. Kept on the phone: {n}. Save them to a backup file and hand it to the office.').replace('{n}',p.length);
 $('refText').textContent=main+(why?' '+(T.dayWhy||'Reason: {why}').replace('{why}',ntIso(why)):'');
 $('refBtn').textContent=T.refAgain||'Send again';$('refBtn').classList.toggle('hide',!ask)}
if($('refBtn'))$('refBtn').onclick=async()=>{const n=await refTick('all');toast(n?(T.refGoing||'Sending again…'):(T.refWaits||'They go as soon as the office can be reached.'));if(!n)flush()};
setInterval(()=>{refTick().catch(()=>{})},20000);
function ntLabel(){ntLoc();ntFull()}
"""


def texts(tr):
    return {
        "tryAgain": tr("Try again"),
        "clockOff": tr("The clock of this phone is wrong. The time of your photos is corrected. "
                       "Set the phone to set its date and time automatically."),
        "noLink": tr("Not linked"),
        "chipBlocked": tr("Not accepted"),
        "keptBlocked": tr("Saved on the phone. The office does not accept this phone now."),
        "locNone": tr("No location"),
        "locAsk": tr("Asking for the position…"),
        "locNo": tr("This phone does not give its location to the page, so no photo can be placed."),
        "locHow": tr("Tap the sign beside the page address, choose Permissions, and allow Location. Then tap Try again."),
        "locHowIos": tr("Open Settings, Privacy and Security, Location Services, Safari Websites, and choose While Using. "
                        "Then tap Try again."),
        "locHowApp": tr("Open the phone settings, then Apps, Biruni, Permissions, Location, and allow it. "
                        "Then tap Try again."),
        "locOff": tr("The phone cannot find its position. Check that Location is switched on in the phone settings."),
        "locSlow": tr("No position yet. Stand in the open, away from walls and roofs, and wait a little."),
        "officeFull": tr("The office computer cannot store photos now: its disk is full or its folder cannot be written. "
                         "Your photos stay on this phone and are sent when there is room. Tell the office."),
        "refAsk": tr("The office does not accept this phone now. Kept on the phone: {n}. Everything is sent by itself "
                     "once it does."),
        "refSoft": tr("The office did not take everything. Kept on the phone: {n}. It is sent again by itself."),
        "refPerm": tr("The office cannot take some items. Kept on the phone: {n}. Save them to a backup file and hand it "
                      "to the office."),
        "refAgain": tr("Send again"),
        "refGoing": tr("Sending again…"),
        "refWaits": tr("They go as soon as the office can be reached."),
        "keptNot": tr("NOT saved: this phone could not store the photo. It is only in memory. Do not close this page."),
        "capRmTitle": tr("Remove {name}?"),
        "capRmBody": tr("This item has photos: {n}. They are still sent to the office, but the item is no longer "
                        "part of the job. This cannot be undone."),
        "capRmKeep": tr("Keep the item"),
        "capRmGo": tr("Remove the item"),
    }
