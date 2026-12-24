"""Phone page module: shift mode (وضع الوردية).

A web page cannot read the position while the screen is off, on any phone. Shift mode is the honest answer for a
browser: the worker starts a shift, the page keeps the screen on (Wake Lock) behind a black, low-power cover, and
every time the position stops arriving (screen turned off, page hidden, GPS silent) the page says so with an explicit
gap marker. The computer draws recorded parts as a solid line and gaps as dashed, never as invented movement.

Items sent while a shift is on (all through sendPos, so they are sealed and queued like positions):
  position  {..., "sh": shift id, "src": "web"}
  gap       {"g": 1, "id", "name", "sk", "t": gap end ms, "dur": ms, "why": "hidden|nofix|killed", "sh", "src"}
  event     {"g": 2, "id", "name", "sk", "t", "ev": "start|end|pause|resume", "why": "user|hours|cap|consent|killed",
             "sh", "src"}
Markers go only to a computer that said it understands them (sm:1); an older computer gets plain positions.

Inside Biruni's Android app (window.BiruniNative), the app records instead: a foreground service keeps taking
positions with the screen locked and queues them sealed on the phone; the page starts and stops it, relays the
queue (drain -> LAD.push -> ack, only after the push) with src "app", and the heartbeat says sf: 2. No wake lock,
no dim cover and no page-side gaps then: the app makes its own gap markers.
The shift follows the office's tracking policy: it starts only when positions may be sent, pauses outside the work
hours (plMode() is 'off' then) and ends by itself after 12 hours.

Vehicle tracking (contract: research_notes/vehicle-tracking-contract-1217.md): when the office said vt:1, the page knows the
office's full identity key (its hash is the verified pin, never a first-signer one) and the app has cap send1, shiftStart
carries `send` (the room key, the pin, the recipients, the device, the tunnel name, our own relay) and `kind`. The app then
seals and sends by itself, and drain answers native:true while that works; when it does not, drain answers as before
and the page's routes save the day. kind is vehicle only when the office's SIGNED tracking policy says veh:1 and the app
has cap veh1. The room key goes to the app's own bridge object and nowhere else.

Walk traverse (contract: research_notes/walk-contract-1218.md): inside the app, a person's mode-"1" shift becomes a walk shift
(steps recorded between GPS fixes, the GPS resting while the person stands) only when all three gates hold: the office said
wk:1 (WK_CAP, kept per room like vt:1), the SIGNED policy says walk:1 while the effective mode is "1" (and not veh:1), and
the app has cap walk1. shiftStart then carries walk:1; an old app ignores it and the shift is today's mode "1". The person
consents to it separately (server.py: plNeedsConsent, the BCN1 record carries walk:1), only inside the app. The shift JSON
of the app gives walk (bool), st (q/w/h/r) and fc {end, sh, say, sav}: the battery forecast (end = when the battery runs out,
sh = when the shift ends, say = it will not last to the end, sav = saving mode is on). The page shows the forecast line
and a saving-mode button (cap fc1, op shiftSaver) and says nothing when the app gave no forecast. Safari and old apps
never see any of it.

The same app bridge also saves and sends backup files (cap file1, app 0.4.1): a WebView cannot download a blob, so the
page hands a sealed backup (.bfx) or a rescued photo (.jpg) to the app in numbered chunks (appShareFiles: fileBegin,
fileChunk or a binary frame, fileEnd, then one fileShare for all files). The app keeps a copy in Downloads/Biruni and
opens the share sheet; page_safe.py counts a backup as made only when every file was saved.
"""

CSS = (
    "#shiftCard .shrow{display:flex;align-items:center;justify-content:space-between;gap:10px}"
    "#shiftCard .shstate{margin-top:6px;font-variant-numeric:tabular-nums}"
    "#shiftCard .shwarn{margin-top:6px;font-size:13px;color:var(--warn,#b26a00)}"
    "#shiftCard .shnote{margin-top:6px;font-size:13px;color:var(--dim)}"
    "#shiftCard .shveh{unicode-bidi:plaintext;font-variant-numeric:tabular-nums}"
    "#shiftCard .shfc{unicode-bidi:plaintext;font-variant-numeric:tabular-nums}"
    "#shiftCard .shfc.warn{color:var(--warn,#b26a00)}"
    "#shiftCard .shbtns{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}"
    "#shiftCard .shbtns button{flex:1 1 140px}"
    "#shiftDim{position:fixed;inset:0;background:#000;z-index:9000;color:#555;display:flex;align-items:flex-start;"
    "justify-content:center;touch-action:none;user-select:none;-webkit-user-select:none}"
    "#shiftDim.hide{display:none}"
    "body.inapp #persistWarn,body.inapp #androidBar,body.inapp #shiftDimBtn{display:none!important}"
    "#shiftDim .shdimtxt{font-size:14px;margin-top:20vh;text-align:center;line-height:1.6;transition:margin-top 1s}"
)

HTML = (
    '<div class="card hide" id="shiftCard">'
    '<div class="shrow"><span class="lbl" id="shiftLbl"></span></div>'
    '<div class="shstate" id="shiftState"></div>'
    '<div class="shnote shveh hide" id="shiftVeh"></div>'
    '<div class="shnote shfc hide" id="shiftFc" aria-live="polite"></div>'
    '<div class="shwarn hide" id="shiftWarn"></div>'
    '<div class="shnote hide" id="shiftNote"></div>'
    '<div class="shbtns"><button class="ghost" id="shiftBtn" type="button"></button>'
    '<button class="ghost hide" id="shiftSavBtn" type="button"></button>'
    '<button class="ghost hide" id="shiftDimBtn" type="button"></button></div>'
    '</div>'
    '<div class="hide" id="shiftDim" role="button" tabindex="0"><div class="shdimtxt" id="shiftDimTxt"></div></div>'
)

JS = r"""/* ---- shift mode (see page_shift.py) ---- */
const SHIFT_GAP_NOFIX=60000,SHIFT_GAP_HIDDEN=15000,SHIFT_CAM_GRACE=120000,SHIFT_MAX=12*3600000,SHIFT_IDLE=30000;
const SHIFT={on:false,sh:'',since:0,lastFix:0,hidAt:0,cam:false,n:0,g:0,paused:false,lock:null,idleT:0,room:null,app:false,
 kind:'person',native:false,st:'',wait:0,okAt:0,walk:false,fc:null,wn:0};
/* ---- Biruni's Android app (B3): it records with the screen locked; the page only starts it and relays ---- */
const APP={ok:false,api:0,caps:[],n:0,cb:new Map(),busy:false,rt:'',rtRoom:null,mode:'',sendOn:false,sendSig:''};
/* The app answers err:"busy" when its work queue is full: the same call again a little later (a few times). An
   answer err:"hidden" (the app was not in front) is a normal answer: the caller shows nothing scary and asks again later. */
async function appCall(op,o){let r=null;
 for(let i=0;i<6;i++){r=await appCall1(op,o);if(!(r&&r.ok===false&&r.err==='busy'))return r;
  await new Promise(x=>setTimeout(x,150*(i+1)*(i+1)))}
 return r}
function appCall1(op,o){return new Promise(res=>{
 if(typeof BiruniNative!=='object'||!BiruniNative){res(null);return}
 const id='m'+(++APP.n);APP.cb.set(id,res);
 setTimeout(()=>{if(APP.cb.has(id)){APP.cb.delete(id);res(null)}},(op==='shiftStart'||op==='gnssStart'||op==='fileEnd')?120000:15000);
 try{BiruniNative.postMessage(JSON.stringify(Object.assign({v:1,id:id,op:op},o||{})))}catch(e){APP.cb.delete(id);res(null)}})}
/* Saving and sending a file through the app (cap file1; NativeBridge, FileXfer): the page hands over a sealed backup
   (.bfx) or a rescued photo (.jpg) in numbered chunks, stop and wait, then the app keeps a copy (Downloads/Biruni) and
   opens one share sheet. A chunk is a binary frame when the app can take one, else base64; the app says which, and how
   big. sum = chain of hashes over the chunks, c0 = 32 zero bytes, c(i+1) = SHA-256(c(i) || SHA-256(chunk i)). */
function appFileOk(){return !!(APP.ok&&APP.caps.includes('file1'))}
async function appBin(id,buf){let r=null;
 for(let i=0;i<6;i++){r=await appBin1(id,buf);if(!(r&&r.ok===false&&r.err==='busy'))return r;
  await new Promise(x=>setTimeout(x,150*(i+1)*(i+1)))}
 return r}
function appBin1(id,buf){return new Promise(res=>{
 if(typeof BiruniNative!=='object'||!BiruniNative){res(null);return}
 APP.cb.set(id,res);
 setTimeout(()=>{if(APP.cb.get(id)===res){APP.cb.delete(id);res(null)}},15000);
 try{BiruniNative.postMessage(buf)}catch(e){if(APP.cb.get(id)===res)APP.cb.delete(id);res(null)}})}
async function appSendOnce(blob,name,prog,bin){
 const b=await appCall('fileBegin',{name:name,size:blob.size,bin:bin});
 if(!b||!b.ok||!(b.x>0)||!(b.chunk>0))return {ok:false,err:b&&b.err?b.err:'none'};
 const x=b.x,enc=(typeof b64u==='object'&&b64u&&b64u.enc)||H64.enc;
 const fail=async(err,retry)=>{await appCall('fileAbort',{x:x});return {ok:false,err:err,retry:!!retry}};
 try{let c=new Uint8Array(32),off=0,seq=0;
  while(off<blob.size){
   const u=new Uint8Array(await blob.slice(off,off+b.chunk).arrayBuffer());
   if(!u.length)return await fail('js');
   const h=new Uint8Array(await crypto.subtle.digest('SHA-256',u)),cc=new Uint8Array(64);cc.set(c,0);cc.set(h,32);
   c=new Uint8Array(await crypto.subtle.digest('SHA-256',cc));
   let r;
   if(b.bin){const f=new Uint8Array(12+u.length);f.set([0x42,0x46,0x43,0x31],0);
    const dv=new DataView(f.buffer);dv.setUint32(4,x,false);dv.setUint32(8,seq,false);f.set(u,12);
    r=await appBin('f'+x+'-'+seq,f.buffer)}
   else r=await appCall('fileChunk',{x:x,seq:seq,b:enc(u)});
   if(!r||!r.ok||+r.got!==off+u.length)return await fail(r&&r.err?r.err:'none',seq===0&&b.bin);
   off+=u.length;seq++;if(prog)prog(off/blob.size)}
  const e=await appCall('fileEnd',{x:x,sum:Array.from(c,v=>v.toString(16).padStart(2,'0')).join('')});
  if(!e||!e.ok)return await fail(e&&e.err?e.err:'none');
  return {ok:true,x:x,saved:!!e.saved,where:e.where||'',why:typeof e.why==='string'?e.why:''}}
 catch(e){return await fail('js')}}
/* one file; if the very first binary chunk fails the app may not take ArrayBuffers from this page: once more in base64 */
async function appSendFile(blob,name,prog){
 if(!(blob&&blob.size>0))return {ok:false,err:'args'};
 let r=await appSendOnce(blob,name,prog,true);
 if(!r.ok&&r.retry)r=await appSendOnce(blob,name,prog,false);
 return r}
/* files = [{blob,name}]: all of them are saved by the app, then one share sheet opens for the lot.
   -> {ok, err, saved: every file has its kept copy, where: "downloads"|"app", shared: the share sheet opened} */
async function appShareFiles(files,title,prog){
 if(APP.fileBusy)return {ok:false,err:'busy'};
 if(!appFileOk()||!Array.isArray(files)||!files.length||files.length>16)return {ok:false,err:'args'};
 APP.fileBusy=true;const xs=[];
 try{let total=0,sent=0,saved=true,where='downloads';for(const f of files)total+=(f.blob&&f.blob.size)||0;
  let quota=false;
  for(const f of files){
   const r=await appSendFile(f.blob,f.name,prog?(p=>prog((sent+p*f.blob.size)/total)):null);
   if(!r.ok){for(const x of xs)await appCall('fileAbort',{x:x});return {ok:false,err:r.err}}
   xs.push(r.x);sent+=f.blob.size;if(!r.saved){saved=false;if(r.why==='quota')quota=true}if(r.where==='app')where='app'}
  /* the app's limit for saved copies: no copy is kept, but the file can still be sent from the share sheet */
  if(!saved&&!quota){for(const x of xs)await appCall('fileAbort',{x:x});return {ok:true,saved:false,where:'',shared:false}}
  const s=await appCall('fileShare',{xs:xs,title:String(title||'').slice(0,80)});
  if(!saved)return {ok:true,saved:false,where:'',why:'quota',shared:!!(s&&s.ok),err:s&&!s.ok?s.err:''}
  return {ok:true,saved:true,where:where,shared:!!(s&&s.ok),err:s&&!s.ok?s.err:''}}
 catch(e){for(const x of xs){try{await appCall('fileAbort',{x:x})}catch(y){}}return {ok:false,err:'js'}}
 finally{APP.fileBusy=false}}
function appShareFile(blob,name){return appShareFiles([{blob:blob,name:name}],'',null)}
async function appRt(){if(APP.rtRoom===ROOM)return APP.rt;APP.rtRoom=ROOM;APP.rt='';if(!ROOM)return '';
 const h=new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('biruni-app-room-1:'+ROOM)));
 APP.rt=Array.from(h.slice(0,16),b=>b.toString(16).padStart(2,'0')).join('');return APP.rt}
/* the app's view of the shift wins: it may have ended it (notification, 12 h) or been killed by the phone */
async function appSync(st){if(!APP.ok||!st)return;const rt=await appRt();shiftLoad();
 if(st.on&&st.rt===rt){Object.assign(SHIFT,{app:true,sh:st.sh,since:+st.since||SHIFT.since,lastFix:+st.lastFix||0,paused:!!st.paused});
  if(st.running){SHIFT.on=true;SHIFT.interrupted=false}else{SHIFT.on=false;SHIFT.interrupted=true}
  /* what the app says about its own sending, kept only in a known shape */
  Object.assign(SHIFT,{kind:st.kind==='vehicle'?'vehicle':'person',native:st.native===true,
   st:typeof st.st==='string'&&'amspvqwhr'.indexOf(st.st)>=0&&st.st.length===1?st.st:'',
   wait:Math.max(0,Math.min(1e7,Math.floor(+st.wait||0))),okAt:+st.okAt>0&&isFinite(+st.okAt)?+st.okAt:0,
   walk:st.walk===true&&appWalkCap(),fc:appFc(st.fc),
   wn:Number.isInteger(st.wn)&&st.wn>=0&&st.wn<=999?st.wn:0});     /* stretches whose closing fix the steps do not explain */
  if(SHIFT.native!==APP.sendOn){APP.sendOn=SHIFT.native;APP.sendSig=''}}
 else if(SHIFT.app&&(SHIFT.on||SHIFT.interrupted)){Object.assign(SHIFT,{on:false,interrupted:false,paused:false,native:false,st:'',wait:0,walk:false,fc:null,wn:0})}
 shiftSave();shiftDraw()}
/* ---- native sending (vehicle tracking, contract section 2) ---- */
/* the office's full identity key: its hash is the verified pin (a pin learnt from a first signer does not count) */
async function appPin(){if(typeof ID!=='object'||!ID||!ID.pin||ID.tofu||typeof ID.ip!=='string')return '';
 try{const raw=b64u.dec(ID.ip);if(raw.length!==65||b64u.enc(await sha(raw)).slice(0,22)!==ID.pin)return ''}catch(e){return ''}
 return ID.ip}
function appTun(){let h='';try{h=(typeof SIG==='object'&&SIG&&SIG._tun&&SIG._tun.h)||kept('biruni-tun-'+ROOM)||(typeof TUNH==='string'?TUNH:'')}catch(e){}
 return /^[a-z0-9-]{3,80}$/.test(h)?h:''}
function appOwn(){try{const o=typeof BR==='object'&&BR&&BR.own;if(!o)return '';const u=new URL(o);return u.protocol==='wss:'?'wss://'+u.host:''}catch(e){return ''}}
function appTo(){let ps=null;try{ps=typeof rlFor==='function'?rlFor('pos'):null}catch(e){}
 if(!ps||!ps.length)ps=PCKEY?[PCKEY]:[];
 return ps.filter((p,i)=>typeof p==='string'&&/^[A-Za-z0-9_-]{87}$/.test(p)&&ps.indexOf(p)===i).slice(0,8)}
function appVeh(){const v=typeof plGet==='function'?plGet():null,l=v&&v.lst;return !!(l&&l.veh===1)}   /* the signed policy only */
/* walk traverse: the app can do it (cap walk1); the three gates together: the office's wk:1, the signed policy's walk:1 at mode "1", the app */
function appWalkCap(){try{return !!(APP.ok&&APP.caps.includes('walk1'))}catch(e){return false}}
function appWalk(){try{const v=typeof plGet==='function'?plGet():null,l=v&&v.lst;
 return !!(l&&l.walk===1&&l.veh!==1&&WK_CAP&&appWalkCap()&&typeof plMode==='function'&&plMode()==='1')}catch(e){return false}}
function appFcCap(){try{return !!(APP.ok&&APP.caps.includes('fc1'))}catch(e){return false}}
/* the forecast the app gives, kept only in a known shape: end = the battery runs out, sh = the shift ends (ms), say = it will
   not last to the end, sav = saving mode on. null when the app said nothing (its history is too thin) */
function appFc(f){if(!f||typeof f!=='object')return null;const ms=v=>(typeof v==='number'&&isFinite(v)&&v>1e12&&v<4.2e12)?v:0;
 const end=ms(f.end),sh=ms(f.sh),sav=f.sav===true;
 return (end||sav)?{end:end,sh:sh,say:end>0&&f.say===true,sav:sav}:null}
/* the `send` object, or null when any condition fails: the office said vt:1, the pin is known and verified, the app has send1 */
async function appSendObj(){
 if(!VT_CAP||!APP.ok||!APP.caps.includes('send1')||!ROOM||typeof KEYB!=='string'||!/^[A-Za-z0-9_-]{43}$/.test(KEYB))return null;
 const pin=await appPin(),to=appTo();if(!pin||!to.length||!/^[A-Za-z0-9_-]{8,64}$/.test(DEVID))return null;
 return {key:KEYB,pin:pin,to:to,dev:DEVID,who:shiftWho(),sk:String(SURVKEY||'').slice(0,64),tun:appTun(),own:appOwn()}}
/* the page tells a running shift about a new tunnel name or new recipients */
async function appSendSync(){if(!APP.sendOn||!SHIFT.app||!SHIFT.on)return;
 const to=appTo(),tun=appTun(),sig=tun+'|'+to.join(',');if(sig===APP.sendSig)return;
 const pin=await appPin(),rt=await appRt();if(!pin||!rt||!to.length)return;
 APP.sendSig=sig;const r=await appCall('sendTo',{rt:rt,tun:tun,to:to,pin:pin});if(!r||!r.ok)APP.sendSig=''}
async function appStart(resume){const rt=await appRt();if(!rt)return false;
 const v=typeof plGet==='function'?plGet():null,l=v&&v.lst;
 const sh=resume&&SHIFT.sh?SHIFT.sh:shiftId(),mode=typeof plMode==='function'?plMode():'live';
 const o={rt:rt,sh:sh,mode:mode,hours:(l&&Array.isArray(l.hours))?l.hours:[],
  tz:(l&&typeof l.tz==='number')?l.tz:0,maxMs:SHIFT_MAX,
  texts:{title:T.shiftAppTitle||'',text:T.shiftAppText||'',pause:T.shiftPause||'',stop:T.shiftEnd||''}};
 const sd=await appSendObj();
 if(sd){o.send=sd;o.kind=appVeh()&&APP.caps.includes('veh1')?'vehicle':'person'}
 const wantWalk=appWalk()&&o.kind!=='vehicle';if(wantWalk)o.walk=1;   /* an old app ignores it: today's mode 1 */
 const r=await appCall('shiftStart',o);
 if(!r||!r.ok){const e=r&&r.err;if(e==='hidden'){shiftDraw();return false}   /* the app was not in front: nothing to say, the next tap works */
 toast(e==='notify'?(T.shiftNeedNotify||''):e==='location'?(T.shiftNeedLocation||''):(T.shiftAppFail||''));
  shiftDraw();return false}
 APP.mode=mode;APP.polSig=appPolSig(mode,l);APP.sendOn=!!(sd&&r.send===true);APP.sendSig=APP.sendOn?sd.tun+'|'+sd.to.join(','):'';
 Object.assign(SHIFT,{app:true,on:true,interrupted:false,paused:false,sh:sh,kind:APP.sendOn?o.kind:'person',native:false,st:'',wait:0,okAt:0,
  walk:wantWalk&&r.walk===true,fc:null,wn:0});
 if(SHIFT.walk)SHIFT.st='q';   /* a walk shift says what it is doing from the first moment */
 if(!resume)Object.assign(SHIFT,{since:NOW(),n:0,g:0});
 /* a walk was asked for and the phone could not do it: the shift goes on as an ordinary one, and the person is told why */
 const ww=wantWalk&&r.walk!==true?(r.walkWhy==='perm'?(T.walkNoPerm||''):r.walkWhy==='sensor'?(T.walkNoSensor||''):''):'';
 shiftSave();shiftWarn(ww||(r.battery===false?(T.shiftBatteryOpt||''):''));shiftDraw();appDrain();return true}
/* A photo under a poor sky: when the page's own fix is not good (the office's own rule: at most 30 s old and 50 m) and
   the app can place the phone by steps (walk1), the photo takes the step-placed position, with the radius the app gave
   (none when its step length is not calibrated) and a `ws` record for the office, which moves the photo to where the
   closed segment says once it knows it. A good fix is used exactly as it always was. Never indoors, never without the
   office's wk:1, and never for longer than a moment: the photo is not held up. */
const WS_GOOD={AGE:30,ACC:50};
function wsGood(meta,p){const age=meta.fix_age,acc=p&&typeof p.acc==='number'?p.acc:meta.acc;
 return !!(typeof age==='number'&&isFinite(age)&&age<=WS_GOOD.AGE&&(typeof acc!=='number'||!isFinite(acc)||acc<=WS_GOOD.ACC))}
function wsEst(r){const e=r&&r.ok===true&&r.est&&typeof r.est==='object'?r.est:null;if(!e)return null;
 const num=v=>typeof v==='number'&&isFinite(v);
 if(!num(e.lat)||!num(e.lon)||Math.abs(e.lat)>90||Math.abs(e.lon)>180)return null;
 if(typeof e.sh!=='string'||!/^[A-Za-z0-9_-]{6,16}$/.test(e.sh))return null;
 const i=(e.i===null||e.i===undefined)?null:(Number.isInteger(e.i)&&e.i>=0&&e.i<=65535?e.i:undefined);if(i===undefined)return null;
 if(!Number.isInteger(e.n)||e.n<0||e.n>38400)return null;
 const rad=(e.r===null||e.r===undefined)?null:(num(e.r)&&e.r>=0&&e.r<=100000?e.r:undefined);if(rad===undefined)return null;
 const age=num(e.age)&&e.age>=0&&e.age<=86400?e.age:null;
 /* k: the fixes behind the estimate (0 to 6); el: its 95% ellipse [major, minor, bearing]; null (or absent, from an older app) is none */
 const kk=Number.isInteger(e.k)&&e.k>=0&&e.k<=6?e.k:null;
 let el=null;if(Array.isArray(e.el)&&e.el.length===3&&e.el.every(num)){const a=e.el[0],b=e.el[1],c=e.el[2];
  if(a>=0&&a<=100000&&b>=0&&b<=a&&c>=0&&c<180)el=[Math.round(a*10)/10,Math.round(b*10)/10,(Math.round(c*10)/10)%180]}
 return {lat:e.lat,lon:e.lon,r:rad,sh:e.sh,i:i,n:e.n,age:age,k:kk,el:el}}
async function walkShot(meta,p){try{
 if(!WK_CAP||!appWalkCap()||!ROOM||!meta||typeof meta!=='object')return false;
 if(meta.unit||meta.level!=null||(typeof room!=='undefined'&&room&&typeof indoorFix!=='undefined'&&indoorFix))return false;
 if(wsGood(meta,p))return false;
 const r=await Promise.race([appCall('walkFix',{}),new Promise(x=>setTimeout(()=>x(null),2500))]);
 const e=wsEst(r);if(!e)return false;
 const ws={v:1,sh:e.sh,i:e.i,n:e.n,r:e.r};if(e.age!==null)ws.age=Math.round(e.age*10)/10;
 if(e.k!==null)ws.k=e.k;if(e.el!==null&&e.r!==null)ws.el=e.el;   /* an ellipse only with the radius it belongs to */
 if(typeof meta.lat==='number'&&typeof meta.lon==='number'&&isFinite(meta.lat)&&isFinite(meta.lon))
  ws.raw=[Math.round(meta.lat*1e6)/1e6,Math.round(meta.lon*1e6)/1e6].concat(typeof meta.acc==='number'&&isFinite(meta.acc)?[Math.round(meta.acc*10)/10]:[]);
 meta.lat=e.lat;meta.lon=e.lon;meta.acc=e.r===null?undefined:e.r;
 if(e.age!==null)meta.fix_age=Math.round(e.age);
 meta.ws=ws;return true}catch(x){return false}}
/* the newest item of the app that is stored here: when the app never got our acknowledgement it hands the same items over
   again. Only the same shift counts, so an app installed again (its numbers start over) is never taken for the old one. */
let APP_SEEN=null;
function appSeen(){if(APP_SEEN&&APP_SEEN.room===ROOM)return APP_SEEN;APP_SEEN={i:0,t:0,sh:''};try{const o=JSON.parse(kept('biruni-appq-'+ROOM)||'null');if(o&&+o.i>0&&typeof o.sh==='string')APP_SEEN={i:+o.i,t:+o.t||0,sh:o.sh}}catch(e){}
 APP_SEEN.room=ROOM;return APP_SEEN}
function appHas(seen,it,t){return !!seen.sh&&seen.sh===String(it.sh||'')&&+it.i>0&&+it.i<=seen.i&&t<=seen.t}
/* relay what the app recorded: in order, into the page's own sealed queue, then tell the app it may forget it. The app
   deletes what we acknowledge, so that is only what the phone's storage really holds: the first failure ends the round */
async function appDrain(){if(!APP.ok)return;if(APP.busy){APP.again=true;return}   /* asked while relaying: once more after */
 const rt=await appRt();if(!rt)return;APP.busy=true;APP.again=false;
 try{for(let round=0;round<25;round++){
  const r=await appCall('drain',{rt:rt,after:0,max:200});
  /* native:true = the app sends by itself and it works (a verified ack lately, or nothing waits): nothing to relay and
     nothing to ack; any items that came with it are left in the app */
  if(r&&r.ok&&r.native===true)break;
  if(!r||!r.ok||!Array.isArray(r.items)||!r.items.length)break;
  let upto=0,fail=false;const lad=typeof LAD==='object'&&typeof LAD.keep==='function',seen=appSeen();
  for(const it of r.items){const b=(it&&typeof it.b==='object'&&it.b)||{};
   if(!(b.g&&!SM_CAP)&&!(b.g>=4&&!WK_CAP)){   /* an older office gets the positions only (walk items only from wk:1) */
    const item=Object.assign({id:DEVID,name:shiftWho(),sk:SURVKEY||undefined},b,{sh:String(it.sh||''),src:'app'});
    if(!(lad&&appHas(seen,it,+b.t||0))){
     let ok=false;
     if(lad)ok=await LAD.keep(item);   /* also before the office was heard: the queue waits for it */
     else if(typeof sendPos==='function'){try{await sendPos(item,true);ok=true}catch(e){}}   /* the office's own page: sent, or not */
     if(!ok){fail=true;break}
     if(b.g===1)SHIFT.g++;else if(!b.g)SHIFT.n++;
     if(lad){seen.i=+it.i||0;seen.t=+b.t||0;seen.sh=String(it.sh||'')}}}
   upto=Math.max(upto,+it.i||0)}
  if(!upto)break;
  if(lad){if(!(await LAD.sync()))break;keep('biruni-appq-'+ROOM,JSON.stringify({i:seen.i,t:seen.t,sh:seen.sh}))}
  const ak=await appCall('ack',{rt:rt,upto:upto});
  if(lad){if(ak&&ak.ok){APP_SEEN=null;keep('biruni-appq-'+ROOM,null)}LAD.tick()}   /* the app forgot them: nothing to compare with */
  if(fail||r.items.length<200)break}}
 catch(e){}finally{APP.busy=false;shiftSave();shiftDraw();if(APP.again)setTimeout(appDrain,0);else appSendSync().catch(()=>{})}}
/* Background sending (cap work1): tell the app what the phone still has, so it can keep the page alive behind another
   app. n = items not yet safe (sent states 0-2 and the position queue; refused ones are not counted), s = those this
   phone must still send itself. Called from count() before this script may have run (TDZ), so all of it is guarded.
   ask: only from a real tap of Start (the app then asks for the notification permission). */
async function appWork(force,ask){try{
 if(!APP.ok||!APP.caps.includes('work1'))return;
 const w=APP.wk||(APP.wk={t:0,on:null,n:-1,s:-1,ask:false,force:false,timer:0,warned:false});
 if(ask)w.ask=true;if(force)w.force=true;
 const gap=Date.now()-w.t;
 if(gap<2000){if(!w.timer)w.timer=setTimeout(()=>{w.timer=0;appWork()},2000-gap+30);return}
 const on=typeof started!=='undefined'&&!!started;
 let n=0,s=0;for(const x of (await all()).filter(x=>!x.cap)){const st=itemSt(x);if(st===0){n++;s++}else if(st===1||st===2)n++}
 const q=(typeof LAD==='object'&&LAD&&Array.isArray(LAD._items))?LAD._items.length:0;n+=q;s+=q;
 if(!w.force&&!w.ask&&on===w.on&&n===w.n&&s===w.s&&Date.now()-w.t<15000)return;
 const a=w.ask;w.ask=false;w.force=false;w.t=Date.now();w.on=on;w.n=n;w.s=s;
 const r=await appCall('work',a?{on:on,n:n,s:s,ask:true}:{on:on,n:n,s:s});
 if(r&&r.ok&&r.notify===false)appWorkNotify()}catch(e){}}
function appWorkNotify(){const w=APP.wk;if(!w||w.warned||!w.on)return;w.warned=true;toast(T.workNeedNotify||'')}
async function appHello(){if(typeof BiruniNative!=='object'||!BiruniNative)return;
 BiruniNative.onmessage=e=>{let m;try{m=JSON.parse(e.data)}catch(x){return}
  if(m&&m.id&&APP.cb.has(m.id)){const f=APP.cb.get(m.id);APP.cb.delete(m.id);f(m);return}
  if(m&&m.ev==='link'){if(typeof linkFromApp==='function')linkFromApp(m.url)}
  else if(m&&m.ev==='tick'){if(m.work&&typeof flush==='function')flush();appWork(true);appSync(m.shift).then(appDrain)}
  else if(m&&m.ev==='work'){if(m.notify===false)appWorkNotify();appWork(true)}
  else if(m&&(m.ev==='driveToken'||m.ev==='driveFolder')&&typeof driveAppEvent==='function')driveAppEvent(m)
  else if(m&&(m.ev==='gnss'||m.ev==='gnssProbe'||m.ev==='gnssStop')&&typeof gqAppEvent==='function')gqAppEvent(m)};
 const r=await appCall('hello',{caps:['link1']});
 if(!r||!r.ok||r.api!==1)return;
 APP.ok=true;APP.api=r.api;APP.caps=Array.isArray(r.caps)?r.caps.filter(c=>typeof c==='string').slice(0,32):[];
 document.body.classList.add('inapp');if(typeof gqAppReady==='function')gqAppReady(APP.caps);if(typeof copyHello==='function')copyHello();
 if(appWalkCap()&&typeof plUpdateUi==='function')plUpdateUi(true);   /* the walk consent depends on what the app can do */
 await appSync(r.shift);appDrain();appWork(true)}
let SM_CAP=false,VT_CAP=false,WK_CAP=false;
function setSmCap(on){if(on){SM_CAP=true;if(ROOM)keep('biruni-sm-'+ROOM,'1')}}   /* sticky per link, like pe/hs */
function setVtCap(on){if(on){VT_CAP=true;if(ROOM)keep('biruni-vt-'+ROOM,'1')}}   /* the office advertised vt:1 */
function setWkCap(on){if(on){WK_CAP=true;if(ROOM)keep('biruni-wk-'+ROOM,'1')}}   /* the office advertised wk:1 (walk traverse) */
function shiftKey(){return 'biruni-shift-'+ROOM}
function shiftLoad(){if(SHIFT.room===ROOM)return;SHIFT.room=ROOM;SM_CAP=!!ROOM&&kept('biruni-sm-'+ROOM)==='1';
 VT_CAP=!!ROOM&&kept('biruni-vt-'+ROOM)==='1';WK_CAP=!!ROOM&&kept('biruni-wk-'+ROOM)==='1';
 try{const s=JSON.parse(kept(shiftKey())||'null');
  if(s&&s.on&&typeof s.sh==='string'&&/^[\w-]{6,16}$/.test(s.sh)){
   Object.assign(SHIFT,{sh:s.sh,since:+s.since||0,lastFix:+s.lastFix||0,n:+s.n||0,g:+s.g||0,interrupted:true,app:!!s.app})}}catch(e){}}
function shiftSave(){if(!ROOM)return;
 keep(shiftKey(),SHIFT.on||SHIFT.interrupted?JSON.stringify({on:1,sh:SHIFT.sh,since:SHIFT.since,lastFix:SHIFT.lastFix,
  n:SHIFT.n,g:SHIFT.g,app:SHIFT.app?1:0}):'')}
function shiftActive(){return SHIFT.on&&!SHIFT.paused}
function shiftAllowed(){const m=typeof plMode==='function'?plMode():'off';return m==='live'||m==='1'||m==='5'||m==='15'}
function shiftWho(){return (SURVNAME||($('me')&&$('me').value)||kept('biruni-me')||'').trim().slice(0,40)}
/* a marker: sealed and queued like a position, but only for a computer that understands it */
function shiftSend(o){if(!SM_CAP||typeof sendPos!=='function')return;
 const b=Object.assign({id:DEVID,name:shiftWho(),sk:SURVKEY||undefined,sh:SHIFT.sh,src:'web',t:NOW()},o);
 /* the marker's time was made on NOW(); every item travels on the phone's raw clock, and the envelope says how much
    skew it adds (sk), so the skew comes off here instead of being added twice */
 if(typeof b.t==='number'&&typeof SKEW==='number'&&isFinite(SKEW))b.t=Math.round(b.t-SKEW);
 try{Promise.resolve(sendPos(b,true)).catch(()=>{})}catch(e){}}
function shiftGap(endMs,dur,why){dur=Math.round(dur);if(!(dur>0))return;SHIFT.g++;
 shiftSend({g:1,t:endMs,dur:dur,why:why});shiftSave();shiftDraw()}
function shiftEvent(ev,why){shiftSend({g:2,ev:ev,why:why})}
function shiftId(){const a=crypto.getRandomValues(new Uint8Array(6));return H64.enc(a)}
function shiftWarn(txt){const w=$('shiftWarn');if(!w)return;w.textContent=txt||'';w.classList.toggle('hide',!txt)}
/* keep the screen on; the browser drops the lock whenever the page is hidden, so it is asked again on return */
async function shiftWake(){if(SHIFT.app)return;if(!navigator.wakeLock){if(SHIFT.on)shiftWarn(T.shiftNoLock||'');return}
 if(SHIFT.lock&&!SHIFT.lock.released)return;
 try{const l=await navigator.wakeLock.request('screen');SHIFT.lock=l;if(SHIFT.on)shiftWarn('');
  l.addEventListener('release',()=>{if(SHIFT.lock===l)SHIFT.lock=null;
   if(SHIFT.on&&document.visibilityState==='visible')setTimeout(shiftWake,500)})}
 catch(e){SHIFT.lock=null;if(SHIFT.on)shiftWarn(T.shiftLockRefused||'')}}
function shiftStart(resume){shiftLoad();
 if(!shiftAllowed()){toast(T.shiftNotAllowed||'');shiftDraw();return false}
 if(APP.ok){appStart(resume);return true}
 const now=NOW();
 if(resume&&SHIFT.interrupted&&SHIFT.sh){
  if(SHIFT.lastFix&&now>SHIFT.lastFix)shiftGap(now,now-SHIFT.lastFix,'killed');
  SHIFT.interrupted=false;SHIFT.on=true;shiftEvent('resume','killed');
 }else{
  Object.assign(SHIFT,{sh:shiftId(),since:now,n:0,g:0,interrupted:false,on:true});shiftEvent('start','user');
 }
 SHIFT.lastFix=now;SHIFT.paused=false;SHIFT.hidAt=0;shiftSave();
 /* a shift started before the location was switched on starts it (start() asks for the lock too) */
 if(typeof started!=='undefined'&&!started&&typeof start==='function')start();else shiftWake();
 if(typeof tellPos==='function')tellPos(true);
 const nb=$('shiftNote');if(nb){nb.textContent=T.shiftCharge||'';nb.classList.remove('hide')}
 shiftDraw();shiftDim(true);return true}
function shiftStop(why){if(!SHIFT.on&&!SHIFT.interrupted)return;
 if(SHIFT.app){appCall('shiftStop',{why:why||'user'}).then(()=>setTimeout(appDrain,1500));
  Object.assign(SHIFT,{on:false,interrupted:false,paused:false,app:false,native:false,st:'',wait:0,walk:false,fc:null,wn:0});APP.sendOn=false;APP.sendSig='';
  shiftSave();shiftWarn('');shiftDraw();return}
 shiftEvent('end',why||'user');   /* also for a shift a reload interrupted: the office closes it */
 Object.assign(SHIFT,{on:false,interrupted:false,paused:false});shiftSave();
 try{if(SHIFT.lock)SHIFT.lock.release()}catch(e){}SHIFT.lock=null;
 if(typeof wake==='function'&&typeof started!=='undefined'&&started)wake();
 shiftDim(false);shiftWarn('');const nb=$('shiftNote');if(nb)nb.classList.add('hide');shiftDraw()}
function appPolSig(m,l){return JSON.stringify([m,(l&&l.hours)||[],(l&&l.tz)||0])}
/* the policy decides: outside the work hours (or consent withdrawn) the shift pauses, and resumes by itself */
function shiftPolicyTick(now){if(!SHIFT.on)return;
 if(SHIFT.app){   /* the app keeps the hours and the 12 h itself; the page passes on consent and policy changes */
  const v=typeof plGet==='function'?plGet():null,l=v&&v.lst,raw=l?plRawMode(l):'off';
  let m=typeof plMode==='function'?plMode():'off';
  if(!shiftAllowed()){
   /* new hours that need a consent not given end the shift, whether this moment is inside them or not */
   if((l&&!plHasConsent(l,raw))||plWhy()==='consent'){shiftStop('consent');return}
   m=raw}   /* only outside the hours: the app pauses by itself, once it has them */
  const sig=appPolSig(m,l);
  if(sig!==APP.polSig){APP.polSig=sig;APP.mode=m;
   appCall('shiftPolicy',{mode:m,hours:(l&&Array.isArray(l.hours))?l.hours:[],tz:(l&&typeof l.tz==='number')?l.tz:0})}
  appSendSync().catch(()=>{});
  return}
 if(now-SHIFT.since>=SHIFT_MAX){shiftStop('cap');toast(T.shiftCapped||'');return}
 const ok=shiftAllowed();
 if(!ok&&!SHIFT.paused){SHIFT.paused=true;shiftEvent('pause',plWhy());shiftWarn(T.shiftHours||'');shiftDraw()}
 else if(ok&&SHIFT.paused){SHIFT.paused=false;SHIFT.lastFix=now;shiftEvent('resume',plWhy());shiftWarn('');shiftDraw()}}
function plWhy(){const v=typeof plGet==='function'?plGet():null,l=v&&v.lst;
 if(l&&typeof plInHours==='function'&&!plInHours(l.hours,l.tz,NOW()))return 'hours';return 'consent'}
function shiftOnFix(){shiftLoad();if(!SHIFT.on||SHIFT.app)return;const now=NOW();shiftPolicyTick(now);if(!SHIFT.on||SHIFT.paused)return;
 if(SHIFT.lastFix&&now-SHIFT.lastFix>SHIFT_GAP_NOFIX)shiftGap(now,now-SHIFT.lastFix,'nofix');
 SHIFT.lastFix=now;SHIFT.n++;if(SHIFT.n%20===0)shiftSave();shiftDraw()}
function shiftOnVis(){shiftLoad();if(SHIFT.app){if(document.visibilityState==='visible')appDrain();return}
 if(!SHIFT.on)return;const now=NOW();
 if(document.visibilityState==='hidden'){SHIFT.hidAt=now;SHIFT.cam=typeof pending!=='undefined'&&!!pending;shiftSave();return}
 if(SHIFT.hidAt){const dur=now-SHIFT.hidAt,cam=SHIFT.cam;SHIFT.hidAt=0;SHIFT.cam=false;
  /* a photo hides the page while the camera is open: that is work, not a gap */
  if(!SHIFT.paused&&dur>SHIFT_GAP_HIDDEN&&!(cam&&dur<SHIFT_CAM_GRACE)){shiftGap(now,dur,'hidden');SHIFT.lastFix=now}}
 shiftPolicyTick(now);shiftWake();shiftDim(true)}
/* positions of a shift carry its id; while a shift is on, the live cadence follows movement more closely */
function shiftTag(p){if(SHIFT.on&&!SHIFT.paused&&!SHIFT.app&&p&&typeof p==='object'){p.sh=SHIFT.sh;p.src='web'}return p}
function shiftHs(){return SHIFT.on?{sf:SHIFT.app?2:1}:{sf:0}}
/* the black cover: the screen stays on but shows (almost) nothing; a tap shows the page, which covers itself again
   after 30 s without a touch. Its small text moves every minute so nothing stays lit in one place. */
function shiftDim(on){const d=$('shiftDim');if(!d)return;clearTimeout(SHIFT.idleT);
 if(on&&SHIFT.on&&!SHIFT.app){SHIFT.idleT=setTimeout(()=>{if(SHIFT.on){d.classList.remove('hide');shiftDimText()}},SHIFT_IDLE)}
 else d.classList.add('hide')}
function shiftDimText(){const t=$('shiftDimTxt');if(!t)return;
 const mins=Math.max(0,Math.round((NOW()-SHIFT.since)/60000)),h=Math.floor(mins/60),m=mins%60;
 const bat=(typeof BAT==='object'&&BAT&&typeof BAT.l==='number')?(' · '+Math.round(BAT.l*100)+'%'+(BAT.c?' ⚡':'')):'';
 t.textContent=(T.shiftDimTxt||'Shift on · tap to show the page').replace('{t}',()=>'⁦'+h+':'+String(m).padStart(2,'0')+'⁩')+bat;
 t.style.marginTop=(10+Math.floor(Math.random()*60))+'vh'}
function shiftTouch(){if(SHIFT.on)shiftDim(true)}
/* the card's line for a shift the app sends by itself: moving or parked, how many wait, when the office last confirmed */
function shiftVehText(){if(!SHIFT.on||!SHIFT.app||!(SHIFT.native||SHIFT.kind==='vehicle'||SHIFT.walk))return '';
 const S=SHIFT.st,p=[],nm=S==='m'?T.vehMoving:S==='s'?T.vehStopped:S==='p'?T.vehParked:S==='a'||S==='q'?T.vehFinding:S==='v'?T.vehChecking:
  S==='w'?T.walkWalking:S==='h'?T.walkHere:S==='r'?T.walkRiding:'';
 if(nm)p.push(nm);
 p.push((T.vehWait||'{n} waiting to be sent').replace('{n}',()=>SHIFT.wait));
 p.push(SHIFT.okAt?(T.vehOkAt||'The office confirmed at {t}').replace('{t}',()=>'⁦'+dayFmt({hour:'2-digit',minute:'2-digit'}).format(new Date(SHIFT.okAt))+'⁩')
  :(T.vehNever||'The office has not confirmed yet'));
 /* a walk shift: how many stretches had a closing fix that the counted steps do not explain (a warning, nothing is dropped) */
 if(SHIFT.walk&&SHIFT.wn>0)p.push((T.walkWarnBound||'This fix is farther from the previous one than the counted steps explain')+' ⁦('+SHIFT.wn+')⁩');
 return p.join(' · ')}
/* the battery forecast, in words, only when the app gave one (it says nothing on thin history) and no figure it did not measure */
function shiftFcText(){const f=SHIFT.fc;if(!SHIFT.on||!SHIFT.app||!f)return '';
 const fm=t=>'⁦'+dayFmt({hour:'2-digit',minute:'2-digit'}).format(new Date(t))+'⁩',p=[];
 if(f.end&&f.say)p.push((T.fcShort||'At this pace the battery may run out around {t}, before the shift ends.').replace('{t}',()=>fm(f.end)));
 else if(f.end&&f.sh)p.push(T.fcEnough||'At this pace the battery should last until the shift ends.');
 if(f.sav)p.push(T.fcSaver||'Saving mode is on.');
 return p.join(' ')}
function shiftSavShow(){const f=SHIFT.fc;return !!(SHIFT.on&&SHIFT.app&&SHIFT.kind!=='vehicle'&&appFcCap()&&f&&(f.say||f.sav))}
function shiftDraw(){shiftLoad();const card=$('shiftCard');if(!card)return;
 const can=shiftAllowed();card.classList.toggle('hide',!SHIFT.on&&!SHIFT.interrupted&&!can);
 const vt=$('shiftVeh');if(vt){const s=shiftVehText();vt.textContent=s;vt.classList.toggle('hide',!s)}
 const fc=$('shiftFc');if(fc){const s=shiftFcText();fc.textContent=s;fc.classList.toggle('hide',!s);fc.classList.toggle('warn',!!(SHIFT.fc&&SHIFT.fc.say))}
 const sb=$('shiftSavBtn');if(sb){const on=shiftSavShow();sb.classList.toggle('hide',!on);
  if(on)sb.textContent=SHIFT.fc.sav?(T.savOff||'Normal mode'):(T.savOn||'Saving mode')}
 $('shiftLbl').textContent=T.shiftTitle||'Shift';
 const st=$('shiftState'),btn=$('shiftBtn'),db=$('shiftDimBtn');
 if(SHIFT.interrupted&&!SHIFT.on){
  const d=new Date(SHIFT.lastFix||SHIFT.since);
  st.textContent=(T.shiftInterrupted||'The shift was interrupted at {t}. Resume?').replace('{t}',()=>dayFmt({hour:'2-digit',minute:'2-digit'}).format(d));
  btn.textContent=T.shiftResume||'Resume';db.textContent=T.shiftEnd||'End shift';db.classList.remove('hide');
  if($('shiftSavBtn'))$('shiftSavBtn').classList.add('hide');return}
 if(SHIFT.on){
  const d=new Date(SHIFT.since);
  st.textContent=(T.shiftOn||'Shift on since {t}').replace('{t}',()=>dayFmt({hour:'2-digit',minute:'2-digit'}).format(d))
   +' · '+(T.shiftCounts||'{n} points · {g} gaps').replace('{n}',()=>SHIFT.n).replace('{g}',()=>SHIFT.g)
   +(SHIFT.app?' · '+(T.shiftAppText||''):'');
  btn.textContent=T.shiftEnd||'End shift';db.textContent=T.shiftDimNow||'Dim the screen';db.classList.remove('hide')}
 else{st.textContent=T.shiftHint||'';btn.textContent=T.shiftStart||'Start shift';db.classList.add('hide')}
 if(SHIFT.on&&typeof BAT==='object'&&BAT&&typeof BAT.l==='number'&&BAT.l<0.2&&!BAT.c)
  shiftWarn((T.shiftBattery||'Battery low ({p}%). Plug in to keep recording.').replace('{p}',()=>Math.round(BAT.l*100)))}
(function(){const sc=$('shiftCard'),anchor=$('navCard')||$('capCard');if(!sc)return;
 if(anchor&&anchor.parentNode)anchor.parentNode.insertBefore(sc,anchor.nextSibling);
 $('shiftBtn').addEventListener('click',()=>{shiftLoad();
  if(SHIFT.interrupted&&!SHIFT.on)shiftStart(true);else if(SHIFT.on)shiftStop('user');else shiftStart(false)});
 if($('shiftSavBtn'))$('shiftSavBtn').addEventListener('click',async()=>{const b=$('shiftSavBtn');if(!b||b.disabled||!SHIFT.fc)return;
  b.disabled=true;
  try{const r=await appCall('shiftSaver',{on:!SHIFT.fc.sav});
   if(r&&r.ok&&r.shift)await appSync(r.shift);
   else if(r&&r.ok===false&&r.err!=='hidden')toast(T.savFail||'')}
  finally{b.disabled=false;shiftDraw()}});
 $('shiftDimBtn').addEventListener('click',()=>{shiftLoad();
  if(SHIFT.interrupted&&!SHIFT.on){shiftStop('killed');return}
  const d=$('shiftDim');if(d){d.classList.remove('hide');shiftDimText()}});
 const d=$('shiftDim');if(d)d.addEventListener('click',()=>{d.classList.add('hide');shiftDim(true)});
 ['touchstart','click','keydown'].forEach(ev=>document.addEventListener(ev,shiftTouch,{passive:true,capture:true}));
 setInterval(()=>{if(SHIFT.on){shiftPolicyTick(NOW());
  /* no fix for a while while visible: the GPS went silent (in a building, switched off) */
  const now=NOW();if(!SHIFT.paused&&document.visibilityState==='visible'&&SHIFT.lastFix&&now-SHIFT.lastFix>SHIFT_GAP_NOFIX*3){
   shiftGap(now,now-SHIFT.lastFix,'nofix');SHIFT.lastFix=now}
  shiftDraw();if(!$('shiftDim').classList.contains('hide'))shiftDimText()}},60000);
 setTimeout(()=>{shiftLoad();shiftDraw();appHello()},0);
 setInterval(()=>{if(APP.ok&&document.visibilityState==='visible')appDrain()},30000)})();"""


def texts(tr):
    return {
        "shiftTitle": tr("Shift"),
        "shiftStart": tr("Start shift"),
        "shiftEnd": tr("End shift"),
        "shiftResume": tr("Resume"),
        "shiftHint": tr("For a full track of the working day: the page keeps the screen on and marks every gap."),
        "shiftOn": tr("Shift on since {t}"),
        "shiftCounts": tr("{n} points · {g} gaps"),
        "shiftCharge": tr("Shift mode keeps the screen on. Connect a charger or a power bank."),
        "shiftDimNow": tr("Dim the screen"),
        "shiftDimTxt": tr("Shift on for {t} · tap to show the page"),
        "shiftNoLock": tr("This browser cannot keep the screen on. Recording stops when the screen turns off."),
        "shiftLockRefused": tr("The phone refused to keep the screen on (battery saver?). Recording stops when the "
                               "screen turns off."),
        "shiftBattery": tr("Battery low ({p}%). Plug in to keep recording."),
        "shiftInterrupted": tr("The shift was interrupted at {t}. Resume?"),
        "shiftHours": tr("Outside work hours: recording paused."),
        "shiftNotAllowed": tr("Location sharing is off for this link, so a shift cannot start."),
        "shiftCapped": tr("The shift ended by itself after 12 hours."),
        "shiftAppTitle": tr("Biruni is recording your location for this shift"),
        "shiftAppText": tr("Recording continues with the screen locked."),
        "shiftPause": tr("Pause"),
        "shiftNeedNotify": tr("Allow notifications to start a shift."),
        "shiftNeedLocation": tr("Allow location for Biruni to start a shift."),
        "shiftAppFail": tr("The app could not start the shift."),
        "shiftBatteryOpt": tr("Keep Biruni running: allow it in the battery settings."),
        "workNeedNotify": tr("Allow notifications so Biruni keeps sending with the screen locked."),
        "vehMoving": tr("Moving"),
        "vehStopped": tr("Stopped"),
        "vehParked": tr("Parked"),
        "vehFinding": tr("Finding the position"),
        "vehChecking": tr("Checking for movement"),
        "vehWait": tr("{n} waiting to be sent"),
        "vehOkAt": tr("The office confirmed at {t}"),
        "vehNever": tr("The office has not confirmed yet"),
        "walkWalking": tr("Walking"),
        "walkHere": tr("Here (standing, GPS resting)"),
        "walkRiding": tr("Riding"),
        "walkWarnBound": tr("This fix is farther from the previous one than the counted steps explain"),
        "walkRough": tr("Steps (rough estimate)"),
        "walkInterp": tr("Steps (interpolated)"),
        "walkNoPerm": tr("Allow physical activity for Biruni to record your steps. The shift records as usual."),
        "walkNoSensor": tr("This phone cannot record steps. The shift records as usual."),
        "fcShort": tr("At this pace the battery may run out around {t}, before the shift ends."),
        "fcEnough": tr("At this pace the battery should last until the shift ends."),
        "fcSaver": tr("Saving mode is on."),
        "savOn": tr("Saving mode"),
        "savOff": tr("Normal mode"),
        "savFail": tr("The mode could not be changed. Try again."),
        "consWalk": tr("While a shift is on, Biruni records your steps and the turning of the phone between GPS fixes, even "
                       "when the screen is locked, and uses them to fill in your path. The GPS may rest while you walk or "
                       "stand. These records are sent to the office with your positions, which keeps them for the period "
                       "it has set; the path they give is drawn as an estimate. Withdrawing consent ends the recording."),
        "consVeh": tr("This phone is registered as a vehicle. While a shift is on, Biruni records the position, speed "
                      "and direction of the vehicle, whether it is moving, stopped or parked, and the battery level, "
                      "even when the screen is locked. These records are sent to the office, which keeps them for "
                      "the period it has set. Withdrawing consent ends the recording."),
    }
