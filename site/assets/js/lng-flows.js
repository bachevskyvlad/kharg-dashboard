// LNG Flows page (/lng/flows): satellite LNG allocation, EU LNG unloading, LNG-carrier queue off EU terminals, export berths,
// export plants loading or stopped.
// Data: /data/lng_allocation.json, /data/lng_queue.json, /data/lng_exports.json (Sentinel-1/-2 via Planetary Computer),
// /data/lng.json (GIE ALSI, ENTSOG).
(function(){
const MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const VIOLET="#7a2ff2",GREY="#9a9a9a";
const PAL=["#7a2ff2","#e0312f","#0a84a8","#e08a00","#5a8f29","#000000","#9a9a9a"];
const D=s=>new Date(s+"T00:00:00Z"),S=d=>d.toISOString().slice(0,10);
const add=(s,n)=>{const d=D(s);d.setUTCDate(d.getUTCDate()+n);return S(d);};
const yAgo=s=>{let md=s.slice(5);if(md==="02-29")md="02-28";return(+s.slice(0,4)-1)+"-"+md;};
const fmt=s=>D(s).toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"});
const fmtS=s=>D(s).toLocaleDateString("en-GB",{day:"numeric",month:"short",timeZone:"UTC"});
const mLab=m=>MON[+m.slice(5,7)-1]+" "+m.slice(0,4);
const nf=v=>Math.round(v).toLocaleString("en-GB");
const signed=(v,u="%",dp=0)=>(v>0?"+":v<0?"−":"")+Math.abs(v).toFixed(dp)+u;
const pct=v=>v==null?null:v*100;  // shares are stored as fractions 0–1
const tip={backgroundColor:"#fff",borderColor:"#000",borderWidth:1,titleColor:"#000",bodyColor:"#1d1d1d"};
const set=(id,v)=>{const e=document.getElementById(id);if(e)e.textContent=v;};
const hide=id=>{const e=document.getElementById(id);if(e)e.style.display="none";};
const charts={};
function line(id,labels,sets,o){
  if(charts[id])charts[id].destroy();
  charts[id]=new Chart(document.getElementById(id),{type:"line",data:{labels,datasets:sets},
    options:{responsive:true,maintainAspectRatio:false,animation:false,interaction:{mode:"index",intersect:false},
      scales:{x:{grid:{display:false},ticks:{autoSkip:false,maxRotation:0,callback:(v,i)=>o.xtick(labels[i],i)}},
        y:Object.assign({beginAtZero:true},o.y||{})},
      plugins:{legend:{display:sets.length>1,position:"bottom",labels:{boxWidth:12,boxHeight:2,font:{family:"Archivo",size:12}}},
        tooltip:{...tip,filter:i=>i.parsed.y!=null,callbacks:{title:it=>o.title(labels[it[0].dataIndex]),label:o.label}}}}});
}
// x ticks: years for long ranges, months for a year or less
const tickY=(l,i,labels)=>{const p=labels[i-1];return(!p||p.slice(0,4)!==l.slice(0,4))&&i>0?l.slice(0,4):null;};
const tickM=(l,i,labels)=>{const p=labels[i-1];return(!p||p.slice(5,7)!==l.slice(5,7))&&i>0?MON[+l.slice(5,7)-1]:null;};
async function getJ(u){try{const r=await fetch(u+"?v="+Date.now(),{cache:"no-store"});if(!r.ok)return null;return await r.json();}catch(e){return null;}}
function segs(id,cb){document.querySelectorAll("#"+id+" button").forEach(b=>b.onclick=()=>{document.querySelectorAll("#"+id+" button").forEach(x=>x.classList.toggle("on",x===b));cb(b.dataset.p);});}
function chips(id,items,on,cb){
  const box=document.getElementById(id);
  box.innerHTML=items.map(s=>`<button class="chip${on.has(s.k)?" on":""}" data-k="${s.k}" style="--c:${s.c}"><i></i>${s.n}</button>`).join("");
  box.querySelectorAll(".chip").forEach(b=>b.onclick=()=>{const k=b.dataset.k;if(on.has(k)){if(on.size>1)on.delete(k);}else on.add(k);b.classList.toggle("on",on.has(k));cb();});
}
function cut(labels,per){if(per==="ALL")return 0;const n={"3M":13,"1Y":52,"3Y":156}[per];return Math.max(0,labels.length-n);}

// ---------------------------------------------------------------- 1. allocation (satellite)
function allocation(A){
  if(!A||!A.weekly||!A.weekly.weeks||!A.weekly.weeks.length){["s1","s1b","s4"].forEach(hide);set("k1","—");set("k1s","Satellite series is being rebuilt");return;}
  const W=A.weekly.weeks,eva=A.weekly.europe_vs_asia,lt=A.latest||{};
  const last=lt.europe_vs_asia!=null?lt.europe_vs_asia:eva[eva.length-1];
  set("k1",pct(last).toFixed(0)+"%");
  // The official monthly split is built partly from JODI-Gas (rights reserved), so it is not drawn here; see /lng/balance.
  set("k1s",[lt.change_13w!=null?signed(pct(lt.change_13w),"pp")+" in 13 weeks":null,lt.week?"to "+fmtS(lt.week):null,"by berth time, not volume"].filter(Boolean).join(" · "));
  let per="3Y";
  const draw=()=>{const s=cut(W,per),lab=W.slice(s);
    line("c1",lab,[{label:"Europe vs Asia, 13 weeks",data:eva.slice(s).map(pct),borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:3,pointRadius:0,spanGaps:false}],
      {xtick:(l,i)=>per==="1Y"?tickM(l,i,lab):tickY(l,i,lab),title:l=>"13 weeks to "+fmt(l),label:c=>` Europe: ${c.parsed.y.toFixed(0)}%`,y:{beginAtZero:false,ticks:{callback:v=>v+"%"}}});};
  segs("per1",p=>{per=p;draw();});draw();
  set("c1src",`LNG carriers at the berths of ${A.coverage?A.coverage.import_terminals+" ":""}import terminals on Copernicus Sentinel-1 radar and Sentinel-2 images, every pass, to ${fmt(W[W.length-1])}. Europe's share = Europe / (Europe + Japan, Korea, Taiwan + China + South & South-east Asia). On 2021–2026 data the line tracks the official monthly split at r 0.84 (0.89 for the change from a year earlier) and runs about 3 months ahead of it. Counts berth time, not volume. Contains modified Copernicus Sentinel data ${W[W.length-1].slice(0,4)}.`);
  // basins
  const B=A.basins||{},sh=A.weekly.share||{},keys=Object.keys(B).filter(k=>sh[k]);
  if(keys.length){
    const items=keys.map((k,i)=>({k,n:B[k],c:PAL[i%PAL.length]})),on=new Set(keys.slice(0,3));
    const draw2=()=>{const s=cut(W,"3Y"),lab=W.slice(s);
      line("c1b",lab,items.filter(x=>on.has(x.k)).map(x=>({label:x.n,data:sh[x.k].slice(s).map(pct),borderColor:x.c,backgroundColor:x.c,borderWidth:2.5,pointRadius:0,spanGaps:false})),
        {xtick:(l,i)=>tickY(l,i,lab),title:l=>"Week to "+fmt(l),label:c=>` ${c.dataset.label}: ${c.parsed.y.toFixed(0)}%`,y:{ticks:{callback:v=>v+"%"}}});};
    chips("bas",items,on,draw2);draw2();
    set("c1bsrc","Share of all occupied LNG import berths worldwide, 13 weeks to date, last 3 years. Source: Copernicus Sentinel-1 via Microsoft Planetary Computer, OilRadar berth counts.");
  }else hide("s1b");
  // exports
  const X=A.exports;
  if(X&&X.weeks&&X.occupancy){
    const XW=X.weeks,sup=X.suppliers||{},ks=Object.keys(sup).filter(k=>X.occupancy[k]&&k!=="qatar");  // Qatar (Ras Laffan) is a paid dashboard series
    const items=ks.map((k,i)=>({k,n:sup[k],c:PAL[i%PAL.length]})),on=new Set(ks.slice(0,3));
    const draw4=()=>{const s=cut(XW,"3Y"),lab=XW.slice(s);
      line("c4",lab,items.filter(x=>on.has(x.k)).map(x=>({label:x.n,data:X.occupancy[x.k].slice(s),borderColor:x.c,backgroundColor:x.c,borderWidth:2.5,pointRadius:0,spanGaps:false})),
        {xtick:(l,i)=>tickY(l,i,lab),title:l=>"Week to "+fmt(l),label:c=>` ${c.dataset.label}: ${c.parsed.y.toFixed(1)} ships`});};
    chips("sup",items,on,draw4);draw4();
    set("c4src",`LNG carriers moored at export berths, average per satellite pass, 13 weeks to date, to ${fmt(XW[XW.length-1])}. Qatar's Ras Laffan, berth by berth, is in the OilRadar dashboard. Source: Copernicus Sentinel-1 via Microsoft Planetary Computer, OilRadar berth counts.`);
  }else hide("s4");
}

// ---------------------------------------------------------------- 2. EU unloading (GIE ALSI) and terminal use (ENTSOG)
function unloading(L){
  const a=L&&L.alsi;
  if(!a||!a.available||!a.dates){hide("s2");set("k2","—");set("k2s","GIE ALSI not available today");return;}
  const ds=a.dates,inv=a.inventory_gwh,so=a.sendout,n=ds.length;
  const u=ds.map((_,i)=>i>0&&inv[i]!=null&&inv[i-1]!=null&&so[i]!=null?inv[i]-inv[i-1]+so[i]:null);
  const avg7=x=>x.map((_,i)=>{if(i<6)return null;let s=0;for(let j=i-6;j<=i;j++){if(x[j]==null)return null;s+=x[j];}return s/7;});
  const u7=avg7(u),s7=avg7(so),last=ds[n-1],ix={};ds.forEach((d,i)=>ix[d]=i);
  const sumR=(x,f,t)=>{let s=0,c=0;for(let d=f;d<=t;d=add(d,1)){const i=ix[d];if(i!=null&&x[i]!=null){s+=x[i];c++;}}return c?s:null;};
  const f30=add(last,-29),n30=sumR(u,f30,last),p30=sumR(u,yAgo(f30),yAgo(last));
  set("k2",(n30/1000).toFixed(0)+" TWh");
  set("k2s",(p30?signed((n30/p30-1)*100)+" vs the same days a year ago · ":"")+"to "+fmtS(last)+" · GIE ALSI");
  let per="1Y";
  const draw=()=>{const k={"3M":91,"1Y":365,"3Y":1095}[per],s=Math.max(0,n-k),lab=ds.slice(s);
    line("c2",lab,[{label:"LNG unloaded from ships",data:u7.slice(s),borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:3,pointRadius:0},
      {label:"Send-out into the grid",data:s7.slice(s),borderColor:GREY,backgroundColor:GREY,borderWidth:2,pointRadius:0}],
      {xtick:(l,i)=>per==="3Y"?tickY(l,i,lab):tickM(l,i,lab),title:l=>fmt(l),label:c=>` ${c.dataset.label}: ${nf(c.parsed.y)} GWh/d`});};
  segs("per2",p=>{per=p;draw();});draw();
  set("c2src",`Unloaded = day-to-day change in LNG stocks in EU terminal tanks + send-out, 7-day average, to ${fmt(last)}. Source: GIE ALSI, EU aggregate. Matches Eurostat monthly LNG imports at r 0.98.`);
}
function capOn(t,s){if(!t.cap_periods||!t.cap_periods.length)return t.cap;let v=0,hit=false;for(const[a,b,c]of t.cap_periods)if(a<=s&&s<b){v+=c;hit=true;}return hit?v:t.cap;}
function terminalUse(L){
  const E=L&&L.entsog;if(!E){set("k4","—");return;}
  const T0=D(E.start),Lc=E.complete_through,at=(x,s)=>{const i=Math.round((D(s)-T0)/864e5);return i>=0&&i<x.length?x[i]:null;};
  const f30=add(Lc,-29);let fs=0,cs=0;
  for(const t of Object.values(E.terminals))for(let d=f30;d<=Lc;d=add(d,1)){const f=at(t.flow,d),c=capOn(t,d);if(f!=null&&c){fs+=f;cs+=c;}}
  set("k4",(fs/cs*100).toFixed(0)+"%");set("k4s",`of ${nf(cs/30)} GWh a day send-out capacity · to ${fmtS(Lc)} · ENTSOG`);
}

// ---------------------------------------------------------------- 3. queue off EU terminals (satellite)
function queue(Q){
  if(!Q||!Q.weekly||!Q.weekly.weeks||!Q.weekly.weeks.length){hide("s3");set("k3","—");set("k3s","Satellite series is being rebuilt");return;}
  const W=Q.weekly.weeks,R=Q.regions||{eu:"EU total"},lt=Q.latest||{};
  if(lt.eu!=null){set("k3",lt.eu.toFixed(0));
    set("k3s",["ships per satellite pass, 14 days to "+fmtS(lt.date),lt.eu_norm!=null?`${lt.eu_norm.toFixed(0)} usual for the season`:null].filter(Boolean).join(" · "));}
  // 28-day rolling series (every anchorage seen at least once in the window); weekly values only if it is missing
  const RS=Q.rolling&&Q.rolling.weeks?Q.rolling:null,SER=RS||Q.weekly,WW=SER.weeks,win=RS?`${RS.window_days||28}-day average`:"weekly";
  const NM=RS&&Q.rolling_norm?Q.rolling_norm:(Q.norm||{});
  const regs=Object.keys(R).filter(k=>SER[k]);
  document.getElementById("reg3").innerHTML=regs.map((k,i)=>`<button data-p="${k}"${i===0?' class="on"':""}>${R[k]}</button>`).join("");
  const woy=w=>{const d=D(w);d.setUTCDate(d.getUTCDate()+4-(d.getUTCDay()||7));const y0=Date.UTC(d.getUTCFullYear(),0,1);return Math.ceil(((d-y0)/864e5+1)/7);};  // ISO week of the Friday
  const normAt=w=>{if(!NM.week_of_year)return null;const i=NM.week_of_year.indexOf(woy(w));return i>=0?NM.eu_mean[i]:null;};
  let reg=regs[0];
  const draw=()=>{const sets=[{label:`${R[reg]}, ${win}`,data:SER[reg],borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:2.5,pointRadius:0,spanGaps:false}];
    if(reg==="eu"&&NM.week_of_year)sets.push({label:`Average for the time of year, ${NM.years||Q.norm_years||"past years"}`,data:WW.map(normAt),borderColor:GREY,backgroundColor:GREY,borderWidth:1.5,borderDash:[4,3],pointRadius:0});
    line("c3",WW,sets,{xtick:(l,i)=>tickY(l,i,WW),title:l=>(RS?"28 days to ":"Week to ")+fmt(l),label:c=>` ${c.dataset.label}: ${c.parsed.y.toFixed(1)} ships`});};
  segs("reg3",p=>{reg=p;draw();});draw();
  const nS=(Q.sites||[]).length;
  set("c3src",`Ships 250–370 m long at anchor in ${nS||"the"} anchorage areas off EU LNG import terminals, average per valid Sentinel-1 pass over 28 days, counted only when every anchorage of the region was seen at least once, to ${fmt(W[W.length-1])}. ${Q.caveat?Q.caveat.replace(/\.?$/,"."):""} Contains modified Copernicus Sentinel data ${W[W.length-1].slice(0,4)}, processed by OilRadar via Microsoft Planetary Computer.`);
  const site={};(Q.sites||[]).forEach(s=>site[s.id]=s);
  const rows=(lt.by_site||[]).slice().sort((a,b)=>(b.n_lng||0)-(a.n_lng||0));
  document.getElementById("qTable").innerHTML=rows.length?rows.map(r=>{const s=site[r.id]||{};return`<tr><td>${s.name||r.id}</td><td>${s.country||""}</td><td class="num">${r.n_lng==null?"—":r.n_lng.toFixed(1)}</td><td>${r.pass_utc?fmt(r.pass_utc.slice(0,10)):"—"}</td></tr>`;}).join(""):`<tr><td colspan="4" style="color:var(--muted)">No valid pass in the last 14 days.</td></tr>`;
}

// ---------------------------------------------------------------- 4. export plants: loading or stopped (satellite + analyst check)
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
function exportsTable(X){
  if(!X||!X.terminals||!X.terminals.length){hide("s5");return;}
  const M=X.monthly||{},two=v=>v==null?"—":v.toFixed(2);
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
  document.getElementById("xTable").innerHTML=X.terminals.map(t=>{const[c,l]=st(t);
    return`<tr><td>${esc(t.name)}</td><td>${esc(t.country)}</td><td class="num">${two(t.carriers_21d)}</td><td class="num">${two(t.usual)}</td><td>${spark(t.id)}</td><td><span class="xs ${c}">${esc(l)}</span></td><td class="num">${t.shortest_stop_weeks==null?"—":Math.ceil(t.shortest_stop_weeks)+" wk"}</td></tr>`;}).join("");
  const n=X.counts||{},tot=X.terminals.length,stop=(n.stopped||0)+(n.idle||0),chk=n.checking||0;
  document.getElementById("xSum").innerHTML=`<b>${n.usual||0}</b> of ${tot} plants show no sign of a stop · <b>${stop}</b> stopped or idle (checked on the images) · <b>${chk}</b> being checked · to ${esc(fmt(X.as_of))}`;
  const E=(X.events||[]);
  if(E.length){document.getElementById("xEvents").hidden=false;
    const nm={};X.terminals.forEach(t=>nm[t.id]=t.name);const what={stop:"Stop",restart:"Restart",start:"Start-up",idle:"Idle"};
    document.getElementById("xEvTable").innerHTML=E.map(e=>`<tr><td>${esc(nm[e.terminal]||e.terminal)}</td><td>${esc(what[e.kind]||e.kind)}</td><td>${esc(fmt(e.start))}</td><td>${e.end?esc(fmt(e.end)):"—"}</td><td>${e.seen?esc(fmt(e.seen)):"—"}</td><td>${esc(e.note||"")}</td></tr>`).join("");}
  set("c5src",`Carriers per pass: LNG carriers moored at the plant's loading berths, average per valid Sentinel-1 radar or Sentinel-2 optical pass. Usual: the same plant 6 months to 1 month before. Sees stops from: how long a full stop must last before it stands out from chance at this plant's usual traffic and number of passes. Stops shorter than that, such as most hurricane shutdowns, are not visible. Qatar's Ras Laffan is in the OilRadar dashboard. Contains modified Copernicus Sentinel data ${X.as_of.slice(0,4)}, processed by OilRadar via Microsoft Planetary Computer.`);
}

async function init(){
  const [L,A,Q,X]=await Promise.all([getJ("/data/lng.json"),getJ("/data/lng_allocation.json"),getJ("/data/lng_queue.json"),getJ("/data/lng_exports.json")]);
  const ld=document.getElementById("loadingState");
  if(!L&&!A&&!Q){ld.innerHTML=`<div class="loading-text" style="color:#c4262e">Failed to load data</div>`;return;}
  ld.style.display="none";document.getElementById("mainContent").style.display="block";
  for(const f of [()=>allocation(A),()=>unloading(L),()=>terminalUse(L),()=>queue(Q),()=>exportsTable(X)]){try{f();}catch(e){console.error(e);}}
  const obs=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting)e.target.classList.add("on");}),{threshold:0.05});
  document.querySelectorAll(".reveal").forEach(el=>obs.observe(el));
}
init();
})();
