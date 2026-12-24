"""Phone page module: what makes the page usable for everyone, in any light and in any tab.

- Long words wrap, and buttons are at least 44 px high.
- Question boxes are named by their question, choices say which one is chosen, sheets are dialogs that take the focus
  and give it back, and the status line and the messages are spoken.
- A second tab of the page follows what the first one delivered.

Hook called from server.py, guarded: acFields(box), after the questions of a form are drawn.
"""

CSS = (
    ".lbl,.cbtn,.cbtn span,.kinds button,.fother button{overflow-wrap:anywhere;min-width:0}"
    ".kinds button,.fother button{max-width:100%}"
    ".cbtn,.cdel,.ghost,button.pill{min-height:44px}"
    ".panel:focus{outline:none}"
)

HTML = ""

JS = r"""/* ---- names and states for screen readers, and a second tab (see page_access.py) ---- */
function acFields(box){for(const f of box.querySelectorAll('.fld')){const l=f.querySelector('.lbl');if(!l)continue;
  const name=(l.firstChild&&l.firstChild.textContent)||l.textContent,req=!!l.querySelector('.req');
  for(const e of f.querySelectorAll('input,textarea')){if(!e.getAttribute('aria-label'))e.setAttribute('aria-label',name);
   if(req)e.setAttribute('aria-required','true')}
  const c=f.querySelector('.kinds');if(c){c.setAttribute('role','group');c.setAttribute('aria-label',name)}}
 acPressed(box)}
function acPressed(root){for(const b of root.querySelectorAll('.kinds button,.fother button')){
  const v=b.classList.contains('sel')?'true':'false';if(b.getAttribute('aria-pressed')!==v)b.setAttribute('aria-pressed',v)}}
const AC_BACK=new Map();
function acSheet(s){const open=!s.classList.contains('hide');
 if(open===AC_BACK.has(s))return;
 if(open){const from=document.activeElement;AC_BACK.set(s,from);
  if(!s.contains(from)){const p=s.querySelector('.panel')||s;p.tabIndex=-1;try{p.focus({preventScroll:true})}catch(e){}}}
 else{const from=AC_BACK.get(s),a=document.activeElement;AC_BACK.delete(s);
  if((!a||a===document.body||s.contains(a))&&from&&from.isConnected)try{from.focus({preventScroll:true})}catch(e){}}}
function acDialog(s){s.setAttribute('role','dialog');s.setAttribute('aria-modal','true');
 const t=s.querySelector('.cpath,.dsheetT,.handStep,.lbl,h2,h3,p,.panel>div:not(.grab)');
 if(t){if(!t.id)t.id=(s.id||'sheet')+'Name';s.setAttribute('aria-labelledby',t.id)}
 acSheet(s)}
(function(){try{
 for(const id of ['st','toast']){const e=$(id);if(e){e.setAttribute('role','status');e.setAttribute('aria-live','polite')}}
 for(const [e,l] of [['capJob','lCap'],['capNote','lCapNote'],['capReason','lCapSkip']])if($(e)&&$(l))$(e).setAttribute('aria-labelledby',l);
 document.querySelectorAll('.sheet').forEach(acDialog);acPressed(document);
 new MutationObserver(list=>{for(const m of list){const t=m.target;
   if(m.type==='attributes'){if(t.classList.contains('sheet'))acSheet(t);else if(t.tagName==='BUTTON'&&t.parentNode&&t.parentNode.matches('.kinds,.fother'))acPressed(t.parentNode)}
   else for(const n of m.addedNodes){if(n.nodeType!==1)continue;
    if(n.classList.contains('sheet'))acDialog(n);else if(t.classList.contains('kinds')||t.classList.contains('fother'))acPressed(t)}}})
  .observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['class']})}catch(e){}})();

/* what another tab of this page delivered is counted and ticked here too */
async function tabSync(){if(!ROOM)return;const n=sentLoad();if(n>sent)sent=n;
 const q=new Map((await all()).map(x=>[x.id,x]));
 for(const d of $('list').querySelectorAll('[data-id]')){const id=d.dataset.id,x=q.get(id);
  if(x)mark(id,badgeFor(x));else if(SENT_IDS.has(id))mark(id,NL?'✓✓':'✓')}
 await count()}
window.addEventListener('storage',e=>{if(e.key==='biruni-sent-'+ROOM)tabSync().catch(()=>{})});
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')tabSync().catch(()=>{})});
"""


def texts(tr):
    return {}
