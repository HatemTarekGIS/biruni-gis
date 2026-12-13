"""Phone page module: storage protection, install gate, unsent banner, and sealed .bfx export."""

CSS = ""

HTML = ""

JS = r"""/* ---- Phase P2: iOS install gate, persistent storage, unsent banner & sealed export (.bfx) ---- */
const HEADROOM_BYTES=15*1024*1024,BFX_MAX_CHUNK=200*1024*1024;
var iosBlocked=false,persistRefused=false,quotaStopped=false,spaceFreeBytes=null,deferredPrompt=null;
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
async function applyBridgeLink(raw){
 const v=validateBridgeLink(raw);
 const err=$('iosPasteErr');
 if(!v){if(err)err.textContent=T.iosPasteBad||'That link is not a valid Biruni field photos link.';
  if($('iosPaste')){$('iosPaste').classList.remove('bad');void $('iosPaste').offsetWidth;$('iosPaste').classList.add('bad')}
  return false}
 if(err)err.textContent='';
 if($('iosPaste'))$('iosPaste').classList.remove('bad');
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
 const u=location.href;
 try{if(navigator.clipboard&&navigator.clipboard.writeText)await navigator.clipboard.writeText(u);
  else{const ta=document.createElement('textarea');ta.value=u;document.body.appendChild(ta);ta.select();document.execCommand('copy');ta.remove()}}catch(e){}
 toast(T.iosCopied||'Link copied. Open the installed app from your Home Screen.');return u}
if($('iosCopyBtn'))$('iosCopyBtn').onclick=copyCurrentLink;
if($('iosPasteBtn'))$('iosPasteBtn').onclick=()=>applyBridgeLink($('iosPasteIn')&&$('iosPasteIn').value);
window.addEventListener('beforeinstallprompt',e=>{
 if(isIos()||isStandalone())return;
 e.preventDefault();deferredPrompt=e;
 if($('androidBar'))$('androidBar').classList.remove('hide')});
if($('androidBtn'))$('androidBtn').onclick=async()=>{
 if(!deferredPrompt)return;const p=deferredPrompt;deferredPrompt=null;
 try{await p.prompt()}catch(e){}
 if($('androidBar'))$('androidBar').classList.add('hide')};
function fmtBytes(b){if(!(typeof b==='number'&&isFinite(b)&&b>=0))return '';
 if(b>=1073741824)return '\u2066'+(b/1073741824).toFixed(1)+' GB\u2069';
 return '\u2066'+Math.max(0,Math.round(b/1048576))+' MB\u2069'}
function updatePersistBanner(){const b=$('persistWarn');if(!b)return;
 b.textContent=T.persistWarn||'Browser storage is not marked persistent. Keep this page open or export a backup bundle before closing.';
 b.classList.toggle('hide',!persistRefused)}
function updateQuotaBanner(){const b=$('quotaWarn');if(!b)return;
 b.textContent='⚠ '+(T.quotaStop||'Phone storage is full. Capture is stopped so queued items are not lost — connect to the office or export a backup bundle.');
 b.classList.toggle('red',quotaStopped);
 b.classList.toggle('hide',!quotaStopped)}
function updateSpaceInfo(){const el=$('spaceInfo');if(!el)return;
 el.textContent=spaceFreeBytes!=null?(T.spaceFree||'Free space on phone: {s}').replace('{s}',fmtBytes(spaceFreeBytes)):''}
function setQuotaStopped(on){quotaStopped=!!on;updateQuotaBanner();
 const blk=iosBlocked||quotaStopped;
 if($('shot'))$('shot').disabled=blk||!shotFix();
 if($('shotHint'))$('shotHint').textContent=quotaStopped?(T.quotaStop||''):shotFix()?T.shoot:T.waiting;
 if($('capShoot'))$('capShoot').disabled=blk;
 if(quotaStopped)toast(T.quotaStop||'Phone storage is full.')}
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
   if(free<HEADROOM_BYTES+needBytes){setQuotaStopped(true);return false}
   if(quotaStopped&&free>=HEADROOM_BYTES*2)setQuotaStopped(false)}}catch(e){}
 return !quotaStopped}
async function updateUnsentBanner(){
 const b=$('unsentWarn');if(!b)return {n:0,days:0,level:''};
 const a=(await all()).filter(x=>{const s=itemSt(x);return s<3||s===9});
 if(!a.length){b.classList.add('hide');b.classList.remove('amber','red');return {n:0,days:0,level:''}}
 const now=NOW();let oldest=now;
 for(const x of a){const t=+(x.t0||(x.meta&&x.meta.t)||x.at||now);if(t>0&&t<oldest)oldest=t}
 const days=Math.floor(Math.max(0,now-oldest)/86400000);
 if(days<3){b.classList.add('hide');b.classList.remove('amber','red');return {n:a.length,days:days,level:''}}
 const level=days>=5?'red':'amber';
 b.textContent='⚠ '+(T.unsentBanner||'{n} items not protected for {d} days').replace('{n}',a.length).replace('{d}',days);
 b.classList.remove('hide','amber','red');b.classList.add(level);
 return {n:a.length,days:days,level:level}}
async function buildBundles(maxChunkBytes){
 const maxB=+maxChunkBytes||BFX_MAX_CHUNK;
 await sealWaiting();
 const raw=(await all()).filter(x=>x&&x.blob&&(itemSt(x)<3||itemSt(x)===9));
 const ready=[];
 for(const x of raw){let it=x;
  if(!(it.meta&&it.meta.sealed)){if(!PCKEY)continue;it=await put(it)}
  if(!(it.meta&&it.meta.sealed)||!it.blob)continue;
  const buf=new Uint8Array(await it.blob.arrayBuffer());
  const h=it.h||await blobSha(new Blob([buf]));
  ready.push({id:String(it.id),size:buf.length,sha:h,st:itemSt(it),bytes:buf})}
 if(!ready.length)return [];
 const groups=[];let cur=[],curBytes=0;
 for(const r of ready){
  if(cur.length&&curBytes+r.size+256>maxB){groups.push(cur);cur=[];curBytes=0}
  cur.push(r);curBytes+=r.size+128}
 if(cur.length)groups.push(cur);
 const ts=new Date(NOW()).toISOString().slice(0,10).replace(/-/g,'');
 const out=[];
 for(let i=0;i<groups.length;i++){
  const g=groups[i];
  const idx={v:1,items:g.map(r=>({id:r.id,size:r.size,sha:r.sha,st:r.st}))};
  const jb=new TextEncoder().encode(JSON.stringify(idx));
  const hdr=new Uint8Array(8);
  hdr.set([0x42,0x46,0x58,0x31],0);
  new DataView(hdr.buffer).setUint32(4,jb.length,false);
  const parts=[hdr,jb,...g.map(r=>r.bytes)];
  const name=groups.length>1?('biruni-'+ts+'-'+(i+1)+'.bfx'):('biruni-'+ts+'.bfx');
  out.push({name:name,blob:new Blob(parts,{type:'application/octet-stream'}),count:g.length,index:idx})}
 return out}
async function exportBundles(){
 const info=$('exportInfo'),links=$('exportLinks'),btn=$('exportBtn');
 if(btn)btn.disabled=true;
 if(info)info.textContent=T.exporting||'Packing sealed backup…';
 if(links)links.textContent='';
 try{const bundles=await buildBundles(BFX_MAX_CHUNK);
  if(!bundles.length){if(info)info.textContent=T.exportEmpty||'No sealed items are waiting on this phone.';
   toast(T.exportEmpty||'No sealed items are waiting on this phone.');return []}
  const total=bundles.reduce((s,b)=>s+b.count,0);
  if(links){for(const b of bundles){const a=document.createElement('a');
   a.href=URL.createObjectURL(b.blob);a.download=b.name;a.textContent='⬇ '+b.name+' ('+b.count+')';
   links.appendChild(a)}}
  let shared=false;
  if(typeof File==='function'&&navigator.share&&navigator.canShare){
   try{const files=bundles.map(b=>new File([b.blob],b.name,{type:'application/octet-stream'}));
    if(navigator.canShare({files:files})){await navigator.share({files:files,title:T.exportTitle||'Biruni backup'});shared=true}}catch(e){}}
  if(!shared&&links&&links.firstChild&&!window.BIRUNI_NO_AUTODL){try{links.firstChild.click()}catch(e){}}
  const msg=(T.exportDone||'Exported {n} sealed items ({f} file(s)). Nothing was deleted from this phone.').replace('{n}',total).replace('{f}',bundles.length);
  if(info)info.textContent=msg;toast(msg);return bundles}
 finally{if(btn)btn.disabled=false}}
if($('exportBtn'))$('exportBtn').onclick=exportBundles;"""


def texts(tr):
    return {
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
        "unsentBanner": tr("{n} items not protected for {d} days"),
        "exportTitle": tr("Sealed backup bundle"),
        "exportBtn": tr("Export sealed backup (.bfx)"),
        "exporting": tr("Packing sealed backup…"),
        "exportDone": tr("Exported {n} sealed items ({f} file(s)). Nothing was deleted from this phone."),
        "exportEmpty": tr("No sealed items are waiting on this phone."),
    }
