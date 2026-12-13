"""Phone page module: GPS position averaging."""

CSS = ""

HTML = ""

JS = r"""/* the averaged position: many readings while the phone stays still, odd ones left out */
const AVG_MS=20000;let avg=null,avgFix=null;
function average(pts){const accs=pts.map(p=>p.acc).sort((a,b)=>a-b),med=accs[accs.length>>1];
 let use=pts.filter(p=>p.acc<=2*med);
 const mean=a=>{let w=0,x=0,y=0;a.forEach(p=>{const k=1/Math.max(p.acc,1)**2;w+=k;x+=k*p.lon;y+=k*p.lat});return {lon:x/w,lat:y/w}};
 let m=mean(use);const P=proj(m.lat,m.lon),d=use.map(p=>Math.hypot(...P(p.lon,p.lat)));
 const rms=Math.sqrt(d.reduce((s,v)=>s+v*v,0)/d.length)||0,kept=use.filter((p,i)=>d[i]<=Math.max(2.5*rms,.5));
 if(kept.length>=3){use=kept;m=mean(use)}
 const P2=proj(m.lat,m.lon),sd=Math.sqrt(use.reduce((s,p)=>{const v=P2(p.lon,p.lat);return s+v[0]*v[0]+v[1]*v[1]},0)/use.length);
 const ua=use.map(p=>p.acc).sort((a,b)=>a-b);
 return {lat:m.lat,lon:m.lon,n:use.length,sd:sd,acc:ua[ua.length>>1]}}
function tickAvg(){if(!avg)return;const n=avg.pts.length,f=Math.min(1,(Date.now()-avg.t0)/AVG_MS);
 $('avgFill').style.width=Math.max(4,f*100)+'%';$('avgInfo').textContent=T.averaging.replace('{n}',n);
 if(f>=1&&n>=3){const r=average(avg.pts);avg=null;$('avgBar').classList.add('hide');$('avgBtn').classList.remove('on');
  $('avgBtn').textContent=T.avg;avgFix={lat:r.lat,lon:r.lon,acc:r.acc,alt:fix&&fix.alt,heading:fix&&fix.heading,
   t:Date.now(),n:r.n,sd:r.sd};$('avgInfo').textContent=T.averaged.replace('{n}',r.n).replace('{s}','\u2066'+r.sd.toFixed(1)+'\u2069');
  if(navigator.vibrate)navigator.vibrate([30,50,30])}}
function toggleAvg(){if(avg){avg=null;$('avgBar').classList.add('hide');$('avgBtn').classList.remove('on');
  $('avgBtn').textContent=T.avg;$('avgInfo').textContent='';return}
 avg={pts:[],t0:Date.now()};avgFix=null;$('avgBar').classList.remove('hide');$('avgBtn').classList.add('on');
 $('avgBtn').textContent=T.stop;tickAvg()}
setInterval(tickAvg,500);
/* the averaged position is used when it is recent and the phone has not moved away from it */
function shotFix(){if(room&&indoorFix)return indoorFix;if(avgFix&&fix&&Date.now()-avgFix.t<120000&&meters(avgFix,fix)<Math.max(15,2*(fix.acc||0))){
  const a=avgFix;avgFix=null;$('avgInfo').textContent='';return a}if(fix)return fix;
 if(typeof capFallbackFix==='function')return capFallbackFix();return null}"""


def texts(tr):
    return {
        "avg": tr("Average here (20 s)"),
        "stop": tr("Stop"),
        "averaging": tr("Averaging… {n} readings - keep the phone still"),
        "averaged": tr("Averaged from {n} readings, spread ± {s} m - used for the next photo"),
    }
