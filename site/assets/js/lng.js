// LNG Monitor (/lng): one page, three questions, the rest behind "More data".
//  1. Is Europe short of gas? EU storage against its 5-year norm and last year (storage series in /data/lng_calc.json, GIE AGSI+),
//     with the weather-driven storage forecast (/data/gas_forecast.json) once its walk-forward test is in the file;
//     LNG unloaded in the EU (GIE ALSI in /data/lng.json)
//  2. Where do LNG cargoes go? Europe's share of LNG-carrier berth time vs Asia (/data/lng_allocation.json) with JKM minus TTF (/data/lng_calc.json)
//  3. Is supply changing? LNG carriers at export berths by supplier (/data/lng_allocation.json) and export plants stopped (/data/lng_exports.json)
//  More data: ships waiting off EU terminals (/data/lng_queue.json), Japan's utility stocks (METI in /data/lng_world.json),
//  official trade data to the last common month (/data/lng_balance.json, the only place JODI-Gas is shown), every export plant.
// No price forecast: none of the tested price signals beat simple baselines reliably (audit of 2 Jan 2027).
// The storage forecast passed a walk-forward test (3.8 pp miss at 60 days vs 5.0 for the 5-year path), so it is shown.
// Every chart title states what the chart shows now; it is built from the data.
(function(){
const MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const MONTH=["January","February","March","April","May","June","July","August","September","October","November","December"];
const VIOLET="#7a2ff2",RED="#e0312f",GREY="#9a9a9a",BLACK="#000000";
const $=id=>document.getElementById(id);
const set=(id,v)=>{const e=$(id);if(e)e.textContent=v;};
const hide=id=>{const e=$(id);if(e)e.style.display="none";};
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const D=s=>new Date(s+"T00:00:00Z"),S=d=>d.toISOString().slice(0,10);
const add=(s,n)=>{const d=D(s);d.setUTCDate(d.getUTCDate()+n);return S(d);};
const yAgo=s=>{let md=s.slice(5);if(md==="02-29")md="02-28";return(+s.slice(0,4)-1)+"-"+md;};
const fmt=s=>D(s).toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"});
const fmtS=s=>D(s).toLocaleDateString("en-GB",{day:"numeric",month:"short",timeZone:"UTC"});
const mLab=m=>MON[+m.slice(5,7)-1]+" "+m.slice(0,4);
const mAdd=(m,n)=>{let y=+m.slice(0,4),k=+m.slice(5,7)-1+n;y+=Math.floor(k/12);k=((k%12)+12)%12;return y+"-"+String(k+1).padStart(2,"0");};
const mRange=(a,b)=>{const o=[];for(let m=a;m<=b;m=mAdd(m,1))o.push(m);return o;};
const num=(v,d=1)=>Math.abs(v).toLocaleString("en-GB",{minimumFractionDigits:d,maximumFractionDigits:d});
const diff=(v,d=1)=>(+v.toFixed(d)>0?"+":+v.toFixed(d)<0?"−":"")+num(v,d);
const ratio=(a,b)=>{if(!b)return"—";const p=(a/b-1)*100;return Math.abs(p)>=300?"×"+(a/b).toFixed(1):diff(p,0)+"%";};
const share=v=>v==null?"—":Math.round(v*100)+"%";
const sumM=(v,ms)=>{let s=0;for(const m of ms){if(v[m]==null)return null;s+=v[m];}return s;};
const prevY=ms=>ms.map(m=>mAdd(m,-12));
const span=ms=>ms.length===1?mLab(ms[0]):ms[0].slice(0,4)===ms[ms.length-1].slice(0,4)?`${MON[+ms[0].slice(5)-1]}–${mLab(ms[ms.length-1])}`:`${mLab(ms[0])} – ${mLab(ms[ms.length-1])}`;
const andList=a=>a.length<2?a.join(""):a.slice(0,-1).join(", ")+" and "+a[a.length-1];
const tip={backgroundColor:"#fff",borderColor:"#000",borderWidth:1,titleColor:"#000",bodyColor:"#1d1d1d"};
const charts={};
function draw(id,cfg){if(charts[id])charts[id].destroy();charts[id]=new Chart($(id),cfg);return charts[id];}
function line(id,labels,sets,o){
  return draw(id,{type:"line",data:{labels,datasets:sets},
    options:{responsive:true,maintainAspectRatio:false,animation:false,interaction:{mode:"index",intersect:false},
      scales:{x:{grid:{display:false},ticks:{autoSkip:false,maxRotation:0,callback:(v,i)=>o.xtick(labels[i],i,labels)}},
        y:Object.assign({beginAtZero:true},o.y||{})},
      plugins:{legend:{display:sets.length>1,position:"bottom",labels:{boxWidth:12,boxHeight:2,font:{family:"Archivo",size:12}}},
        tooltip:{...tip,filter:i=>i.parsed.y!=null,callbacks:{title:it=>o.title(labels[it[0].dataIndex]),label:o.label}}}}});
}
// x ticks: a year at each new year, a month at each new month, or a month every quarter
const tickY=(l,i,L)=>{const p=L[i-1];return p&&p.slice(0,4)!==l.slice(0,4)?l.slice(0,4):null;};
const tickM=(l,i,L)=>{const p=L[i-1];return p&&p.slice(5,7)!==l.slice(5,7)?(l.slice(5,7)==="01"?l.slice(0,4):MON[+l.slice(5,7)-1]):null;};
const tickQ=(l,i,L)=>{const t=tickM(l,i,L);return t&&["01","04","07","10"].includes(l.slice(5,7))?t:null;};
function segs(id,cb){document.querySelectorAll("#"+id+" button").forEach(b=>b.onclick=()=>{document.querySelectorAll("#"+id+" button").forEach(x=>x.classList.toggle("on",x===b));cb(b.dataset.p);});}
async function getJ(u){try{const r=await fetch(u+"?v="+Date.now(),{cache:"no-store"});if(!r.ok)return null;return await r.json();}catch(e){return null;}}

// ---------------------------------------------------------------- 1a. EU gas storage against normal, and the storage forecast
// The forecast (/data/gas_forecast.json, scripts/gas_forecast.py) is the one forecast on the page: shown only when its test
// is the walk-forward one (fitted only on data before each start), with that test's hit count and miss.
function storage(P,F){
  const s=P&&P.storage,S2=s&&s.series;
  if(!s||s.full==null||s.norm==null){hide("s-stor");set("k1s","Storage data not available today");return;}
  const g=s.full-s.norm,gl=s.gap_last_year;
  const rel=v=>Math.abs(v)<1?"at normal":`${Math.abs(v).toFixed(0)} points ${v<0?"below":"above"} normal`;
  const T=F&&F.model&&F.model.test,E=F&&F.eu,p60=E&&E.points&&(E.points["60"]||E.points["30"]);
  const fc=F&&F.active&&T&&/^walk-forward/.test(T.method||"")&&p60&&E.dates&&E.dates.length?{E,p:p60,h:E.points["60"]?"60":"30"}:null;
  let title=`EU gas storage is ${Math.round(s.full)}% full, ${rel(g)} for the date`;
  if(fc)title+=`; our weather model expects about ${Math.round(fc.p.median)}% by ${fmtS(fc.p.date)} (range ${Math.round(fc.p.lo)}–${Math.round(fc.p.hi)}%)`;
  else if(gl!=null)title+=`; a year ago it was ${rel(gl)}`;
  set("t-stor",title);
  set("k1",diff(g,0)+" pts");set("k1s",`${Math.round(s.full)}% full, normal ${Math.round(s.norm)}%`+(gl!=null?` · a year ago ${diff(gl,0)}`:""));
  if(!S2||!S2.dates||!S2.dates.length){$("c-stor").parentNode.style.display="none";}
  else{
    const lab=S2.dates.slice(),ix={};lab.forEach((d,i)=>ix[d]=i);
    if(fc)fc.E.dates.forEach(d=>{if(!(d in ix)){ix[d]=lab.length;lab.push(d);}});
    const col=k=>{const a=new Array(lab.length).fill(null);S2.dates.forEach((d,i)=>a[i]=S2[k][i]);return a;};
    const sets=[{label:"This year",data:col("full"),borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:3,pointRadius:0,spanGaps:true},
      {label:"Normal, previous 5 years",data:col("norm"),borderColor:GREY,backgroundColor:GREY,borderWidth:2,borderDash:[5,4],pointRadius:0,spanGaps:true},
      {label:"Last year",data:col("last_year"),borderColor:BLACK,backgroundColor:BLACK,borderWidth:1.5,pointRadius:0,spanGaps:true}];
    if(fc){const f=k=>{const a=new Array(lab.length).fill(null);fc.E.dates.forEach((d,i)=>a[ix[d]]=fc.E[k][i]);
        const li=S2.full.reduce((b,v,i)=>v!=null?i:b,-1);if(li>=0)a[li]=S2.full[li];return a;};   // join the forecast to the last observed day
      sets.push({label:"Forecast, range",data:f("hi"),borderColor:"rgba(122,47,242,0)",backgroundColor:"rgba(122,47,242,.13)",pointRadius:0,fill:"+1",spanGaps:true},
        {label:"Forecast, range low",data:f("lo"),borderColor:"rgba(122,47,242,0)",backgroundColor:"rgba(122,47,242,0)",pointRadius:0,spanGaps:true},
        {label:"Forecast",data:f("median"),borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:2,borderDash:[3,3],pointRadius:0,spanGaps:true});}
    const ch=line("c-stor",lab,sets,{xtick:innerWidth<700?tickQ:tickM,title:l=>fmt(l),label:c=>` ${c.dataset.label==="Forecast, range"?"Forecast, top of range":c.dataset.label}: ${c.parsed.y.toFixed(1)}%`,y:{min:0,max:100,ticks:{callback:v=>v+"%"}}});
    ch.options.plugins.legend.labels.filter=it=>it.text!=="Forecast, range low";
    ch.options.plugins.tooltip.filter=i=>i.parsed.y!=null&&i.dataset.label!=="Forecast, range low";ch.update();
  }
  let src=`Source: GIE AGSI+, EU aggregate, to ${fmt(s.date)}. Normal: the average fill on the same day over the previous 5 years.`;
  if(fc){const n=T.inside&&T.inside[fc.h],nm=T.norm5_mae_pp&&T.norm5_mae_pp[fc.h];
    src+=` Forecast: daily withdrawal by country from temperature, weekday and fill, with the weather forecast for 16 days and then each past winter as a scenario. Tested on past winters using only data available at the time: at ${fc.h} days the outcome fell in the range ${n?n[0]+" of "+n[1]+" times":""}, average miss ${(+T.mae_pp[fc.h]).toFixed(1)} points${nm!=null?` (the 5-year average path missed by ${(+nm).toFixed(1)})`:""}. Three winters only, so treat it as a guide.`;}
  set("src-stor",src);
}

// ---------------------------------------------------------------- 2. Europe or Asia, with the price gap
function where(A,P){
  const W=A&&A.weekly&&A.weekly.weeks,eva=A&&A.weekly&&A.weekly.europe_vs_asia;
  // JKM minus TTF by day: 2 years of closes if present, else the 400-day spread
  const sp={},H=P&&P.history;
  if(H&&H.dates)H.dates.forEach((d,i)=>{if(H.jkm[i]!=null&&H.ttf[i]!=null)sp[d]=H.jkm[i]-H.ttf[i];});
  else if(P&&P.spread&&P.spread.dates)P.spread.dates.forEach((d,i)=>{if(P.spread.jkm_ttf[i]!=null)sp[d]=P.spread.jkm_ttf[i];});
  const pr=P&&P.prices,j=pr&&pr.jkm&&pr.jkm.v,t=pr&&pr.ttf&&pr.ttf.v,dd=j!=null&&t!=null?j-t:null;
  if(dd!=null){set("k4",(dd>=0?"+":"−")+"$"+Math.abs(dd).toFixed(2));set("k4s",`JKM $${j.toFixed(2)} · TTF $${t.toFixed(2)} per MMBtu · ${fmtS(pr.ttf.date)}`);}
  if(!W||!W.length||!eva){hide("s-where");return;}
  let k=eva.length-1;while(k>0&&eva[k]==null)k--;
  const now=Math.round(eva[k]*100),ya=eva[k-52]!=null?Math.round(eva[k-52]*100):null;
  set("k3",now+"%");set("k3s",`vs Asia, 13 weeks${ya!=null?` · a year ago ${ya}%`:""}`);
  const cmp=ya==null?"":Math.abs(now-ya)<2?`, about as much as a year ago (${ya}%)`:`, ${now>ya?"up":"down"} from ${ya}% a year ago`;
  const gap=dd==null?"":Math.abs(dd)<0.25?"; Asia and Europe pay about the same for LNG":dd>0?`; Asia pays $${dd.toFixed(2)} more`:`; Europe pays $${(-dd).toFixed(2)} more`;
  set("t-where",`Europe has ${now}% of LNG-carrier berth time in Europe and Asia${cmp}${gap}`);
  const wk=w=>{let s=0,c=0;for(let i=0;i<7;i++){const v=sp[add(w,-i)];if(v!=null){s+=v;c++;}}return c?s/c:null;};
  let per="2Y";
  const drawIt=()=>{const n={"1Y":52,"2Y":104,"ALL":1e9}[per],s=Math.max(0,W.length-n),lab=W.slice(s);
    const sets=[{label:"Europe's share, 13 weeks",data:eva.slice(s).map(v=>v==null?null:v*100),borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:3,pointRadius:0,spanGaps:false,yAxisID:"y"},
      {label:"JKM minus TTF, weekly",data:lab.map(wk),borderColor:GREY,backgroundColor:GREY,borderWidth:1.5,pointRadius:0,spanGaps:true,yAxisID:"y1"}];
    const ch=line("c-where",lab,sets,{xtick:per==="ALL"?tickY:tickQ,title:l=>"Week to "+fmt(l),label:c=>c.datasetIndex?` JKM minus TTF: ${c.parsed.y>=0?"+":"−"}$${Math.abs(c.parsed.y).toFixed(2)}`:` Europe: ${c.parsed.y.toFixed(0)}%`,y:{beginAtZero:false,ticks:{callback:v=>v+"%"}}});
    ch.options.scales.y1={position:"right",grid:{display:false},ticks:{callback:v=>(v>=0?"$":"−$")+Math.abs(v)}};ch.update();};
  segs("per-where",p=>{per=p;drawIt();});drawIt();
  set("src-where",`Satellite: LNG carriers at the berths of ${A.coverage?A.coverage.import_terminals+" ":""}import terminals on Copernicus Sentinel-1 and Sentinel-2 images, every pass, to ${fmt(W[W.length-1]>((A.latest||{}).week||"")?(A.latest||{}).week||W[W.length-1]:W[W.length-1])}. Europe's share = Europe / (Europe + Japan, Korea, Taiwan + China + South and South-east Asia); it counts berth time, not volume. It tracks the official monthly split at r 0.84 and is available about 3 months before it. Prices: front-month futures, Yahoo Finance. Contains modified Copernicus Sentinel data ${W[W.length-1].slice(0,4)}.`);
}

// ---------------------------------------------------------------- 3a. LNG carriers at export berths by supplier
function supply(A){
  const X=A&&A.exports;
  if(!X||!X.weeks||!X.occupancy){hide("s-sup");return;}
  const XW=X.weeks,sup=X.suppliers||{},ks=Object.keys(sup).filter(k=>X.occupancy[k]&&k!=="qatar");  // Qatar (Ras Laffan) is a paid dashboard series
  const PAL={us:VIOLET,australia:"#0a84a8",russia:RED,other:GREY};
  const yoy=k=>{const v=X.occupancy[k];let i=v.length-1;while(i>0&&v[i]==null)i--;return v[i]!=null&&v[i-52]?(v[i]/v[i-52]-1)*100:null;};
  const us=yoy("us");
  if(us!=null){const others=ks.filter(k=>k!=="us"&&k!=="other").map(k=>({n:sup[k],p:yoy(k)})).filter(x=>x.p!=null);
    set("t-sup",`US LNG export berths were ${Math.abs(us)<2?"about as busy as":`${Math.abs(us).toFixed(0)}% ${us>0?"busier":"quieter"} than`} a year earlier`+(others.length?` (${others.map(x=>`${x.n} ${diff(x.p,0)}%`).join(", ")})`:""));}
  const items=ks.map(k=>({k,n:sup[k],c:PAL[k]||BLACK})),on=new Set(ks.filter(k=>k==="us"||k==="australia"||k==="russia"));
  const box=$("sup");
  box.innerHTML=items.map(s=>`<button class="chip${on.has(s.k)?" on":""}" data-k="${s.k}" style="--c:${s.c}"><i></i>${esc(s.n)}</button>`).join("");
  const drawIt=()=>{const s=Math.max(0,XW.length-156),lab=XW.slice(s);
    line("c-sup",lab,items.filter(x=>on.has(x.k)).map(x=>({label:x.n,data:X.occupancy[x.k].slice(s),borderColor:x.c,backgroundColor:x.c,borderWidth:2.5,pointRadius:0,spanGaps:false})),
      {xtick:tickY,title:l=>"13 weeks to "+fmt(l),label:c=>` ${c.dataset.label}: ${c.parsed.y.toFixed(1)} ships`});};
  box.querySelectorAll(".chip").forEach(b=>b.onclick=()=>{const k=b.dataset.k;if(on.has(k)){if(on.size>1)on.delete(k);}else on.add(k);b.classList.toggle("on",on.has(k));drawIt();});
  drawIt();
  set("src-sup",`LNG carriers moored at export berths, average per satellite pass, 13 weeks to ${fmt(XW[XW.length-1])}, last 3 years. US berths track EIA US LNG exports at r 0.80; Australia's track official exports only at r 0.37. Counts berth time, not volume. Source: Copernicus Sentinel-1 and -2 via Microsoft Planetary Computer, OilRadar berth counts.`);
}

// ---------------------------------------------------------------- 1b. LNG unloaded in the EU (GIE ALSI)
function unloading(L){
  const a=L&&L.alsi;
  if(!a||!a.available||!a.dates){hide("s-unload");return;}
  const ds=a.dates,inv=a.inventory_gwh,so=a.sendout,n=ds.length;
  const u=ds.map((_,i)=>i>0&&inv[i]!=null&&inv[i-1]!=null&&so[i]!=null?inv[i]-inv[i-1]+so[i]:null);
  const u7=u.map((_,i)=>{if(i<6)return null;let s=0;for(let j=i-6;j<=i;j++){if(u[j]==null)return null;s+=u[j];}return s/7;});
  const last=ds[n-1],ix={};ds.forEach((d,i)=>ix[d]=i);
  const sumR=(f,t)=>{let s=0,c=0;for(let d=f;d<=t;d=add(d,1)){const i=ix[d];if(i!=null&&u[i]!=null){s+=u[i];c++;}}return c?s:null;};
  const f30=add(last,-29),n30=sumR(f30,last),p30=sumR(yAgo(f30),yAgo(last));
  if(n30!=null){const p=p30?(n30/p30-1)*100:null;
    set("k2",p==null?Math.round(n30/1000)+" TWh":diff(p,0)+"%");set("k2s",(p==null?"":`vs a year earlier · ${Math.round(n30/1000)} TWh · `)+"to "+fmtS(last));
    set("t-unload",`The EU unloaded ${Math.round(n30/1000)} TWh of LNG in the last 30 days`+(p==null?"":Math.abs(p)<3?", about as much as a year earlier":`, ${Math.abs(p).toFixed(0)}% ${p>0?"more":"less"} than a year earlier`));}
  let per="1Y";
  const drawIt=()=>{const k={"3M":91,"1Y":365,"3Y":1095}[per],s=Math.max(0,n-k),lab=ds.slice(s);
    const sets=[{label:"LNG unloaded from ships",data:u7.slice(s),borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:3,pointRadius:0}];
    if(per!=="3Y")sets.push({label:"Same days a year earlier",data:lab.map(d=>{const i=ix[yAgo(d)];return i==null?null:u7[i];}),borderColor:GREY,backgroundColor:GREY,borderWidth:2,pointRadius:0});
    line("c-unload",lab,sets,{xtick:per==="3Y"?tickY:per==="1Y"&&innerWidth<700?tickQ:tickM,title:l=>fmt(l),label:c=>` ${c.dataset.label}: ${Math.round(c.parsed.y).toLocaleString("en-GB")} GWh/d`});};
  segs("per-unload",p=>{per=p;drawIt();});drawIt();
  set("src-unload",`Unloaded = day-to-day change in LNG stocks in EU terminal tanks + send-out into the grid, 7-day average, to ${fmt(last)}. Source: GIE ALSI, EU aggregate. Month by month it matches Eurostat LNG imports at r 0.98.`);
}

// ---------------------------------------------------------------- 3b. export plants loading or stopped (summary line in block 3, table in More data)
function plants(X){
  if(!X||!X.terminals||!X.terminals.length){hide("s-plants");return;}
  const M=X.monthly||{},two=v=>v==null?"—":v.toFixed(2),T=X.terminals,tot=T.length;
  const st=t=>{const a=t.alert,e=t.event;
    if(t.status==="stopped")return["stop",`Stopped since ${fmt(e.start)}`];
    if(t.status==="idle")return["stop",`Idle since ${fmt(e.start)}`];
    if(t.status==="restart")return["ok",`Restarted ${fmt(e.start)}`];
    if(t.status==="start")return["ok",`Started ${fmt(e.start)}`];
    if(t.status==="checking")return["chk",a&&a.kind==="more"?"More carriers, checking images":a&&a.kind==="idle"?"Few carriers for 6 months, checking images":"Fewer carriers than usual, checking images"];
    if(t.status==="few_passes")return["na","Too few passes in 3 weeks"];
    return["ok","No sign of a stop"];};
  const spark=id=>{const m=M[id]||[],mx=Math.max(0.5,...m.map(r=>r[1]||0));
    return`<span class="spark" title="Carriers per pass by month">${m.map(r=>`<i class="${r[1]==null?"na":""}" style="height:${r[1]==null?8:Math.max(4,r[1]/mx*100).toFixed(0)}%" title="${esc(mLab(r[0]))}: ${r[1]==null?"too few passes":r[1].toFixed(2)}"></i>`).join("")}</span>`;};
  const row=(t,wk)=>{const[c,l]=st(t);return`<tr><td>${esc(t.name)}</td><td>${esc(t.country)}</td><td><span class="xs ${c}">${esc(l)}</span></td><td class="num">${two(t.carriers_21d)}</td><td class="num">${two(t.usual)}</td><td>${spark(t.id)}</td>${wk?`<td class="num">${t.shortest_stop_weeks==null?"—":Math.ceil(t.shortest_stop_weeks)+" wk"}</td>`:""}</tr>`;};
  const stopT=T.filter(t=>t.status==="stopped"||t.status==="idle"),chk=T.filter(t=>t.status==="checking"),back=T.filter(t=>t.status==="restart"||t.status==="start");
  const usual=T.filter(t=>t.status==="usual").length,few=T.filter(t=>t.status==="few_passes").length;
  const since=t=>`${esc(t.name)} (${esc(t.country)}) since ${esc(fmt(t.event.start).replace(/^\d+ /,""))}`;
  const why=t=>t.alert&&t.alert.kind==="more"?"more carriers than usual":t.alert&&t.alert.kind==="idle"?"few carriers for 6 months":"fewer carriers than usual";
  let s=chk.length?`<b>Being checked on the images:</b> ${chk.map(t=>`${esc(t.name)} (${esc(t.country)}), ${why(t)}`).join("; ")}. `:`<b>No new stop</b> at the ${usual} export plants seen in the last 3 weeks${few?` (${few} more were not seen often enough)`:""}. `;
  if(back.length)s+=`Loading again: ${back.map(t=>esc(t.name)).join(", ")}. `;
  if(stopT.length)s+=`${stopT.every(t=>t.status==="idle")?"Idle":"Stopped or idle"}: ${stopT.map(since).join(", ")}. `;
  $("xSum").innerHTML=s+`<a href="#moreData" onclick="document.getElementById('moreData').open=true">Every plant →</a>`;
  set("t-plants",`Every LNG export plant we watch: ${stopT.length} stopped or idle, ${chk.length} being checked, ${usual} with no sign of a stop`);
  $("xTable").innerHTML=T.map(t=>row(t,true)).join("");
  const E=X.events||[];
  if(E.length){$("xEvents").hidden=false;const nm={};T.forEach(t=>nm[t.id]=t.name);const what={stop:"Stop",restart:"Restart",start:"Start-up",idle:"Idle"};
    $("xEvTable").innerHTML=E.map(e=>`<tr><td>${esc(nm[e.terminal]||e.terminal)}</td><td>${esc(what[e.kind]||e.kind)}</td><td>${esc(fmt(e.start))}</td><td>${e.end?esc(fmt(e.end)):"—"}</td><td>${e.seen?esc(fmt(e.seen)):"—"}</td><td>${esc(e.note||"")}</td></tr>`).join("");}
  set("src-plants",`Carriers per pass: LNG carriers moored at the plant's loading berths, average per Sentinel-1 radar or Sentinel-2 optical pass, 3 weeks to ${fmt(X.as_of)}. Usual: the same plant 6 months to 1 month before. Sees stops from: how long a full stop must last to stand out from chance at this plant. Qatar's Ras Laffan is in the paid dashboard. Contains modified Copernicus Sentinel data ${X.as_of.slice(0,4)}, processed by OilRadar via Microsoft Planetary Computer.`);
}

// ---------------------------------------------------------------- More data: ships waiting off EU terminals
function queue(Q){
  if(!Q||!Q.weekly||!Q.weekly.weeks||!Q.weekly.weeks.length){hide("s-queue");return;}
  const R=Q.regions||{eu:"EU total"},lt=Q.latest||{};
  if(lt.eu!=null){const e=Math.round(lt.eu),nm=lt.eu_norm!=null?Math.round(lt.eu_norm):null;
    set("t-queue",`${e} ships of LNG-carrier size wait off EU terminals`+(nm!=null?`, against ${nm} usual for the time of year`:""));}
  const RS=Q.rolling&&Q.rolling.weeks?Q.rolling:null,SER=RS||Q.weekly,WW=SER.weeks,win=RS?`${RS.window_days||28}-day average`:"weekly";
  const NM=RS&&Q.rolling_norm?Q.rolling_norm:(Q.norm||{}),regs=Object.keys(R).filter(k=>SER[k]);
  $("reg-queue").innerHTML=regs.map((k,i)=>`<button data-p="${k}"${i===0?' class="on"':""}>${esc(R[k])}</button>`).join("");
  const woy=w=>{const d=D(w);d.setUTCDate(d.getUTCDate()+4-(d.getUTCDay()||7));const y0=Date.UTC(d.getUTCFullYear(),0,1);return Math.ceil(((d-y0)/864e5+1)/7);};
  const normAt=w=>{if(!NM.week_of_year)return null;const i=NM.week_of_year.indexOf(woy(w));return i>=0?NM.eu_mean[i]:null;};
  let reg=regs[0];
  const drawIt=()=>{const s=Math.max(0,WW.length-156),lab=WW.slice(s);
    const sets=[{label:`${R[reg]}, ${win}`,data:SER[reg].slice(s),borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:2.5,pointRadius:0,spanGaps:false}];
    if(reg==="eu"&&NM.week_of_year)sets.push({label:`Usual for the time of year, ${NM.years||Q.norm_years||"past years"}`,data:lab.map(normAt),borderColor:GREY,backgroundColor:GREY,borderWidth:1.5,borderDash:[4,3],pointRadius:0});
    line("c-queue",lab,sets,{xtick:tickY,title:l=>(RS?"28 days to ":"Week to ")+fmt(lt.date&&l>lt.date?lt.date:l),label:c=>` ${c.dataset.label}: ${c.parsed.y.toFixed(1)} ships`});};
  segs("reg-queue",p=>{reg=p;drawIt();});drawIt();
  set("src-queue",`Ships 250–370 m long at anchor in ${(Q.sites||[]).length||"the"} anchorage areas off EU LNG import terminals, average per valid Sentinel-1 pass over 28 days, last 3 years, latest pass ${fmt(lt.date||WW[WW.length-1])}. Radar sees the size of a ship, not its type. Contains modified Copernicus Sentinel data ${WW[WW.length-1].slice(0,4)}, processed by OilRadar via Microsoft Planetary Computer.`);
}

// ---------------------------------------------------------------- More data: official trade data against a year earlier
function changeBars(id,wrap,rows,lim){
  rows=rows.map(r=>({...r,d:r.a-r.b})).sort((x,y)=>y.d-x.d);
  $(wrap).style.height=(rows.length*30+36)+"px";
  const labels={id:"v",afterDatasetsDraw(ch){const x=ch.ctx,z=ch.scales.x.getPixelForValue(0);x.save();x.fillStyle="#000";x.fillRect(z-.5,ch.chartArea.top,1,ch.chartArea.height);x.font="600 12px Archivo, sans-serif";x.textBaseline="middle";
    ch.getDatasetMeta(0).data.forEach((b,i)=>{const pos=rows[i].d>=0;x.textAlign=pos?"left":"right";x.fillText(diff(rows[i].d)+(innerWidth<700?"":` (${ratio(rows[i].a,rows[i].b)})`),pos?Math.max(b.x,z)+6:Math.min(b.x,z)-6,b.y);});x.restore();}};
  draw(id,{type:"bar",plugins:[labels],data:{labels:rows.map(r=>r.n),datasets:[{data:rows.map(r=>r.d),backgroundColor:rows.map(r=>r.d>=0?VIOLET:BLACK),barThickness:16}]},
    options:{indexAxis:"y",responsive:true,maintainAspectRatio:false,animation:false,
      scales:{x:{min:lim[0],max:lim[1],ticks:{includeBounds:false,callback:v=>diff(v,0)}},y:{border:{display:false},grid:{display:false},ticks:{color:"#000",autoSkip:false}}},
      plugins:{legend:{display:false},tooltip:{...tip,callbacks:{label:c=>{const r=rows[c.dataIndex];return` ${num(r.a)} bcm, a year earlier ${num(r.b)} bcm`;}}}}}});
}
function limits(rows){const d=rows.map(r=>r.a-r.b),lo=Math.min(0,...d),hi=Math.max(0,...d),r=hi-lo||1,k=innerWidth<700?.3:.55;
  return[Math.floor(lo-(lo<0?r*k:r*.04)),Math.ceil(hi+r*k)];}
function balance(Bl){
  if(!Bl||!Bl.exp||!Bl.imp||!Bl.common){hide("s-bal");return;}
  const X=Bl.exp,I=Bl.imp,Wm=Bl.common,ytd=mRange(Wm.slice(0,4)+"-01",Wm),m3=mRange(mAdd(Wm,-2),Wm);
  const calc=ms=>{const pm=prevY(ms),skip=[];
    const rows=g=>Object.values(g).map(x=>{const a=sumM(x.v,ms),b=sumM(x.v,pm);if(a==null||b==null){skip.push(`${x.name} (data to ${mLab(x.last)})`);return null;}return{n:x.name,a,b};}).filter(Boolean);
    const e=rows(X),i=rows(I),te=e.reduce((s,r)=>s+r.a-r.b,0),ti=i.reduce((s,r)=>s+r.a-r.b,0);return{ms,pm,e,i,te,ti,skip};};
  const Y=calc(ytd);
  let win="ytd";
  const render=()=>{const R=win==="ytd"?Y:calc(m3),L=limits([...R.e,...R.i]);
    changeBars("cE","w_cE",R.e,L);changeBars("cI","w_cI",R.i,L);
    const top=R.e.map(r=>({n:{"United States":"the US","United Kingdom":"the UK"}[r.n]||r.n,d:r.a-r.b})).sort((a,b)=>Math.abs(b.d)-Math.abs(a.d)).slice(0,2);
    const parts=top.map(r=>`${r.n} ${r.d<0?"lost":"added"} ${num(r.d)} bcm`);
    set("t-bal",`Official data, ${span(R.ms)}: LNG exports ${Math.abs(R.te)<0.5?"about level with a year earlier":`${num(R.te)} bcm ${R.te<0?"below":"above"} a year earlier`}, as ${andList(parts)}`);
    set("sub-bal",`${span(R.ms)} against ${span(R.pm)}, bcm. Imports of the countries shown: ${diff(R.ti)} bcm. The two totals differ because some countries publish no monthly data and cargoes spend weeks at sea.`);
    set("src-bal",`Sources: EIA (United States), Eurostat (EU), Trade Statistics of Japan, PPAC (India), JODI-Gas (other countries). The window ends in ${mLab(Wm)}, the last month all large traders have published.`+(R.skip.length?` Left out: ${R.skip.join(", ")}.`:"")+` These exporters shipped ${Math.round(Bl.coverage.exp*100)}% of world LNG in ${Bl.coverage.year} and these importers received ${Math.round(Bl.coverage.imp*100)}% (${Bl.coverage.source}). Qatar is scaled to the GIIGNL total.`);
    document.querySelectorAll("#win-bal button").forEach(b=>b.classList.toggle("on",b.dataset.p===win));};
  document.querySelectorAll("#win-bal button").forEach(b=>b.onclick=()=>{win=b.dataset.p;render();});render();
  return render;
}

// ---------------------------------------------------------------- More data: LNG stocks of Japan's power utilities (METI)
function japan(Wd){
  const s=Wd&&Wd.stocks;
  if(!s||!s.weekly||!s.weekly.length){hide("s-jp");return;}
  const w=s.weekly,lab=w.map(x=>x[0]),f=d=>+d.slice(8)+" "+MON[+d.slice(5,7)-1];
  const [ld,lv]=w[w.length-1],ref=(s.month_end||{})[ld.slice(0,7)];
  let title=`Japan's power utilities hold ${num(lv/100,2)} million tonnes of LNG`;
  if(ref&&ref.avg5){const r=lv/ref.avg5;title+=`, ${r>1.05?"more than":r<0.95?"less than":"close to"} the 5-year average for the end of ${MONTH[+ld.slice(5,7)-1]} (${num(ref.avg5/100,2)})`;}
  set("t-jp",title);
  const mk=k=>{const o=lab.map(()=>null);for(const[m,r]of Object.entries(s.month_end||{})){const e=Date.UTC(+m.slice(0,4),+m.slice(5),0);
    const i=lab.findIndex(d=>Math.abs(Date.parse(d+"T00:00:00Z")-e)<=3*864e5);if(i>=0)o[i]=r[k]/100;}return o;};
  draw("c-jp",{type:"line",data:{labels:lab,datasets:[{label:"Stocks",data:w.map(x=>x[1]/100),borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:3,pointRadius:3},
    {label:"Month end a year earlier",data:mk("last_year"),showLine:false,borderColor:BLACK,backgroundColor:BLACK,pointRadius:5,pointStyle:"rect"},
    {label:"Month-end average, 5 years",data:mk("avg5"),showLine:false,borderColor:GREY,backgroundColor:GREY,pointRadius:5,pointStyle:"rectRot"}]},
    options:{responsive:true,maintainAspectRatio:false,animation:false,layout:{padding:{right:16}},interaction:{mode:"index",intersect:false},
      scales:{x:{grid:{display:false},ticks:{maxRotation:0,callback:(v,i)=>f(lab[i])}},y:{beginAtZero:true,ticks:{callback:v=>num(v)}}},
      plugins:{legend:{display:true,position:"bottom",labels:{usePointStyle:true,font:{family:"Archivo",size:12}}},tooltip:{...tip,filter:i=>i.parsed.y!=null,callbacks:{title:it=>f(lab[it[0].dataIndex]),label:c=>` ${c.dataset.label}: ${num(c.parsed.y,2)} Mt`}}}}});
  set("src-jp",`Source: Agency for Natural Resources and Energy, METI, published every week; latest ${fmt(ld)}. Large power utilities only; city gas companies are not included.`);
}

async function init(){
  const [X,A,Q,L,Bl,Wd,P,F]=await Promise.all(["/data/lng_exports.json","/data/lng_allocation.json","/data/lng_queue.json",
    "/data/lng.json","/data/lng_balance.json","/data/lng_world.json","/data/lng_calc.json","/data/gas_forecast.json"].map(getJ));
  const ld=$("loadingState");
  if(![X,A,Q,L,Bl,Wd,P].some(Boolean)){ld.innerHTML=`<div class="loading-text" style="color:#c4262e">Failed to load data</div>`;return;}
  ld.style.display="none";$("mainContent").style.display="block";
  let bal=null;
  for(const f of [()=>storage(P,F),()=>unloading(L),()=>where(A,P),()=>supply(A),()=>plants(X),()=>queue(Q),()=>japan(Wd),()=>{bal=balance(Bl);}]){try{f();}catch(e){console.error(e);}}
  // charts inside "More data" are drawn while hidden; redraw the balance bars when it opens and when the layout changes
  // the content was hidden while loading, so the browser could not jump to #europe, #cargoes… itself; old /lng/balance links land on #moreData
  const h=location.hash.slice(1),el=h&&/^[\w-]+$/.test(h)&&$(h);
  if(el){if(el.tagName==="DETAILS")el.open=true;requestAnimationFrame(()=>el.scrollIntoView());}
  $("moreData").addEventListener("toggle",()=>{Object.values(charts).forEach(c=>c.resize());if(bal)try{bal();}catch(e){console.error(e);}});
  let w=innerWidth,tm;addEventListener("resize",()=>{clearTimeout(tm);tm=setTimeout(()=>{if((w<700)!==(innerWidth<700)){w=innerWidth;if(bal)try{bal();}catch(e){console.error(e);}}},200);});
}
init();
})();
