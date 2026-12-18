"""Phone page module: location quality (GNSS) - the quality engine on the phone.

What it does, in the phone page and in the Biruni Field app alike:
  * stillness and tilt of the phone from devicemotion (gqMotion): a point recorded while the phone moves or lies flat
    is worse, and the averaging drops the readings taken while it moves;
  * one honest error estimate (gqEstimate): the receiver's own accuracy, the number of independent readings (they are
    correlated, so at most 8) and the robust spread of the readings: r68 and r95, shown as "uncalibrated";
  * one line of guidance (gqAdvice): hold it upright, keep it still, weak sky, wait, or good;
  * the `gq` record that goes with each photo (gqMeta), checked again by the computer (server.clean_gq).

Only inside the app (BiruniNative with cap "gnss1") there is more: satellites used and visible, the L5 count, C/N0,
HDOP, GNSS-only fixes that replace the browser's for the averaging, and the capability check of the phone's receiver
(class A / B / C / N, a report to copy or share). A plain browser shows the motion chips, the guidance and the
estimate, and says that the satellite details need the app. No third-party app is involved anywhere.

Every threshold is in one table (GQC, in the JS below). They are first guesses, not measured on a phone: the page
labels every figure built on them "uncalibrated" until the field tests.
"""

CSS = (
    ".gq{margin-top:12px;padding-top:12px;border-top:1px solid var(--line)}"
    ".gqchips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}"
    ".gqchip{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;background:var(--soft);"
    "color:var(--text);font-size:12.5px;font-weight:600;line-height:1.4;font-variant-numeric:tabular-nums;"
    "border:1px solid var(--line)}"
    # one border logic for every chip: neutral grey, good subtle green, warn amber, bad red
    ".gqchip.good{border-color:var(--good);border-color:color-mix(in srgb,var(--good) 55%,var(--line))}"
    ".gqchip.fair{border-color:var(--fair)}.gqchip.poor{border-color:var(--poor)}"
    ".gqchip bdi{direction:ltr;unicode-bidi:isolate}"
    ".gqico svg.no{display:none}.gqchip.fair .gqico svg.ok,.gqchip.poor .gqico svg.ok{display:none}"
    ".gqchip.fair .gqico svg.no,.gqchip.poor .gqico svg.no{display:block}"
    ".gqchip.good .gqico svg{color:var(--good)}.gqchip.fair .gqico svg{color:var(--fair)}.gqchip.poor .gqico svg{color:var(--poor)}"
    ".gqbar{width:34px;height:6px;border-radius:6px;background:var(--line);overflow:hidden}"
    ".gqbar i{display:block;height:100%;width:0;border-radius:6px;background:var(--dim);transition:width .6s,background .6s}"
    ".gqbar i.good{background:var(--good)}.gqbar i.fair{background:var(--fair)}.gqbar i.poor{background:var(--poor)}"
    ".gqico{display:inline-flex}.gqico svg{width:16px;height:16px;display:block}"
    ".gqadv{margin-top:8px;font-size:14px;font-weight:600;color:var(--text)}"
    ".gqadv.good{color:var(--good)}.gqadv.fair{color:var(--fair)}.gqadv.poor{color:var(--poor)}"
    ".gqest{margin-top:6px;font-size:13px;color:var(--dim);font-variant-numeric:tabular-nums}"
    ".gqtag{display:inline-block;margin-inline-start:8px;padding:1px 8px;border-radius:8px;border:1px dashed var(--dim);"
    "font-size:11px;font-weight:600;color:var(--dim)}"
    ".acc.gqhead{direction:inherit;unicode-bidi:normal;font-size:15px}"
    ".gqnote{margin-top:6px;font-size:12px;color:var(--dim)}"
    "#avgSheet .gqadv,#avgSheet .gqest,#avgSheet .gqnote{padding:0 6px;margin-top:0}"
    "#gqCard .row{align-items:center}"
    "#gqCard .gqtxt{margin-top:8px;font-size:13px;color:var(--dim);line-height:1.5}"
    "#gqCard .gqclsbox{display:flex;align-items:center;gap:12px;margin-top:12px}"
    "#gqCard .gqbadge{display:flex;flex-direction:column;align-items:center;min-width:56px;padding:6px 10px;border-radius:12px;"
    "border:1.5px solid var(--accent);color:var(--accent);line-height:1.1}"
    "#gqCard .gqbadge small{font-size:11px;font-weight:600}#gqCard .gqbadge b{font-size:24px;font-weight:800}"
    "#gqCard .gqmean{font-size:15px;font-weight:700;line-height:1.4}"
    "#gqCard .gqverdict{margin-top:10px;font-size:15px;font-weight:700}"
    "#gqCard .gqverdict.tech{margin-top:6px;font-size:12px;font-weight:500;color:var(--dim)}"
    "#gqCard .meter{margin-top:10px}"
    "#gqCard .gqbtns{display:flex;flex-direction:column;gap:8px;margin-top:12px}"
    "#gqCard .gqbtns button.primary{padding:13px;font-size:15px;border-radius:14px}"
    "#gqCard .gqpair{display:flex;flex-wrap:wrap;gap:8px}"
    "#gqCard .gqpair button{flex:1 1 auto;white-space:nowrap}"
    "#gqCard .gqmore{margin-top:10px}"
    "#gqCard .gqlink{background:none;border:0;padding:6px 0;font-size:12.5px;font-weight:500;color:var(--dim);"
    "text-decoration:underline;cursor:pointer}"
    "#gqCard .gqlongbox{margin-top:8px;padding:10px 12px;border-radius:12px;background:var(--soft)}"
    "#gqCard .gqlongbox .gqtxt{margin:0 0 8px}"
    "#gqCard .wrbox{margin-top:10px;padding:10px 12px;border-radius:12px;background:var(--soft)}"
    "#gqCard .wrbox .wrh{margin:0 0 4px;font-size:14px;font-weight:700;color:var(--text)}"
    "#gqCard .wrbox .gqtxt{margin-top:6px}"
    "#gqCard .wrchk{display:flex;align-items:flex-start;gap:8px;margin-top:10px;font-size:13px;color:var(--text);line-height:1.45}"
    "#gqCard .wrchk input{margin-top:2px;flex:none}"
    "#gqCard .wrlive{font-variant-numeric:tabular-nums;color:var(--text);font-weight:600}"
    "#gqCard .wrlive bdi{direction:ltr;unicode-bidi:isolate}"
    "#gqCard .wrmsg{color:var(--dim)}#gqCard .wrmsg.bad{color:var(--poor)}"
    "#gqCard .wrbox .gqpair{margin-top:10px}"
    "#gqCard textarea{width:100%;margin-top:10px;min-height:120px;border:1px solid var(--line);border-radius:12px;"
    "background:var(--bg);color:var(--text);padding:8px;font-size:12px;direction:ltr;box-sizing:border-box}"
)

_SVG = ('<svg class="%s" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round" aria-hidden="true">%s</svg>')
# still: a steady ring with a tick / a wavy line;  upright: a phone with a tick / a phone leaning over
_STILL = (_SVG % ("ok", '<circle cx="12" cy="12" r="8.5"/><path d="M8.3 12.4l2.6 2.6 4.8-5.2"/>')
          + _SVG % ("no", '<path d="M3 9c2.2-2.6 3.8 2.6 6 0s3.8 2.6 6 0 3.8 2.6 6 0"/><path d="M3 15c2.2-2.6 3.8 2.6 6 0s3.8 2.6 6 0 3.8 2.6 6 0"/>'))
_PHONE = (_SVG % ("ok", '<rect x="7.5" y="2.5" width="9" height="19" rx="2.2"/><path d="M9.8 12.2l1.7 1.7 3-3.3"/>')
          + _SVG % ("no", '<g transform="rotate(35 12 12)"><rect x="7.5" y="2.5" width="9" height="19" rx="2.2"/><path d="M11 18.5h2"/></g>'))

HTML = (
    '<div class="gq hide" id="gqBox">'
    '<span class="lbl" id="gqLbl"></span>'
    '<div class="gqchips" id="gqChips">'
    '<span class="gqchip hide" id="gqSats"></span>'
    '<span class="gqchip hide" id="gqL5"></span>'
    '<span class="gqchip hide" id="gqCn"><span class="gqbar"><i id="gqCnFill"></i></span><bdi id="gqCnTxt"></bdi></span>'
    '<span class="gqchip hide" id="gqHd"></span>'
    '<span class="gqchip hide" id="gqChipStill"><span class="gqico">' + _STILL + '</span><span id="gqStillTxt"></span></span>'
    '<span class="gqchip hide" id="gqChipUp"><span class="gqico">' + _PHONE + '</span><span id="gqUpTxt"></span></span>'
    '</div>'
    '<div class="gqadv" id="gqAdv" aria-live="polite"></div>'
    '<div class="gqest hide" id="gqEst"></div>'
    '<div class="gqnote hide" id="gqNote"></div>'
    '</div>'
    '<div class="gqadv hide" id="avgAdv" aria-live="polite"></div>'
    '<div class="gqest hide" id="avgEst"></div>'
    '<div class="gqnote hide" id="avgBat"></div>'
    '<div class="card hide" id="gqCard">'
    '<div class="row"><span class="lbl" id="gqCardLbl"></span></div>'
    '<div class="gqtxt" id="gqCardTxt"></div>'
    '<div class="gqclsbox hide" id="gqClsBox"><span class="gqbadge"><small id="gqClsLbl"></small><b id="gqCls"></b></span>'
    '<div class="gqmean" id="gqMean"></div></div>'
    '<div class="gqverdict hide" id="gqVerdict"></div>'
    '<div class="meter hide" id="gqProbeBar"><i id="gqProbeFill"></i></div>'
    '<div class="gqtxt hide" id="gqProbeLive" aria-live="polite"></div>'
    '<div class="gqtxt hide" id="gqKeep"></div>'
    '<div class="gqtxt hide" id="gqMsg"></div>'
    '<textarea class="hide" id="gqRep" readonly></textarea>'
    '<div class="gqbtns">'
    '<button class="primary" id="gqBtnRun" type="button"></button>'
    '<div class="gqpair"><button class="ghost hide" id="gqBtnCopy" type="button"></button>'
    '<button class="ghost hide" id="gqBtnShare" type="button"></button></div>'
    '<button class="ghost hide" id="gqBtnCancel" type="button"></button>'
    '</div>'
    '<div class="gqmore" id="gqMoreWrap"><button class="gqlink" id="gqMore" type="button" aria-expanded="false"></button>'
    '<div class="gqlongbox hide" id="gqLongBox"><div class="gqtxt" id="gqLongTxt"></div>'
    '<button class="ghost" id="gqBtnLong" type="button"></button></div>'
    '<div class="wrbox hide" id="wrBox"><div class="wrh" id="wrTitle"></div><div class="gqtxt" id="wrTxt"></div>'
    '<label class="wrchk"><input type="checkbox" id="wrWake" checked><span id="wrWakeTxt"></span></label>'
    '<div class="gqtxt wrlive" id="wrLive" aria-live="polite"></div>'
    '<div class="gqtxt wrmsg hide" id="wrMsg" aria-live="polite"></div>'
    '<div class="gqpair"><button class="primary" id="wrStart" type="button"></button>'
    '<button class="ghost hide" id="wrStop" type="button"></button>'
    '<button class="ghost hide" id="wrShare" type="button"></button>'
    '<button class="ghost hide" id="wrDel" type="button"></button></div></div>'
    '</div>'
    '</div>'
)

JS = r"""/* ---- location quality: the quality engine on the phone (see page_gnss.py) ---- */
/* every threshold of the page side in one table; all of them UNCALIBRATED until the field tests */
const GQC={
 STILL_STD:0.5,STILL_ROT:15,STILL_WIN_MS:1500,STILL_MIN_SPAN_MS:800,STILL_HOLD_MS:700,MOTION_MIN_N:8,MOTION_STALE_MS:3000,
 G_ALPHA:0.15,TILT_OK:35,TILT_FLAT:60,
 NEFF_MAX:8,NEFF_PER_S:1/60,ACC_MIN_FACTOR:0.6,R68_PER_SIGMA:1.51,R95_PER_R68:2.0,
 DRIFT_MIN_N:8,DRIFT_MIN_M:1.0,DRIFT_K:1.0,
 SKY_MIN_SATS:6,SKY_MIN_CN4:28,SETTLE_ACC:12,CN_LO:15,CN_HI:45,HDOP_GOOD:1.5,HDOP_FAIR:2.5,
 LIVE_STALE_MS:4000,LIVE_MS:600000,PROBE_MS:60000,PROBE_LONG_MS:600000,RETRY_MS:60000,RETRY_DENIED_MS:3600000,
 AUTO_LIVE:true,OCC_FULL:true,DROP_MOVING:true};
const GQ={app:false,share:false,act:false,actFull:false,busy:false,retryAt:0,ev:null,evAt:0,fixAt:0,info:null,err:'',
 m:{n:0,t:0,buf:[],g:null,tilt:null,still:false,since:0,energy:0,rot:0,lis:false},
 probe:{on:false,starting:false,stopping:false,t0:0,ms:0,report:null,msg:'',long:false,left:0},more:false,
 moved:false,metaEst:null,drawT:0};
function gqNow(){return Date.now()}
function gqApp(){return !!(GQ.app&&typeof APP==='object'&&APP&&APP.ok)}
function gqIso(v){return '⁦'+v+'⁩'}
function gqR(v,d){const k=10**d;return Math.round(v*k)/k}
/* ---- motion: still and upright, from the phone's own sensors ---- */
function gqMotionFresh(){return GQ.m.n>=GQC.MOTION_MIN_N&&gqNow()-GQ.m.t<=GQC.MOTION_STALE_MS}
function gqStill(){return gqMotionFresh()?GQ.m.still:null}
function gqTilt(){return gqMotionFresh()&&GQ.m.tilt!=null?GQ.m.tilt:null}
function gqMoving(){return GQC.DROP_MOVING&&gqMotionFresh()&&!GQ.m.still}
function gqNoteMoved(){GQ.moved=true}
function gqMotion(e){if(!e)return;
 const ag=e.accelerationIncludingGravity,al=e.acceleration,a=(ag&&ag.x!=null)?ag:((al&&al.x!=null)?al:null);if(!a)return;
 const x=+a.x,y=+a.y,z=+a.z;if(!isFinite(x)||!isFinite(y)||!isFinite(z))return;
 const m=GQ.m,t=gqNow();
 if(t-m.t>1000){m.buf=[];m.since=0;m.still=false}
 m.t=t;m.n++;
 const r=e.rotationRate,rot=(r&&isFinite(+r.alpha)&&isFinite(+r.beta)&&isFinite(+r.gamma))?Math.hypot(+r.alpha,+r.beta,+r.gamma):0;
 m.buf.push([t,x,y,z,rot]);while(m.buf.length&&t-m.buf[0][0]>GQC.STILL_WIN_MS)m.buf.shift();
 if(a===ag){   /* gravity by low-pass; the angle of the long axis from vertical (upside down counts as upright) */
  m.g=m.g?m.g.map((v,i)=>v+GQC.G_ALPHA*([x,y,z][i]-v)):[x,y,z];
  const gn=Math.hypot(m.g[0],m.g[1],m.g[2]);
  m.tilt=gn>3?Math.round(Math.acos(Math.min(1,Math.abs(m.g[1])/gn))*180/Math.PI):null}
 const b=m.buf,span=b.length>1?t-b[0][0]:0;
 if(b.length>=5&&span>=GQC.STILL_MIN_SPAN_MS){
  const n=b.length,mean=[1,2,3].map(k=>b.reduce((s,q)=>s+q[k],0)/n);
  const v=[1,2,3].reduce((s,k,i)=>s+b.reduce((c,q)=>c+(q[k]-mean[i])*(q[k]-mean[i]),0)/n,0);
  m.energy=Math.sqrt(v);m.rot=b.reduce((s,q)=>s+q[4],0)/n;
  if(m.energy<GQC.STILL_STD&&m.rot<GQC.STILL_ROT){if(!m.since)m.since=t;if(t-m.since>=GQC.STILL_HOLD_MS)m.still=true}
  else{m.still=false;m.since=0}}
 gqDrawSoon()}
function gqMotionSync(){const want=document.visibilityState==='visible'&&typeof started!=='undefined'&&started;
 if(want&&!GQ.m.lis){window.addEventListener('devicemotion',gqMotion);GQ.m.lis=true}
 else if(!want&&GQ.m.lis){window.removeEventListener('devicemotion',gqMotion);GQ.m.lis=false}}
/* ---- the honest estimate: the receiver's own figure, few independent readings, a robust spread ----
   res: the averaging result {n,dur,...}; use: the readings it kept; raw: how many valid readings there were */
function gqEstimate(res,use,raw){
 if(!Array.isArray(use)||!use.length)return null;
 const n=use.length,dur=(res&&isFinite(res.dur))?res.dur:0;
 const accMed=avgMedian(use.map(p=>p.acc));
 const neff=Math.min(GQC.NEFF_MAX,1+dur*GQC.NEFF_PER_S);
 let sig=0;
 if(n>=3){const P=proj(avgMedian(use.map(p=>p.lat)),avgMedian(use.map(p=>p.lon))),xy=use.map(p=>P(p.lon,p.lat));
  const mx=avgMedian(xy.map(v=>v[0])),my=avgMedian(xy.map(v=>v[1]));
  sig=(1.4826*avgMedian(xy.map(v=>Math.abs(v[0]-mx)))+1.4826*avgMedian(xy.map(v=>Math.abs(v[1]-my))))/2}
 const r68=Math.max(accMed*Math.max(GQC.ACC_MIN_FACTOR,1/Math.sqrt(neff)),GQC.R68_PER_SIGMA*sig);
 let drift=false;
 if(n>=GQC.DRIFT_MIN_N){const h=n>>1,c1=avgWMean(use.slice(0,h)),c2=avgWMean(use.slice(h));
  drift=meters(c1,c2)>Math.max(GQC.DRIFT_MIN_M,GQC.DRIFT_K*accMed)}   /* the centre moved more than the receiver claims */
 return {r68:gqR(r68,2),r95:gqR(GQC.R95_PER_R68*r68,2),ne:gqR(neff,2),rej:Math.max(0,Math.trunc((raw!=null?raw:n)-n)),drift:drift}}
/* the phone's class goes with the heartbeat (0 N, 1 C, 2 B, 3 A), only once the phone has checked itself */
function gqHs(){const c=GQ.info&&GQ.info.cls,v={A:3,B:2,C:1,N:0}[c];return v==null?{}:{gc:v}}
function gqSetEst(r){GQ.metaEst=(r&&r.r68!=null)?{r68:r.r68,r95:r.r95,ne:r.ne,rej:r.rej||0,drift:!!r.drift}:null}
function gqCurEst(){
 if(typeof avgReq!=='undefined'&&avgReq&&avgReq.res&&avgReq.res.r68!=null)return avgReq.res;
 if(typeof avg!=='undefined'&&avg&&avg.pts.length>=2){const r=average(avg.pts,avg.cfg||avgConfig());if(r&&r.r68!=null)return r}
 if(typeof avgFix!=='undefined'&&avgFix&&avgFix.r68!=null&&gqNow()-avgFix.t<120000)return avgFix;
 return null}
/* ---- what the receiver says (app only) ---- */
function gqSky(){const e=GQ.ev;return(e&&gqNow()-GQ.evAt<=GQC.LIVE_STALE_MS)?e:null}
function gqWeak(e){return !!e&&(e.su<GQC.SKY_MIN_SATS||(typeof e.cn4==='number'&&e.cn4>0&&e.cn4<GQC.SKY_MIN_CN4))}
function gqNativeLive(){return GQ.act&&GQ.fixAt>0&&gqNow()-GQ.fixAt<GQC.LIVE_STALE_MS+1000}
function gqSettling(){
 if(typeof avgReq!=='undefined'&&avgReq)return !avgReq.ready;
 if(typeof avg!=='undefined'&&avg)return true;
 return !(typeof fix!=='undefined'&&fix&&fix.acc<=GQC.SETTLE_ACC)}
/* one rule wins: the first that applies */
function gqAdvice(){const e=gqSky(),mo=gqMotionFresh();if(!e&&!mo)return '';
 const tilt=gqTilt();
 if(tilt!=null&&tilt>GQC.TILT_OK)return 'gqUpright';
 if(mo&&!GQ.m.still)return 'gqStill';
 if(e&&gqWeak(e))return 'gqWeak';
 if(gqSettling())return 'gqWait';
 return 'gqGood'}
/* chip states (one logic everywhere): good green, fair amber, poor red, '' neutral grey; the advice wears the colour of its cause */
function gqUpCls(t){return t==null?'':t<=GQC.TILT_OK?'good':t>GQC.TILT_FLAT?'poor':'fair'}
function gqAdvCls(key){return key==='gqUpright'?gqUpCls(gqTilt()):key==='gqStill'?'fair':key==='gqWeak'?'poor':key==='gqGood'?'good':''}
/* the ONE headline number in the position card: our estimate when there is one, else the phone's own figure, each labelled */
function gqHead(){const el=$('acc');if(!el||typeof fix==='undefined'||!fix||!isFinite(fix.acc))return;
 const ps=$('pos');if(ps&&ps.classList.contains('inroom'))return;
 const est=gqCurEst(),num=v=>gqIso(String(v));
 el.classList.add('gqhead');
 el.textContent=est&&est.r68!=null?(T.gqHeadEst||'Estimated error ± {a} m').replace('{a}',()=>num(est.r68.toFixed(1)))
  :(T.gqHeadPhone||"Phone's estimate ± {a} m").replace('{a}',()=>num(Math.round(fix.acc)))}
/* the detail line: the 95% figure only (the 68% one is the headline); in the sheet it carries the headline as well */
function gqEstText(r,full){const d=(T.gqEst||'At 95% confidence: ± {b} m').replace('{b}',()=>gqIso(r.r95.toFixed(1)));
 return full?(T.gqHeadEst||'Estimated error ± {a} m').replace('{a}',()=>gqIso(r.r68.toFixed(1)))+' · '+d:d}
function gqChip(id,show,cls,txt){const el=$(id);if(!el)return;el.classList.toggle('hide',!show);
 el.classList.remove('good','fair','poor');if(cls)el.classList.add(cls);if(txt!=null)el.textContent=txt}
function gqDrawSoon(){if(GQ.drawT)return;GQ.drawT=setTimeout(()=>{GQ.drawT=0;gqDraw()},250)}
function gqDraw(){const box=$('gqBox');if(!box)return;
 const e=gqSky(),mo=gqMotionFresh(),tilt=gqTilt();
 box.classList.toggle('hide',!(e||mo));
 gqChip('gqSats',!!e,e&&e.su>=GQC.SKY_MIN_SATS?'good':'poor',e?(T.gqSats||'{u} of {v} satellites').replace('{u}',e.su).replace('{v}',e.sv):'');
 gqChip('gqL5',!!(e&&e.l5>0),'good',e?'L5 · '+e.l5:'');
 const cn=e&&typeof e.cn4==='number'?e.cn4:0;
 const cq=cn>=35?'good':cn>=GQC.SKY_MIN_CN4?'fair':'poor';
 gqChip('gqCn',!!(e&&cn>0),cq,null);
 if(e&&cn>0){const f=Math.max(0.06,Math.min(1,(cn-GQC.CN_LO)/(GQC.CN_HI-GQC.CN_LO))),q=cq;
  $('gqCnFill').style.width=Math.round(f*100)+'%';$('gqCnFill').className=q;$('gqCnTxt').textContent=Math.round(cn)+' dB-Hz'}
 const hd=e&&typeof e.hd==='number'?e.hd:null;
 gqChip('gqHd',hd!=null,hd==null?'':hd<=GQC.HDOP_GOOD?'good':hd<=GQC.HDOP_FAIR?'fair':'poor','HDOP '+(hd==null?'':hd.toFixed(1)));
 gqChip('gqChipStill',mo,mo?(GQ.m.still?'good':'fair'):'',null);
 if($('gqStillTxt'))$('gqStillTxt').textContent=T.gqChipStill||'Still';
 gqChip('gqChipUp',tilt!=null,gqUpCls(tilt),null);
 if($('gqUpTxt'))$('gqUpTxt').textContent=T.gqChipUp||'Upright';
 const key=gqAdvice(),adv=$('gqAdv');
 if(adv){adv.textContent=key?(T[key]||''):'';adv.className='gqadv '+gqAdvCls(key)}
 const est=gqCurEst(),eb=$('gqEst');
 if(eb){eb.classList.toggle('hide',!est);if(est){eb.textContent=gqEstText(est);const tg=document.createElement('span');
  tg.className='gqtag';tg.textContent=T.gqUncal||'';eb.appendChild(tg)}}
 const nb=$('gqNote');if(nb){const need=!gqApp()&&mo;nb.classList.toggle('hide',!need);nb.textContent=need?(T.gqBrowserNote||''):''}
 gqHead();gqRenderAvg(est,key);gqCardDraw()}
/* the same guidance and estimate inside the averaging sheet */
function gqRenderAvg(est,key){
 if(key===undefined)key=gqAdvice();if(est===undefined)est=gqCurEst();
 const a=$('avgAdv'),e=$('avgEst'),b=$('avgBat');if(!a||!e||!b)return;
 const open=typeof avgReq!=='undefined'&&avgReq;
 const showAdv=!!(open&&key&&key!=='gqGood');   /* "Averaged position ready" already says it */
 a.textContent=showAdv?(T[key]||''):'';a.className='gqadv '+gqAdvCls(key);a.classList.toggle('hide',!showAdv);
 e.classList.toggle('hide',!(open&&est));
 if(open&&est){e.textContent=gqEstText(est,true);const tg=document.createElement('span');tg.className='gqtag';tg.textContent=T.gqUncal||'';e.appendChild(tg)}
 const bat=!!(open&&gqApp()&&GQ.act&&GQ.actFull);b.classList.toggle('hide',!bat);b.textContent=bat?(T.gqBattery||''):''}
/* ---- the app: start and stop the receiver monitor, take its events ---- */
function gqAppReady(caps){WR.cap=Array.isArray(caps)&&caps.includes('wrec1');GQ.app=Array.isArray(caps)&&caps.includes('gnss1');GQ.share=Array.isArray(caps)&&caps.includes('share1');
 if(!GQ.app){gqCardDraw();return}
 appCall('gnssInfo').then(r=>{if(r&&r.ok)GQ.info=r;gqDraw()});
 gqTick();gqDraw()}
function gqFeedFix(f){if(!f||typeof f!=='object'||f.acc==null)return;
 const lat=+f.lat,lon=+f.lon,acc=+f.acc;if(!isFinite(lat)||!isFinite(lon)||!isFinite(acc)||acc<0)return;
 GQ.fixAt=gqNow();
 if(typeof avgOnFix==='function')avgOnFix({lat:lat,lon:lon,acc:acc,alt:f.alt==null?null:+f.alt,spd:f.spd==null?null:+f.spd,
  t:(+f.t>0)?+f.t:gqNow()},'app')}
function gqAppEvent(m){if(!m)return;
 if(m.ev==='gnss'){GQ.ev=m;GQ.evAt=gqNow();GQ.act=true;GQ.probe.left=+m.left||0;if(m.fix)gqFeedFix(m.fix);gqDraw();
  if(GQ.probe.on)gqProbeUi();return}
 if(m.ev==='gnssProbe'){const p=GQ.probe;p.on=false;p.starting=false;p.stopping=false;
  p.report=(m.report&&typeof m.report==='object')?m.report:null;p.msg='';
  if(p.report&&GQ.info)GQ.info.cls=p.report.cls||'';
  gqProbeUi();return}
 if(m.ev==='gnssStop'){GQ.act=false;GQ.ev=null;
  if(GQ.probe.on){GQ.probe.on=false;GQ.probe.starting=false;GQ.probe.stopping=false;if(!GQ.probe.report)GQ.probe.msg=T.gqStopped||'';gqProbeUi()}
  gqDraw();setTimeout(gqTick,1500)}}
async function gqEnsure(){if(!gqApp()||GQ.busy||GQ.probe.on||GQ.probe.starting)return;
 const vis=document.visibilityState==='visible';
 const occ=!!((typeof avgReq!=='undefined'&&avgReq)||(typeof avg!=='undefined'&&avg));
 const work=typeof started!=='undefined'&&started;
 const want=vis&&(occ||(GQC.AUTO_LIVE&&work)),full=occ&&GQC.OCC_FULL;
 if(!want){if(GQ.act){GQ.act=false;GQ.ev=null;appCall('gnssStop')}return}
 if(GQ.act&&GQ.actFull===full&&gqNow()-GQ.evAt<GQC.LIVE_STALE_MS*2)return;
 if(gqNow()<GQ.retryAt)return;
 GQ.busy=true;
 try{const r=await appCall('gnssStart',{mode:'live',full:full,ms:GQC.LIVE_MS});
  if(r&&r.ok){GQ.act=true;GQ.actFull=full;GQ.evAt=gqNow();GQ.err=''}
  else{GQ.act=false;GQ.err=(r&&r.err&&r.err!=='hidden')?r.err:'';GQ.retryAt=gqNow()+(GQ.err==='location'?GQC.RETRY_DENIED_MS:GQC.RETRY_MS)}}
 finally{GQ.busy=false}}
function gqTick(){gqMotionSync();gqEnsure();if(GQ.probe.on)gqProbeUi()}
/* ---- the check of this phone's receiver (app only) ---- */
function gqCleanReport(o){if(!o||typeof o!=='object')return null;
 const keep=['v','kind','app','t','dur','dev','caps','req','sky','bands','cons','meas','cls','why','conf'];
 const strip=v=>{if(Array.isArray(v))return v.map(strip);
  if(v&&typeof v==='object'){const r={};for(const k of Object.keys(v)){if(/^(lat|lon|latitude|longitude|fix|alt|altitude)$/i.test(k))continue;r[k]=strip(v[k])}return r}
  return v};
 const out={};for(const k of keep)if(k in o)out[k]=strip(o[k]);return out}
function gqReportText(){const r=gqCleanReport(GQ.probe.report);return r?JSON.stringify(r,null,1):''}
function gqVerdict(rep){if(!rep)return '';
 if(/^[ABCN]$/.test(rep.cls||''))return T['gqCls'+rep.cls]||'';
 return rep.conf==='low_sky'?(T.gqNoSky||''):(T.gqStopped||'')}
async function gqProbeStart(long){if(!gqApp()||GQ.probe.on||GQ.probe.starting)return;
 const ms=long?GQC.PROBE_LONG_MS:GQC.PROBE_MS;
 GQ.probe={on:true,starting:true,stopping:false,t0:gqNow(),ms:ms,report:null,msg:'',long:!!long,left:ms};GQ.more=false;gqProbeUi();
 const r=await appCall('gnssStart',{mode:'probe',full:true,ms:ms});
 if(!r||!r.ok){GQ.probe.on=false;GQ.probe.starting=false;GQ.probe.msg=T.gqProbeErr||'';gqProbeUi();return}
 GQ.probe.starting=false;GQ.act=true;GQ.actFull=!!r.full;gqProbeUi()}
/* Stop keeps what was measured: the app ends the check there and then and sends the partial report as the result */
function gqProbeStop(){const p=GQ.probe;if(!p.on||p.stopping)return;
 if(p.starting){p.on=false;p.starting=false;GQ.act=false;GQ.ev=null;appCall('gnssStop');gqProbeUi();setTimeout(gqTick,500);return}
 p.stopping=true;appCall('gnssStop',{keep:true});
 setTimeout(()=>{const q=GQ.probe;if(q.on&&q.stopping){q.on=false;q.stopping=false;GQ.act=false;GQ.ev=null;
  if(!q.report)q.msg=T.gqStopped||'';gqProbeUi();setTimeout(gqTick,500)}},3000)}
async function gqCopy(){const txt=gqReportText();if(!txt)return;let ok=false;
 try{if(navigator.clipboard&&navigator.clipboard.writeText){await navigator.clipboard.writeText(txt);ok=true}}catch(e){}
 const ta=$('gqRep');
 if(!ok&&ta){ta.value=txt;ta.classList.remove('hide');ta.focus();ta.select();try{ok=document.execCommand('copy')}catch(e){}}
 toast(ok?(T.gqCopied||''):(T.gqNotCopied||''))}
async function gqShare(){const txt=gqReportText();if(!txt)return;
 const r=GQ.share?await appCall('shareText',{title:T.gqCardTitle||'',text:txt.slice(0,19000)}):null;
 if(!r||!r.ok)gqCopy()}
function gqProbeUi(){gqCardDraw()}
function gqCardDraw(){const c=$('gqCard');if(!c)return;
 c.classList.toggle('hide',!gqApp());if(!gqApp())return;
 const p=GQ.probe,rep=p.report,busy=p.on;
 $('gqCardLbl').textContent=T.gqCardTitle||'';
 $('gqCardTxt').textContent=busy?'':(T.gqHint||'');
 const cls=(rep&&/^[ABCN]$/.test(rep.cls||''))?rep.cls:((GQ.info&&/^[ABCN]$/.test(GQ.info.cls||''))?GQ.info.cls:'');
 $('gqCardTxt').classList.toggle('hide',busy||!!cls||!!rep);   /* the how-to is for the first check; a result needs no lecture */
 const show=!busy&&!!cls;$('gqClsBox').classList.toggle('hide',!show);
 $('gqCls').textContent=cls;$('gqClsLbl').textContent=T.gqClassLbl||'Class';$('gqMean').textContent=cls?(T['gqMean'+cls]||''):'';
 const bar=$('gqProbeBar'),live=$('gqProbeLive'),keep=$('gqKeep');
 bar.classList.toggle('hide',!busy);live.classList.toggle('hide',!busy);
 keep.classList.toggle('hide',!(busy&&p.long));keep.textContent=T.gqKeep||'';
 if(busy){const left=Math.max(0,Math.round((p.starting?p.ms:(p.left||Math.max(0,p.ms-(gqNow()-p.t0))))/1000));
  const f=Math.max(0.04,Math.min(1,1-left*1000/Math.max(1,p.ms)));
  $('gqProbeFill').style.width=Math.round(f*100)+'%';
  const e=gqSky();
  live.textContent=(T.gqLeft||'Checking… {s} s left').replace('{s}',left)+(e?' · '+(T.gqSats||'{u} of {v} satellites').replace('{u}',e.su).replace('{v}',e.sv):'')}
 /* with a class the verdict line is the small technical one; without, it is the message (not enough sky, stopped early) */
 const vd=$('gqVerdict'),vt=busy?'':(rep?gqVerdict(rep):(cls?(T['gqCls'+cls]||''):''));
 vd.classList.toggle('hide',!vt);vd.textContent=vt;vd.classList.toggle('tech',!!(vt&&cls&&(!rep||/^[ABCN]$/.test(rep.cls||''))));
 const ms=$('gqMsg'),mt=!busy?(p.msg||''):'';ms.classList.toggle('hide',!mt);ms.textContent=mt;
 const done=!!(rep||cls);
 $('gqBtnRun').textContent=done?(T.gqAgain||'Check again'):(T.gqRun||'Start the check');
 $('gqBtnCopy').textContent=T.gqCopy||'';$('gqBtnShare').textContent=T.gqShare||'';$('gqBtnCancel').textContent=T.stop||'Stop';
 $('gqBtnRun').classList.toggle('hide',busy);$('gqBtnCancel').classList.toggle('hide',!busy);
 const has=!busy&&!!rep;$('gqBtnCopy').classList.toggle('hide',!has);$('gqBtnShare').classList.toggle('hide',!has);
 $('gqBtnShare').parentNode.classList.toggle('hide',!has);
 if(!has)$('gqRep').classList.add('hide');
 /* the thorough check: only behind a quiet link, never offered while a check runs, never started by the page itself */
 $('gqMoreWrap').classList.toggle('hide',busy);
 const open=!!GQ.more&&!busy;$('gqMore').textContent=T.gqMore||'More options';$('gqMore').setAttribute('aria-expanded',open?'true':'false');
 $('gqLongBox').classList.toggle('hide',!open);$('gqLongTxt').textContent=T.gqLongTxt||'';$('gqBtnLong').textContent=T.gqLongGo||'Start the thorough check';
 wrDraw();if(open&&WR.cap&&!WR.st)wrState()}
/* ---- the trial recorder (cap wrec1, bridge op walkRec): a plain file of the phone's own GPS, steps and turning, kept on the phone ---- */
const WR={cap:false,st:null,msg:'',bad:false,arm:0,busy:false,tick:0};
function wrOpen(){return !!(WR.cap&&gqApp()&&GQ.more&&!GQ.probe.on)}
function wrFmtT(ms){const s=Math.max(0,Math.floor((+ms||0)/1000)),h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;
 return gqIso((h?h+':'+String(m).padStart(2,'0'):m)+':'+String(x).padStart(2,'0'))}
function wrFmtSize(b){b=+b||0;return gqIso(b>=1048576?(b/1048576).toFixed(1)+' MB':Math.max(1,Math.round(b/1024))+' KB')}
function wrWhy(w){return (typeof w==='string'&&T['wrWhy_'+w])||''}
function wrErr(e){return (typeof e==='string'&&T['wrErr_'+e])||T.wrErrOther||'The recording did not start.'}
async function wrState(){if(!WR.cap||!gqApp())return;
 const r=await appCall('walkRec',{cmd:'state'});
 if(r&&r.ok){WR.st=r}else if(r&&r.err==='hidden'){}else if(r&&r.ok===false){WR.st=null}
 wrDraw()}
function wrDraw(){const box=$('wrBox');if(!box)return;
 const show=wrOpen();box.classList.toggle('hide',!show);if(!show)return;
 const st=WR.st,on=!!(st&&st.on),have=!!(st&&st.have&&!on);
 $('wrTitle').textContent=T.wrTitle||'Walking trial recording';
 $('wrTxt').textContent=T.wrTxt||'';
 $('wrWakeTxt').textContent=T.wrWake||'';$('wrWake').disabled=on;
 if(on&&st&&typeof st.wake==='boolean')$('wrWake').checked=st.wake;
 const live=$('wrLive');
 if(on){live.textContent=(T.wrLive||'Recording {t} · {f} GPS fixes · {s} steps · {k}').replace('{t}',wrFmtT(st.el)).replace('{f}',+st.fixes||0).replace('{s}',+st.steps||0).replace('{k}',wrFmtSize(st.bytes))}
 else if(have){live.textContent=(T.wrKept||'Saved on this phone: {k}').replace('{k}',wrFmtSize(st.size))}
 else live.textContent='';
 live.classList.toggle('hide',!live.textContent);
 const m=$('wrMsg'),mt=WR.msg;m.textContent=mt;m.classList.toggle('hide',!mt);m.classList.toggle('bad',!!(mt&&WR.bad));
 $('wrStart').textContent=have?(T.wrAgain||'Record again'):(T.wrStart||'Start recording');
 $('wrStop').textContent=T.wrStop||'Stop';$('wrShare').textContent=T.wrShare||'Share the file';
 $('wrDel').textContent=WR.arm>Date.now()?(T.wrDelSure||'Press again to delete'):(T.wrDel||'Delete the file');
 $('wrStart').classList.toggle('hide',on);$('wrStop').classList.toggle('hide',!on);
 $('wrShare').classList.toggle('hide',!have);$('wrDel').classList.toggle('hide',!have);
 for(const id of ['wrStart','wrStop','wrShare','wrDel'])$(id).disabled=WR.busy}
async function wrStart(){if(WR.busy)return;WR.busy=true;WR.msg='';WR.bad=false;WR.arm=0;wrDraw();
 try{const r=await appCall('walkRec',{cmd:'start',wake:!!$('wrWake').checked});
  if(r&&r.ok){WR.st=r}else{WR.bad=true;WR.msg=(r&&r.ok===false)?wrErr(r.err):(T.wrErrOther||'')}}
 catch(e){WR.bad=true;WR.msg=T.wrErrOther||''}
 WR.busy=false;wrDraw()}
async function wrStop(){if(WR.busy)return;WR.busy=true;wrDraw();
 try{const r=await appCall('walkRec',{cmd:'stop'});
  if(r&&r.ok){WR.st=r;WR.bad=false;WR.msg=wrWhy(r.why)||(T.wrStopped||'The recording stopped.')}}
 catch(e){}
 WR.busy=false;wrDraw();setTimeout(wrState,1200)}
async function wrShare(){if(WR.busy)return;WR.busy=true;WR.msg='';wrDraw();
 try{const r=await appCall('walkRec',{cmd:'share'});
  if(!r||!r.ok){WR.bad=true;WR.msg=T.wrShareFail||'There is nothing to share yet.'}}
 catch(e){}
 WR.busy=false;wrDraw()}
async function wrDelete(){if(WR.busy)return;
 if(WR.arm<=Date.now()){WR.arm=Date.now()+5000;wrDraw();setTimeout(wrDraw,5100);return}
 WR.arm=0;WR.busy=true;WR.msg='';wrDraw();
 try{const r=await appCall('walkRec',{cmd:'delete'});
  if(r&&r.ok){WR.st=r;WR.bad=false;WR.msg=T.wrDeleted||'The file was deleted.'}
  else{WR.bad=true;WR.msg=T.wrDelFail||'The file could not be deleted while recording.'}}
 catch(e){}
 WR.busy=false;wrDraw()}
/* every two seconds while the card is open and the page is in front; never otherwise */
function wrTick(){if(!wrOpen()||document.hidden)return;WR.tick++;
 if(WR.st&&WR.st.on||WR.tick%5===0||!WR.st)wrState();else wrDraw()}
/* ---- what goes with each photo: gq (checked again by the computer: server.clean_gq) ---- */
function gqMeta(p){
 if((typeof room!=='undefined'&&room&&typeof indoorFix!=='undefined'&&indoorFix)||(p&&p.unit)){GQ.metaEst=null;GQ.moved=false;return null}
 const g={v:1,src:gqApp()?'app':'web'},e=gqSky(),tilt=gqTilt(),fl=[];
 if(GQ.info&&/^[ABCN]$/.test(GQ.info.cls||''))g.cls=GQ.info.cls;
 if(e){g.su=+e.su||0;g.sv=+e.sv||0;g.l5=+e.l5||0;if(typeof e.cn==='number')g.cn=gqR(e.cn,1);
  if(typeof e.hd==='number')g.hd=gqR(e.hd,2);g.ft=!!e.ft}
 let est=GQ.metaEst;GQ.metaEst=null;
 if(!est&&p&&isFinite(+p.acc)&&p.acc>=0)est=gqEstimate(null,[{lat:+p.lat,lon:+p.lon,acc:+p.acc,t:p.t}],1);
 if(est){g.r68=est.r68;g.r95=est.r95;g.ne=est.ne;g.rej=est.rej}
 if(tilt!=null){g.tilt=tilt;if(tilt>GQC.TILT_FLAT)fl.push('flat')}
 if(e&&gqWeak(e))fl.push('lowsky');
 if(GQ.moved)fl.push('moved');
 if(est&&est.drift)fl.push('drift');
 GQ.moved=false;g.fl=fl;return g}
/* ---- wiring ---- */
(function(){
 const pos=$('accBar')&&$('accBar').parentNode,box=$('gqBox');
 if(pos&&box&&pos.parentNode)pos.parentNode.insertBefore(box,pos.nextSibling);
 const live=$('avgLive');
 if(live&&live.parentNode){let at=live;for(const id of ['avgAdv','avgEst','avgBat']){const el=$(id);if(el){at.parentNode.insertBefore(el,at.nextSibling);at=el}}}
 const card=$('gqCard'),anchor=$('navCard')||$('capCard')||$('formCard');
 if(card&&anchor&&anchor.parentNode)anchor.parentNode.insertBefore(card,anchor.nextSibling);
 if($('gqBtnRun'))$('gqBtnRun').addEventListener('click',()=>gqProbeStart(false));
 if($('gqBtnLong'))$('gqBtnLong').addEventListener('click',()=>gqProbeStart(true));
 if($('gqBtnCancel'))$('gqBtnCancel').addEventListener('click',gqProbeStop);
 if($('gqMore'))$('gqMore').addEventListener('click',()=>{GQ.more=!GQ.more;gqCardDraw()});
 if($('wrStart'))$('wrStart').addEventListener('click',wrStart);
 if($('wrStop'))$('wrStop').addEventListener('click',wrStop);
 if($('wrShare'))$('wrShare').addEventListener('click',wrShare);
 if($('wrDel'))$('wrDel').addEventListener('click',wrDelete);
 setInterval(wrTick,2000);
 if($('gqBtnCopy'))$('gqBtnCopy').addEventListener('click',gqCopy);
 if($('gqBtnShare'))$('gqBtnShare').addEventListener('click',gqShare);
 /* iOS asks for the motion sensors only from a tap: the Start button is that tap */
 if($('go'))$('go').addEventListener('click',()=>{try{if(window.DeviceMotionEvent&&typeof DeviceMotionEvent.requestPermission==='function')
  DeviceMotionEvent.requestPermission().catch(()=>{})}catch(e){}});
 if(typeof label==='function'){const _o=label;label=function(){const r=_o.apply(this,arguments);
  const l=$('gqLbl');if(l)l.textContent=T.gqTitle||'';try{gqDraw()}catch(e){}return r}}
 document.addEventListener('visibilitychange',()=>setTimeout(gqTick,0));
 setInterval(gqTick,1000);
 setTimeout(()=>{const l=$('gqLbl');if(l)l.textContent=T.gqTitle||'';gqTick()},0)})();"""


def texts(tr):
    return {
        "gqTitle": tr("Location quality"),
        "gqSats": tr("{u} of {v} satellites"),
        "gqChipStill": tr("Still"),
        "gqChipUp": tr("Upright"),
        "gqUpright": tr("Hold the phone upright, top edge to the sky"),
        "gqStill": tr("Keep the phone still"),
        "gqWait": tr("Wait: the position is still settling"),
        "gqWeak": tr("Weak sky view: move away from walls and trees"),
        "gqGood": tr("Good: you can record the point"),
        "gqHeadEst": tr("Estimated error ± {a} m"),
        "gqHeadPhone": tr("Phone's estimate ± {a} m"),
        "gqEst": tr("At 95% confidence: ± {b} m"),
        "gqUncal": tr("Rough estimate (not yet calibrated)"),
        "gqBattery": tr("High-accuracy mode uses more battery while a point is recorded"),
        "gqBrowserNote": tr("Satellite details need the Biruni Field app for Android — ask your office for it."),
        "gqCardTitle": tr("Receiver check"),
        "gqHint": tr("Takes about a minute. Stand in the open with the phone upright and still, and keep the screen on."),
        "gqRun": tr("Start the check"),
        "gqAgain": tr("Check again"),
        "gqMore": tr("More options"),
        "gqLongTxt": tr("Thorough check (optional, 10 min) — only for a stricter reliability measurement; not needed for normal work"),
        "gqLongGo": tr("Start the thorough check"),
        "gqKeep": tr("If you stop early, what was measured so far is still reported."),
        "gqLeft": tr("Checking… {s} s left"),
        "gqCopy": tr("Copy the report"),
        "gqShare": tr("Share the report"),
        "gqNoSky": tr("Not enough sky to judge: repeat in the open"),
        "gqClassLbl": tr("Class"),
        "gqMeanA": tr("Supports the highest accuracy after processing"),
        "gqMeanB": tr("Two frequencies, no carrier phase"),
        "gqMeanC": tr("Single frequency"),
        "gqMeanN": tr("Gives no raw measurements"),
        "gqClsA": tr("Class A: dual frequency with carrier phase"),
        "gqClsB": tr("Class B: dual frequency"),
        "gqClsC": tr("Class C: single frequency"),
        "gqClsN": tr("Class N: no raw measurements"),
        "gqProbeErr": tr("Could not start the check. Allow the location and switch the GPS on."),
        "gqStopped": tr("The check stopped early. Repeat it with the screen on."),
        "gqCopied": tr("Report copied"),
        "gqNotCopied": tr("The report was not copied. Select it and copy it by hand."),
        "wrTitle": tr("Walking trial recording"),
        "wrTxt": tr("Records the phone's own GPS, steps and turning into a file kept on this phone, for the field trial. Nothing is sent. Walk in the open for a while, then stop and share the file. It stops by itself after 60 minutes."),
        "wrWake": tr("Complete recording: keeps the processor awake. Uses more battery."),
        "wrStart": tr("Start recording"),
        "wrAgain": tr("Record again"),
        "wrStop": tr("Stop"),
        "wrShare": tr("Share the file"),
        "wrDel": tr("Delete the file"),
        "wrDelSure": tr("Press again to delete"),
        "wrLive": tr("Recording {t} · {f} GPS fixes · {s} steps · {k}"),
        "wrKept": tr("Saved on this phone: {k}"),
        "wrStopped": tr("The recording stopped."),
        "wrDeleted": tr("The file was deleted."),
        "wrDelFail": tr("The file could not be deleted while recording."),
        "wrShareFail": tr("There is nothing to share yet."),
        "wrErrOther": tr("The recording did not start."),
        "wrErr_location": tr("Allow the location to start the recording."),
        "wrErr_notify": tr("Allow notifications to start the recording."),
        "wrErr_steps": tr("Allow physical activity to start the recording."),
        "wrErr_sensors": tr("This phone has no step sensor."),
        "wrErr_shift": tr("Stop the shift first. A recording cannot run during a shift."),
        "wrErr_gps": tr("The GPS could not be started. Switch the location on."),
        "wrErr_busy": tr("A recording is already running."),
        "wrErr_fgs": tr("The system did not allow the recording to run in the background."),
        "wrWhy_user": tr("The recording was stopped."),
        "wrWhy_time": tr("The recording stopped by itself after 60 minutes."),
        "wrWhy_size": tr("The recording stopped by itself because the file reached its size limit."),
        "wrWhy_shift": tr("The recording stopped because a shift started."),
        "wrWhy_io": tr("The recording stopped because the file could not be written."),
    }
