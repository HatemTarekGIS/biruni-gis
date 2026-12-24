"""Phone page module: storage protection, install gate, unsent banner, and sealed .bfx export."""

CSS = (
    ".safeCol{flex:1;min-width:0}"
    "#rescueWarn .ghost{border-color:var(--poor);color:var(--poor);flex:none}"
)

HTML = (
    '<div class="banner red hide" id="memWarn"></div>'
    '<div class="banner red row hide" id="rescueWarn">'
    '<div class="safeCol"><div id="rescueText"></div><div class="dlbox" id="rescueLinks"></div></div>'
    '<button class="ghost" id="rescueBtn" type="button"></button>'
    '</div>'
    '<div class="banner amber hide" id="lowSpaceWarn"></div>'
    '<div class="banner amber hide" id="orphanWarn"></div>'
    '<div class="banner red hide" id="damagedWarn"></div>'
    '<div class="banner amber hide" id="trustNote"></div>'
    '<div class="sheet hide" id="linkSheet"><div class="panel"><div class="grab"></div>'
    '<div class="cpath" id="linkTitle"></div><div class="dstate" id="linkBody"></div>'
    '<div class="dstate hide" id="linkBrand"></div><div class="dstate hide" id="linkWarn"></div>'
    '<button class="primary cfin" id="linkStay" type="button"></button>'
    '<button type="button" id="linkGo"></button></div></div>'
    '<div class="dstate hide" id="lastExportInfo"></div>'
)

JS = r"""/* ---- Phase P2 + Feature 1: iOS install gate, storage safety, self-check, orphans & sealed export (.bfx) ---- */
const HEADROOM_BYTES=15*1024*1024,CAMERA_RESERVE_BYTES=10*1024*1024;
const BFX_MAX_CHUNK=200*1024*1024,BFX_IOS_MAX_CHUNK=50*1024*1024;
const ALLOWED_BFX_ST=new Set([0,1,2,3,9]);
const SAFE_SEQ_KEY='biruni-seq',SAFE_RV_KEY='biruni-rv-count',SAFE_EX_KEY='biruni-ex-count';
var iosBlocked=false,persistRefused=false,quotaStopped=false,lowSpaceWarn=false,spaceFreeBytes=null,deferredPrompt=null;
var safeUnloadArmed=false,safeMemTimer=null,safeRetrying=false,safeRescueItem=null;
/* the latch: a write failed, so the camera stays stopped until a test write worked. safeWriteKind: 'quota' or 'other' */
var safeWriteBad=false,safeWriteKind='';
const SAFE_PROBE='#probe',SAFE_LATCH='biruni-nostore';
var safeSeqMem=0,safeRvMem=0,safeExMem=0,safeCheckOffset=0,safeChecking=false;
var lastBuildMeta={skipped:0,unsealed:0};

/* Place safety banners into the top banner stack and last-export note into exportCard */
(function placeSafeNodes(){
 const anchor=$('unsentWarn');
 if(anchor&&anchor.parentNode){
  let after=anchor;
  for(const id of ['memWarn','rescueWarn','lowSpaceWarn','orphanWarn','damagedWarn','trustNote']){
   const el=$(id);
   if(el){after.parentNode.insertBefore(el,after.nextSibling);after=el}
  }
 }
 const expCard=$('exportCard'),expLinks=$('exportLinks'),le=$('lastExportInfo');
 if(expCard&&le){
  if(expLinks&&expLinks.parentNode===expCard)expCard.insertBefore(le,expLinks);
  else expCard.appendChild(le);
 }
})();

function safeCounterGet(key,memVal){
 const raw=parseInt(kept(key)||'0',10);
 const n=(isFinite(raw)&&raw>=0)?Math.trunc(raw):0;
 return Math.max(memVal||0,n);
}
function safeCounterInc(key,which){
 const cur=safeCounterGet(key,which==='rv'?safeRvMem:safeExMem);
 const next=cur+1;
 if(which==='rv')safeRvMem=next;else safeExMem=next;
 keep(key,String(next));
 return next;
}
function safeSeqLast(){return safeCounterGet(SAFE_SEQ_KEY,safeSeqMem)}
function safeSeq(){
 const next=safeSeqLast()+1;
 safeSeqMem=next;
 keep(SAFE_SEQ_KEY,String(next));
 return next;
}

function isIos(){const u=String(window.BIRUNI_UA!=null?window.BIRUNI_UA:(navigator.userAgent||''));
 const p=String(window.BIRUNI_PLATFORM!=null?window.BIRUNI_PLATFORM:(navigator.platform||''));
 const mt=window.BIRUNI_MAX_TOUCH!=null?window.BIRUNI_MAX_TOUCH:(navigator.maxTouchPoints||0);
 return /iPad|iPhone|iPod/.test(u)||(p==='MacIntel'&&mt>1)}
function isStandalone(){if(window.BIRUNI_STANDALONE!=null)return !!window.BIRUNI_STANDALONE;
 if(typeof navigator.standalone==='boolean')return navigator.standalone;
 return !!(window.matchMedia&&window.matchMedia('(display-mode: standalone)').matches)}
function hasBridgeKey(){return typeof KEYB==='string'&&/^[A-Za-z0-9_-]{43}$/.test(KEYB)}
function validateBridgeLink(raw){
 const s=String(raw||'').trim();if(!s)return null;
 let frag='';
 try{if(/^https?:\/\//i.test(s)){const u=new URL(s);
   if(u.origin!==location.origin&&!/^https:\/\/(photos\.)?biruni-gis\.com$/i.test(u.origin))return null;
   frag=(u.hash||'').replace(/^#/,'')}
  else if(s.startsWith('#'))frag=s.slice(1);
  else if(s.includes('#')){const idx=s.indexOf('#'),pre=s.slice(0,idx).trim();
   if(pre&&!/^(https:\/\/(photos\.)?biruni-gis\.com)?(\/p\/?)?$/i.test(pre))return null;
   frag=s.slice(idx+1)}
  else if(/^k=[A-Za-z0-9_-]{43}(&|$)/.test(s))frag=s;
  else return null}catch(e){return null}
 const hp=new URLSearchParams(frag),k=hp.get('k')||'';
 if(!/^[A-Za-z0-9_-]{43}$/.test(k))return null;
 const i=hp.get('i')||'';if(i&&!/^[A-Za-z0-9_-]{22}$/.test(i))return null;
 const pk=hp.get('pk')||'';if(pk&&!/^[\w-]{81,99}$/.test(pk))return null;
 const o=(hp.get('o')||'').trim().toLowerCase();if(o&&!/^[a-z0-9-]{1,63}\.[a-z0-9-]{1,63}\.workers\.dev$/.test(o))return null;
 const t=hp.get('t')||'';if(t&&!/^[a-z0-9-]{3,80}$/.test(t))return null;
 return {hash:'#'+frag,k:k,i:i,pk:pk,d:hp.get('d')==='1',o:o,t:t,l:hp.get('l')||'',sk:hp.get('sk')||'',sn:hp.get('sn')||''}}
/* ---- a link for another project or another office computer is never taken without asking ---- */
let LINK_PEND=null;
function linkCur(){return typeof HP==='object'&&HP?HP:new URLSearchParams('')}
/* 'bad' | 'same' | 'ask' (the sheet is open and decides) */
function linkConsider(raw){
 const v=validateBridgeLink(raw);if(!v)return 'bad';
 const np=new URLSearchParams(v.hash.slice(1)),d=typeof linkDiff==='function'?linkDiff(np,linkCur()):'same';
 if(d==='same')return 'same';
 LINK_PEND={v:v,diff:d};linkSheetShow();return 'ask'}
async function linkSheetShow(){const p=LINK_PEND;if(!p||!$('linkSheet'))return;
 const v=p.v,np=new URLSearchParams(v.hash.slice(1));
 $('linkTitle').textContent=T.linkTitle||'A different link was opened';
 let body=p.diff==='room'?(T.linkRoom||'This link belongs to another project. If you switch, this phone leaves the project it is working on now.')
  :(T.linkOffice||'This link points to another office computer for the same project.');
 if(v.o)body+=' '+(T.linkRelay||'Relay host: {h}').replace('{h}',v.o);
 $('linkBody').textContent=body;
 let bn='';try{bn=typeof brClean==='function'?brClean({n:np.get('bn')||'',w:'',ac:''}).n:''}catch(e){bn=''}
 $('linkBrand').textContent=bn?(T.linkSays||'The link says: {n} (not verified)').replace('{n}',bn):'';$('linkBrand').classList.toggle('hide',!bn);
 const w=[];try{if(typeof shiftActive==='function'&&shiftActive())w.push(T.linkShift||'A shift is running on this phone.');
  const n=(await all()).filter(x=>!x.cap&&itemSt(x)<3).length;
  if(n)w.push((T.linkWait||'{n} items are still waiting to be sent from this phone.').replace('{n}',n))}catch(e){}
 $('linkWarn').textContent=w.join(' ');$('linkWarn').classList.toggle('hide',!w.length);
 $('linkStay').textContent=T.linkStay||'Stay where I am';$('linkGo').textContent=T.linkGo||'Switch to the new link';
 $('linkSheet').classList.remove('hide');try{$('linkStay').focus()}catch(e){}}
function linkStay(){LINK_PEND=null;if($('linkSheet'))$('linkSheet').classList.add('hide')}
function linkSwitch(){const p=LINK_PEND;LINK_PEND=null;if($('linkSheet'))$('linkSheet').classList.add('hide');if(!p)return;
 const v=p.v;
 if(v.i){keep('biruni-pin-'+v.k.slice(0,16),v.i);keep('biruni-tofu-'+v.k.slice(0,16),null)}
 if(v.o)keep('biruni-org-'+v.k.slice(0,12),v.o);
 keep('biruni-last-link',location.origin+location.pathname+v.hash);
 try{history.replaceState(null,'',location.pathname+location.search)}catch(e){}
 try{location.reload()}catch(e){}}
/* the app hands over a link it was opened with (cap link1): the same question, no reload when it is the same link */
function linkFromApp(url){
 /* a page without a link has nothing to lose: take this one and start with it */
 const n=!hasBridgeKey()&&typeof KEYB==='string'?validateBridgeLink(url):null;
 if(n){keep('biruni-last-link',location.origin+location.pathname+n.hash);
  try{history.replaceState(null,'',location.pathname+location.search+n.hash)}catch(e){}
  if(n.i)keep('biruni-pin-'+n.k.slice(0,16),n.i);
  try{location.reload()}catch(e){}return}
 const r=linkConsider(url);if(r==='bad')toast(T.iosPasteBad||'That link is not a valid Biruni field photos link.');
 else if(r==='same'){const v=validateBridgeLink(url);if(v&&v.k===KEYB)keep('biruni-last-link',location.origin+location.pathname+v.hash)}}
window.addEventListener('hashchange',()=>{const h=location.hash;if(!h||h.length<2)return;
 const u=location.origin+location.pathname+h;try{history.replaceState(null,'',location.pathname+location.search)}catch(e){}
 if(typeof KEYB==='string')linkFromApp(u)});
if($('linkStay'))$('linkStay').onclick=linkStay;if($('linkGo'))$('linkGo').onclick=linkSwitch;
if($('linkSheet'))$('linkSheet').onclick=e=>{if(e.target===$('linkSheet'))linkStay()};
/* what the page cannot tell the worker about the office: no pin, a pin only learnt from the first signer, refused messages */
function trustDraw(){const el=$('trustNote');if(!el||typeof ID!=='object'||typeof KEYB!=='string'||!KEYB)return;const parts=[];
 if(!ID.pin)parts.push(T.trustNone||'Office computer not verified');
 else if(ID.tofu)parts.push(T.trustTofu||'Office computer recognised by its first message, not by the link');
 const n=(typeof SIG==='object'&&SIG&&SIG.refused)||0;if(n)parts.push((T.trustRefused||'{n} messages refused').replace('{n}',n));
 if(typeof SIG==='object'&&SIG&&SIG._legacyAt&&(!SIG._v2At||SIG._v2At<SIG._legacyAt)&&Date.now()-SIG._legacyAt>=60000)
  parts.push(T.trustOld||'The office computer needs updating');
 el.textContent=parts.join(' · ');el.classList.toggle('hide',!parts.length);
 const c=$('chip');if(c){if(parts.length)c.title=parts.join(' · ');else c.removeAttribute('title')}}
setInterval(()=>{try{trustDraw()}catch(e){}},3000);
async function applyBridgeLink(raw){
 const v=validateBridgeLink(raw);
 const err=$('iosPasteErr');
 if(!v){if(err)err.textContent=T.iosPasteBad||'That link is not a valid Biruni field photos link.';
  if($('iosPaste')){$('iosPaste').classList.remove('bad');void $('iosPaste').offsetWidth;$('iosPaste').classList.add('bad')}
  return false}
 if(err)err.textContent='';
 if($('iosPaste'))$('iosPaste').classList.remove('bad');
 if(linkConsider(raw)==='ask')return false;   /* another project or office computer: the sheet asks first */
 HASHX=v.hash;
 if(typeof HP==='object')HP=new URLSearchParams(v.hash.slice(1));   /* the next link is compared with this one */
 try{history.replaceState(null,'',v.hash)}catch(e){try{location.hash=v.hash}catch(x){}}
 keep('biruni-last-link',location.origin+location.pathname+v.hash);
 ROOM=v.k.slice(0,12);
 if(v.pk&&v.d){PCKEY=v.pk;keep('biruni-pckey-'+ROOM,v.pk)}
 if(v.o)keep('biruni-org-'+ROOM,v.o);
 if(v.t)keep('biruni-tun-'+ROOM,v.t);
 if(v.sk){keep('biruni-sk-'+ROOM,v.sk);if(v.sn){keep('biruni-sn-'+ROOM,v.sn);keep('biruni-me',v.sn);if($('me')){$('me').value=v.sn;$('me').readOnly=true}}}
 if(v.l&&pick(v.l))setLang(pick(v.l));
 if(typeof startBridge==='function')await startBridge(v.k);
 checkIosGate();
 return true}
function checkIosGate(){
 const ios=isIos(),sa=isStandalone(),bridgeMode=typeof KEYB!=='undefined',needKey=bridgeMode&&!hasBridgeKey();
 const blockInstall=ios&&!sa;
 const blockPaste=bridgeMode&&sa&&needKey;
 iosBlocked=blockInstall||blockPaste;
 if($('iosGate'))$('iosGate').classList.toggle('hide',!blockInstall);
 if($('iosPaste'))$('iosPaste').classList.toggle('hide',!blockPaste);
 if($('intro'))$('intro').classList.toggle('hide',started||iosBlocked);
 if($('work'))$('work').classList.toggle('hide',!started||iosBlocked);
 if($('bar'))$('bar').classList.toggle('hide',!started||iosBlocked);
 if($('go'))$('go').disabled=iosBlocked||quotaStopped||(bridgeMode&&(!hasBridgeKey()||!window.isSecureContext||!window.RTCPeerConnection));
 if($('shot'))$('shot').disabled=iosBlocked||quotaStopped||!shotFix();
 if($('capShoot'))$('capShoot').disabled=iosBlocked||quotaStopped;
 return !iosBlocked}
async function copyCurrentLink(){
 const u=kept('biruni-last-link')||location.href;   /* the address bar no longer holds the key */
 try{if(navigator.clipboard&&navigator.clipboard.writeText)await navigator.clipboard.writeText(u);
  else{const ta=document.createElement('textarea');ta.value=u;document.body.appendChild(ta);ta.select();document.execCommand('copy');ta.remove()}}catch(e){}
 toast(T.iosCopied||'Link copied. Open the installed app from your Home Screen.');return u}
if($('iosCopyBtn'))$('iosCopyBtn').onclick=copyCurrentLink;
if($('iosPasteBtn'))$('iosPasteBtn').onclick=()=>applyBridgeLink($('iosPasteIn')&&$('iosPasteIn').value).then(ok=>{
 if(ok){try{navigator.clipboard.writeText('').catch(()=>{})}catch(e){}   /* the key does not stay on the clipboard (best effort) */
  if($('iosPasteIn'))$('iosPasteIn').value=''}});
window.addEventListener('beforeinstallprompt',e=>{
 if(isIos()||isStandalone())return;
 e.preventDefault();deferredPrompt=e;
 if($('androidBar'))$('androidBar').classList.remove('hide')});
if($('androidBtn'))$('androidBtn').onclick=async()=>{
 if(!deferredPrompt)return;const p=deferredPrompt;deferredPrompt=null;
 try{await p.prompt()}catch(e){}
 if($('androidBar'))$('androidBar').classList.add('hide')};
function fmtBytes(b){if(!(typeof b==='number'&&isFinite(b)&&b>=0))return '';
 if(b>=1073741824)return '\u2066'+(b/1073741824).toFixed(1)+'\u00a0GB\u2069';
 return '\u2066'+Math.max(0,Math.round(b/1048576))+'\u00a0MB\u2069'}
function fmtExportTime(ts){
 try{return dayFmt({month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(ts))}
 catch(e){return new Date(ts).toISOString().slice(0,16).replace('T',' ')}
}
function updatePersistBanner(){const b=$('persistWarn');if(!b)return;
 b.textContent=T.persistWarn||'Browser storage is not marked persistent. Keep this page open or export a backup bundle before closing.';
 b.classList.toggle('hide',!persistRefused)}
/* why the camera is stopped */
function stopText(){return ''+(safeWriteBad&&safeWriteKind!=='quota'
 ?(T.storeFail||'This phone could not save. The camera is stopped until saving works again: the page tries by itself. Free some space on the phone, or close other pages of Biruni.')
 :(T.quotaStop||'Phone storage is full. Capture is stopped so queued items are not lost — connect to the office or export a backup bundle.'))}
/* the line beside the camera button: short, the banner says the rest */
function stopHint(){return T.camStop||'Camera stopped'}
function updateQuotaBanner(){const b=$('quotaWarn');if(!b)return;
 b.textContent=stopText();
 b.classList.toggle('red',quotaStopped);
 b.classList.toggle('hide',!quotaStopped||mem.length>0)}   /* photos in memory: their banner says that the camera is stopped too */
function updateLowSpaceBanner(){const b=$('lowSpaceWarn');if(!b)return;
 const show=lowSpaceWarn&&!quotaStopped&&spaceFreeBytes!=null;
 b.textContent=show?(''+(T.spaceFree||'Free space on phone: {s}').replace('{s}',fmtBytes(spaceFreeBytes))):'';
 b.classList.toggle('hide',!show)}
function updateSpaceInfo(){const el=$('spaceInfo');if(!el)return;
 el.textContent=spaceFreeBytes!=null?(T.spaceFree||'Free space on phone: {s}').replace('{s}',fmtBytes(spaceFreeBytes)):''}
function setQuotaStopped(on){const was=quotaStopped;quotaStopped=!!on||safeWriteBad;updateQuotaBanner();updateLowSpaceBanner();
 const blk=iosBlocked||quotaStopped;
 if($('shot'))$('shot').disabled=blk||!shotFix();
 if($('shotHint'))$('shotHint').textContent=quotaStopped?stopHint():shotFix()?T.shoot:ntWaitText();
 if($('capShoot'))$('capShoot').disabled=blk;
 if(quotaStopped&&!was)toast(stopText())}
async function checkPersist(){
 let ok=true;
 if(window.BIRUNI_PERSISTED!=null){ok=!!window.BIRUNI_PERSISTED}
 else if(navigator.storage){
  try{if(typeof navigator.storage.persist==='function')await navigator.storage.persist()}catch(e){}
  try{if(typeof navigator.storage.persisted==='function')ok=!!await navigator.storage.persisted()}catch(e){ok=false}}
 persistRefused=!ok;updatePersistBanner();return ok}
async function checkStorageSpace(needBytes){
 needBytes=+needBytes||0;
 if(!navigator.storage||typeof navigator.storage.estimate!=='function')return !quotaStopped;
 try{const e=await navigator.storage.estimate();
  if(e&&typeof e.quota==='number'&&e.quota>0){
   const u=typeof e.usage==='number'?e.usage:0,free=Math.max(0,e.quota-u);
   spaceFreeBytes=free;updateSpaceInfo();
   lowSpaceWarn=free<(HEADROOM_BYTES+CAMERA_RESERVE_BYTES);
   updateLowSpaceBanner();
   if(free<HEADROOM_BYTES+needBytes){setQuotaStopped(true);return false}
   if(quotaStopped&&!safeWriteBad&&free>=HEADROOM_BYTES*2)setQuotaStopped(false)}}catch(e){}
 return !quotaStopped}
async function checkPreCameraSpace(){
 if(!navigator.storage||typeof navigator.storage.estimate!=='function')return true;
 try{const e=await navigator.storage.estimate();
  if(e&&typeof e.quota==='number'&&e.quota>0){
   const u=typeof e.usage==='number'?e.usage:0,free=Math.max(0,e.quota-u);
   spaceFreeBytes=free;updateSpaceInfo();
   lowSpaceWarn=free<(HEADROOM_BYTES+CAMERA_RESERVE_BYTES);
   updateLowSpaceBanner();
   if(lowSpaceWarn)toast((T.spaceFree||'Free space on phone: {s}').replace('{s}',fmtBytes(free)));
   return !lowSpaceWarn}}catch(e){}
 return true}
if($('shot'))$('shot').addEventListener('click',()=>{checkPreCameraSpace()},true);
if($('capShoot'))$('capShoot').addEventListener('click',()=>{checkPreCameraSpace()},true);

/* ---- All rooms & orphans ---- */
async function allRooms(){
 let a=[];
 if(db){try{a=(await tx('readonly',s=>s.getAll())||[]).filter(x=>x&&x.id!==SAFE_PROBE)}catch(e){}}
 if(!mem.length)return a;
 const byId=new Map();
 for(const x of a)if(x&&x.id!=null)byId.set(x.id,x);
 for(const m of mem)if(m&&m.id!=null)byId.set(m.id,m);
 return Array.from(byId.values());
}

/* ---- Close warning, app badge & title prefix ---- */
function safeBeforeUnload(e){e.preventDefault();try{e.returnValue=''}catch(x){}}
function setUnloadArmed(on){
 on=!!on;
 if(on&&!safeUnloadArmed){window.addEventListener('beforeunload',safeBeforeUnload);safeUnloadArmed=true}
 else if(!on&&safeUnloadArmed){window.removeEventListener('beforeunload',safeBeforeUnload);safeUnloadArmed=false}
}
async function updateCloseGuard(){
 const cur=await all();
 const notAtOffice=cur.filter(x=>x&&itemSt(x)<2);
 const memIds=new Set(mem.map(x=>x&&x.id));
 let extraMem=0;
 for(const m of mem)if(m&&((m.room||'')!==ROOM||itemSt(m)>=2))extraMem++;
 const n=notAtOffice.length+extraMem;
 let posMem=0;try{posMem=LAD.unsaved()}catch(e){}   /* positions the phone could not write */
 const needGuard=n>0||memIds.size>0||posMem>0;
 setUnloadArmed(needGuard);
 const baseTitle=String(document.title||'').replace(/^\(\d+\)\s*/,'');
 document.title=n>0?('('+n+') '+baseTitle):baseTitle;
 try{
  if(n>0){if(typeof navigator.setAppBadge==='function')Promise.resolve(navigator.setAppBadge(n)).catch(()=>{})}
  else{
   if(typeof navigator.clearAppBadge==='function')Promise.resolve(navigator.clearAppBadge()).catch(()=>{});
   else if(typeof navigator.setAppBadge==='function')Promise.resolve(navigator.setAppBadge(0)).catch(()=>{});
  }
 }catch(e){}
 return {armed:safeUnloadArmed,count:n};
}

/* ---- Memory-only items & 10 s IndexedDB rewrite ---- */
function updateMemBanner(){
 const b=$('memWarn');if(!b)return;
 const n=mem.length;
 updateQuotaBanner();
 if(!n){b.classList.add('hide');b.textContent='';return}
 b.textContent=''+(T.memOnlyWarn||'{n} photos are held in memory only. Do not close this page.').replace('{n}',n)
  +(quotaStopped?' '+(T.camStopLong||'The camera is stopped until saving works again.'):'');
 b.classList.remove('hide');
}
/* a real write of a few MB (what a photo needs), read back and removed: only this lifts the stop */
async function safeTestWrite(bytes){
 const size=Math.max(2097152,Math.min(6291456,Math.round(+bytes||0)));
 try{
  if(!db)return false;
  const part=crypto.getRandomValues(new Uint8Array(65536)),parts=[];
  for(let i=0;i<size;i+=part.length)parts.push(part);
  await tx('readwrite',s=>s.put({id:SAFE_PROBE,room:SAFE_PROBE,st:3,c:2,blob:new Blob(parts),meta:{id:SAFE_PROBE,t:0,sealed:1}}));
  const x=await tx('readonly',s=>s.get(SAFE_PROBE));
  return !!(x&&x.blob&&x.blob.size>=size);
 }catch(e){return false}
 finally{try{if(db)await tx('readwrite',s=>s.delete(SAFE_PROBE))}catch(e){}}
}
function safeLatch(err){
 const q=!!err&&(err.name==='QuotaExceededError'||err.code===22||/quota/i.test(String(err.message||err)));
 safeWriteBad=true;safeWriteKind=q?'quota':'other';keep(SAFE_LATCH,safeWriteKind);
 setQuotaStopped(true);
 if(!safeMemTimer)safeMemTimer=setInterval(safeRetryMem,10000);
}
function safeUnlatch(){
 safeWriteBad=false;safeWriteKind='';keep(SAFE_LATCH,null);
 setQuotaStopped(false);
 toast(T.storeOk||'Saving works again. The camera is ready.');
}
/* at start: a test write the last session left, and a stop that has not been lifted yet */
async function safeBoot(){
 try{if(db)await tx('readwrite',s=>s.delete(SAFE_PROBE))}catch(e){}
 const k=kept(SAFE_LATCH);if(!k)return;
 safeWriteBad=true;safeWriteKind=k==='quota'?'quota':'other';setQuotaStopped(true);
 if(!safeMemTimer)safeMemTimer=setInterval(safeRetryMem,10000);
 await safeRetryMem();
}
async function safeRetryMem(){
 if(safeRetrying)return false;
 if(!mem.length&&!safeWriteBad){
  if(safeMemTimer){clearInterval(safeMemTimer);safeMemTimer=null}
  updateMemBanner();safeHideRescue();await updateCloseGuard();
  return true;
 }
 safeRetrying=true;
 try{
  const ndb=await openDb();
  if(ndb)db=ndb;
  if(!db)return false;
  const snap=mem.slice();let big=0;
  for(const it of snap){
   try{
    await tx('readwrite',s=>s.put(it));
    big=Math.max(big,(it.blob&&it.blob.size)||0);
    mem=mem.filter(x=>x!==it);
    if(typeof capKept==='function')capKept(it.id);   /* now the job may count this photo */
   }catch(e){}
  }
  if(!mem.length&&safeWriteBad&&await safeTestWrite(big*1.5))safeUnlatch();
  if(!mem.length&&!safeWriteBad){
   if(safeMemTimer){clearInterval(safeMemTimer);safeMemTimer=null}
   safeHideRescue();
  }
  updateMemBanner();
  await updateCloseGuard();
  return mem.length===0&&!safeWriteBad;
 }finally{safeRetrying=false}
}
function safePutFailed(item,err){
 safeLatch(err);
 updateMemBanner();
 updateCloseGuard();
}

/* ---- Single-item rescue ---- */
function updateRescueBanner(){
 const b=$('rescueWarn'),txt=$('rescueText'),btn=$('rescueBtn');
 if(!b)return;
 if(!safeRescueItem){b.classList.add('hide');return}
 if(txt)txt.textContent=''+(T.rescueWarn||'Storage is full. This photo is not saved safely - share it now.');
 if(btn)btn.textContent=T.rescueBtn||'Share now';
 b.classList.remove('hide');
}
function safeHideRescue(){
 safeRescueItem=null;
 const b=$('rescueWarn'),links=$('rescueLinks');
 if(b)b.classList.add('hide');
 if(links)links.textContent='';
}
function safeRescue(item){
 if(!item)return;
 safeRescueItem=item;
 if($('rescueLinks'))$('rescueLinks').textContent='';
 updateRescueBanner();
}
async function safeShareRescue(item){
 let it=item||safeRescueItem;
 if(!it)return null;
 if(!(it.meta&&it.meta.sealed)&&PCKEY){try{it=await sealRecord(it)}catch(e){}}
 if(!it.blob||!(it.blob instanceof Blob)||!(it.blob.size>0))return null;
 const safeId=String(it.id||'item').replace(/[^A-Za-z0-9_-]/g,'').slice(0,24)||'item';
 let outBlob=it.blob,name='biruni-rescue-'+safeId+'.jpg';
 if(it.meta&&it.meta.sealed){
  let h=(typeof it.h==='string'&&/^[0-9a-f]{64}$/.test(it.h))?it.h:'';
  if(!h){try{h=await blobSha(it.blob)}catch(e){h=''}}
  if(h){
   const st=ALLOWED_BFX_ST.has(itemSt(it))?itemSt(it):0;
   name='biruni-rescue-'+safeId+'.bfx';
   outBlob=packBfxItems([{id:String(it.id),size:it.blob.size,sha:h,st:st,blob:it.blob}],name).blob;
  }
 }
 const links=$('rescueLinks');
 if(links){
  links.textContent='';
  const a=document.createElement('a');
  a.href=URL.createObjectURL(outBlob);a.download=name;a.textContent='⬇ '+name;
  if(APP.ok)a.addEventListener('click',ev=>{ev.preventDefault();safeAppRescue(outBlob,name)});   /* a WebView cannot download a blob */
  links.appendChild(a);
 }
 if(APP.ok){   /* inside Biruni's app: the app saves the file and opens the share sheet; counted only when it was saved */
  const saved=await safeAppRescue(outBlob,name);
  return {name:name,blob:outBlob,shared:saved};
 }
 let shared=false,shareAttempted=false;
 if(typeof File==='function'&&navigator.share){
  try{
   const file=new File([outBlob],name,{type:outBlob.type||'application/octet-stream'});
   const can=!navigator.canShare||navigator.canShare({files:[file]});
   if(can){shareAttempted=true;await navigator.share({files:[file],title:T.exportTitle||'Biruni backup'});shared=true}
  }catch(e){}
 }
 if(!shared&&!shareAttempted&&links&&links.firstChild&&!window.BIRUNI_NO_AUTODL){
  try{links.firstChild.click()}catch(e){}
 }
 if(shared||!shareAttempted)safeCounterInc(SAFE_RV_KEY,'rv');
 return {name:name,blob:outBlob,shared:shared};
}
if($('rescueBtn'))$('rescueBtn').onclick=()=>safeShareRescue();

/* ---- Inside Biruni's Android app: the app saves the file on the phone and opens the share sheet (page_shift.py) ---- */
function safeAppMsg(r){
 if(r&&r.ok&&!r.saved&&r.why==='quota')return T.fileQuota||'The limit for copies saved on this phone is reached, so no copy was kept. You can still send the file now: choose an app.';
 if(!(r&&r.ok&&r.saved))return r&&r.err==='space'?(T.fileNoSpace||'Not enough free space on this phone to save the backup.')
  :(T.fileFail||'The app could not save the backup. Try again.');
 return r.where==='app'?(T.fileSavedApp||"Kept inside the app on this phone. Send it now to keep a copy outside the app.")
  :(T.fileSavedDl||'Saved on this phone in Downloads/Biruni. Choose an app to send it.')}
function safeAppProgress(info){return p=>{const m=(T.fileSaving||'Saving the backup on this phone… {p}%').replace('{p}',Math.round(Math.max(0,Math.min(1,p))*100));
 if(info)info.textContent=m}}
/* true = every file was saved on the phone (the share sheet was asked for too) */
async function safeAppRescue(blob,name){
 if(!appFileOk()){toast(T.fileOld||'This version of the app cannot save the backup. Update the Biruni app.');return false}
 const r=await appShareFiles([{blob:blob,name:name}],T.exportTitle||'Biruni backup',null);
 if(r&&r.err==='busy')return false;
 toast(safeAppMsg(r));
 if(!(r&&r.ok&&r.saved))return false;
 safeCounterInc(SAFE_RV_KEY,'rv');return true}

/* ---- Orphan & damaged banners ---- */
async function updateOrphanBanner(){
 const b=$('orphanWarn');
 const allIt=await allRooms();
 const n=allIt.filter(x=>x&&(x.room||'')!==ROOM&&(itemSt(x)<3||itemSt(x)===9)).length;
 let pn=0;try{pn=await LAD.others()}catch(e){}   /* positions are kept apart from the photos */
 const pt=pn?(T.posOrphan||"{n} positions from another office link are still on this phone. "
   +"Open that office's link to send them.").replace('{n}',pn):'';
 if(b){
  if(!n){b.classList.toggle('hide',!pt);b.textContent=pt}
  else{
   b.textContent=''+(T.orphanWarn||'{n} items from another office link are still on this phone.')
     .replace('{n}',n)+(pt?' '+pt:'');
   b.classList.remove('hide');
  }
 }
 return n;
}
async function updateDamagedBanner(){
 const b=$('damagedWarn');
 const allIt=await allRooms();
 const n=allIt.filter(x=>x&&x.bad===true).length;
 if(b){
  if(!n){b.classList.add('hide');b.textContent=''}
  else{
   b.textContent=''+(T.damagedWarn||'{n} items are damaged on this phone. Export a backup file now.').replace('{n}',n);
   b.classList.remove('hide');
  }
 }
 return n;
}
async function updateLastExportInfo(){
 const el=$('lastExportInfo');if(!el)return null;
 const ts=parseInt(kept('biruni-last-export-'+ROOM)||kept('biruni-last-export')||'0',10);
 if(!(ts>0)){el.classList.add('hide');el.textContent='';return null}
 const allIt=await allRooms();
 const newer=allIt.filter(x=>{
  if(!x)return false;
  const s=itemSt(x);if(!(s<3||s===9))return false;
  const t=+(x.at||x.t0||(x.meta&&x.meta.t)||0);
  return t>ts;
 }).length;
 el.textContent=(T.lastExportInfo||'Last backup file: {t} - {n} newer items are not in it')
  .replace('{t}',fmtExportTime(ts)).replace('{n}',newer);
 el.classList.remove('hide');
 return {ts:ts,newer:newer};
}

/* ---- Self-check (up to 25 items per pass, never deletes) ---- */
async function safeSelfCheck(limit){
 if(safeChecking)return {checked:0,bad:0};
 safeChecking=true;
 const maxN=Math.max(1,Math.min(25,Math.trunc(+limit||25)));
 try{
  const allIt=(await allRooms()).filter(x=>x&&typeof x.h==='string'&&/^[0-9a-f]{64}$/.test(x.h));
  if(!allIt.length){await updateDamagedBanner();return {checked:0,bad:0}}
  const n=Math.min(maxN,allIt.length);
  const start=allIt.length<=maxN?0:(safeCheckOffset%allIt.length);
  let checked=0,foundBad=0;
  for(let i=0;i<n;i++){
   const it=allIt[(start+i)%allIt.length];
   checked++;
   let actual='';
   try{if(it.blob&&it.blob instanceof Blob)actual=await blobSha(it.blob)}catch(e){actual=''}
   const mismatch=!actual||actual!==it.h;
   if(mismatch){
    foundBad++;
    if(!it.bad){
     it.bad=true;
     if(db){try{await tx('readwrite',s=>s.put(it))}catch(e){}}
     const m=mem.find(y=>y&&y.id===it.id);if(m)m.bad=true;
    }
   }else if(it.bad){
    it.bad=false;
    if(db){try{await tx('readwrite',s=>s.put(it))}catch(e){}}
    const m=mem.find(y=>y&&y.id===it.id);if(m)m.bad=false;
   }
  }
  safeCheckOffset=(start+n)%allIt.length;
  const totalBad=await updateDamagedBanner();
  return {checked:checked,bad:totalBad,foundBad:foundBad};
 }finally{safeChecking=false}
}
setTimeout(()=>{
 const run=()=>{if(db)safeSelfCheck(25)};
 if(typeof requestIdleCallback==='function')requestIdleCallback(run,{timeout:5000});
 else run();
},3000);

/* ---- Heartbeat extension ---- */
async function safeHs(){
 const allIt=await allRooms();
 let bd=0,orph=0;
 for(const x of allIt){
  if(!x)continue;
  if(x.bad===true)bd++;
  if((x.room||'')!==ROOM&&(itemSt(x)<3||itemSt(x)===9))orph++;
 }
 const clamp=v=>Math.max(0,Math.min(1000000000,Math.trunc(+v||0)));
 return {
  mem:clamp(mem.length),
  bd:clamp(bd),
  orph:clamp(orph),
  ct:clamp(safeSeqLast()),
  rv:clamp(safeCounterGet(SAFE_RV_KEY,safeRvMem)),
  ex:clamp(safeCounterGet(SAFE_EX_KEY,safeExMem))
 };
}

/* ---- Unsent banner & unified UI sync ---- */
async function updateUnsentBanner(){
 updateMemBanner();
 updateRescueBanner();
 updateLowSpaceBanner();
 await updateOrphanBanner();
 await updateDamagedBanner();
 await updateLastExportInfo();
 await updateCloseGuard();
 const b=$('unsentWarn');if(!b)return {n:0,days:0,level:''};
 const a=(await all()).filter(x=>{const s=itemSt(x);return s<3||s===9});
 if(!a.length){b.classList.add('hide');b.classList.remove('amber','red');return {n:0,days:0,level:''}}
 const now=NOW();let oldest=now;
 for(const x of a){const t=+(x.t0||(x.meta&&x.meta.t)||x.at||now);if(t>0&&t<oldest)oldest=t}
 const days=Math.floor(Math.max(0,now-oldest)/86400000);
 if(days<3){b.classList.add('hide');b.classList.remove('amber','red');return {n:a.length,days:days,level:''}}
 const level=days>=5?'red':'amber';
 b.textContent=''+(T.unsentBanner||'{n} items not protected for {d} days').replace('{n}',a.length).replace('{d}',days);
 b.classList.remove('hide','amber','red');b.classList.add(level);
 return {n:a.length,days:days,level:level}}

/* ---- Streaming / Blob-composed BFX1 export (grouped by key/room, iOS 50 MB cap) ---- */
async function probeBlobReadable(b){
 if(!b||!(b instanceof Blob)||!(typeof b.size==='number'&&b.size>0))return false;
 try{
  const head=b.slice(0,1);
  if(typeof head.stream==='function'){
   const rd=head.stream().getReader();
   const res=await rd.read();
   try{await rd.cancel()}catch(x){}
   return !!(res&&!res.done&&res.value&&res.value.byteLength>0);
  }
  const ab=await head.arrayBuffer();
  return !!(ab&&ab.byteLength>0);
 }catch(e){return false}
}
function packBfxItems(entries,name,extra){
 const idx={v:1,items:entries.map(r=>({id:r.id,size:r.size,sha:r.sha,st:r.st}))};
 const jb=new TextEncoder().encode(JSON.stringify(idx));
 const hdr=new Uint8Array(8);
 hdr.set([0x42,0x46,0x58,0x31],0);
 new DataView(hdr.buffer).setUint32(4,jb.length,false);
 const parts=[hdr,jb];
 for(const r of entries)parts.push(r.blob);
 return Object.assign({name:name,blob:new Blob(parts,{type:'application/octet-stream'}),count:entries.length,index:idx},extra||{});
}
/* extra (page_export.js): {manifest: true} seals a set manifest into every part of the current room's files, {skip: Set of
   ids} leaves out items a saved file already holds. Without it the files are exactly what they always were. */
async function buildBundles(maxChunkBytes,extra){
 const defMax=isIos()?BFX_IOS_MAX_CHUNK:BFX_MAX_CHUNK;
 const maxB=maxChunkBytes?(isIos()?Math.min(+maxChunkBytes,BFX_IOS_MAX_CHUNK):+maxChunkBytes):defMax;
 const xo=extra||{},skipSet=xo.skip instanceof Set?xo.skip:null,left=[];
 await sealWaiting();
 const raw=(await allRooms()).filter(x=>x&&(itemSt(x)<3||itemSt(x)===9));
 const groupMap=new Map();
 let skipped=0,unsealed=0,known=0;
 for(const x of raw){
  let it=x;
  const itemRoom=it.room||'';
  if(skipSet&&skipSet.has(String(x.id))){known++;continue}
  if(!(it.meta&&it.meta.sealed)){
   if(itemRoom===ROOM&&PCKEY){try{it=await put(it)}catch(e){}}
   if(!(it.meta&&it.meta.sealed)){unsealed++;if(itemRoom===ROOM)left.push([String(it.id),'seal']);continue}
  }
  if(it.bad===true||!(await probeBlobReadable(it.blob))){skipped++;if(itemRoom===ROOM)left.push([String(it.id),'read']);continue}
  let h=(typeof it.h==='string'&&/^[0-9a-f]{64}$/.test(it.h))?it.h:'';
  if(!h){
   try{h=await blobSha(it.blob)}catch(e){h=''}
   if(!h||!/^[0-9a-f]{64}$/.test(h)){skipped++;if(itemRoom===ROOM)left.push([String(it.id),'read']);continue}
  }
  const st=ALLOWED_BFX_ST.has(itemSt(it))?itemSt(it):0;
  const itemPk=(itemRoom===ROOM&&(!it.pk||it.pk===PCKEY))?(PCKEY||''):(it.pk||'');
  const gkey=itemRoom+'|'+itemPk;
  let grp=groupMap.get(gkey);
  if(!grp){
   grp={room:itemRoom,pk:itemPk,isCurrent:itemRoom===ROOM&&(!PCKEY||itemPk===PCKEY),items:[]};
   groupMap.set(gkey,grp);
  }
  grp.items.push({id:String(it.id),size:it.blob.size,sha:h,st:st,blob:it.blob});
 }
 lastBuildMeta={skipped:skipped,unsealed:unsealed,known:known};
 const ordered=Array.from(groupMap.values()).sort((a,b)=>(b.isCurrent?1:0)-(a.isCurrent?1:0));
 const ts=new Date(NOW()).toISOString().slice(0,10).replace(/-/g,'');
 const out=[];
 let otherIdx=0;
 for(const grp of ordered){
  if(!grp.items.length)continue;
  /* the manifest is for this office only (other rooms' items go out as before) and only when it fits its bounds */
  const wantMan=!!xo.manifest&&grp.isCurrent&&typeof xpManifest==='function'&&grp.items.length<=XP_MAXITEMS&&grp.items.every(r=>XP_ID.test(r.id));
  const gl=wantMan?left.filter(r=>XP_ID.test(r[0])).slice(0,XP_MAXLEFT):[];
  const res=wantMan?xpReserve(grp,gl):0;   /* room kept free in every part for its manifest */
  const chunks=[];let cur=[],curBytes=32+res;
  for(const r of grp.items){
   const cost=r.size+JSON.stringify({id:r.id,size:r.size,sha:r.sha,st:r.st}).length+1;
   if(cur.length&&curBytes+cost>maxB){chunks.push(cur);cur=[];curBytes=32+res}
   cur.push(r);curBytes+=cost;
  }
  if(cur.length)chunks.push(cur);
  /* second pass: now the parts are known, every part gets the same list of the whole set, with its own part number */
  let mans=null;
  if(wantMan&&chunks.length&&chunks.length<=XP_MAXPARTS){
   try{const set=xpSetId(),rows=[];
    chunks.forEach((c,pi)=>c.forEach(r=>rows.push([r.id,r.sha,r.size,pi+1])));
    const ms=[];
    for(let i=0;i<chunks.length;i++){const m=await xpManifest(set,i+1,chunks.length,rows,gl);if(!m)throw new Error('manifest');ms.push(m)}
    mans=ms;out.set=set;out.manId='xm-'+set;out.left=gl}
   catch(e){mans=null}
  }
  let tag='';
  if(!grp.isCurrent){
   otherIdx++;
   const cleanRoom=String(grp.room||'').replace(/[^A-Za-z0-9_-]/g,'').slice(0,8);
   tag=(grp.room&&grp.room!==ROOM&&cleanRoom)?cleanRoom:('other'+otherIdx);
   if(out.some(b=>b.name.includes('-'+tag+'.bfx')||b.name.includes('-'+tag+'-1.bfx')))tag=tag+'_'+otherIdx;
  }
  for(let i=0;i<chunks.length;i++){
   const c=chunks[i];
   const base=tag?('biruni-'+ts+'-'+tag):('biruni-'+ts);
   const name=chunks.length>1?(base+'-'+(i+1)+'.bfx'):(base+'.bfx');
   const ex={room:grp.room,pk:grp.pk,orphan:grp.room!==ROOM};
   if(mans){ex.count=c.length;ex.part=i+1;ex.parts=chunks.length}   /* count stays the photos; the manifest is not one */
   out.push(packBfxItems(mans?[mans[i]].concat(c):c,name,ex));
  }
 }
 out.skipped=skipped;
 out.unsealed=unsealed;
 out.known=known;
 return out;
}
/* the backup counts as made: the time of it, the counter the office sees, the "newer items" note */
async function safeMarkExported(){
 const nowTs=NOW();
 keep('biruni-last-export-'+ROOM,String(nowTs));
 keep('biruni-last-export',String(nowTs));
 safeCounterInc(SAFE_EX_KEY,'ex');
 await updateLastExportInfo()}
async function exportBundles(){
 const info=$('exportInfo'),links=$('exportLinks'),btn=$('exportBtn');
 if(btn)btn.disabled=true;
 if(info)info.textContent=T.exporting||'Preparing the backup…';
 if(links)links.textContent='';
 try{
  await safeSelfCheck(25);
  const bundles=await buildBundles(isIos()?BFX_IOS_MAX_CHUNK:BFX_MAX_CHUNK);
  const notes=[];
  if(lastBuildMeta.skipped>0)notes.push((T.exportSkipped||'{n} items could not be read and were left out').replace('{n}',lastBuildMeta.skipped));
  if(lastBuildMeta.unsealed>0)notes.push((T.exportUnsealed||'{n} items cannot be exported yet: this phone has not received the office key.').replace('{n}',lastBuildMeta.unsealed));
  if(!bundles.length){
   const msg=notes.length?notes.join(' · '):(T.exportEmpty||'No items are waiting on this phone.');
   if(info)info.textContent=msg;
   toast(msg);
   return [];
  }
  const total=bundles.reduce((s,b)=>s+b.count,0);
  /* inside Biruni's app a tapped link asks the app to save and share the files (a WebView cannot download a blob) */
  const appRun=async()=>{const r=await appShareFiles(bundles.map(b=>({blob:b.blob,name:b.name})),T.exportTitle||'Biruni backup',safeAppProgress(info));
   if(r&&r.err==='busy')return false;
   const m0=safeAppMsg(r),m=notes.length?(m0+' · '+notes.join(' · ')):m0;if(info)info.textContent=m;toast(m);
   if(!(r&&r.ok&&r.saved))return false;
   await safeMarkExported();return true};
  if(links){for(const b of bundles){const a=document.createElement('a');
   a.href=URL.createObjectURL(b.blob);a.download=b.name;a.textContent='⬇ '+b.name+' ('+b.count+')';
   if(APP.ok)a.addEventListener('click',ev=>{ev.preventDefault();if(appFileOk())appRun();else{const m=T.fileOld||'This version of the app cannot save the backup. Update the Biruni app.';if(info)info.textContent=m;toast(m)}});
   links.appendChild(a)}}
  if(APP.ok){   /* the app saves the files and opens one share sheet; counted only when every file was saved */
   if(!appFileOk()){const m=T.fileOld||'This version of the app cannot save the backup. Update the Biruni app.';
    if(info)info.textContent=m;toast(m);return bundles}
   await appRun();return bundles}
  let shared=false,cancelled=false,clicked=false;
  if(typeof File==='function'&&navigator.share&&navigator.canShare){
   try{const files=bundles.map(b=>new File([b.blob],b.name,{type:'application/octet-stream'}));
    if(navigator.canShare({files:files})){await navigator.share({files:files,title:T.exportTitle||'Biruni backup'});shared=true}}
   catch(e){cancelled=!!(e&&e.name==='AbortError')}}
  if(!shared&&!cancelled&&links&&links.firstChild){
   if(window.BIRUNI_NO_AUTODL)clicked=true;/* tests: count as downloaded without clicking */
   else{try{links.firstChild.click();clicked=true}catch(e){}}}
  /* only count the backup as made when it actually left the page (shared or downloaded);
     a cancelled share leaves the download links on screen and records nothing */
  if(!shared&&!clicked){
   const m=T.exportPending||'The backup is ready but was not saved yet. Tap a file below to save it.';
   if(info)info.textContent=notes.length?(m+' · '+notes.join(' · ')):m;
   toast(m);return bundles}
  await safeMarkExported();
  const baseMsg=(T.exportDone||'Exported {n} items ({f} file(s)). Nothing was deleted from this phone.').replace('{n}',total).replace('{f}',bundles.length);
  const msg=notes.length?(baseMsg+' · '+notes.join(' · ')):baseMsg;
  if(info)info.textContent=msg;toast(msg);return bundles}
 finally{if(btn)btn.disabled=false}}
if($('exportBtn'))$('exportBtn').onclick=exportBundles;"""


def texts(tr):
    return {
        "exportPending": tr("The backup is ready but was not saved yet. Tap a file below to save it."),
        "iosGateTitle": tr("Install to Home Screen first"),
        "iosGateBody": tr("Safari on iPhone and iPad erases browser storage after 7 days. Add this page to your Home Screen before taking photos so your work is never lost."),
        "iosStep1": tr("1. Tap the Share button in Safari."),
        "iosStep2": tr("2. Choose “Add to Home Screen”, then tap Add."),
        "iosCopyLink": tr("Copy link"),
        "iosCopied": tr("Link copied. Open the installed app from your Home Screen."),
        "iosPasteTitle": tr("Paste the office link"),
        "iosPasteBody": tr("Paste the link you copied from Safari (or scan the office QR code again) to connect this installed app."),
        "iosPasteHint": tr("https://photos.biruni-gis.com/p/#k=…"),
        "iosPasteUse": tr("Use link"),
        "iosPasteBad": tr("That link is not a valid Biruni field photos link."),
        "androidInstall": tr("Install app to Home Screen for safer offline storage"),
        "androidInstallBtn": tr("Install"),
        "persistWarn": tr("Browser storage is not marked persistent. Keep this page open or export a backup bundle before closing."),
        "spaceFree": tr("Free space on phone: {s}"),
        "quotaStop": tr("Phone storage is full. Capture is stopped so queued items are not lost — connect to the office or export a backup bundle."),
        "storeFail": tr("This phone could not save. The camera is stopped until saving works again: the page tries by itself. "
                        "Free some space on the phone, or close other pages of Biruni."),
        "camStop": tr("Camera stopped"),
        "camStopLong": tr("The camera is stopped until saving works again."),
        "storeOk": tr("Saving works again. The camera is ready."),
        "unsentBanner": tr("{n} items not protected for {d} days"),
        "exportTitle": tr("Backup of waiting photos"),
        "exportBtn": tr("Save a backup file (.bfx)"),
        "exporting": tr("Preparing the backup…"),
        "exportDone": tr("Exported {n} items ({f} file(s)). Nothing was deleted from this phone."),
        "exportEmpty": tr("No items are waiting on this phone."),
        "memOnlyWarn": tr("{n} photos are held in memory only. Do not close this page."),
        "rescueWarn": tr("Storage is full. This photo is not saved safely - share it now."),
        "rescueBtn": tr("Share now"),
        "orphanWarn": tr("{n} items from another office link are still on this phone."),
        "damagedWarn": tr("{n} items are damaged on this phone. Export a backup file now."),
        "lastExportInfo": tr("Last backup file: {t} - {n} newer items are not in it"),
        "exportSkipped": tr("{n} items could not be read and were left out"),
        "exportUnsealed": tr("{n} items cannot be exported yet: this phone has not received the office key."),
        "fileSaving": tr("Saving the backup on this phone… {p}%"),
        "fileSavedDl": tr("Saved on this phone in Downloads/Biruni. Choose an app to send it."),
        "fileSavedApp": tr("Kept inside the app on this phone. Send it now to keep a copy outside the app."),
        "fileQuota": tr("The limit for copies saved on this phone is reached, so no copy was kept. You can still send the file now: choose an app."),
        "roomSet": tr("Room selected: {n}"),
        "linkTitle": tr("A different link was opened"),
        "linkRoom": tr("This link belongs to another project. If you switch, this phone leaves the project it is working on now."),
        "linkOffice": tr("This link points to another office computer for the same project."),
        "linkRelay": tr("Relay host: {h}"),
        "linkSays": tr("The link says: {n} (not verified)"),
        "linkShift": tr("A shift is running on this phone."),
        "linkWait": tr("{n} items are still waiting to be sent from this phone."),
        "linkStay": tr("Stay where I am"),
        "linkGo": tr("Switch to the new link"),
        "trustNone": tr("Office computer not verified"),
        "trustTofu": tr("Office computer recognised by its first message, not by the link"),
        "trustRefused": tr("{n} messages refused"),
        "trustOld": tr("The office computer needs updating"),
        "fileNoSpace": tr("Not enough free space on this phone to save the backup."),
        "fileFail": tr("The app could not save the backup. Try again."),
        "fileOld": tr("This version of the app cannot save the backup. Update the Biruni app."),
    }
