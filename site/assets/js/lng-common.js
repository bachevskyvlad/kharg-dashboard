/* Shared by /lng, /lng/asia, /lng/suppliers and /lng/balance. Data: /data/lng_world.json (monthly, bcm). */
const MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const C={violet:"#7a2ff2",red:"#e0312f",teal:"#0a84a8",orange:"#e08a00",green:"#5a8f29",black:"#000000",grey:"#9a9a9a"};
const $=id=>document.getElementById(id);
const set=(id,v)=>{const e=$(id);if(e)e.textContent=v;};
const mLab=m=>MON[+m.slice(5)-1]+" "+m.slice(0,4);
const mAdd=(m,n)=>{let y=+m.slice(0,4),k=+m.slice(5)-1+n;y+=Math.floor(k/12);k=((k%12)+12)%12;return y+"-"+String(k+1).padStart(2,"0");};
const mRange=(a,b)=>{const o=[];for(let m=a;m<=b;m=mAdd(m,1))o.push(m);return o;};
const num=(v,d=1)=>Math.abs(v).toLocaleString("en-GB",{minimumFractionDigits:d,maximumFractionDigits:d});
const val=(v,d=1)=>(v<0?"−":"")+num(v,d);
const diff=(v,d=1)=>(+v.toFixed(d)>0?"+":+v.toFixed(d)<0?"−":"")+num(v,d);
const pct=(a,b)=>{if(!b)return"—";const p=(a/b-1)*100;return Math.abs(p)>=300?"×"+(a/b).toFixed(1):diff(p,0)+"%";};
const lastOf=v=>Object.keys(v).sort().pop();
// sum over months; null when any month is missing, so a gap never looks like a fall
const sumM=(v,ms)=>{let s=0;for(const m of ms){if(v[m]==null)return null;s+=v[m];}return s;};
const addUp=(list,from)=>{const o={};for(const m of Object.keys(list[0]))if(m>=from&&list.every(v=>v[m]!=null))o[m]=list.reduce((s,v)=>s+v[m],0);return o;};
const prevY=ms=>ms.map(m=>mAdd(m,-12));
const span=ms=>ms.length===1?mLab(ms[0]):ms[0].slice(0,4)===ms[ms.length-1].slice(0,4)?`${MON[+ms[0].slice(5)-1]}–${mLab(ms[ms.length-1])}`:`${mLab(ms[0])} – ${mLab(ms[ms.length-1])}`;
const tip={backgroundColor:"#fff",borderColor:"#000",borderWidth:1,titleColor:"#000",bodyColor:"#1d1d1d"};
const charts={};
function draw(id,cfg){if(charts[id])charts[id].destroy();charts[id]=new Chart($(id),cfg);return charts[id];}

/* Lines by month with a period switch and country chips.
   o: {id, per, chips, series:[{k,n,c,v,dash}], on:[keys], unit, dec, start} */
function lineChips(o){
  let per=o.start||"3Y";const on=new Set(o.on||o.series.map(s=>s.k)),dec=o.dec==null?1:o.dec;
  const last=o.series.map(s=>lastOf(s.v)).sort().pop(),first=o.series.map(s=>Object.keys(s.v).sort()[0]).sort()[0];
  const box=$(o.chips);
  box.innerHTML=o.series.map(s=>`<button class="chip" data-k="${s.k}" style="--c:${s.c}"><i></i>${s.n}</button>`).join("");
  const render=()=>{
    box.querySelectorAll(".chip").forEach(b=>b.classList.toggle("on",on.has(b.dataset.k)));
    if(o.per)document.querySelectorAll(`#${o.per} button`).forEach(b=>b.classList.toggle("on",b.dataset.p===per));
    const n={"1Y":13,"3Y":36,"5Y":60,"All":999}[per];
    const from=[first,mAdd(last,1-n)].sort().pop(),labels=mRange(from,last),narrow=innerWidth<700;
    draw(o.id,{type:"line",data:{labels,datasets:o.series.filter(s=>on.has(s.k)).map(s=>({label:s.n,data:labels.map(m=>s.v[m]??null),borderColor:s.c,backgroundColor:s.c,
        borderWidth:s.w||2.5,pointRadius:labels.length<14?2.5:0,pointHoverRadius:4,spanGaps:false,segment:s.dashFrom?{borderDash:c=>labels[c.p1DataIndex]>=s.dashFrom?[5,4]:undefined}:undefined}))},
      options:{responsive:true,maintainAspectRatio:false,animation:false,layout:{padding:{right:8}},interaction:{mode:"index",intersect:false},
        scales:{x:{grid:{display:false},ticks:{autoSkip:false,maxRotation:0,callback:(v,i)=>{const l=labels[i];if(labels.length<14)return narrow&&i%2?null:MON[+l.slice(5)-1]+(i===0||l.slice(5)==="01"?" "+l.slice(0,4):"");return l.slice(5)==="01"?l.slice(0,4):null;}}},
          y:{beginAtZero:true,max:o.max,ticks:{callback:v=>val(v,v%1?1:0)+(o.suffix||"")}}},
        plugins:{legend:{display:false},tooltip:{...tip,filter:i=>i.parsed.y!=null,callbacks:{title:it=>mLab(labels[it[0].dataIndex])+(o.tipNote?o.tipNote(labels[it[0].dataIndex]):""),label:c=>` ${c.dataset.label}: ${val(c.parsed.y,dec)}${o.suffix||" "+o.unit}`}}}}});
  };
  box.querySelectorAll(".chip").forEach(b=>b.onclick=()=>{const k=b.dataset.k;if(on.has(k)){if(on.size>1)on.delete(k);}else on.add(k);render();});
  if(o.per)document.querySelectorAll(`#${o.per} button`).forEach(b=>b.onclick=()=>{per=b.dataset.p;render();});
  render();
}

/* Two bars per country: this period and the same months a year earlier. rows:[{n,a,b}] */
function pairBars(id,wrap,rows,la,lb){
  rows=rows.slice().sort((x,y)=>y.a-x.a);
  $(wrap).style.height=(rows.length*36+60)+"px";
  const top=Math.max(...rows.map(r=>Math.max(r.a,r.b)));
  const labels={id:"v",afterDatasetsDraw(ch){const x=ch.ctx;x.save();x.font="600 12px Archivo, sans-serif";x.fillStyle="#000";x.textBaseline="middle";
    ch.getDatasetMeta(0).data.forEach((b,i)=>{const e=Math.max(b.x,ch.getDatasetMeta(1).data[i].x);x.fillText(`${num(rows[i].a)}  ${rows[i].b>0?pct(rows[i].a,rows[i].b):"(0 a year earlier)"}`,e+8,b.y+6);});x.restore();}};
  draw(id,{type:"bar",plugins:[labels],data:{labels:rows.map(r=>r.n),datasets:[{label:la,data:rows.map(r=>r.a),backgroundColor:C.violet,barThickness:11},{label:lb,data:rows.map(r=>r.b),backgroundColor:"#bdbdbd",barThickness:11}]},
    options:{indexAxis:"y",responsive:true,maintainAspectRatio:false,animation:false,
      scales:{x:{beginAtZero:true,max:Math.ceil(top*(innerWidth<700?1.45:1.18)),ticks:{includeBounds:false,callback:v=>val(v,0)}},y:{grid:{display:false},ticks:{color:"#000",autoSkip:false}}},
      plugins:{legend:{display:true,position:"top",align:"start"},tooltip:{...tip,callbacks:{label:c=>` ${c.dataset.label}: ${num(c.parsed.x)} bcm`}}}}});
}

/* One line per calendar year */
function yearLines(id,v,years=3){
  const ly=+lastOf(v).slice(0,4),col=[C.violet,C.black,"#bdbdbd"];
  const sets=[];for(let i=years-1;i>=0;i--){const y=ly-i;sets.push({label:String(y),data:MON.map((_,k)=>v[y+"-"+String(k+1).padStart(2,"0")]??null),borderColor:col[i],backgroundColor:col[i],borderWidth:i?2:3,pointRadius:i?0:3,pointHoverRadius:4,spanGaps:false});}
  draw(id,{type:"line",data:{labels:MON,datasets:sets},options:{responsive:true,maintainAspectRatio:false,animation:false,layout:{padding:{right:8}},interaction:{mode:"index",intersect:false},
    scales:{x:{grid:{display:false},ticks:{maxRotation:0}},y:{beginAtZero:true,ticks:{callback:x=>val(x,x%1?1:0)}}},
    plugins:{legend:{display:true,position:"top",align:"start",reverse:true},tooltip:{...tip,filter:i=>i.parsed.y!=null,callbacks:{label:c=>` ${c.dataset.label}: ${num(c.parsed.y)} bcm`}}}}});
}

/* Change against a year earlier, one bar per country. rows:[{n,a,b}] */
function changeBars(id,wrap,rows,lim){
  rows=rows.map(r=>({...r,d:r.a-r.b})).sort((x,y)=>y.d-x.d);
  $(wrap).style.height=(rows.length*30+36)+"px";
  const labels={id:"v",afterDatasetsDraw(ch){const x=ch.ctx,z=ch.scales.x.getPixelForValue(0);x.save();x.fillStyle="#000";x.fillRect(z-.5,ch.chartArea.top,1,ch.chartArea.height);x.font="600 12px Archivo, sans-serif";x.fillStyle="#000";x.textBaseline="middle";
    ch.getDatasetMeta(0).data.forEach((b,i)=>{const pos=rows[i].d>=0;x.textAlign=pos?"left":"right";x.fillText(diff(rows[i].d)+(innerWidth<700?"":` (${pct(rows[i].a,rows[i].b)})`),pos?Math.max(b.x,z)+6:Math.min(b.x,z)-6,b.y);});x.restore();}};
  const ch=draw(id,{type:"bar",plugins:[labels],data:{labels:rows.map(r=>r.n),datasets:[{data:rows.map(r=>r.d),backgroundColor:rows.map(r=>r.d>=0?C.violet:C.black),barThickness:16}]},
    options:{indexAxis:"y",responsive:true,maintainAspectRatio:false,animation:false,
      scales:{x:{min:lim[0],max:lim[1],ticks:{includeBounds:false,callback:v=>diff(v,0)}},y:{border:{display:false},grid:{display:false},ticks:{color:"#000",autoSkip:false}}},
      plugins:{legend:{display:false},tooltip:{...tip,callbacks:{label:c=>{const r=rows[c.dataIndex];return` ${num(r.a)} bcm, a year earlier ${num(r.b)} bcm`;}}}}}});
  ch.options.scales.y.border.display=false;ch.update(); // the axis line is the zero line, not the left edge
}
// axis limits with room for the value labels
function limits(rows){const d=rows.map(r=>r.a-r.b),lo=Math.min(0,...d),hi=Math.max(0,...d),r=hi-lo||1,k=innerWidth<700?.3:.36;
  return[Math.floor(lo-(lo<0?r*k:r*.04)),Math.ceil(hi+r*k)];}

async function start(build,urls=["/data/lng_world.json"]){
  const fail=t=>{$("loadingState").style.display="flex";$("loadingState").innerHTML=`<div class="loading-text" style="color:#c4262e">${t}</div>`;};
  let d;
  try{d=await Promise.all(urls.map(async u=>{const r=await fetch(u+"?v="+Date.now(),{cache:"no-store"});if(!r.ok)throw new Error("HTTP "+r.status);return r.json();}));}
  catch(e){return fail("Failed to load data · "+e.message);}
  $("loadingState").style.display="none";$("mainContent").style.display="block";
  const run=()=>{try{build(...d);}catch(e){console.error(e);fail("JS error: "+e.message);}};
  run();
  let w=innerWidth,t;addEventListener("resize",()=>{clearTimeout(t);t=setTimeout(()=>{if((w<700)!==(innerWidth<700)){w=innerWidth;run();}},200);});
}

const qatarNote=o=>`Qatar: JODI reports a higher level than the GIIGNL annual tonnage, so its monthly series is scaled to the GIIGNL total for ${o.coverage.year} (factor ${o.qatar_factor.toFixed(2)}).`;
