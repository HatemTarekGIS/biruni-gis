"use strict";
const $ = s => document.querySelector(s), all = s => [...document.querySelectorAll(s)];
const D = JSON.parse($("#data").textContent), M = D.meta, files = D.files, F = D.features;
const index = rows => Object.fromEntries(rows.map(x => [x.id,x]));
const features = index(F), tabs = index(D.tabs), groups = index(D.groups), targets = index(D.targets);
const views = {dial:"الإسطرلاب", list:"الفهرس", flow:"تدفّق البيانات", rebuild:"إعادة البناء", sizes:"أحجام الوحدات", gaps:"الفجوات"};
const esc = s => String(s ?? "").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
const en = s => '<bdi dir="ltr">'+esc(s)+'</bdi>';
const ar = s => String(s || "").split(/([A-Za-z][A-Za-z0-9_.:/+-]*(?: [A-Za-z][A-Za-z0-9_.:/+-]*)*)/g)
    .map((v,i)=>i%2?en(v):esc(v)).join("");
const path = i => files[i].path, short = i => path(i).replace("app/plugins/biruni/","");
const unique = a => [...new Set(a)], sum = a => a.reduce((x,y)=>x+y,0);
const strong = f => f.tests.some(t => t.how!=="name");
const homeLines = f => sum(f.files.home.map(i=>files[i].lines||0));
const fmt = n => n.toLocaleString("en-US");
const fold = s => Array.from(s,c=>c in D.fold ? D.fold[c]||"" : c).join("").toLowerCase().normalize("NFKD")
    .replace(/\p{M}/gu,"").replace(/[^\p{L}\p{N}]+/gu," ").trim();
const link = (k,id,text,cls="") => '<a class="'+cls+'" href="#'+k+'='+encodeURIComponent(id)+'">'+text+'</a>';
const button = (key,value,text,cls="") => '<button class="'+cls+'" data-'+key+'="'+esc(value)+'">'+text+'</button>';
const icon = (f,size=22) => f.icon ? '<svg width="'+size+'" height="'+size+'"><use href="#i-'+f.icon+'"/></svg>' : '<span class="diamond">◇</span>';
const heading = (title,n="") => '<h2>'+ar(title)+'<small>'+n+'</small></h2>';
const chip = text => '<span class="chip">'+text+'</span>';
const row = f => link("f",f.id,icon(f)+'<span>'+ar(f.ar)+'</span><small>'+en(f.id)+'</small>',"row");
const fileRow = i => '<div class="file">'+en(short(i))+'<small>'+fmt(files[i].lines||0).replace(/^0$/,"—")+'</small></div>';
const fileList = ids => ids.map(fileRow).join("");
const detail = (label,body,open=false) => '<details '+(open?"open":"")+'><summary>'+label+'</summary>'+body+'</details>';
const copy = text => button("copy",text,"نسخ","copy");
const command = text => '<div class="cmd">'+en(text)+copy(text)+'</div>';
const ref = r => r ? en(path(r.f)+":"+r.line+(r.name?"   "+r.name:"")) : "";
const panel = $("aside"), plot = $("#plot"), legend = $("#legend"), query = $("#query");
let view="dial", focusTab="", focusGroup="", selected="", q="", matches=null, workspace="all";
let angle=0, zoom=1, cx=0, cy=0, marks=[], sectors=[], moving=null, dragged=false, keyboard=null;
for(const t of D.tabs){
    t.groups=D.groups.filter(g=>g.tab===t.id);
    t.items=t.groups.flatMap(g=>g.items);
}
for(const f of F){
    f.label=fold(f.ar+" "+f.en+" "+f.id);
    f.alias=fold(Object.values(f.aka).flat().join(" "));
    f.group=D.groups.find(g=>g.items.includes(f.id));
}
function rank(s){
    const key=fold(s), words=key.split(" ");
    const score=f=> [f.ar,f.en,f.id].some(v=>fold(v).startsWith(key))?0:
        words.every(w=>f.label.includes(w))?1:words.every(w=>f.alias.includes(w))?2:3;
    return F.filter(f=>words.every(w=>f.hay.includes(w))).sort((a,b)=>score(a)-score(b));
}
function overview(){
    const max=Math.max(...D.tabs.map(t=>t.items.length));
    return '<div class="eyebrow">دليل المشروع · '+en("v"+M.version)+'</div>'+heading("أقسام البرنامج",D.tabs.length+" قسمًا")+
        '<div class="stats">'+[[F.length,"ميزة"],[D.groups.length,"مجموعة"],[D.tests.length,"اختبارًا"]]
        .map(([n,l])=>'<div><strong>'+n+'</strong>'+l+'</div>').join("")+'</div>'+
        D.tabs.map((t,i)=>link("t",t.id,'<small>'+String(i+1).padStart(2,"0")+'</small><b>'+ar(t.ar)+'</b>'+
            '<i><em style="width:'+100*t.items.length/max+'%"></em></i><span>'+t.items.length+'</span>',"tabrow"+(i>=10?" extra":""))).join("")+
        detail("الأساس المشترك · "+M.hubs.length,fileList(M.hubs))+
        '<p>تظهر مواضع الأزرار المعلنة في الشيفرة. قد يختلف الشريط عند التشغيل.</p>';
}
function plate(t){
    return link("v","dial","العودة إلى الأقسام","back")+heading(t.ar,t.items.length+" موضعًا")+
        t.groups.map(g=>'<section id="group-'+esc(g.id)+'">'+link("g",g.id,ar(g.ar)+" · "+g.items.length,"groupTitle")+
        g.items.map(id=>row(features[id])).join("")+'</section>').join("");
}
function places(f){
    const labels={layer:"طبقة نشطة",vector:"طبقة متجهة",raster:"طبقة نقطية",selection:"معالم محددة",
        editing:"تحرير",saved_project:"مشروع محفوظ",layers_any:"طبقة واحدة على الأقل"};
    let parts=f.places.map(p=>{
        if(p.via==="ribbon"){
            const g=groups[p.group];
            return link("g",p.group,"الشريط ‹ "+ar(tabs[g.tab].ar)+" ‹ "+ar(g.ar)+" · "+(p.size==="L"?"كبير":"صغير"),"chip");
        }
        if(p.via==="dropdown")return link("f",p.parent,"قائمة "+ar(features[p.parent].ar),"chip");
        if(p.via==="menu")return chip("قائمة "+en(short(p.f)));
        if(p.via==="toolbox")return chip("صندوق الأدوات ‹ "+ar(p.ar));
        return chip("البحث فقط");
    });
    if(f.command&&!f.places.some(p=>p.via==="search"))parts.push(chip("البحث"));
    if(f.alg)parts.push(chip(en(f.alg)));
    return parts.join("")+f.needs.map(n=>chip("يتطلب "+(labels[n]||en(n)))).join("")+
        f.hidden_in.map(k=>chip("مخفي في "+ar(M.workspaces[k].ar))).join("");
}
function targetInfo(t){
    return heading(t.ar)+(t.id==="update"?"<p>حدّث رقم الإصدار في "+en("version.py")+" قبل النشر.</p>":"")+
        (t.id==="update"?"<p>استبدل "+en("SITE")+" بمجلد موقع التحديث.</p>":"")+
        (t.id==="map_site"?"<p>استبدل "+en("OUT")+" بمجلد إخراج الموقع.</p>":"")+
        (t.id==="relay"?"<p>يولّد البناء ملف "+en("field_photos/org_relay_worker.js")+".</p>":"")+t.commands.map(command).join("");
}
function promptText(f){
    const r=f.entry||f.def, tests=f.tests;
    return ["لنطوّر ميزة «"+f.ar+"».",[f.id,f.entry?path(r.f)+" : "+r.name:!f.def?path(f.files.home[0]):"",
        f.def?short(f.def.f)+":"+f.def.line:""].filter(Boolean).join("  |  "),
        tests.length?path(D.tests[tests[0].t].f)+(tests.length>1?" (+"+(tests.length-1)+")":""):"",
        f.rebuild.length?"بعد التعديل نعيد بناء "+f.rebuild.map(k=>targets[k].ar).join(" و")+".":"",
        f.strings.ar_json_line?"ملف النصوص\ni18n/ar.json:"+f.strings.ar_json_line:"","المطلوب …"]
        .filter(Boolean).join("\n").replace(/[\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,"");
}
function card(f){
    const d=f.desc, home=f.files.home, deps=f.files.deps, text=promptText(f);
    return link("t",focusTab,"العودة إلى "+ar(tabs[focusTab].ar),"back")+
        '<div class="title">'+icon(f,36)+heading(f.ar)+'</div><div class="sub">'+en(f.en)+" · "+en(f.id)+'</div>'+
        '<p>'+(d.ar?ar(d.ar):d.en?chip("من الشيفرة بالإنجليزية")+" "+en(d.en):"لا يوجد وصف.")+'</p>'+
        (f.kind==="part"?"":heading("طرق الفتح والمتطلبات")+places(f))+
        heading("الشيفرة")+'<div class="refs">'+[ref(f.def),ref(f.entry),f.binding?en(f.binding):""].filter(Boolean).join("<br>")+'</div>'+
        (f.strings.ar_json_line?'<p>النصوص '+en("i18n/ar.json:"+f.strings.ar_json_line)+'</p>':"")+
        (home.length?detail("الملفات الأساسية · "+home.length,fileList(home),home.length<6):"")+
        (deps.length?detail("الاعتماديات · "+deps.length,fileList(deps)):"")+
        (f.files.neighbors.length?detail("ملفات مجاورة · "+f.files.neighbors.length,fileList(f.files.neighbors)):"")+
        (f.refs?.length?detail("مواضع ذكر المعرّف · "+f.refs.length,fileList(f.refs)):"")+
        detail("الاختبارات · "+f.tests.length,f.tests.map(x=>{
            const t=D.tests[x.t];
            return '<div class="test '+(x.how==="name"?"weak":"")+'">'+(x.how==="name"?chip("تشابه الاسم"):"")+
                (t.skipped?chip("مستبعد من التشغيل الجماعي"):"")+command(t.run)+'</div>';
        }).join("")||"لم يُعثر على اختبار مرتبط.")+
        heading("بعد التعديل")+(f.rebuild.map(k=>detail(targets[k].ar,targetInfo(targets[k]))).join("")||"لا يوجد هدف بناء مسجّل.")+
        f.possible.map(k=>chip("محتمل · "+targets[k].ar)).join("")+(f.contract?chip("راجع توافق تطبيق أندرويد"):"")+
        heading("بدء التطوير")+copy(text)+'<div class="prompt">'+text.split("\n").map(s=>/^[a-zA-Z_]/.test(s)?en(s):ar(s)).join("<br>")+'</div>';
}

const rad=Math.PI/180, pt=(a,r)=>[Math.sin(a*rad)*r,-Math.cos(a*rad)*r], norm=a=>(a%360+360)%360;
function arc(a,b,r,R){
    const flag=+(b-a>180);
    return "M"+pt(a,r)+"L"+pt(a,R)+"A"+R+" "+R+" 0 "+flag+" 1 "+pt(b,R)+"L"+pt(b,r)+"A"+r+" "+r+" 0 "+flag+" 0 "+pt(a,r)+"Z";
}
const line=(a,b,cls="")=>'<path class="'+cls+'" d="M'+a+'L'+b+'"/>';
function layout(){
    const active=tabs[focusTab], span=active?Math.min(200,9*active.items.length):0;
    const weight=t=>Math.max(t.items.length,12), total=sum(D.tabs.filter(t=>t!==active).map(weight));
    const widths=D.tabs.map(t=>t===active?span:(360-span-1.2*D.tabs.length)*weight(t)/total);
    const idx=Math.max(0,D.tabs.indexOf(active));
    let a=-widths[idx]/2-sum(widths.slice(0,idx))-idx*1.2;
    marks=[];sectors=[];
    D.tabs.forEach((t,i)=>{
        let b=a+widths[i], step=(b-a-.4*(t.groups.length-1))/t.items.length, start=a;
        sectors.push({a,b,t,id:t.id,level:1});
        for(const g of t.groups){
            const end=start+g.items.length*step;
            sectors.push({a:start,b:end,t,g,id:g.id,level:2});
            for(const id of g.items){
                const f=features[id],p=f.places.find(x=>x.group===g.id);
                marks.push({a:start,b:start+step,mid:start+step/2,t,g,f,p,id,level:3});
                start+=step;
            }
            start=end+.4;
        }
        a=b+1.2;
    });
}
function treeAttrs(x){
    const label=(x.f||x.g||x.t).ar;
    return ' role="treeitem" aria-level="'+x.level+'" aria-label="'+esc(label)+'" tabindex="'+
        (keyboard===x||(!keyboard&&x===sectors[0])?0:-1)+'" data-level="'+x.level+'" data-key="'+esc(x.id)+'"';
}
function markClass(m){
    let f=m.f, cls=f.kind==="part"?"part":f.origin==="engine"?"engine":f.alg?"alg":"own";
    if(matches)cls+=matches.has(f.id)?" hit":" dim";
    else if(selected===f.id)cls+=" hit";
    else if((focusTab&&focusTab!==m.t.id)||(focusGroup&&focusGroup!==m.g.id)||m.p?.hidden_in.includes(workspace))cls+=" dim";
    return cls;
}
function renderDisc(){
    const bands=M.bands.map(x=>x.map(y=>2.5*y));
    let html="";
    for(let i=0;i<360;i+=2)html+=line(pt(i,490),pt(i,i%10?495:502),"tick");
    for(const x of sectors){
        const [r,R]=bands[x.level-1], active=x.id===(x.g?focusGroup:focusTab);
        html+='<path'+treeAttrs(x)+' class="sector l'+x.level+(active?" active":"")+'" d="'+arc(x.a,x.b,r,R)+'"><title>'+
            esc((x.g||x.t).ar)+'</title></path>';
    }
    for(const m of marks){
        const [r,R]=bands[2], end=m.p?.size==="S"?430:R, pad=Math.min(.11,(m.b-m.a)*.13);
        const [x,y]=pt(m.mid,486), [ix,iy]=pt(m.mid,401), n=m.f.tests.length;
        html+='<g'+treeAttrs(m)+' class="mark '+markClass(m)+'"><path class="bar" d="'+arc(m.a+pad,m.b-pad,r,end)+'"/>';
        if(m.f.kind==="part")html+='<path class="gem" d="M'+pt(m.mid,443)+'L'+pt(m.mid+.44,459)+'L'+pt(m.mid,475)+'L'+pt(m.mid-.44,459)+'Z"/>';
        if(n)html+='<circle cx="'+x+'" cy="'+y+'" r="'+(n>5?4:n>1?3:2)+'" class="star '+(strong(m.f)?"":"weak")+'"/>';
        if(focusTab===m.t.id&&m.f.icon)html+='<use href="#i-'+m.f.icon+'" x="'+(ix-10)+'" y="'+(iy-10)+
            '" width="20" height="20" transform="rotate('+(-angle)+' '+ix+' '+iy+')" class="glyph"/>';
        html+='</g>';
    }
    plot.innerHTML='<svg id="dial" viewBox="-700 -560 1400 1120" role="tree" aria-label="قرص أقسام البرنامج">'+
        '<circle r="504" class="rim"/><circle r="511" class="rim"/><g id="disc" transform="rotate('+angle+')">'+html+
        '</g><g id="leaders"></g><path class="pointer" d="M-12 -530H12L0 -504Z"/><g id="rule"></g>'+
        '<circle class="hub" r="'+M.hub*2.5+'"/><circle class="rim" r="107"/></svg><div id="readout"></div>'+
        '<div class="tools">'+button("zoom","+","+")+button("zoom","-","−")+button("zoom","reset","ضبط")+'</div>';
    legend.innerHTML=["شيفرة البيروني","خوارزمية","المحرّك","مكوّن","اختبارات"].map((s,i)=>'<span><i class="k'+i+'"></i>'+s+'</span>').join("");
    position();
}
function position(){
    const svg=$("#dial");if(!svg||view!=="dial")return;
    const half=Math.max(700,Math.min(1060,700*545/plot.clientWidth));
    svg.setAttribute("viewBox",[cx-half/zoom,cy-560/zoom,2*half/zoom,1120/zoom].join(" "));
    $("#disc").setAttribute("transform","rotate("+angle+")");
    for(const el of all(".glyph")){
        el.setAttribute("transform","rotate("+(-angle)+" "+(+el.getAttribute("x")+10)+" "+(+el.getAttribute("y")+10)+")");
    }
    const scale=svg.getScreenCTM().a||.5;
    const pts=sectors.filter(x=>!x.g).map(x=>({x,p:pt((x.a+x.b)/2+angle,512)}));
    let html="";
    for(const side of [-1,1]){
        const items=pts.filter(o=>Math.sign(o.p[0]||1)===side).sort((a,b)=>a.p[1]-b.p[1]);
        const gap=Math.min(1050/Math.max(1,items.length-1),Math.max(36,20/scale));
        let last=-520-gap;
        for(const o of items){o.y=last=Math.max(last+gap,o.p[1]);}
        last=520+gap;
        for(const o of items.reverse()){
            const y=last=Math.min(last-gap,o.y), edge=side*535;
            html+='<g data-tab="'+o.x.id+'" class="leader '+(o.x.id===focusTab?"current":"")+'">'+line(o.p,[edge,y])+
                '<circle r="4" cx="'+o.p[0]+'" cy="'+o.p[1]+'"/><text x="'+side*548+'" y="'+y+
                '" dominant-baseline="central" text-anchor="'+(side>0?"end":"start")+'" style="font-size:'+
                Math.max(21,12.5/scale)+'px">'+esc(o.x.t.ar)+'</text></g>';
        }
    }
    $("#leaders").innerHTML=html;
    const readout=$("#readout"), p=new DOMPoint(0,0).matrixTransform(svg.getScreenCTM()), box=plot.getBoundingClientRect();
    readout.style.cssText="left:"+(p.x-box.left)+"px;top:"+(p.y-box.top)+"px;width:"+(194*scale)+"px";
    showHub(selected?marks.find(x=>x.id===selected&&x.t.id===focusTab):null);
}
function showHub(m){
    const el=$("#readout");if(!el)return;
    el.classList.toggle("hasFeature",!!m);
    $("#rule").innerHTML=m?line(pt(m.mid+angle,115),pt(m.mid+angle,483),"rule"):"";
    if(m){
        const f=m.f,r=f.entry||f.def;
        const file=r?short(r.f):short(f.files.home[0]);
        el.innerHTML=icon(f,24)+"<b>"+ar(f.ar)+"</b>"+en(file);
        el.title=f.ar+" · "+file;
    }else{
        const t=tabs[focusTab];
        el.innerHTML='<strong>'+(matches?matches.size:t?t.items.length:F.length)+'</strong><b>'+
            (matches?"نتائج البحث":t?ar(t.ar):"ميزة")+'</b>';
    }
}
function nearest(a){
    a=norm(a-marks[0].mid)+marks[0].mid;
    let lo=0,hi=marks.length;
    while(lo<hi){const i=(lo+hi)>>1;if(marks[i].mid<a)lo=i+1;else hi=i;}
    const left=marks[Math.max(0,lo-1)], right=marks[lo%marks.length];
    return a-left.mid<norm(right.mid-a)?left:right;
}
function point(e){
    const p=new DOMPoint(e.clientX,e.clientY).matrixTransform($("#dial").getScreenCTM().inverse());
    return {x:p.x,y:p.y,a:Math.atan2(p.x,-p.y)/rad,r:Math.hypot(p.x,p.y)};
}
function setZoom(z,p={x:cx,y:cy}){
    z=Math.min(5,Math.max(1,z));
    cx=p.x-(p.x-cx)*zoom/z;cy=p.y-(p.y-cy)*zoom/z;zoom=z;
    if(z===1)cx=cy=0;
    position();
}
plot.addEventListener("wheel",e=>{
    if(view!=="dial"||!$("#dial"))return;
    e.preventDefault();setZoom(zoom*1.15**-Math.sign(e.deltaY),point(e));
},{passive:false});
plot.onpointerdown=e=>{
    if(!e.target.closest("#dial"))return;
    moving={...point(e),angle,cx,cy,X:e.clientX,Y:e.clientY,pan:e.shiftKey};dragged=false;
};
plot.onpointermove=e=>{
    if(view!=="dial"||!$("#dial"))return;
    const p=point(e);
    if(moving&&e.buttons){
        const dx=e.clientX-moving.X,dy=e.clientY-moving.Y, scale=$("#dial").getScreenCTM().a;
        if(Math.hypot(dx,dy)<5&&!dragged)return;
        dragged=true;
        if(moving.pan){cx=moving.cx-dx/scale;cy=moving.cy-dy/scale;}
        else angle=moving.angle+p.a-moving.a;
        position();
    }else if(p.r>115&&p.r<505)showHub(nearest(p.a-angle));
};
window.addEventListener("pointerup",()=>{moving=null;});
plot.onpointerleave=()=>{if($("#dial"))position();};
plot.ondblclick=()=>{clearTimeout(plot.pending);if($("#dial")){angle=0;setZoom(1);}};

function svgPlate(w,h,content){
    return '<svg class="plate" viewBox="0 0 '+w+' '+h+'">'+content+'</svg>';
}
function box(x,y,w,h,text,action="",cls=""){
    return '<g '+action+' class="cell '+cls+'"><rect x="'+x+'" y="'+y+'" rx="7" width="'+w+'" height="'+h+'"/>'+
        '<text x="'+(x+w/2)+'" y="'+(y+h/2)+'" dominant-baseline="central" text-anchor="middle">'+esc(text)+'</text></g>';
}
function flow(){
    const coords={office:[480,265],phone:[480,84],apk:[795,84],drive:[165,84],relay:[795,265],public:[165,265],
        tunnel:[795,475],update:[165,475]};
    let lines="",labels="";
    const seen=new Set();
    for(const e of D.flow.edges){
        if(seen.has(e.b))continue;
        seen.add(e.b);
        const a=coords[e.a],b=coords[e.b],x=(a[0]+b[0])/2,y=(a[1]+b[1])/2;
        lines+=line(a,b,e.a==="drive"||e.b==="drive"?"edge primary":"edge");
        const keys=D.flow.edges.filter(v=>v.b===e.b).map(v=>v.key);
        labels+='<foreignObject x="'+(x-80)+'" y="'+(y-39)+'" width="160" height="78"><div class="edgeLabel">'+
            keys.map(en).join("")+'</div></foreignObject>';
    }
    plot.innerHTML=svgPlate(960,555,lines+labels+Object.entries(D.flow.nodes).map(([k,v])=>{
        const [x,y]=coords[k];
        return box(x-89,y-37,178,74,v.ar,'data-node="'+k+'"',k==="office"||k==="drive"?"hot":"");
    }).join(""));
    panel.innerHTML=heading(views.flow)+"<p>اختر عقدة لعرض الميزات التي تستورد وحدتها. تبيّن الخطوط مواضع الاتصال في الشيفرة.</p>"+
        D.flow.edges.map(e=>'<div class="edgeRef">'+en(e.key)+ref(e)+'</div>').join("");
}
function matrix(){
    const areas=[...D.tabs.map(t=>[t.ar,unique(t.items.flatMap(id=>features[id].files.home))]),
        ["الأساس المشترك",M.hubs],["كل الملفات",files.map((_,i)=>i)]];
    let html="";
    const cellFiles=[];
    areas.forEach(([name,ids],j)=>{
        html+=box(868,46+j*38,186,34,name,"","label");
        D.targets.forEach((t,i)=>{
            const hits=ids.filter(k=>files[k].rebuild.includes(t.id)),x=(6-i)*124;
            if(!j)html+=box(x,0,120,40,t.ar,"","label col");
            html+=box(x,46+j*38,120,34,hits.length||"—",hits.length?'data-cell="'+cellFiles.length+'"':"",
                hits.length?"hot":"empty");
            cellFiles.push([name,hits,t]);
        });
    });
    plot.innerHTML=svgPlate(1060,660,html);
    plot.cells=cellFiles;
    panel.innerHTML=heading("قائمة مراجعة الإصدار")+"<p>تعدّ المصفوفة الملفات الأساسية الفريدة لكل قسم. اختر عددًا لعرض الملفات والأوامر.</p>"+
        D.targets.map(t=>'<label class="check"><input type="checkbox">'+ar(t.ar)+'</label>'+targetInfo(t)).join("");
}
function squarify(items,w,h){
    const out=[],unit=w*h/sum(items.map(i=>i.lines));
    let x=0,y=0;
    const todo=items.map(i=>({...i,size:i.lines*unit}));
    while(todo.length){
        const vertical=w>=h, side=vertical?h:w, row=[todo.shift()];
        const worst=r=>{
            const a=sum(r.map(i=>i.size))**2;
            return Math.max(side**2*r[0].size/a,a/(side**2*r.at(-1).size));
        };
        while(todo.length&&worst([...row,todo[0]])<=worst(row))row.push(todo.shift());
        const thickness=sum(row.map(i=>i.size))/side;
        let offset=0;
        for(const item of row){
            const len=item.size/thickness;
            out.push({...item,x:x+(vertical?0:offset),y:y+(vertical?offset:0),w:vertical?thickness:len,h:vertical?len:thickness});
            offset+=len;
        }
        if(vertical){x+=thickness;w-=thickness;}else{y+=thickness;h-=thickness;}
    }
    return out;
}
function sizes(){
    const areas=new Map(),tested=new Set(F.filter(strong).flatMap(f=>f.files.home));
    files.forEach((file,i)=>{
        if(!file.path.startsWith("app/plugins/biruni/")||!file.path.endsWith(".py"))return;
        const key=file.area.endsWith(".py")?"ملفات الجذر":file.area;
        if(!areas.has(key))areas.set(key,{key,ids:[],lines:0});
        const a=areas.get(key);a.ids.push(i);a.lines+=file.lines;
    });
    const items=[...areas.values()].sort((a,b)=>b.lines-a.lines);
    plot.areas=items;
    const pattern='<defs><pattern id="hatch" width="9" height="9" patternUnits="userSpaceOnUse"><path d="M0 9L9 0" class="edge"/></pattern></defs>';
    plot.innerHTML=svgPlate(1000,690,pattern+squarify(items,1000,690).map((a,i)=>{
        const label=a.w>10*a.key.length+6&&a.h>55;
        return '<g data-area="'+i+'" class="tile tone'+i%4+'"><title>'+esc(a.key)+" · "+fmt(a.lines)+'</title>'+
            '<rect x="'+a.x+'" y="'+a.y+'" width="'+a.w+'" height="'+a.h+'"/>'+
            (!a.ids.some(n=>tested.has(n))?'<rect x="'+a.x+'" y="'+a.y+'" width="'+a.w+'" height="'+a.h+'" style="fill:url(#hatch)"/>':"")+
            (label?'<foreignObject x="'+a.x+'" y="'+a.y+'" width="'+a.w+'" height="'+a.h+'"><div class="tileLabel">'+
              ar(a.key)+'<b>'+fmt(a.lines)+'</b></div></foreignObject>':"")+'</g>';
    }).join(""));
    panel.innerHTML=heading(views.sizes,fmt(sum(items.map(a=>a.lines)))+" سطرًا")+
        "<p>تمثّل المساحة عدد أسطر بايثون. تشير الخطوط المائلة إلى وحدة بلا ارتباط قوي باختبار.</p>"+
        items.map((a,i)=>button("area",i,ar(a.key)+"<small>"+fmt(a.lines)+"</small>","row")).join("");
}
function gaps(){
    const sets=[["ميزات بلا اختبار قوي",F.filter(f=>!strong(f)).sort((a,b)=>homeLines(b)-homeLines(a))],
        ["أوامر بلا وصف عربي",F.filter(f=>f.command&&!f.desc.ar)],["أوامر بالبحث فقط",F.filter(f=>f.places.some(p=>p.via==="search"))],
        ["خوارزميات بلا زر",F.filter(f=>f.kind==="algorithm")],["ملفات غير مرتبطة",M.unclaimed],["استيرادات غير محسومة",M.dynamic]];
    plot.sets=sets;
    const max=Math.max(...sets.map(x=>x[1].length));
    plot.innerHTML=svgPlate(920,500,sets.map(([title,items],i)=>{
        const y=30+i*76,w=548*items.length/max;
        return '<g data-gap="'+i+'" class="gap"><rect x="0" y="'+y+'" width="570" height="42" rx="6"/>'+
            '<rect class="bar" x="'+(570-w)+'" y="'+y+'" width="'+w+'" height="42" rx="6"/>'+
            '<text x="900" y="'+(y+28)+'">'+title+'</text><text x="618" y="'+(y+28)+'">'+items.length+'</text></g>';
    }).join(""));
    gapList(0);
}
function gapList(i){
    const [title,values]=plot.sets[i];
    panel.innerHTML=heading(title,values.length)+(i===0?"<p>مرتبة حسب عدد أسطر الملفات الأساسية. لا يكفي تشابه الاسم لإثبات التغطية.</p>":"")+
        (i===4?values.map(j=>fileRow(j)+"<p>"+(files[j].doc?en(files[j].doc):"لا يوجد وصف في الملف.")+"</p>").join(""):i===5?values.map(r=>'<p>'+ref(r)+"<br>"+en(r.expr)+'</p>').join(""):values.map(row).join(""));
}

function render(){
    document.body.dataset.view=view;
    $("nav").innerHTML=Object.entries(views).map(([k,v])=>link("v",k,v,view===k?"active":"")).join("");
    legend.innerHTML="";
    panel.scrollTop=0;plot.scrollTop=0;
    if(view==="list"){plot.innerHTML="";return;}
    if(view!=="dial"){({flow,rebuild:matrix,sizes,gaps})[view]();return;}
    const results=q?rank(q):null;
    matches=results?new Set(results.map(f=>f.id)):null;
    layout();renderDisc();
    panel.innerHTML=selected?card(features[selected]):q?heading("نتائج البحث",results.length)+
        (results.map(row).join("")||"<p>لا توجد نتائج مطابقة.</p>"):focusTab?plate(tabs[focusTab]):overview();
    if(focusGroup&&!selected){
        const node=document.getElementById("group-"+focusGroup);
        if(node){node.classList.add("chosen");panel.scrollTop=node.offsetTop-panel.offsetTop;}
    }
}
function route(){
    clearTimeout(plot.pending);
    const params=new URLSearchParams(location.hash.slice(1)), old=focusTab;
    const lookup=(data,key)=>Object.hasOwn(data,params.get(key))?data[params.get(key)]:null;
    const f=lookup(features,"f"), g=lookup(groups,"g"), t=lookup(tabs,"t");
    const prior=sectors.find(x=>x.id===(t?.id||g?.tab||f?.group.tab));
    view=Object.hasOwn(views,params.get("v"))?params.get("v"):"dial";
    focusGroup=g?.id||"";focusTab=t?.id||g?.tab||(f&&tabs[old]?.items.includes(f.id)?old:f?.group.tab)||"";
    selected=f?.id||"";q=params.get("q")||"";query.value=q;
    angle=0;zoom=1;cx=cy=0;keyboard=null;
    render();
    if(params.has("f")&&!f){
        panel.innerHTML=heading("لم يُعثر على هذه الميزة")+en(params.get("f"))+"<p>"+link("v","dial","العودة إلى الخريطة")+"</p>";
        return;
    }
    if(prior&&old!==focusTab&&$("#disc")&&!matchMedia("(prefers-reduced-motion: reduce)").matches){
        const start=norm((prior.a+prior.b)/2+180)-180;
        $("#disc").animate([{transform:"rotate("+start+"deg)"},{transform:"rotate(0deg)"}],{duration:250,easing:"ease-out"});
    }
}
function go(k,v){location.hash=k+"="+encodeURIComponent(v);}
function theme(){
    const root=document.documentElement;
    root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
    $("#theme").textContent=root.dataset.theme==="dark"?"مظهر فاتح":"مظهر داكن";
}
function back(){
    if(view!=="dial")go("v","dial");
    else if(selected||focusGroup)go("t",focusTab);
    else go("v","dial");
}
function navigate(x){go(["","t","g","f"][x.level],x.id);}
function moveKey(e){
    let x=keyboard||sectors.find(v=>v.id===focusTab)||sectors[0];
    if(e.key==="Enter"){navigate(x);return;}
    if(e.key==="ArrowDown"){
        if(x.level===1)x=sectors.find(y=>y.g&&y.t===x.t);
        else if(x.level===2)x=marks.find(y=>y.g===x.g);
    }else if(e.key==="ArrowUp"){
        x=sectors.find(y=>y.id===(x.level===3?x.g.id:x.t.id));
    }else{
        const siblings=(x.level===3?marks:sectors).filter(y=>y.level===x.level&&
            (x.level===1||(x.level===2?x.t===y.t:x.g===y.g)));
        x=siblings[(siblings.indexOf(x)+(e.key==="ArrowRight"?1:-1)+siblings.length)%siblings.length];
    }
    keyboard=x;angle=-(x.a+x.b)/2;renderDisc();
    $('#dial [tabindex="0"]').focus({preventScroll:true});
    if(x.f)showHub(x);else $("#readout").innerHTML="<b>"+ar((x.g||x.t).ar)+"</b>";
}
document.addEventListener("keydown",e=>{
    const k=e.key.toLowerCase();
    if((e.ctrlKey&&k==="k")||(k==="/"&&e.target!==query)){e.preventDefault();query.focus();query.select();return;}
    if(k==="escape"){query.blur();back();return;}
    if(e.ctrlKey||e.metaKey||e.altKey||e.target.matches("input,select"))return;
    if(k==="t")theme();
    if(k==="l")go("v",view==="list"?"dial":"list");
    if(k==="p")print();
    if(view==="dial"&&(k.startsWith("arrow")||(k==="enter"&&!e.target.closest("button,a,summary")))){
        e.preventDefault();moveKey(e);
    }
});
document.addEventListener("click",async e=>{
    const el=e.target.closest("button,[data-tab],[data-level],[data-area],[data-node],[data-cell],[data-gap]");
    if(dragged&&e.target.closest("#dial")){dragged=false;return;}
    const a=el?.dataset||{};
    if(a.reset){render();return;}
    if(a.copy){
        try{await navigator.clipboard.writeText(a.copy);}
        catch{const tmp=document.createElement("textarea");tmp.value=a.copy;document.body.append(tmp);tmp.select();
            const ok=document.execCommand("copy");tmp.remove();if(!ok)return;}
        $("#toast").textContent="تم النسخ";setTimeout(()=>$("#toast").textContent="",1500);
    }else if(a.tab)go("t",a.tab);
    else if(a.zoom){if(a.zoom==="reset")angle=0;setZoom(a.zoom==="reset"?1:zoom*1.15**(a.zoom==="+"?1:-1));}
    else if(a.node){
        const n=D.flow.nodes[a.node],hits=F.filter(f=>unique([...f.files.home,...(f.entry?[f.entry.f]:[])])
            .some(i=>files[i].imports.includes(n.f)));
        panel.innerHTML=heading(n.ar,hits.length)+en(short(n.f))+hits.map(row).join("");
    }else if(a.area!=null){const r=plot.areas[a.area];panel.innerHTML=heading(r.key,r.ids.length)+fileList(r.ids);}
    else if(a.cell!=null){const [name,ids,t]=plot.cells[a.cell];panel.innerHTML=heading(name,ids.length)+targetInfo(t)+fileList(ids);}
    else if(a.gap!=null)gapList(+a.gap);
    else if(e.target.closest("#dial")){
        const p=point(e);
        const x=p.r>=356&&p.r<=504?nearest(p.a-angle):a.level?{level:a.level,id:a.key}:null;
        if(zoom===1&&!angle){
            if(x)navigate(x);else if(p.r<116)back();
        }else{
            clearTimeout(plot.pending);
            if(e.detail<2)plot.pending=setTimeout(()=>{if(x)navigate(x);else if(p.r<116)back();},280);
        }
    }
    if(a.area!=null||a.cell!=null||a.node||a.gap!=null){
        if(a.gap==null)panel.insertAdjacentHTML("afterbegin",button("reset","1","العودة إلى "+views[view],"back"));
        panel.scrollTop=0;
    }
});
query.oninput=()=>{
    history.replaceState(null,"","#q="+encodeURIComponent(query.value));route();query.focus();
};
query.onkeydown=e=>{if(e.key==="Enter"&&matches?.size)go("f",[...matches][0]);};
$("#work").innerHTML=Object.entries(M.workspaces).map(([k,v])=>'<option value="'+k+'">'+esc(v.ar)+'</option>').join("");
$("#work").onchange=e=>{workspace=e.target.value;if(view==="dial")render();};
$("#theme").onclick=theme;$("#theme").textContent="مظهر فاتح";$("#print").onclick=()=>print();
let closed=[];
window.onbeforeprint=()=>{
    closed=all("#list details:not([open])");closed.forEach(x=>x.open=true);
    view="dial";selected=focusTab=focusGroup=q="";angle=0;zoom=1;cx=cy=0;render();
};
window.onafterprint=()=>{closed.forEach(x=>x.open=false);route();};
window.onhashchange=route;
window.onresize=position;
route();
