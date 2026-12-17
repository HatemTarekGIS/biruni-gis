"""Phone page module: the worker's own plain copy of every photo, on their phone.

The waiting photos are sealed for the office, so the phone cannot show them again. The copy is a normal photo that
belongs to the worker: Biruni never reads, sends or deletes it. Ways, best first:
- Biruni's Android app with cap "gal1": the app itself saves the camera's file in Pictures/Biruni when the camera
  returns; the page only gives it the office's file name.
- An older app (cap "file1"): the page hands the photo over and the app keeps it in Downloads/Biruni (32 files a day).
- An Android browser: a normal download.
- iPhone: no page may save by itself; a tap on the photo's tile opens the share sheet (Save Image).
On by default, with a switch. A failed copy never disturbs taking or sending the photo.
"""

CSS = (
    ".cprow{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:48px;margin-top:12px;"
    "padding-top:10px;border-top:1px solid var(--line)}"
    ".cprow>span{font-weight:600;font-size:15px;min-width:0}"
    ".cpnote{font-size:13px;line-height:1.5;color:var(--dim)}"
    ".cpnote.bad{color:var(--poor);font-weight:600;margin-top:6px}"
    ".grid div.nopic{display:grid;place-items:center;color:var(--dim)}"
    ".grid div.nopic svg,.last svg{width:34px;height:34px}"
    ".last:has(svg){display:grid;place-items:center;color:var(--dim)}"
)

HTML = (
    '<div class="hide" id="copyBox"><div class="cprow" id="copyRow"><span id="copyLbl"></span>'
    '<label class="sw"><input type="checkbox" id="copySw" checked><span></span></label></div>'
    '<div class="cpnote" id="copyNote"></div><div class="cpnote bad hide" id="copyBad" role="status"></div></div>'
)

JS = r"""/* ---- the worker's own copy of every photo (see page_copy.py) ---- */
const COPY={on:kept('biruni-copy')!=='0',q:Promise.resolve(),bad:''};
(function(){const b=$('copyBox'),c=$('exportCard');if(b&&c)c.appendChild(b);
 if($('copySw'))$('copySw').addEventListener('change',()=>copySet($('copySw').checked))})();
function copyWay(){if(APP.ok)return APP.caps.includes('gal1')?'gal':appFileOk()?'file':'';
 if(typeof BiruniNative==='object'&&BiruniNative)return '';
 if(isIos())return typeof File==='function'&&navigator.share&&navigator.canShare?'tap':'';
 return /Android/.test(String(window.BIRUNI_UA!=null?window.BIRUNI_UA:(navigator.userAgent||'')))?'down':''}
function copyDraw(){const w=copyWay(),b=$('copyBox');if(!b)return;b.classList.toggle('hide',!w);if(!w)return;
 $('copyLbl').textContent=T.copyLbl||'Keep a copy of every photo on this phone';$('copySw').checked=COPY.on;
 $('copySw').setAttribute('aria-label',$('copyLbl').textContent);$('copyRow').classList.toggle('hide',w==='tap');
 $('copyNote').textContent=w==='tap'?(T.copyTap||'To keep a copy on this phone, tap the photo under Recent photos, then choose Save Image.'):
  (w==='gal'?(T.copyGal||'Saved in the gallery, in the Biruni album.'):(T.copyDown||'Saved in the Downloads folder.'))+' '+
  (T.copyNote||'The copies are normal photos: other apps can see them, and you can delete them at any time. The photos sent to the office are not affected.');
 const why=COPY.on?COPY.bad:'',t=why==='quota'?(T.copyQuota||"Today's limit of copies in this version of the app is reached. Update the app to copy every photo."):
  why==='space'?(T.copySpace||'The last photo was not copied: little space is left on the phone. It is still sent to the office.'):
  why==='perm'?(T.copyPerm||'The last photo was not copied: allow the app to use the storage in the phone settings. It is still sent to the office.'):
  why?(T.copyFail||'The last photo could not be copied to the phone. It is still sent to the office.'):'';
 $('copyBad').textContent=t;$('copyBad').classList.toggle('hide',!t)}
/* the app keeps the switch itself: it saves the copy before the page is told about the photo */
async function copyHello(){try{if(copyWay()==='gal'){const r=await appCall('photoCopy');if(r&&r.ok)COPY.on=!!r.on}}catch(e){}copyDraw()}
async function copySet(on){COPY.on=!!on;COPY.bad='';keep('biruni-copy',on?'1':'0');
 try{if(copyWay()==='gal'){const r=await appCall('photoCopy',{on:!!on});if(r&&r.ok)COPY.on=!!r.on}}catch(e){}copyDraw()}
function copyName(meta){return dayNameOf(meta)+'.jpg'}
async function copyOne(blob,name){const w=copyWay();let why='';
 if(w==='gal'){const r=await appCall('photoName',{name:name});why=!r||!r.ok?'io':r.saved||r.why==='off'?'':(r.why||'io')}
 else if(w==='file'){
  for(let i=0;APP.fileBusy&&i<240;i++)await new Promise(x=>setTimeout(x,500));
  if(APP.fileBusy)why='io';
  else{APP.fileBusy=true;
   try{const r=await appSendFile(blob,name,null);why=!r.ok?(r.err==='space'?'space':'io'):r.saved?'':(r.why||'io');
    if(r.ok)await appCall('fileAbort',{x:r.x})}   /* only the app's working copy goes; the kept one stays */
   finally{APP.fileBusy=false}}}
 else if(w==='down'){const a=document.createElement('a'),u=URL.createObjectURL(blob);a.href=u;a.download=name;a.className='hide';
  document.body.appendChild(a);a.click();setTimeout(()=>{a.remove();URL.revokeObjectURL(u)},60000)}
 COPY.bad=why;copyDraw();if(why&&!$('copyBad').classList.contains('hide'))toast($('copyBad').textContent)}
/* called after the photo is kept for sending; never awaited */
function copyKeep(blob,meta){try{if(!blob||!meta)return;const w=copyWay();if(!w||w==='tap'||(w!=='gal'&&!COPY.on))return;
 const name=copyName(meta);COPY.q=COPY.q.then(()=>copyOne(blob,name)).catch(()=>{COPY.bad='io';copyDraw()})}catch(e){}}
/* a photo's tile: a sealed photo (the page was opened again) cannot be drawn, so it shows a plain sign, never a broken picture */
function picSign(){const s=document.createElementNS('http://www.w3.org/2000/svg','svg');s.setAttribute('viewBox','0 0 24 24');
 for(const [k,v] of [['fill','none'],['stroke','currentColor'],['stroke-width','1.8'],['stroke-linecap','round'],['stroke-linejoin','round'],['aria-hidden','true']])s.setAttribute(k,v);
 const p=document.createElementNS('http://www.w3.org/2000/svg','path');
 p.setAttribute('d','M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zM4 16l4.5-4.5a2 2 0 0 1 2.8 0L18 18M14 14l1.5-1.5a2 2 0 0 1 2.8 0L20 14M15 9h.01');
 s.appendChild(p);return s}
function picTile(box,url,it){const sealed=!!(it.meta&&it.meta.sealed),bad=()=>{if(box.querySelector('svg'))return;const i=box.querySelector('img');
  if(i)i.remove();box.prepend(picSign());box.classList.add('nopic')};
 if(sealed||!url){bad();return}
 const i=document.createElement('img');i.alt='';i.onerror=bad;i.src=url;box.prepend(i);
 if(copyWay()==='tap')box.addEventListener('click',()=>{try{const f=new File([it.blob],copyName(it.meta),{type:'image/jpeg'});
  if(navigator.canShare({files:[f]}))navigator.share({files:[f]}).catch(()=>{})}catch(e){}})}
"""


def texts(tr):
    return {
        "copyLbl": tr("Keep a copy of every photo on this phone"),
        "copyGal": tr("Saved in the gallery, in the Biruni album."),
        "copyDown": tr("Saved in the Downloads folder."),
        "copyNote": tr("The copies are normal photos: other apps can see them, and you can delete them at any time. "
                       "The photos sent to the office are not affected."),
        "copyTap": tr("To keep a copy on this phone, tap the photo under Recent photos, then choose Save Image."),
        "copyQuota": tr("Today's limit of copies in this version of the app is reached. Update the app to copy every photo."),
        "copySpace": tr("The last photo was not copied: little space is left on the phone. It is still sent to the office."),
        "copyPerm": tr("The last photo was not copied: allow the app to use the storage in the phone settings. "
                       "It is still sent to the office."),
        "copyFail": tr("The last photo could not be copied to the phone. It is still sent to the office."),
    }
