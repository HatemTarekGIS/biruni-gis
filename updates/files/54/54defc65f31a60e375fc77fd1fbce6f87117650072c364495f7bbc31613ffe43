"""Phone page module: barcode and room code scanner."""

CSS = (
    ".scanRow{display:flex;gap:8px;align-items:stretch}"
    ".scanRow input.in{flex:1;min-width:0}"
    ".scanBtn{flex:none;white-space:nowrap}"
    ".panel .scanRow .scanBtn{width:auto;display:inline-block;font-size:15px;padding:0 14px;border:1px solid var(--accent);"
    "border-radius:12px;color:var(--accent);text-align:center}.panel .scanRow .in{flex:1 1 0;min-width:0}"
    ".scanDup{margin-top:6px;font-size:13px;font-weight:600;color:var(--fair)}"
    ".scanErr{margin-top:6px;font-size:13px;font-weight:600;color:var(--poor)}"
    ".scanFull{position:fixed;inset:0;z-index:15;background:#000;color:#fff;display:flex;flex-direction:column}"
    ".scanTop{padding:calc(16px + env(safe-area-inset-top)) 18px 12px;text-align:center;background:rgba(0,0,0,.68)}"
    ".scanHint{font-size:16px;font-weight:700;line-height:1.4}"
    ".scanStatus{margin-top:6px;font-size:14px;color:rgba(255,255,255,.85)}"
    ".scanStage{position:relative;flex:1;min-height:0;overflow:hidden;background:#000}"
    ".scanStage video{width:100%;height:100%;object-fit:cover;display:block}"
    ".scanFrame{position:absolute;inset:18% 12%;border:3px solid rgba(255,255,255,.85);border-radius:18px;pointer-events:none}"
    ".scanFoot{padding:14px 18px calc(18px + env(safe-area-inset-bottom));background:rgba(0,0,0,.78)}"
    ".scanTypeBtn{background:var(--card);color:var(--text)}"
)

HTML = (
    '<div class="scanFull hide" id="scanFull" role="dialog" aria-modal="true">'
    '<div class="scanTop">'
    '<div class="scanHint" id="scanFullHint"></div>'
    '<div class="scanStatus hide" id="scanFullStatus" aria-live="polite"></div>'
    '</div>'
    '<div class="scanStage">'
    '<video id="scanFullVideo" playsinline muted></video>'
    '<i class="scanFrame" aria-hidden="true"></i>'
    '</div>'
    '<div class="scanFoot">'
    '<button class="primary scanTypeBtn" id="scanTypeBtn" type="button"></button>'
    '</div>'
    '</div>'
)

JS = r"""/* ---- Feature 3: shared barcode/QR scanner (native BarcodeDetector or zxing-wasm worker) ---- */
const SCAN_FORMATS=['qr_code','data_matrix','code_128','code_39','ean_13','ean_8','upc_a','upc_e','itf'];
const SCAN_MAX_W=640,SCAN_INTERVAL_MS=170;
let scanActive=null,scanSeqId=0,scanWorker=null,scanWorkerSha='',scanWasmCache=null,scanCanvas=null,scanCtx=null;
let scanWorkerP=null,scanWorkerDead=false,scanFid=0;
const scanFreeSeen=new Set();

function scanClean(v){
 if(v==null||v==='')return '';
 return String(v).replace(/[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,' ').trim().slice(0,250);
}
function scanAssetUrl(name){
 try{
  const p=location.pathname||'/';
  if(/\/p$/.test(p))return new URL('/p/'+name,location.origin).href;
  return new URL(name,location.href).href;
 }catch(e){return name}
}
function scanExpectedSha(){
 let v='';
 if(typeof window.SCAN_WASM_SHA!=='undefined'&&window.SCAN_WASM_SHA!==null)v=window.SCAN_WASM_SHA;
 else if(typeof SCAN_WASM_SHA!=='undefined'&&SCAN_WASM_SHA!==null)v=SCAN_WASM_SHA;
 return typeof v==='string'?v.trim().toLowerCase():'';
}
async function scanSha256Hex(buf){
 const d=await crypto.subtle.digest('SHA-256',buf);
 const u=new Uint8Array(d);
 let s='';for(let i=0;i<u.length;i++)s+=u[i].toString(16).padStart(2,'0');
 return s;
}
async function scanNativeFormats(){
 if(typeof BarcodeDetector!=='function')return null;
 try{
  if(typeof BarcodeDetector.getSupportedFormats==='function'){
   const f=await BarcodeDetector.getSupportedFormats();
   return Array.isArray(f)?f:null;
  }
  return ['qr_code'];
 }catch(e){return null}
}
async function scanNativeCan(formats){
 const need=Array.isArray(formats)&&formats.length?formats:SCAN_FORMATS;
 const sup=await scanNativeFormats();
 if(!sup||!sup.length)return false;
 return need.every(f=>sup.includes(f));
}
async function scanCan(){
 if(typeof window.BIRUNI_SCAN_TEST==='function')return true;
 const sup=await scanNativeFormats();
 if(sup&&sup.includes('qr_code'))return true;
 return typeof Worker==='function'&&typeof WebAssembly==='object'&&WebAssembly!==null;
}
function scanResetWorker(){
 if(scanWorker){try{scanWorker.terminate()}catch(e){}scanWorker=null;scanWorkerSha=''}
 scanWorkerDead=false;
}
async function scanLoadWasm(){
 const expected=scanExpectedSha();
 if(!expected||!/^[0-9a-f]{64}$/.test(expected))throw new Error('scan_sha_missing');
 if(scanWasmCache&&scanWasmCache.sha===expected&&scanWasmCache.buf&&scanWasmCache.buf.byteLength>0){
  return scanWasmCache.buf;
 }
 const r=await fetch(scanAssetUrl('zxing_reader.wasm'));
 if(!r||!r.ok)throw new Error('scan_wasm_http_'+(r?r.status:0));
 const buf=await r.arrayBuffer();
 if(!buf||!buf.byteLength)throw new Error('scan_wasm_empty');
 const got=await scanSha256Hex(buf);
 if(got!==expected)throw new Error('scan_wasm_mismatch');
 scanWasmCache={sha:expected,buf:buf};
 return buf;
}
/* one worker at a time: a second call while the first is loading waits for the same one (no leaked worker,
   no second download); the worker must say {ready:true} within 15 s, or it is dropped and typing is offered */
function scanEnsureWorker(){
 const expected=scanExpectedSha();
 if(!expected||!/^[0-9a-f]{64}$/.test(expected)){scanResetWorker();return Promise.reject(new Error('scan_sha_missing'))}
 if(scanWorker&&scanWorkerSha===expected&&!scanWorkerDead)return Promise.resolve(scanWorker);
 if(scanWorkerP)return scanWorkerP;
 scanResetWorker();
 scanWorkerP=(async()=>{
  try{
   const buf=await scanLoadWasm();
   const w=new Worker(typeof ttUrl==='function'?ttUrl(scanAssetUrl('scan.js')):scanAssetUrl('scan.js'));
   try{
    await new Promise((res,rej)=>{
     const to=setTimeout(()=>rej(new Error('scan_worker_timeout')),15000);
     w.onerror=()=>{clearTimeout(to);rej(new Error('scan_worker_error'))};
     w.onmessage=ev=>{const d=ev&&ev.data;
      if(d&&d.ready){clearTimeout(to);res()}else if(d&&d.error){clearTimeout(to);rej(new Error('scan_worker_init'))}};
     const copy=buf.slice(0);
     w.postMessage({wasm:copy},[copy]);
    });
   }catch(e){try{w.terminate()}catch(_){}throw e}
   w.onmessage=null;w.onerror=()=>{scanWorkerDead=true};
   scanWorker=w;scanWorkerSha=expected;scanWorkerDead=false;
   return w;
  }finally{scanWorkerP=null}
 })();
 return scanWorkerP;
}
function scanStop(keepStream){
 const s=scanActive;
 scanActive=null;
 if(s){
  if(s.timer){clearTimeout(s.timer);s.timer=null}
  if(scanWorker){scanWorker.onmessage=null;scanWorker.onerror=null}
  if(!keepStream&&s.ownStream&&s.stream){
   try{s.stream.getTracks().forEach(t=>t.stop())}catch(e){}
  }
  if(!keepStream&&s.video&&s.ownStream){
   try{s.video.srcObject=null}catch(e){}
  }
  if(s.mode==='full'&&$('scanFull'))$('scanFull').classList.add('hide');
 }else if($('scanFull')){
  $('scanFull').classList.add('hide');
 }
 if($('scanFullStatus')){$('scanFullStatus').textContent='';$('scanFullStatus').classList.add('hide')}
}
function scanFailLoad(sess){
 const msg=T.scanLoadErr||'The code reader could not be loaded - type the code.';
 const onErr=sess&&sess.onError,mode=sess&&sess.mode,vid=sess&&sess.video;
 scanStop();
 if(typeof toast==='function')toast(msg);
 if(typeof onErr==='function'){try{onErr(msg)}catch(e){}}
 if(mode==='embed'){
  if(vid&&vid===$('scanVideo')&&$('scanBox')){$('scanBox').classList.add('hide');try{if($('roomFind'))$('roomFind').focus()}catch(e){}}
  if(vid&&vid===$('handVideo')&&$('handScan'))$('handScan').classList.add('hide');
 }
}
async function scanStart(a,b,c,d){
 const isFull=typeof a==='function';
 const opts=isFull&&(b&&typeof b==='object')?b:{};
 const mode=isFull?'full':'embed';
 const video=isFull?$('scanFullVideo'):a;
 const formats=isFull?(Array.isArray(opts.formats)&&opts.formats.length?opts.formats:SCAN_FORMATS)
  :(Array.isArray(b)&&b.length?b:['qr_code']);
 const onResult=isFull?a:c;
 const existingStream=isFull?null:(d||null);
 scanStop();
 if(typeof window.BIRUNI_SCAN_TEST==='function'){
  try{
   const res=await window.BIRUNI_SCAN_TEST({formats:formats,mode:mode});
   const txt=(res&&typeof res==='object'&&typeof res.text==='string')?res.text:(typeof res==='string'?res:'');
   if(txt){
    if(navigator.vibrate)navigator.vibrate(25);
    if(typeof onResult==='function')await onResult(txt);
   }
  }catch(e){}
  return;
 }
 const sid=++scanSeqId;
 const sess={id:sid,mode:mode,video:video,stream:existingStream,ownStream:!existingStream,
  formats:formats,onResult:onResult,onError:opts.onError||null,onFallback:opts.onFallback||null,
  timer:null,busy:false,lastVal:'',lastAt:0};
 scanActive=sess;
 if(mode==='full'&&$('scanFull')){
  if($('scanFullHint'))$('scanFullHint').textContent=T.scanHint||'Point the camera at the barcode or QR code';
  if($('scanTypeBtn'))$('scanTypeBtn').textContent=T.scanTypeInstead||'Type the code instead';
  if($('scanFullStatus')){$('scanFullStatus').textContent='';$('scanFullStatus').classList.add('hide')}
  $('scanFull').classList.remove('hide');
 }
 let det=null,worker=null;
 const useNative=await scanNativeCan(formats);
 if(!scanActive||scanActive.id!==sid)return;
 if(useNative){
  try{det=new BarcodeDetector({formats:formats})}catch(e){det=null}
 }
 if(!det){
  if(typeof Worker!=='function'||typeof WebAssembly!=='object'||!WebAssembly){scanFailLoad(sess);return}
  const prep=T.scanPreparing||'Preparing the code reader…';
  if(mode==='full'&&$('scanFullStatus')){$('scanFullStatus').textContent=prep;$('scanFullStatus').classList.remove('hide')}
  else if(!scanWorker&&typeof toast==='function')toast(prep);
  try{worker=await scanEnsureWorker()}
  catch(e){if(scanActive&&scanActive.id===sid)scanFailLoad(sess);return}
  if(!scanActive||scanActive.id!==sid)return;
 }
 if(!sess.stream){
  if(!navigator.mediaDevices||typeof navigator.mediaDevices.getUserMedia!=='function'){
   scanStop();
   if(mode==='full'){
    if(typeof toast==='function')toast(T.noCamera||'The camera cannot read codes here.');
    if(typeof sess.onFallback==='function')sess.onFallback();
    return;
   }
   throw new Error('scan_no_camera');
  }
  let st=null;
  try{st=await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'}})}
  catch(e){
   if(scanActive&&scanActive.id===sid)scanStop();
   if(mode==='full'){
    if(typeof toast==='function')toast(T.noCamera||'The camera cannot read codes here.');
    if(typeof sess.onFallback==='function')sess.onFallback();
    return;
   }
   throw e;
  }
  if(!scanActive||scanActive.id!==sid){try{st.getTracks().forEach(t=>t.stop())}catch(e){}return}
  sess.stream=st;sess.ownStream=true;
  if(video){video.srcObject=st;try{await video.play()}catch(e){}}
 }
 const handleHit=async rawVal=>{
  if(!scanActive||scanActive.id!==sid)return true;
  const txt=String(rawVal||'');
  if(!txt)return false;
  if(mode==='full'){
   if(navigator.vibrate)navigator.vibrate(25);
   const cb=sess.onResult;
   scanStop();
   if(typeof cb==='function')await cb(txt);
   return true;
  }
  const now=Date.now();
  if(txt===sess.lastVal&&now-sess.lastAt<600)return false;
  sess.lastVal=txt;sess.lastAt=now;
  let accepted=false;
  if(typeof sess.onResult==='function'){
   try{accepted=!!(await sess.onResult(txt))}catch(e){}
  }
  if(accepted&&navigator.vibrate)navigator.vibrate(25);
  return !scanActive||scanActive.id!==sid;
 };
 if(det){
  const tickNative=async()=>{
   if(!scanActive||scanActive.id!==sid)return;
   if(video&&video.readyState>=2){
    try{
     const codes=await det.detect(video);
     if(codes&&codes.length&&codes[0].rawValue){
      if(await handleHit(codes[0].rawValue))return;
     }
    }catch(e){}
   }
   if(scanActive&&scanActive.id===sid)sess.timer=setTimeout(tickNative,SCAN_INTERVAL_MS);
  };
  sess.timer=setTimeout(tickNative,100);
  return;
 }
 let lastSent=0;
 const sendFrame=()=>{
  if(!scanActive||scanActive.id!==sid||sess.busy)return;
  if(!video||video.readyState<2||!video.videoWidth||!video.videoHeight){
   sess.timer=setTimeout(sendFrame,120);return;
  }
  const vw=video.videoWidth,vh=video.videoHeight;
  const sc=vw>SCAN_MAX_W?(SCAN_MAX_W/vw):1;
  const cw=Math.max(1,Math.round(vw*sc)),ch=Math.max(1,Math.round(vh*sc));
  if(!scanCanvas){scanCanvas=document.createElement('canvas');scanCtx=scanCanvas.getContext('2d',{willReadFrequently:true})}
  if(scanCanvas.width!==cw||scanCanvas.height!==ch){scanCanvas.width=cw;scanCanvas.height=ch}
  try{
   scanCtx.drawImage(video,0,0,cw,ch);
   const img=scanCtx.getImageData(0,0,cw,ch);
   sess.busy=true;
   lastSent=Date.now();
   sess.fid=++scanFid;
   worker.postMessage({image:img,formats:formats,fid:sess.fid});
  }catch(e){
   sess.timer=setTimeout(sendFrame,SCAN_INTERVAL_MS);
  }
 };
 worker.onerror=()=>{
  scanResetWorker();
  if(scanActive&&scanActive.id===sid)scanFailLoad(sess);
 };
 worker.onmessage=async ev=>{
  if(!scanActive||scanActive.id!==sid)return;
  const dd=ev&&ev.data;
  if(dd&&dd.fid!==undefined&&dd.fid!==sess.fid)return;   /* a reply to a frame of an earlier session */
  sess.busy=false;
  if(mode==='full'&&$('scanFullStatus'))$('scanFullStatus').classList.add('hide');
  const data=ev&&ev.data;
  if(data&&data.error){
   scanResetWorker();
   scanFailLoad(sess);
   return;
  }
  if(data&&typeof data.text==='string'&&data.text){
   if(await handleHit(data.text))return;
  }
  if(scanActive&&scanActive.id===sid){
   const waitMs=Math.max(0,SCAN_INTERVAL_MS-(Date.now()-lastSent));
   sess.timer=setTimeout(sendFrame,waitMs);
  }
 };
 sendFrame();
}
function scanSchemaBarcodeFields(fieldName){
 const out=new Set();
 if(fieldName)out.add(fieldName);
 const s=typeof capSchema==='function'?capSchema():null;
 if(s&&Array.isArray(s.nodes)){
  const walk=nodes=>{
   for(const n of nodes||[]){
    for(const q of n.q||[])if(q&&q.type==='barcode'&&q.name)out.add(q.name);
    if(n.nodes)walk(n.nodes);
   }
  };
  walk(s.nodes);
 }
 if(Array.isArray(FORM)){
  for(const f of FORM)if(f&&f.type==='barcode'&&f.name)out.add(f.name);
 }
 return out;
}
function scanItemsHaveCode(items,code,bcNames,curJob){
 for(const it of items||[]){
  if(!it||!it.meta||!it.meta.f||typeof it.meta.f!=='object')continue;
  if(curJob&&it.meta.cap&&it.meta.cap.j&&it.meta.cap.j!==curJob)continue;
  if(!curJob&&it.meta.cap&&it.meta.cap.j)continue;
  for(const qn of Object.keys(it.meta.f)){
   if(bcNames.size&&!bcNames.has(qn))continue;
   if(typeof it.meta.f[qn]==='string'&&scanClean(it.meta.f[qn])===code)return true;
  }
 }
 return false;
}
function scanIsDuplicateSync(code,fieldName,el){
 if(!code)return false;
 const bcNames=scanSchemaBarcodeFields(fieldName);
 const inCap=!!(el&&el.closest&&el.closest('#capForm'));
 if(typeof CAPST==='object'&&CAPST&&CAPST.ans&&typeof CAPST.ans==='object'){
  const curK=(inCap&&typeof CAPSHEET==='object'&&CAPSHEET)?CAPSHEET.k:'';
  const inst=CAPST.inst||{};
  for(const k of Object.keys(CAPST.ans)){
   const sep=k.indexOf(':');
   const iid=sep>0?k.slice(0,sep):'';
   if(iid&&inst[iid]&&inst[iid].del)continue;
   const qm=CAPST.ans[k];
   if(!qm||typeof qm!=='object')continue;
   for(const qn of Object.keys(qm)){
    if(curK&&k===curK&&qn===fieldName)continue;
    if(bcNames.size&&!bcNames.has(qn))continue;
    const raw=qm[qn],v=Array.isArray(raw)?raw[0]:raw;
    if(typeof v==='string'&&scanClean(v)===code)return true;
   }
  }
 }
 if(!inCap){
  if(typeof vals==='object'&&vals){
   for(const qn of Object.keys(vals)){
    if(qn===fieldName)continue;
    if(bcNames.size&&!bcNames.has(qn))continue;
    if(typeof vals[qn]==='string'&&scanClean(vals[qn])===code)return true;
   }
  }
  if(scanFreeSeen.has(code))return true;
 }
 const curJob=typeof CAPJOB==='string'?CAPJOB:'';
 if(Array.isArray(mem)&&scanItemsHaveCode(mem,code,bcNames,curJob))return true;
 return false;
}
function scanRecordFreeVals(){
 if(typeof vals!=='object'||!vals||!Array.isArray(FORM))return;
 for(const f of FORM){
  if(f&&f.type==='barcode'&&!f.keep&&typeof vals[f.name]==='string'){
   const c=scanClean(vals[f.name]);
   if(c)scanFreeSeen.add(c);
  }
 }
}
function scanField(el,field){
 if(!el)return;
 const fname=(field&&field.name)||el.dataset.name||'';
 let inp=el.querySelector('input.in,input');
 if(!inp){
  inp=document.createElement('input');
  inp.className='in';
  inp.autocomplete='off';
  inp.enterKeyHint='next';
 }
 inp.type='text';
 inp.dir='ltr';
 inp.maxLength=250;
 const row=document.createElement('div');
 row.className='scanRow';
 row.appendChild(inp);
 const btn=document.createElement('button');
 btn.type='button';
 btn.className='ghost scanBtn';
 btn.textContent=T.scanCode||'Scan code';
 if(fname)btn.dataset.scanField=fname;
 row.appendChild(btn);
 el.appendChild(row);
 const dupEl=document.createElement('div');
 dupEl.className='scanDup hide';
 dupEl.setAttribute('role','status');
 el.appendChild(dupEl);
 const errEl=document.createElement('div');
 errEl.className='scanErr hide';
 errEl.setAttribute('role','alert');
 el.appendChild(errEl);
 let dupGen=0;
 const showDup=on=>{
  dupEl.textContent=on?(T.scanDup||'This code was already scanned in this job.'):'';
  dupEl.classList.toggle('hide',!on);
 };
 const updateDup=()=>{
  const gen=++dupGen;
  const code=scanClean(inp.value);
  if(!code){showDup(false);return}
  if(scanIsDuplicateSync(code,fname,el)){showDup(true);return}
  showDup(false);
  if(typeof all==='function'){
   const bcNames=scanSchemaBarcodeFields(fname),curJob=typeof CAPJOB==='string'?CAPJOB:'';
   all().then(items=>{
    if(gen!==dupGen||scanClean(inp.value)!==code)return;
    if(scanItemsHaveCode(items,code,bcNames,curJob))showDup(true);
   }).catch(()=>{});
  }
 };
 inp.addEventListener('input',()=>{
  errEl.textContent='';
  errEl.classList.add('hide');
  updateDup();
 });
 btn.onclick=()=>{
  errEl.textContent='';
  errEl.classList.add('hide');
  scanStart(val=>{
   const cleaned=scanClean(val);
   if(!cleaned)return;
   inp.value=cleaned;
   inp.dispatchEvent(new Event('input',{bubbles:true}));
   updateDup();
  },{
   onError:msg=>{
    errEl.textContent=msg;
    errEl.classList.remove('hide');
    try{inp.focus()}catch(e){}
   },
   onFallback:()=>{try{inp.focus()}catch(e){}}
  });
 };
 updateDup();
}
async function openScan(){
 $('lPick').textContent=T.pickRoom;
 $('roomFind').placeholder=T.findRoom;
 $('roomFind').value='';
 roomList();
 $('scanSheet').classList.remove('hide');
 const can=await scanCan();
 $('scanBox').classList.toggle('hide',!can);
 if(!can){toast(T.noCamera);return}
 try{
  await scanStart($('scanVideo'),['qr_code'],val=>{
   if(roomFromText(val)){closeScan();return true}
   return false;
  });
 }catch(e){
  $('scanBox').classList.add('hide');
  toast(T.noCamera);
 }
}
function closeScan(){
 scanStop();
 clearInterval(scanTimer);scanTimer=null;
 if(scanStream){scanStream.getTracks().forEach(t=>t.stop());scanStream=null}
 $('scanSheet').classList.add('hide');
}
function scanSyncLabels(){
 if($('scanFullHint'))$('scanFullHint').textContent=T.scanHint||'Point the camera at the barcode or QR code';
 if($('scanTypeBtn'))$('scanTypeBtn').textContent=T.scanTypeInstead||'Type the code instead';
 document.querySelectorAll('.scanBtn').forEach(b=>{b.textContent=T.scanCode||'Scan code'});
 document.querySelectorAll('.scanDup:not(.hide)').forEach(d=>{d.textContent=T.scanDup||'This code was already scanned in this job.'});
}
if($('scanTypeBtn'))$('scanTypeBtn').onclick=()=>{
 const fb=scanActive&&scanActive.onFallback;
 scanStop();
 if(typeof fb==='function')fb();
};
if(typeof label==='function'){const _scanOrigLabel=label;label=function(){const r=_scanOrigLabel.apply(this,arguments);scanSyncLabels();return r}}
if(typeof afterShot==='function'){const _scanOrigAfterShot=afterShot;afterShot=function(){scanRecordFreeVals();return _scanOrigAfterShot.apply(this,arguments)}}"""


def texts(tr):
    return {
        "scanCode": tr("Scan code"),
        "scanHint": tr("Point the camera at the barcode or QR code"),
        "scanTypeInstead": tr("Type the code instead"),
        "scanPreparing": tr("Preparing the code reader…"),
        "scanLoadErr": tr("The code reader could not be loaded - type the code."),
        "scanDup": tr("This code was already scanned in this job."),
    }
