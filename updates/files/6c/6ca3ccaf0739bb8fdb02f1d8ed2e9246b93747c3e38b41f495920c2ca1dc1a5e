"""Phone page module: GPS position averaging (off / opt / auto / req)."""

CSS = (
    "#avgSheet{z-index:12}"
    ".avgPanel{display:flex;flex-direction:column;gap:8px}"
    ".avgTitle{font-weight:700;font-size:16px;padding:2px 6px;line-height:1.4}"
    ".avgLive{font-size:14px;color:var(--dim);padding:0 6px;font-variant-numeric:tabular-nums}"
    ".avgMoved{font-size:14px;font-weight:600;color:var(--fair);padding:8px 12px;border-radius:12px;"
    "background:var(--bg);border:1px solid var(--fair);margin:0 4px}"
    ".avgReady{font-size:14px;font-weight:700;color:var(--good);padding:0 6px}"
    "#avgPlot{display:block;width:180px;height:180px;margin:4px auto;border-radius:16px;"
    "background:var(--bg);border:1px solid var(--line)}"
    "#avgReqBar{margin:0 6px}"
    "#avgSheet .panel button#avgTakeBtn{justify-content:center;background:var(--accent);color:var(--ink);"
    "font-weight:700;border-radius:16px;padding:15px}"
    "#avgSheet .panel button#avgAnywayBtn{justify-content:center;border:1px solid var(--accent);"
    "color:var(--accent);font-weight:600;border-radius:14px;padding:12px}"
    "#avgSheet .panel button#avgCancelBtn{justify-content:center;color:var(--dim);font-size:15px;padding:10px}"
)

HTML = (
    '<div class="sheet hide" id="avgSheet"><div class="panel avgPanel"><div class="grab"></div>'
    '<div class="avgTitle" id="avgTitle"></div>'
    '<div class="avgLive" id="avgLive" aria-live="polite"></div>'
    '<div class="meter" id="avgReqBar"><i id="avgReqFill"></i></div>'
    '<div class="avgMoved hide" id="avgMoved" aria-live="assertive"></div>'
    '<div class="avgReady hide" id="avgReady"></div>'
    '<canvas id="avgPlot" width="180" height="180"></canvas>'
    '<button class="primary hide" id="avgTakeBtn" type="button"></button>'
    '<button class="ghost" id="avgAnywayBtn" type="button"></button>'
    '<button type="button" id="avgCancelBtn"></button>'
    '</div></div>'
)

JS = r"""/* ---- Feature 2: GPS position averaging (off / opt / auto / req) ---- */
const AVG_BUF_MS=30000,AVG_MAX_SPEED=0.7,AVG_AUTO_MIN_N=5,AVG_AUTO_MIN_S=5;
const AVG_MODES=['off','opt','auto','req'];
let avg=null,avgFix=null,avgBuf=[],avgReq=null,avgReqResult=null,avgPendingAuto=null,avgAutoToast=null,avgAutoToastAt=0;

function avgRound(v,d){const k=10**d;return Math.round(v*k)/k}
function avgMedian(a){
 if(!a.length)return 0;
 const s=a.slice().sort((x,y)=>x-y),m=s.length>>1;
 return s.length%2?s[m]:(s[m-1]+s[m])/2;
}
function avgNormFix(p){
 if(!p||typeof p!=='object')return null;
 const c=p.coords||p;
 const lat=c.latitude!=null?+c.latitude:+c.lat;
 const lon=c.longitude!=null?+c.longitude:+c.lon;
 const acc=c.accuracy!=null?+c.accuracy:+c.acc;
 if(!isFinite(lat)||!isFinite(lon)||!isFinite(acc)||acc<0)return null;
 const altRaw=c.altitude!=null?c.altitude:c.alt;
 const alt=(altRaw!=null&&altRaw!==''&&isFinite(+altRaw))?+altRaw:null;
 const spdRaw=c.speed!=null?c.speed:c.spd;
 const speed=(spdRaw!=null&&spdRaw!==''&&isFinite(+spdRaw)&&+spdRaw>=0)?+spdRaw:null;
 const tRaw=p.timestamp!=null?p.timestamp:p.t;
 const t=(typeof tRaw==='number'&&isFinite(tRaw)&&tRaw>0)?tRaw:null;
 return {lat:lat,lon:lon,alt:alt,acc:acc,speed:speed,t:t};
}
function avgWMean(pts){
 let w=0,x=0,y=0,wz=0,z=0;
 for(const p of pts){
  const a=Math.max(p.acc,0.1),k=1/(a*a);
  w+=k;x+=k*p.lon;y+=k*p.lat;
  if(p.alt!=null&&isFinite(p.alt)){wz+=k;z+=k*p.alt}
 }
 return {lat:y/w,lon:x/w,alt:wz>0?z/wz:null};
}
function avgConfig(nodeGps,schemaGps,guideGps){
 const sources=arguments.length>0?[nodeGps,schemaGps,guideGps]:[
  (typeof CAPSHEET!=='undefined'&&CAPSHEET&&CAPSHEET.node&&CAPSHEET.node.gps)||null,
  (typeof capSchema==='function'&&capSchema()&&capSchema().gps)||null,
  (typeof GUIDE==='object'&&GUIDE&&GUIDE.opt&&GUIDE.opt.gps)||null
 ];
 const out={avg:'opt',n:10,t:20,sd:null,acc:null};
 const pickVal=(k,ok)=>{
  for(const s of sources){
   if(s&&typeof s==='object'&&s[k]!=null&&ok(s[k]))return s[k];
  }
  return undefined;
 };
 const m=pickVal('avg',v=>typeof v==='string'&&AVG_MODES.includes(v));
 if(m!==undefined)out.avg=m;
 const n=pickVal('n',v=>typeof v==='number'&&isFinite(v)&&v>=3&&v<=60);
 if(n!==undefined)out.n=Math.round(n);
 const t=pickVal('t',v=>typeof v==='number'&&isFinite(v)&&v>=5&&v<=120);
 if(t!==undefined)out.t=Math.round(t);
 const sd=pickVal('sd',v=>typeof v==='number'&&isFinite(v)&&v>0&&v<=1000);
 if(sd!==undefined)out.sd=sd;
 const acc=pickVal('acc',v=>typeof v==='number'&&isFinite(v)&&v>0&&v<=10000);
 if(acc!==undefined)out.acc=acc;
 return out;
}
function average(pts,opt){
 if(!Array.isArray(pts)||!pts.length)return null;
 const valid=[];
 for(const item of pts){const np=avgNormFix(item);if(np)valid.push(np)}
 const raw=valid.length;
 if(!raw)return null;
 const maxAcc=(opt&&opt.acc!=null&&isFinite(+opt.acc)&&+opt.acc>0)?+opt.acc:null;
 let use=valid.filter(p=>{
  if(p.speed!=null&&p.speed>AVG_MAX_SPEED)return false;
  if(maxAcc!=null&&p.acc>maxAcc)return false;
  return true;
 });
 if(!use.length)return null;
 if(use.length>=3){
  const mLat=avgMedian(use.map(p=>p.lat)),mLon=avgMedian(use.map(p=>p.lon));
  const medPt={lat:mLat,lon:mLon};
  const kept=use.filter(p=>meters(medPt,p)<=2*p.acc);
  if(!kept.length)return null;
  use=kept;
 }
 for(let pass=0;pass<2&&use.length>=3;pass++){
  const mLat=avgMedian(use.map(p=>p.lat)),mLon=avgMedian(use.map(p=>p.lon));
  const P=proj(mLat,mLon),d=use.map(p=>Math.hypot(...P(p.lon,p.lat)));
  const medD=avgMedian(d),mad=avgMedian(d.map(v=>Math.abs(v-medD)));
  const lim=medD+Math.max(3*1.4826*mad,0.5);
  const kept=use.filter((p,i)=>d[i]<=lim);
  if(kept.length>=2&&kept.length<use.length)use=kept;
  else break;
 }
 const m=avgWMean(use);
 const Pm=proj(m.lat,m.lon);
 let sumSq=0,best=Infinity,minT=Infinity,maxT=-Infinity,tCnt=0;
 for(const p of use){
  const v=Pm(p.lon,p.lat);
  sumSq+=v[0]*v[0]+v[1]*v[1];
  if(p.acc<best)best=p.acc;
  if(p.t!=null){if(p.t<minT)minT=p.t;if(p.t>maxT)maxT=p.t;tCnt++}
 }
 const sd=Math.sqrt(sumSq/use.length);
 const dur=tCnt>=2?Math.max(0,(maxT-minT)/1000):0;
 const out={lat:m.lat,lon:m.lon,alt:m.alt,n:use.length,sd:sd,best:best,dur:dur,raw:raw};
 /* the honest estimate (r68, r95, ne, rej, drift): added next to the numbers above, which are unchanged */
 if(typeof gqEstimate==='function'){const g=gqEstimate(out,use,raw);if(g)Object.assign(out,g)}
 return out;
}
function avgStillCluster(cfg){
 if(avgBuf.length<AVG_AUTO_MIN_N)return null;
 const last=avgBuf[avgBuf.length-1];
 if(last.t>1e12&&Date.now()-last.t>AVG_BUF_MS)return null;
 if(last.speed!=null&&last.speed>AVG_MAX_SPEED)return null;
 if(cfg&&cfg.acc!=null&&last.acc>cfg.acc)return null;
 const rev=[last];
 for(let i=avgBuf.length-2;i>=0;i--){
  const pt=avgBuf[i];
  if(last.t-pt.t>AVG_BUF_MS)break;
  if(pt.speed!=null&&pt.speed>AVG_MAX_SPEED)break;
  if(cfg&&cfg.acc!=null&&pt.acc>cfg.acc)continue;
  const cm=avgWMean(rev);
  if(meters(cm,pt)>Math.max(3,2*Math.max(pt.acc,last.acc)))break;
  rev.push(pt);
 }
 if(rev.length<AVG_AUTO_MIN_N)return null;
 const cluster=rev.reverse();
 if((cluster[cluster.length-1].t-cluster[0].t)<AVG_AUTO_MIN_S*1000)return null;
 const r=average(cluster,cfg);
 if(!r||r.n<AVG_AUTO_MIN_N||r.dur<AVG_AUTO_MIN_S)return null;
 return r;
}
function drawAvgPlot(pts,res,cfg){
 const cv=$('avgPlot');if(!cv)return;
 const W=cv.clientWidth||180,H=cv.clientHeight||180,dpr=window.devicePixelRatio||1;
 if(cv.width!==Math.round(W*dpr)||cv.height!==Math.round(H*dpr)){cv.width=Math.round(W*dpr);cv.height=Math.round(H*dpr)}
 const g=cv.getContext('2d');if(!g)return;
 const css=getComputedStyle(document.documentElement),col=n=>css.getPropertyValue(n).trim()||'#888';
 g.setTransform(dpr,0,0,dpr,0,0);g.clearRect(0,0,W,H);
 const cx=W/2,cy=H/2,rad=Math.min(W,H)*0.42;
 g.strokeStyle=col('--line');g.lineWidth=1;
 g.beginPath();g.moveTo(cx,10);g.lineTo(cx,H-10);g.moveTo(10,cy);g.lineTo(W-10,cy);g.stroke();
 g.beginPath();g.arc(cx,cy,rad,0,Math.PI*2);g.stroke();
 if(!pts||!pts.length)return;
 const c0=res||{lat:pts[pts.length-1].lat,lon:pts[pts.length-1].lon};
 const P=proj(c0.lat,c0.lon),xy=pts.map(p=>P(p.lon,p.lat));
 let maxD=1;
 for(const [x,y] of xy){const d=Math.hypot(x,y);if(d>maxD)maxD=d}
 const span=Math.max(1,maxD*1.25,res?res.sd*2.2:1,(cfg&&cfg.sd)?cfg.sd*1.5:0);
 const k=rad/span;
 if(cfg&&cfg.sd){
  g.save();g.setLineDash([4,4]);g.strokeStyle=col('--good');g.lineWidth=1.5;
  g.beginPath();g.arc(cx,cy,Math.min(rad,cfg.sd*k),0,Math.PI*2);g.stroke();g.restore();
 }
 if(res&&res.sd>0){
  g.save();g.globalAlpha=0.35;g.strokeStyle=col('--accent');g.lineWidth=2;
  g.beginPath();g.arc(cx,cy,Math.min(rad,res.sd*k),0,Math.PI*2);g.stroke();g.restore();
 }
 for(let i=0;i<xy.length;i++){
  const sx=cx+xy[i][0]*k,sy=cy-xy[i][1]*k,isLast=i===xy.length-1;
  g.fillStyle=isLast?'#2B7FFF':col('--accent');
  g.globalAlpha=isLast?1:0.65;
  g.beginPath();g.arc(sx,sy,isLast?4:3,0,Math.PI*2);g.fill();
 }
 g.globalAlpha=1;
 g.fillStyle=(avgReq&&avgReq.ready)?col('--good'):col('--text');
 g.beginPath();g.arc(cx,cy,4.5,0,Math.PI*2);g.fill();
 g.fillStyle=col('--dim');g.font='11px system-ui,sans-serif';g.direction='ltr';g.textAlign='right';   /* explicit: 'end' follows the page direction and ran off the canvas in Arabic */
 g.fillText('± '+span.toFixed(1)+' m',W-8,H-6);
}
function avgReqRender(){
 if(!avgReq)return;
 const r=avgReq.res,cfg=avgReq.cfg;
 if($('avgTitle'))$('avgTitle').textContent=T.avgReqTitle||'This item needs an averaged position: keep the phone still';
 const n=r?r.n:0,s=r?r.sd.toFixed(1):'—',b=r?r.best.toFixed(1):'—';
 const t=r?Math.round(r.dur):Math.max(0,Math.floor((Date.now()-avgReq.t0)/1000));
 if($('avgLive'))$('avgLive').textContent=(T.avgLive||'{n} readings - spread ± {s} m - best ± {b} m - {t} s')
  .replace('{n}',n).replace('{s}',s).replace('{b}',b).replace('{t}',t);
 const fill=$('avgReqFill');
 if(fill){
  const pN=Math.min(1,n/Math.max(1,cfg.n)),pT=Math.min(1,(r?r.dur:0)/Math.max(1,cfg.t));
  const f=avgReq.ready?1:Math.min(pN,pT);
  fill.style.width=Math.max(4,Math.round(f*100))+'%';
  fill.className=avgReq.ready?'good':'';
 }
 const mv=$('avgMoved');
 if(mv){
  const showMv=!!(avgReq.movedAt&&!avgReq.ready&&(Date.now()-avgReq.movedAt<8000||avgReq.pts.length<=1));
  mv.textContent=showMv?(T.avgMoved||'The phone moved - averaging restarted'):'';
  mv.classList.toggle('hide',!showMv);
 }
 if($('avgReady')){
  $('avgReady').textContent=T.avgReady||'Averaged position ready';
  $('avgReady').classList.toggle('hide',!avgReq.ready);
 }
 if($('avgTakeBtn')){
  $('avgTakeBtn').textContent=T.avgTake||'Take photo';
  $('avgTakeBtn').classList.toggle('hide',!avgReq.ready);
 }
 if($('avgAnywayBtn')){
  $('avgAnywayBtn').textContent=T.avgAnyway||'Take the photo now anyway';
  $('avgAnywayBtn').disabled=false;
 }
 if($('avgCancelBtn'))$('avgCancelBtn').textContent=T.handCancel||'Cancel';
 drawAvgPlot(avgReq.pts,r,cfg);
 if(typeof gqRenderAvg==='function')gqRenderAvg();
}
function avgReqClose(){
 avgReq=null;
 if($('avgSheet'))$('avgSheet').classList.add('hide');
 if(typeof gqRenderAvg==='function')gqRenderAvg();
}
function avgReqProceed(ok){
 if(!avgReq||avgReq.done)return;
 avgReq.done=true;
 const cb=avgReq.cb;
 const r=avgReq.res||(avgReq.pts.length?average(avgReq.pts,avgReq.cfg):null);
 avgReqResult={r:r,avg_m:'r',avg_ok:!!ok,at:Date.now()};
 avgReqClose();
 cb();
}
function avgReqOnFix(pt){
 if(!avgReq||avgReq.done)return;
 if(avgReq.pts.length>=1){
  const cm=avgReq.res||avgWMean(avgReq.pts);
  if(meters(cm,pt)>Math.max(3,2*pt.acc)){
   avgReq.pts=(pt.speed!=null&&pt.speed>AVG_MAX_SPEED)?[]:[pt];
   avgReq.t0=Date.now();avgReq.res=null;avgReq.ready=false;avgReq.movedAt=Date.now();
   if(typeof gqNoteMoved==='function')gqNoteMoved();
   if(navigator.vibrate)navigator.vibrate([40,60,40]);
   avgReqRender();return;
  }
 }
 avgReq.pts.push(pt);
 const r=average(avgReq.pts,avgReq.cfg),cfg=avgReq.cfg;
 avgReq.res=r;
 const wasReady=avgReq.ready;
 avgReq.ready=!!(r&&r.n>=cfg.n&&r.dur>=cfg.t&&(cfg.sd==null||r.sd<=cfg.sd));
 if(avgReq.ready&&!wasReady&&navigator.vibrate)navigator.vibrate([30,50,30]);
 avgReqRender();
}
/* src 'app': a GNSS-only fix from Biruni's app; while those arrive the browser's own fixes are not mixed in */
function avgOnFix(pos,src){
 if(src!=='app'&&typeof gqNativeLive==='function'&&gqNativeLive())return;
 const pt=avgNormFix(pos);if(!pt)return;
 const hadT=pt.t!=null;
 if(pt.t==null)pt.t=Date.now();
 const prev=avgBuf[avgBuf.length-1];
 /* the very same reading delivered twice (same time, place and accuracy) counts once */
 if(hadT&&prev&&prev.t===pt.t&&prev.lat===pt.lat&&prev.lon===pt.lon&&prev.acc===pt.acc)return;
 /* a reading taken while the phone moves (its own sensors say so) is dropped */
 if(typeof gqMoving==='function'&&gqMoving()){if(typeof gqNoteMoved==='function')gqNoteMoved();return}
 avgBuf.push(pt);
 const cut=pt.t-AVG_BUF_MS;
 avgBuf=avgBuf.filter(x=>x.t>=cut&&x.t<=pt.t+5000);
 if(avg){
  if(avg.pts.length>=1){
   const cm=avgWMean(avg.pts);
   if(meters(cm,pt)>Math.max(3,2*pt.acc)){
    avg.pts=(pt.speed!=null&&pt.speed>AVG_MAX_SPEED)?[]:[pt];
    avg.t0=Date.now();avg.movedAt=Date.now();
    if(typeof gqNoteMoved==='function')gqNoteMoved();
    if($('avgInfo'))$('avgInfo').textContent=T.avgMoved||'The phone moved - averaging restarted';
    if(navigator.vibrate)navigator.vibrate([40,60,40]);
    tickAvg();return;
   }
  }
  avg.pts.push(pt);tickAvg();
 }
 if(avgReq)avgReqOnFix(pt);
}
function avgSyncUi(){
 const cfg=avgConfig(),isOff=cfg.avg==='off',btn=$('avgBtn');
 if(btn){
  btn.classList.toggle('hide',isOff);
  if(btn.parentNode)btn.parentNode.classList.toggle('hide',isOff);
  if(isOff){
   if(avg){avg=null;if($('avgBar'))$('avgBar').classList.add('hide');btn.classList.remove('on')}
   avgFix=null;if($('avgInfo'))$('avgInfo').textContent='';
  }else if(!avg){
   btn.textContent=(T.avg||'Average here ({t} s)').replace('{t}',cfg.t);
  }
 }
 if(avgReq)avgReqRender();
}
function tickAvg(){
 if(avg){
  const cfg=avg.cfg||avgConfig(),durMs=Math.max(5,cfg.t)*1000;
  const n=avg.pts.length,f=Math.min(1,(Date.now()-avg.t0)/durMs);
  if($('avgFill'))$('avgFill').style.width=Math.max(4,f*100)+'%';
  if($('avgInfo')&&(!avg.movedAt||Date.now()-avg.movedAt>=2500||n>=2)){
   $('avgInfo').textContent=(T.averaging||'Averaging… {n} readings - keep the phone still').replace('{n}',n);
  }
  if(f>=1&&n>=3){
   const r=average(avg.pts,cfg);
   if(r&&r.n>=3){
    avg=null;if($('avgBar'))$('avgBar').classList.add('hide');if($('avgBtn'))$('avgBtn').classList.remove('on');
    avgSyncUi();
    avgFix={lat:r.lat,lon:r.lon,acc:r.best,alt:r.alt!=null?r.alt:(fix&&fix.alt),heading:fix&&fix.heading,
     t:Date.now(),n:r.n,sd:r.sd,best:r.best,dur:r.dur,raw:r.raw,avg_m:'m',avg_ok:true,
     r68:r.r68,r95:r.r95,ne:r.ne,rej:r.rej,drift:r.drift};
    if($('avgInfo'))$('avgInfo').textContent=(r.r68!=null&&T.averagedEst)?T.averagedEst.replace('{n}',r.n)   /* one headline error number: the spread stays out of the card */
     :(T.averaged||'Averaged from {n} readings, spread ± {s} m - used for the next photo').replace('{n}',r.n).replace('{s}','\u2066'+r.sd.toFixed(1)+'\u2069');
    if(navigator.vibrate)navigator.vibrate([30,50,30]);
   }
  }
 }
 if(avgReq)avgReqRender();
}
function toggleAvg(){
 const cfg=avgConfig();
 if(cfg.avg==='off')return;
 if(avg){avg=null;if($('avgBar'))$('avgBar').classList.add('hide');if($('avgBtn'))$('avgBtn').classList.remove('on');
  avgSyncUi();if($('avgInfo'))$('avgInfo').textContent='';return}
 avg={pts:[],t0:Date.now(),cfg:cfg,movedAt:0};avgFix=null;
 if(typeof gqTick==='function')gqTick();
 if($('avgBar'))$('avgBar').classList.remove('hide');
 if($('avgBtn')){$('avgBtn').classList.add('on');$('avgBtn').textContent=T.stop||'Stop'}
 tickAvg();
}
setInterval(tickAvg,500);
/* a required-averaging result belongs to the next photo only, and only for a short time */
function avgReqFresh(){return !!avgReqResult&&Date.now()-avgReqResult.at<60000}
function avgGate(cb){
 if(typeof cb!=='function')return;
 avgReqResult=null;
 if(room&&indoorFix){cb();return}
 const cfg=avgConfig();
 if(cfg.avg==='off'||cfg.avg==='opt'){avgPendingAuto=null;cb();return}
 if(cfg.avg==='auto'){
  const r=avgStillCluster(cfg);
  avgPendingAuto=r?{r:r,at:Date.now()}:null;
  cb();return;
 }
 avgPendingAuto=null;avgReqResult=null;
 avgReq={cb:cb,cfg:cfg,pts:[],t0:Date.now(),res:null,ready:false,done:false,movedAt:0};
 if($('avgSheet'))$('avgSheet').classList.remove('hide');
 avgReqRender();
 if(typeof gqTick==='function')gqTick();    /* inside the app: the receiver's full tracking starts now */
}
function avgMeta(p){
 if((room&&indoorFix)||(p&&p.unit))return null;
 if(avgReqResult&&!avgReqFresh())avgReqResult=null;
 if(avgReqResult){
  const rr=avgReqResult;avgReqResult=null;
  const am={avg_m:'r',avg_ok:!!rr.avg_ok};
  if(typeof gqSetEst==='function')gqSetEst(rr.r);
  if(rr.r){
   am.lat=rr.r.lat;am.lon=rr.r.lon;am.acc=rr.r.best;
   if(rr.r.alt!=null)am.alt=rr.r.alt;
   am.avg_n=rr.r.n;am.avg_sd=avgRound(rr.r.sd,2);am.avg_best=avgRound(rr.r.best,2);
   am.avg_dur=avgRound(rr.r.dur,1);am.avg_raw=Math.trunc(rr.r.raw);
  }
  return am;
 }
 const cfg=avgConfig();
 if(cfg.avg==='off')return null;
 if(p&&p.avg_m==='m'){
  if(typeof gqSetEst==='function')gqSetEst(p);
  if(avgFix===p){avgFix=null;if($('avgInfo'))$('avgInfo').textContent=''}
  return {avg_n:p.n,avg_sd:avgRound(p.sd,2),avg_best:avgRound(p.best,2),
   avg_dur:avgRound(p.dur,1),avg_raw:Math.trunc(p.raw),avg_m:'m',avg_ok:p.avg_ok!==false};
 }
 if(cfg.avg==='auto'){
  let r=null;
  if(typeof pending!=='undefined'&&pending&&p===pending.fix&&avgPendingAuto&&Date.now()-avgPendingAuto.at<60000){
   r=avgPendingAuto.r;
  }else{
   r=avgStillCluster(cfg);
  }
  avgPendingAuto=null;
  if(!r)return null;
  if(typeof gqSetEst==='function')gqSetEst(r);
  const am={lat:r.lat,lon:r.lon,acc:r.best,avg_n:r.n,avg_sd:avgRound(r.sd,2),
   avg_best:avgRound(r.best,2),avg_dur:avgRound(r.dur,1),avg_raw:Math.trunc(r.raw),avg_m:'a',avg_ok:true};
  if(r.alt!=null)am.alt=r.alt;
  const msg=(T.avgAutoToast||'Position averaged automatically ({n} readings)').replace('{n}',r.n);
  avgAutoToast=msg;avgAutoToastAt=Date.now();
  if(typeof toast==='function')toast(msg);
  return am;
 }
 return null;
}
/* the averaged position is used when it is recent and the phone has not moved away from it */
function shotFix(){
 if(room&&indoorFix)return indoorFix;
 if(avgReqResult&&avgReqResult.r&&avgReqFresh()){
  const r=avgReqResult.r;
  return {lat:r.lat,lon:r.lon,acc:r.best,alt:r.alt!=null?r.alt:(fix&&fix.alt),heading:fix&&fix.heading,
   t:Date.now(),n:r.n,sd:r.sd};
 }
 if(avgConfig().avg!=='off'&&avgFix&&fix&&Date.now()-avgFix.t<120000&&meters(avgFix,fix)<Math.max(15,2*(fix.acc||0))){
  return avgFix;
 }
 if(fix)return fix;
 if(typeof capFallbackFix==='function')return capFallbackFix();
 return null;
}
if($('avgTakeBtn'))$('avgTakeBtn').onclick=()=>{if(avgReq&&avgReq.ready)avgReqProceed(true)};
if($('avgAnywayBtn'))$('avgAnywayBtn').onclick=()=>avgReqProceed(false);
if($('avgCancelBtn'))$('avgCancelBtn').onclick=avgReqClose;
if($('avgSheet'))$('avgSheet').onclick=e=>{if(e.target===$('avgSheet'))avgReqClose()};
if(typeof label==='function'){const _avgOrigLabel=label;label=function(){const r=_avgOrigLabel.apply(this,arguments);avgSyncUi();return r}}
if(typeof setGuide==='function'){const _avgOrigGuide=setGuide;setGuide=function(){const r=_avgOrigGuide.apply(this,arguments);avgSyncUi();return r}}
if(typeof capSelectJob==='function'){const _avgOrigCapSel=capSelectJob;capSelectJob=function(){const r=_avgOrigCapSel.apply(this,arguments);avgSyncUi();return r}}
if(typeof capOpen==='function'){const _avgOrigCapOpen=capOpen;capOpen=function(){const r=_avgOrigCapOpen.apply(this,arguments);avgSyncUi();return r}}
if(typeof capCloseSheet==='function'){const _avgOrigCapClose=capCloseSheet;capCloseSheet=function(){const r=_avgOrigCapClose.apply(this,arguments);avgSyncUi();return r}}
if(typeof toast==='function'){const _avgOrigToast=toast;toast=function(s){
 if(avgAutoToast&&s===T.kept&&Date.now()-avgAutoToastAt<3000){const m=avgAutoToast;avgAutoToast=null;return _avgOrigToast.call(this,m)}
 return _avgOrigToast.apply(this,arguments);
}}
window.average=average;
window.avgConfig=avgConfig;"""


def texts(tr):
    return {
        "avg": tr("Average here ({t} s)"),
        "stop": tr("Stop"),
        "averaging": tr("Averaging… {n} readings - keep the phone still"),
        "averaged": tr("Averaged from {n} readings, spread ± {s} m - used for the next photo"),
        "averagedEst": tr("Averaged from {n} readings - used for the next photo"),
        "avgLive": tr("{n} readings - spread ± {s} m - best ± {b} m - {t} s"),
        "avgReqTitle": tr("This item needs an averaged position: keep the phone still"),
        "avgMoved": tr("The phone moved - averaging restarted"),
        "avgAnyway": tr("Take the photo now anyway"),
        "avgAutoToast": tr("Position averaged automatically ({n} readings)"),
        "avgTake": tr("Take photo"),
        "avgReady": tr("Averaged position ready"),
    }
