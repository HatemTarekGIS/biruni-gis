"""Phone page module: the always-visible strip of unsent items, and saving today's work to a file with its set manifest.

The strip sits under the header and never hides while something is waiting: how many items are not at the office yet and
how old the oldest is (amber from 6 hours, red from 24). Its button saves every item still on the phone, from any day, into
sealed .bfx files (page_safe.py builds them) without deleting or marking anything as delivered: only the office's
acknowledgement removes an item from the phone.

Delivery by what the phone offers:
- Biruni's Android app with cap file1: one file goes through appShareFiles (kept copy and share sheet); several files are
  staged, each is sent to the app, kept in Downloads/Biruni, and its working copy dropped before the next one starts.
- An older app: no download is possible from its page, so it is told to update.
- A browser: one button per file (one tap, one download); the export counts as made only when every part was tapped.

When the office announced xm:1 (setXmCap), each part carries a sealed manifest (see export_manifest.py) so the office can
say which part is missing and which items the phone could not read. An office that did not say it gets files exactly as
before. The hook contract: xpStrip() is called guarded from count() in server.py; setXmCap(on) from the ping reply and the
bridge hellos.
"""

CSS = (
    "#xpStrip{order:9;flex:1 1 100%;display:flex;align-items:center;gap:10px;min-width:0;padding-block:6px;"
    "padding-inline:11px 6px;border-radius:12px;background:var(--card);border:1px solid var(--line);color:var(--dim);"
    "font-size:13px;font-weight:600}"
    "#xpStrip.hide{display:none}"
    "#xpStrip.amber{border-color:var(--fair);color:var(--fair)}"
    "#xpStrip.red{border-color:var(--poor);color:var(--poor)}"
    # the count and the age are the whole point of the strip: on a narrow phone they wrap onto a second line, never cut
    "#xpText{flex:1 1 auto;min-width:0;white-space:normal;overflow-wrap:anywhere;line-height:1.35}"
    "#xpBtn{flex:none;min-height:36px;padding:5px 11px;font-size:13px;max-width:55%;overflow:hidden;text-overflow:ellipsis;"
    "white-space:nowrap}"
    "#xpStrip.amber #xpBtn{border-color:var(--fair);color:var(--fair)}"
    "#xpStrip.red #xpBtn{border-color:var(--poor);color:var(--poor)}"
    "#xpSheet .panel{max-height:86vh;overflow-y:auto}"
    "#xpParts{display:flex;flex-direction:column;gap:8px;margin-top:8px}"
    "#xpParts:empty{display:none}"
    "#xpSheet .panel button.ghost{justify-content:center;text-align:center;margin-top:8px}"
)

HTML = (
    '<div class="hide" id="xpStrip" role="status"><span id="xpText"></span>'
    '<button class="ghost hide" id="xpBtn" type="button"></button></div>'
    '<div class="sheet hide" id="xpSheet"><div class="panel"><div class="grab"></div>'
    '<div class="cpath" id="xpTitle"></div><div class="dstate" id="xpBody"></div>'
    '<div class="dstate" id="xpInfo" aria-live="polite"></div><div id="xpParts"></div>'
    '<button class="primary cfin" id="xpGo" type="button"></button>'
    '<button class="ghost hide" id="xpAll" type="button"></button>'
    '<button class="ghost" id="xpClose" type="button"></button></div></div>'
)

JS = r"""/* ---- export strip and set manifest (see page_export.py) ---- */
let XM_CAP=false;
function setXmCap(on){if(on){XM_CAP=true;if(ROOM)keep('biruni-xm-'+ROOM,'1')}}   /* the office advertised xm:1 (export manifests) */
function xmCap(){return XM_CAP||(!!ROOM&&kept('biruni-xm-'+ROOM)==='1')}
const XP_AMBER=6*3600000,XP_RED=24*3600000,XP_MAXAGE=60*86400000,XP_ID=/^[A-Za-z0-9_-]{8,64}$/;
const XP_MAXPARTS=64,XP_MAXITEMS=5000,XP_MAXLEFT=500,XP_MAXMAN=1048576;
const XP={busy:false,bundles:null,tapped:null};
/* a number or a time inside a sentence keeps its own direction in a right-to-left line */
function xpIso(s){return '\u2066'+s+'\u2069'}
/* a span of time as the strip shows it: minutes, hours and minutes, or days and hours */
function xpAge(ms){const m=Math.max(0,Math.floor((+ms||0)/60000));
 if(m<60)return (T.xpAgeM||'{m} min').replace('{m}',m);
 const h=Math.floor(m/60);
 if(h<24)return (T.xpAgeHM||'{h} h {m} min').replace('{h}',h).replace('{m}',m%60);
 return (T.xpAgeDH||'{d} d {h} h').replace('{d}',Math.floor(h/24)).replace('{h}',h%24)}
function xpWay(){if(APP.ok)return appFileOk()?'app':'old';
 if(typeof BiruniNative==='object'&&BiruniNative)return 'old';   /* an app without file1: its page cannot download */
 return 'browser'}
function xpInfo(s){const e=$('xpInfo');if(e)e.textContent=s||''}
function xpLabels(){
 if($('xpBtn'))$('xpBtn').textContent=T.xpSave||"Save today's work to a file";
 if($('xpTitle'))$('xpTitle').textContent=T.xpSave||"Save today's work to a file";
 if($('xpClose'))$('xpClose').textContent=T.xpClose||'Close'}
/* where the strip lives: a third row of the sticky header */
(function xpPlace(){const h=document.querySelector('header.top'),s=$('xpStrip');if(h&&s)h.appendChild(s)})();
/* items not at the office yet (the page's unsent count, plus the refused ones that stay on the phone), from every room */
async function xpUnsent(){return (await allRooms()).filter(x=>x&&(itemSt(x)<2||itemSt(x)===9))}
async function xpStrip(){
 const el=$('xpStrip');if(!el)return null;
 if(!db&&!mem.length)return null;   /* storage not open yet: say nothing rather than a wrong "nothing waiting" */
 const a=await xpUnsent(),now=NOW();let oldest=0;
 for(const x of a){const t=+(x.t0||(x.meta&&x.meta.t)||x.at||0);if(t>0&&isFinite(t)&&(!oldest||t<oldest))oldest=t}
 const age=oldest?Math.max(0,Math.min(XP_MAXAGE,now-oldest)):0,n=a.length;
 const lvl=!n?'':age>=XP_RED?'red':age>=XP_AMBER?'amber':'';
 xpLabels();
 $('xpText').textContent=n?(T.xpUnsent||'Unsent: {n} · oldest {age}').replace('{n}',xpIso(n)).replace('{age}',xpIso(xpAge(age)))
  :(T.xpNone||'Nothing is waiting on this phone');
 el.classList.remove('hide');el.classList.toggle('amber',lvl==='amber');el.classList.toggle('red',lvl==='red');
 if($('xpBtn'))$('xpBtn').classList.toggle('hide',!n);
 return {n:n,age:age,level:lvl}}
setInterval(()=>{try{xpStrip()}catch(e){}},60000);

/* ---- the manifest: one sealed item in every part, built when the files are planned (page_safe.js buildBundles) ---- */
function xpSetId(){const r=crypto.getRandomValues(new Uint8Array(12)),c='abcdefghijklmnopqrstuvwxyz0123456789';let s='';
 for(const b of r)s+=c[b%36];return s}
/* a safe upper bound for the sealed manifest, kept free in every part so a part never grows past its limit */
function xpReserve(g,left){let n=4096+600;for(const r of g.items)n+=r.id.length+64+36;for(const r of left)n+=r[0].length+16;return n}
function xpWho(){return String((typeof SURVNAME==='string'&&SURVNAME)||($('me')&&$('me').value)||kept('biruni-me')||'').trim().slice(0,40)}
/* sealed like sealItem does (same envelope, same device signature) but from bytes, so no Blob is read in bulk */
async function xpSeal(meta,bytes){
 if(plainOn()){const p=await plainWrap(await devSigned(meta,bytes),bytes);
  return {blob:new Blob([p],{type:'application/octet-stream'}),size:p.length,sha:hex(await sha(p))}}
 const m=new TextEncoder().encode(JSON.stringify(await devSigned(meta,bytes))),n=new Uint8Array(4);
 new DataView(n.buffer).setUint32(0,m.length);const ps=rlFor('photo');
 const sealed=ps?await sealFor2(ps,hcat(n,m,bytes)):await sealFor(PCKEY,hcat(n,m,bytes));
 return {blob:new Blob([sealed],{type:'application/octet-stream'}),size:sealed.length,sha:hex(await sha(sealed))}}
/* rows: [[id, sha of the sealed item, its size, part]] for the whole set; left: [[id, 'read'|'seal']] */
async function xpManifest(set,i,n,rows,left){
 if(!PCKEY||n>XP_MAXPARTS||rows.length>XP_MAXITEMS||left.length>XP_MAXLEFT)return null;
 const who=xpWho(),t=Math.round(NOW());
 const doc={v:1,set:set,part:[i,n],made:t,dev:/^[A-Za-z0-9_-]{8,64}$/.test(DEVID)?DEVID:'',items:rows,left:left};
 const body=new TextEncoder().encode(JSON.stringify(doc)),bytes=new Uint8Array(4+body.length);
 bytes.set([0x42,0x58,0x4d,0x31],0);bytes.set(body,4);
 if(bytes.length>XP_MAXMAN)return null;
 const meta={id:'xm-'+set,t:t,device_id:DEVID,by:who,surveyor:who,sk:SURVKEY||undefined,xm:1},s=await xpSeal(meta,bytes);
 return {id:meta.id,size:s.size,sha:s.sha,st:0,blob:s.blob}}

/* ---- what the last saved file held: {set, at, ids}, so a second save can hold only what is new ---- */
function xpLast(){try{const o=JSON.parse(kept('biruni-xp-'+ROOM)||'null');
 if(!o||typeof o!=='object'||!Array.isArray(o.ids)||!(+o.at>0))return null;
 return {set:typeof o.set==='string'?o.set.slice(0,16):'',at:+o.at,
  ids:new Set(o.ids.filter(s=>typeof s==='string'&&s.length<=64).slice(0,XP_MAXITEMS))}}catch(e){return null}}
/* the export counts as made: the backup time and counter the office sees, and the ids this file held (never a deletion) */
async function xpMarkSaved(bundles){
 await safeMarkExported();
 const prev=xpLast(),ids=new Set(prev?prev.ids:[]),man=bundles.manId||'';
 for(const b of bundles)for(const e of (b.index&&b.index.items)||[])if(e.id!==man)ids.add(String(e.id));
 keep('biruni-xp-'+ROOM,JSON.stringify({set:bundles.set||'',at:Math.round(NOW()),ids:Array.from(ids).slice(-XP_MAXITEMS)}))}

/* ---- the sheet that opens from the strip ---- */
async function xpPending(){return (await allRooms()).filter(x=>x&&(itemSt(x)<3||itemSt(x)===9))}
async function xpOpen(){
 const sh=$('xpSheet');if(!sh)return;
 xpLabels();$('xpParts').textContent='';sh.classList.remove('hide');
 if(XP.busy)return;
 XP.bundles=null;xpInfo('');
 const go=$('xpGo'),al=$('xpAll'),body=$('xpBody');
 go.classList.remove('hide');go.disabled=false;al.classList.add('hide');al.disabled=false;
 if(xpWay()==='old'){body.textContent=T.xpOld||'Update the Biruni app to save files on this phone.';go.classList.add('hide');return}
 const a=await xpPending();
 if(!a.length){body.textContent=T.xpNothing||'Nothing to save: no unsent items on this phone.';go.classList.add('hide');return}
 const last=xpLast(),known=last?a.filter(x=>last.ids.has(String(x.id))).length:0,fresh=a.length-known;
 let size=0;for(const x of a)size+=(x.blob&&x.blob.size)||0;
 const need=(T.xpNeed||'This needs about {s} of free space on the phone.').replace('{s}',fmtBytes(size));
 if(known>0&&fresh>0){
  body.textContent=(T.xpKnown||'{n} items are already in the file saved at {t}. Save only the {k} new items?')
   .replace('{n}',xpIso(known)).replace('{t}',xpIso(fmtExportTime(last.at))).replace('{k}',xpIso(fresh))+' '+need;
  go.textContent=T.xpNew||'Save only new items';go.onclick=()=>xpRun(last.ids);
  al.textContent=T.xpAgain||'Save everything again';al.onclick=()=>xpRun(null);al.classList.remove('hide')}
 else if(known>0){
  body.textContent=(T.xpAll||'All {n} items are already in the file saved at {t}.').replace('{n}',xpIso(known))
   .replace('{t}',xpIso(fmtExportTime(last.at)))+' '+need;
  go.classList.add('hide');al.textContent=T.xpAgain||'Save everything again';al.onclick=()=>xpRun(null);al.classList.remove('hide')}
 else{
  body.textContent=(T.xpIncl||'Includes every item still on this phone ({n}), also from earlier days.').replace('{n}',xpIso(a.length))+' '+need;
  go.textContent=T.xpSave||"Save today's work to a file";go.onclick=()=>xpRun(null)}}
function xpProg(i,n){return p=>xpInfo((T.xpSaving||'Saving part {i} of {n}…').replace('{i}',i).replace('{n}',n)+' '+
 Math.round(Math.max(0,Math.min(1,p))*100)+'%')}
/* several files into the app, one at a time: each is kept in Downloads/Biruni and its working copy dropped before the next
   starts, so the phone never holds the whole day twice. -> {ok, done: parts kept, part: the one that stopped, err, limit} */
async function xpSaveStaged(bundles){
 if(APP.fileBusy)return {ok:false,done:0,part:0,err:'busy'};
 APP.fileBusy=true;let k=0;const n=bundles.length;
 try{for(let i=0;i<n;i++){
   const b=bundles[i],r=await appSendFile(b.blob,b.name,xpProg(i+1,n));
   if(!r.ok)return {ok:false,done:k,part:i+1,err:r.err||'none'};
   if(r.saved&&r.where!=='app'){await appCall('fileAbort',{x:r.x});k++;continue}
   if(!r.saved&&r.why!=='quota'){await appCall('fileAbort',{x:r.x});return {ok:false,done:k,part:i+1,err:'io'}}
   /* the daily limit, or a copy kept only inside the app: the share sheet is how this part leaves (its file stays for it) */
   await appCall('fileShare',{xs:[r.x],title:String(T.exportTitle||'Biruni backup').slice(0,80)});
   return {ok:false,done:k,part:i+1,err:'',limit:true}}
  return {ok:true,done:k,part:n,err:''}}
 catch(e){return {ok:false,done:k,part:k+1,err:'js'}}
 finally{APP.fileBusy=false}}
/* a browser: one button per part. A tap is one user gesture and one download; the page cannot see the download finish, so
   the label says started, and the export counts as made only when every part was tapped */
function xpBrowserList(bundles){
 const box=$('xpParts');box.textContent='';XP.tapped=new Set();XP.bundles=bundles;
 const n=bundles.length;
 bundles.forEach((b,i)=>{const btn=document.createElement('button');btn.type='button';btn.className='ghost';
  btn.textContent=n===1?(T.xpSave||"Save today's work to a file"):(T.xpPart||'Save part {i} of {n}').replace('{i}',i+1).replace('{n}',n);
  btn.onclick=()=>xpTap(i,btn);box.appendChild(btn)});
 xpInfo(n>1?(T.xpTapEach||'Tap each part to save it. The export is complete only when all {n} parts are saved.').replace('{n}',n):'')}
async function xpTap(i,btn){
 const bundles=XP.bundles,b=bundles&&bundles[i];if(!b||!XP.tapped||XP.tapped.has(i))return;
 const a=document.createElement('a');a.href=URL.createObjectURL(b.blob);a.download=b.name;a.className='hide';document.body.appendChild(a);
 if(!window.BIRUNI_NO_AUTODL){try{a.click()}catch(e){a.remove();return}}   /* tests: count as tapped without downloading */
 setTimeout(()=>{a.remove();URL.revokeObjectURL(a.href)},60000);
 XP.tapped.add(i);btn.textContent=T.xpStarted||'Saving started';btn.disabled=true;
 if(XP.tapped.size===bundles.length){
  await xpMarkSaved(bundles);
  const m=(T.xpTapDone||'Saving started for all {n} file(s). Nothing was deleted from this phone.').replace('{n}',bundles.length);
  xpInfo(m);toast(m)}}
async function xpRun(skip){
 if(XP.busy)return;XP.busy=true;
 const go=$('xpGo'),al=$('xpAll');if(go)go.disabled=true;if(al)al.disabled=true;
 const fin=(m,ok)=>{xpInfo(m);toast(m);if(ok){if(go)go.classList.add('hide');if(al)al.classList.add('hide')}};
 try{
  if(xpWay()==='old'){fin(T.xpOld||'Update the Biruni app to save files on this phone.',false);return}
  xpInfo(T.exporting||'Preparing the backup…');$('xpParts').textContent='';
  await safeSelfCheck(25);
  const bundles=await buildBundles(isIos()?BFX_IOS_MAX_CHUNK:BFX_MAX_CHUNK,{manifest:xmCap(),skip:skip||null});
  const notes=[];
  if(lastBuildMeta.skipped>0)notes.push((T.exportSkipped||'{n} items could not be read and were left out').replace('{n}',lastBuildMeta.skipped));
  if(lastBuildMeta.unsealed>0)notes.push((T.exportUnsealed||'{n} items cannot be exported yet: this phone has not received the office key.').replace('{n}',lastBuildMeta.unsealed));
  const tail=notes.length?' · '+notes.join(' · '):'';
  if(!bundles.length){fin((T.xpNothing||'Nothing to save: no unsent items on this phone.')+tail,false);return}
  XP.bundles=bundles;
  const n=bundles.length,items=bundles.reduce((s,b)=>s+b.count,0);
  if(xpWay()==='app'){
   if(n===1){   /* one file: kept in Downloads/Biruni and the share sheet opens, as the backup button does */
    const b=bundles[0],r=await appShareFiles([{blob:b.blob,name:b.name}],T.exportTitle||'Biruni backup',xpProg(1,1));
    if(r&&r.err==='busy')return;
    if(!(r&&r.ok&&r.saved)){fin(safeAppMsg(r)+tail,false);return}
    await xpMarkSaved(bundles);
    fin((r.where==='app'?safeAppMsg(r):(T.xpDone||'Saved {n} file(s) in Downloads/Biruni. Nothing was deleted from this phone.').replace('{n}',1))+tail,true);return}
   const s=await xpSaveStaged(bundles);
   if(s.err==='busy')return;
   if(s.ok){await xpMarkSaved(bundles);fin((T.xpDone||'Saved {n} file(s) in Downloads/Biruni. Nothing was deleted from this phone.').replace('{n}',n)+tail,true);return}
   let m;
   if(s.limit)m=(T.xpQuota||"The phone's daily saving limit is reached. Part {i} can be shared now but was not kept in Downloads.").replace('{i}',s.part);
   else if(s.err==='space')m=s.done>0?(T.xpSpace||'Not enough free space for part {i} ({s}). Parts 1 to {k} were saved.')
     .replace('{i}',s.part).replace('{s}',fmtBytes(bundles[s.part-1].blob.size*2+8*1048576)).replace('{k}',s.done)
    :(T.fileNoSpace||'Not enough free space on this phone to save the backup.');
   else m=(T.xpStop||'Saving stopped at part {i} of {n}. {k} part(s) were saved. Nothing was deleted from this phone.')
    .replace('{i}',s.part).replace('{n}',n).replace('{k}',s.done);
   fin(m+tail,false);return}
  /* a browser: a single part of 50 MB or less can go through the share sheet, anything else is a list of buttons */
  if(n===1&&bundles[0].blob.size<=BFX_IOS_MAX_CHUNK&&typeof File==='function'&&navigator.share&&navigator.canShare){
   try{const f=new File([bundles[0].blob],bundles[0].name,{type:'application/octet-stream'});
    if(navigator.canShare({files:[f]})){await navigator.share({files:[f],title:T.exportTitle||'Biruni backup'});
     await xpMarkSaved(bundles);
     fin((T.exportDone||'Exported {n} items ({f} file(s)). Nothing was deleted from this phone.').replace('{n}',items).replace('{f}',1)+tail,true);return}}
   catch(e){}}   /* cancelled or refused: nothing is marked, the button below stays for another try */
  xpBrowserList(bundles);
  if(tail)xpInfo(($('xpInfo').textContent+tail).trim());
  if(go)go.classList.add('hide');if(al)al.classList.add('hide')}
 catch(e){fin(T.fileFail||'The app could not save the backup. Try again.',false)}
 finally{XP.busy=false;if(go)go.disabled=false;if(al)al.disabled=false}}
if($('xpBtn'))$('xpBtn').onclick=()=>{xpOpen()};
if($('xpClose'))$('xpClose').onclick=()=>$('xpSheet').classList.add('hide');
if($('xpSheet'))$('xpSheet').onclick=e=>{if(e.target===$('xpSheet'))$('xpSheet').classList.add('hide')};
"""


def texts(tr):
    return {
        "xpUnsent": tr("Unsent: {n} · oldest {age}"),
        "xpNone": tr("Nothing is waiting on this phone"),
        "xpAgeM": tr("{m} min"),
        "xpAgeHM": tr("{h} h {m} min"),
        "xpAgeDH": tr("{d} d {h} h"),
        "xpSave": tr("Save today's work to a file"),
        "xpIncl": tr("Includes every item still on this phone ({n}), also from earlier days."),
        "xpNothing": tr("Nothing to save: no unsent items on this phone."),
        "xpNeed": tr("This needs about {s} of free space on the phone."),
        "xpSaving": tr("Saving part {i} of {n}…"),
        "xpDone": tr("Saved {n} file(s) in Downloads/Biruni. Nothing was deleted from this phone."),
        "xpPart": tr("Save part {i} of {n}"),
        "xpStarted": tr("Saving started"),
        "xpTapEach": tr("Tap each part to save it. The export is complete only when all {n} parts are saved."),
        "xpTapDone": tr("Saving started for all {n} file(s). Nothing was deleted from this phone."),
        "xpSpace": tr("Not enough free space for part {i} ({s}). Parts 1 to {k} were saved."),
        "xpQuota": tr("The phone's daily saving limit is reached. Part {i} can be shared now but was not kept in Downloads."),
        "xpStop": tr("Saving stopped at part {i} of {n}. {k} part(s) were saved. Nothing was deleted from this phone."),
        "xpKnown": tr("{n} items are already in the file saved at {t}. Save only the {k} new items?"),
        "xpAll": tr("All {n} items are already in the file saved at {t}."),
        "xpNew": tr("Save only new items"),
        "xpAgain": tr("Save everything again"),
        "xpOld": tr("Update the Biruni app to save files on this phone."),
        "xpClose": tr("Close"),
    }
