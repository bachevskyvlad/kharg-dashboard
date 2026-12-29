// LNG cargo calculator (/lng/calculator): netbacks Europe vs Asia for a US Gulf cargo, switching levels, EU storage refill.
// Data: /data/lng_calc.json (scripts/lng_calc.py: Yahoo Finance futures, World Bank, GIE AGSI+, OilRadar satellite counts).
// All arithmetic runs here, so the visitor's freight rate and assumptions change every number on the page.
(function(){
const MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const VIOLET="#7a2ff2";
const NM={eu:4950,panama:9200,cape:15900};       // Sabine Pass to Rotterdam / Tokyo, nautical miles
const MMBTU_PER_M3=21.5, MWH_PER_MMBTU=0.293071;
const COAL_MMBTU_T=23.81;                          // 6,000 kcal/kg coal
const EFF=[1.375,1.657];                           // gas plant / coal plant efficiency
const D=s=>new Date(s+"T00:00:00Z");
const fmt=s=>s?D(s).toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"}):"—";
const fmtS=s=>s?D(s).toLocaleDateString("en-GB",{day:"numeric",month:"short",timeZone:"UTC"}):"—";
const mLab=m=>m?MON[+m.slice(5,7)-1]+" "+m.slice(0,4):"—";
const ok=v=>typeof v==="number"&&isFinite(v);
const usd=(v,dp=2)=>ok(v)?(v<0?"−":"")+"$"+Math.abs(v).toFixed(dp):"—";
const sgn=(v,dp=2)=>ok(v)?(v>0?"+":v<0?"−":"")+"$"+Math.abs(v).toFixed(dp):"—";
const num=(v,dp=0)=>ok(v)?(v<0?"−":"")+Math.abs(v).toLocaleString("en-GB",{minimumFractionDigits:dp,maximumFractionDigits:dp}):"—";
const set=(id,v)=>{const e=document.getElementById(id);if(e)e.textContent=v;};
const html=(id,v)=>{const e=document.getElementById(id);if(e)e.innerHTML=v;};
const $=id=>document.getElementById(id);
const tip={backgroundColor:"#fff",borderColor:"#000",borderWidth:1,titleColor:"#000",bodyColor:"#1d1d1d"};
let J=null, A={rate:60000,route:"panama",cargo:174000,speed:17,boil:0.10,port:0.30,canal:0.80,fee:2.50,target:90};
let c1=null, c3=null;

async function getJ(u){try{const r=await fetch(u+"?v="+Date.now(),{cache:"no-store"});if(!r.ok)return null;return await r.json();}catch(e){return null;}}
const P=k=>J&&J.prices&&J.prices[k]?J.prices[k].v:null;
const PD=k=>J&&J.prices&&J.prices[k]?J.prices[k].date:null;

// ---------------------------------------------------------------- voyage cost, USD per delivered MMBtu
function voyage(nm,canal){
  const hh=P("hh"), days=nm/(A.speed*24), load=A.cargo*MMBTU_PER_M3;
  const lost=Math.min(0.5,A.boil/100*days), delivered=load*(1-lost);
  const charter=A.rate*(2*days+3), fees=(A.port+canal)*1e6;
  const boilCost=ok(hh)?lost*load*1.15*hh:0;
  return {days, delivered, cost:(charter+fees+boilCost)/delivered};
}
function calc(){
  const ttf=P("ttf"), jkm=P("jkm"), hh=P("hh");
  const eu=voyage(NM.eu,0), as=A.route==="panama"?voyage(NM.panama,A.canal):voyage(NM.cape,0);
  const ne=ok(ttf)?ttf-eu.cost:null, na=ok(jkm)?jkm-as.cost:null;
  return {ttf,jkm,hh,eu,as,ne,na,be:as.cost-eu.cost,spread:ok(ttf)&&ok(jkm)?jkm-ttf:null};
}

// ---------------------------------------------------------------- 1. netbacks
function netbacks(R){
  set("eP",usd(R.ttf)); set("aP",usd(R.jkm));
  set("eDays","Shipping, "+R.eu.days.toFixed(0)+" days");
  set("aDays","Shipping, "+R.as.days.toFixed(0)+" days via "+(A.route==="panama"?"Panama":"the Cape"));
  set("eS","−"+usd(R.eu.cost)); set("aS","−"+usd(R.as.cost));
  set("eN",usd(R.ne)); set("aN",usd(R.na));
  if(!ok(R.ne)||!ok(R.na)){set("vWin","—");set("vDiff","Prices not available");set("vTxt","");set("k1","—");return;}
  const win=R.ne>=R.na?"Europe":"Asia", d=Math.abs(R.ne-R.na), perCargo=d*R.eu.delivered/1e6;
  set("vWin",win+" pays more");
  set("vDiff","by "+usd(d)+" per MMBtu ≈ $"+perCargo.toFixed(1)+"M per cargo");
  set("vTxt","Asia needs JKM at least "+usd(R.be)+" above TTF to pull this cargo. Now JKM is "+(R.spread>=0?usd(R.spread)+" above":usd(-R.spread)+" below")+" TTF.");
  set("k1",win); set("k1s","by "+usd(d)+"/MMBtu ≈ $"+perCargo.toFixed(1)+"M a cargo, at $"+Math.round(A.rate/1000)+"k/day");
  set("k2",sgn(R.spread)); set("k2s","Asia needs "+sgn(R.be)+" to win, via "+(A.route==="panama"?"Panama":"the Cape"));
  set("c1src",`JKM and TTF front-month futures (Yahoo Finance), TTF converted at the EUR/USD rate. Latest close: TTF ${usd(R.ttf)} (${fmtS(PD("ttf"))}), JKM ${usd(R.jkm)} (${fmtS(PD("jkm"))}), Henry Hub ${usd(R.hh)}. The dashed line is today's shipping difference at your inputs; JKM and TTF front months can be for different delivery months.`);
  spreadChart(R.be);
}
function spreadChart(be){
  const S=J.spread; if(!S||!S.dates||!S.dates.length){$("c1").parentNode.style.display="none";return;}
  const lab=S.dates, beLine=lab.map(()=>+be.toFixed(2));
  if(c1){c1.data.datasets[1].data=beLine;c1.update("none");return;}
  c1=new Chart($("c1"),{type:"line",data:{labels:lab,datasets:[
      {label:"JKM − TTF",data:S.jkm_ttf,borderColor:"#000",backgroundColor:"#000",borderWidth:2,pointRadius:0},
      {label:"Asia wins above this line",data:beLine,borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:2,borderDash:[6,5],pointRadius:0}]},
    options:{responsive:true,maintainAspectRatio:false,animation:false,interaction:{mode:"index",intersect:false},
      scales:{x:{grid:{display:false},ticks:{autoSkip:false,maxRotation:0,callback:(v,i)=>{const l=lab[i],p=lab[i-1];if(!(i>0&&p&&p.slice(5,7)!==l.slice(5,7)))return null;const m=+l.slice(5,7);if(window.innerWidth<700&&(m-1)%3)return null;return MON[m-1]+(m===1&&window.innerWidth>=700?" "+l.slice(0,4):"");}}},
        y:{grid:{color:c=>c.tick.value===0?"#000":"#e3e3e3"},ticks:{callback:v=>(v<0?"−$":"$")+Math.abs(v)}}},
      plugins:{legend:{position:"bottom",labels:{boxWidth:14,boxHeight:2,font:{family:"Archivo",size:12}}},
        tooltip:{...tip,callbacks:{title:it=>fmt(lab[it[0].dataIndex]),label:c=>" "+c.dataset.label+": "+sgn(c.parsed.y)}}}}});
}

// ---------------------------------------------------------------- 2. switching levels
function switching(R){
  const hh=R.hh, jkm=R.jkm, ttf=R.ttf, C=J.coal||{}, jp=J.japan_lng||{};
  const rows=[];
  if(ok(hh)){
    const lvl=1.15*hh, nb=Math.min(ok(R.ne)?R.ne:Infinity,ok(R.na)?R.na:Infinity);
    rows.push({k:"us",name:"US cargo cancellation (115% of Henry Hub)",lo:lvl,hi:lvl,
      say:ok(nb)&&nb<lvl?"A netback is below the gas cost: US buyers start cancelling cargoes.":"Both netbacks are far above the gas cost: every US cargo gets lifted."});
    const full=lvl+A.fee+R.eu.cost;
    rows.push({k:"full",name:"US full cost delivered to Europe (gas + liquefaction fee + shipping)",lo:full,hi:full,
      say:ok(ttf)&&ttf>full?"TTF covers the full cost of new US supply: new offtake contracts pay.":"TTF is below the full cost of new US supply: new projects need contract prices above spot."});
  }
  if(ok(C.sa_usd_t)){
    const lo=C.sa_usd_t/COAL_MMBTU_T*EFF[0], hi=C.sa_usd_t/COAL_MMBTU_T*EFF[1];
    rows.push({k:"coal",name:`India: gas vs imported coal (Richards Bay $${C.sa_usd_t.toFixed(0)}/t, ${mLab(C.sa_month)})`,lo,hi,
      say:!ok(jkm)?"":jkm>hi?"LNG is dearer than coal for Indian power: India burns less gas and buys less LNG.":jkm<lo?"LNG is cheaper than coal for Indian power: India adds gas-fired output and LNG.":"LNG is in the switching zone: Indian gas demand swings with every move in JKM."});
  }
  if(ok(jp.v)){
    rows.push({k:"jp",name:`Japan: average LNG import price, mostly oil-linked contracts (${mLab(jp.month)})`,lo:jp.v,hi:jp.v,
      say:!ok(jkm)?"":jkm>jp.v?"Spot is dearer than contract gas: Japan and Korea take full contract volumes and buy little spot.":"Spot is cheaper than contract gas: Japanese and Korean buyers add spot cargoes."});
  }
  const lvl=r=>r.lo===r.hi?usd(r.lo):usd(r.lo,1)+"–"+usd(r.hi,1).slice(1);
  const vs=r=>{if(!ok(jkm))return"—";const m=(r.lo+r.hi)/2,x=jkm/m;return x>=1.05?x.toFixed(1)+"× above":x<=0.95?(1/x).toFixed(1)+"× below":"at the level";};
  html("swBody",rows.map(r=>`<tr><th scope="row">${r.name}</th><td class="num">${lvl(r)}</td><td class="num">${vs(r)}</td><td>${r.say}</td></tr>`).join("")||`<tr><td colspan="4">Inputs not available.</td></tr>`);
  // scale: levels and today's prices on one axis
  const marks=[...rows.map(r=>({lo:r.lo,hi:r.hi,k:r.k,l:{us:"US cancel",full:"US full cost",coal:"India coal",jp:"Japan contract"}[r.k]}))];
  const pts=[ok(ttf)?{v:ttf,l:"TTF"}:null,ok(jkm)?{v:jkm,l:"JKM"}:null].filter(Boolean);
  const max=Math.ceil(Math.max(...marks.map(m=>m.hi),...pts.map(p=>p.v),10)*1.1/2)*2;
  const x=v=>(v/max*100).toFixed(2)+"%";
  let h=`<div class="sc-axis">`;
  for(let t=0;t<max;t+=max>30?5:2)h+=`<span class="sc-t" style="left:${x(t)}">$${t}</span>`;
  h+=`</div>`;
  // labels on up to three rows, so that neighbours do not overlap
  const W=$("scale").clientWidth||900, ends=[-1e9,-1e9,-1e9];
  marks.slice().sort((a,b)=>a.lo+a.hi-b.lo-b.hi).forEach(m=>{
    h+=m.hi>m.lo?`<div class="sc-band sc-${m.k}" style="left:${x(m.lo)};width:calc(${x(m.hi)} - ${x(m.lo)})"></div>`:`<div class="sc-line sc-${m.k}" style="left:${x(m.lo)}"></div>`;
    const cx=(m.lo+m.hi)/2/max*W, half=m.l.length*3.6+6;
    let r=ends.findIndex(e=>cx-half>e+8); if(r<0)r=ends.indexOf(Math.min(...ends));
    ends[r]=cx+half;
    h+=`<span class="sc-lab sc-${m.k}" style="left:${x((m.lo+m.hi)/2)};top:${r*20}px;--h:${49-r*20}px">${m.l}</span>`;});
  const sp=pts.slice().sort((a,b)=>a.v-b.v);
  sp.forEach((p,i)=>{h+=`<div class="sc-pt" style="left:${x(p.v)}"></div><span class="sc-plab ${p.v/max>0.6?"l":"r"}" style="left:${x(p.v)};top:${88+i*18}px">${p.l} ${usd(p.v)}</span>`;});
  html("scale",h);
  set("c2src",`Henry Hub ${usd(hh)} (${fmtS(PD("hh"))}), JKM ${usd(jkm)}, TTF ${usd(ttf)}. Coal and Japan import price: World Bank Pink Sheet, monthly averages. Liquefaction fee and shipping from your assumptions above.`);
}

// ---------------------------------------------------------------- 3. satellites
function flows(R){
  const F=J.flows||{};
  const share=F.europe_vs_asia, ch=F.change_13w;
  set("aVal",ok(share)?(share*100).toFixed(0)+"%"+(ok(ch)?" ("+(ch>=0?"+":"−")+Math.abs(ch*100).toFixed(1)+" pp in 13 weeks)":""):"—");
  if(ok(F.queue_eu)){
    set("qVal",F.queue_eu.toFixed(0)+(ok(F.queue_norm)?" vs "+F.queue_norm.toFixed(0)+" usual":""));
    set("qBig",F.queue_eu.toFixed(1));
    const d=ok(F.queue_norm)&&F.queue_norm>0?(F.queue_eu/F.queue_norm-1)*100:null;
    set("qSub",(ok(F.queue_norm)?"usual for the season "+F.queue_norm.toFixed(1)+(ok(d)?" · "+(d>=0?"+":"−")+Math.abs(d).toFixed(0)+"%":""):"")+" · 14 days to "+fmtS(F.queue_date));
  }
  if(ok(R.ne)&&ok(R.na)&&ok(ch)){
    const eu=R.ne>=R.na, up=ch>0;
    set("s3sub",eu&&up?"Yes. Europe pays more for a US cargo, and Europe's share of LNG arrivals is rising.":
      !eu&&!up?"Yes. Asia pays more for a US cargo, and Europe's share of LNG arrivals is falling.":
      eu?"Not yet. Europe pays more, but Europe's share of LNG arrivals is still falling. Ships react to price gaps weeks later.":
      "Not yet. Asia pays more, but Europe's share of LNG arrivals is still rising. Ships react to price gaps weeks later.");
  }
  const W=F.alloc_weeks||[], V=(F.alloc_series||[]).map(v=>ok(v)?v*100:null);
  if(!W.length||c3)return;
  c3=new Chart($("c3"),{type:"line",data:{labels:W,datasets:[{label:"Europe vs Asia",data:V,borderColor:VIOLET,backgroundColor:VIOLET,borderWidth:3,pointRadius:0,spanGaps:false}]},
    options:{responsive:true,maintainAspectRatio:false,animation:false,interaction:{mode:"index",intersect:false},
      scales:{x:{grid:{display:false},ticks:{autoSkip:false,maxRotation:0,callback:(v,i)=>{const l=W[i],p=W[i-1];return i>0&&p&&p.slice(5,7)!==l.slice(5,7)?MON[+l.slice(5,7)-1]:null;}}},
        y:{ticks:{callback:v=>v+"%"}}},
      plugins:{legend:{display:false},tooltip:{...tip,callbacks:{title:it=>"13 weeks to "+fmt(W[it[0].dataIndex]),label:c=>" Europe: "+c.parsed.y.toFixed(1)+"%"}}}}});
}

// ---------------------------------------------------------------- 4. storage
function storage(R){
  const S=J.storage; if(!S){set("s4sub","Storage data not available.");return;}
  const se=S.season||{}, Y=se.years||[];
  const gap=ok(S.norm)?S.full-S.norm:null;
  set("k3",ok(gap)?(gap>0?"+":"−")+Math.abs(gap).toFixed(1)+" pp":"—");
  set("k3s",S.full.toFixed(1)+"% full vs "+(ok(S.norm)?S.norm.toFixed(1)+"% norm":"—")+", "+fmtS(S.date));
  const mean=k=>Y.length?Y.reduce((a,y)=>a+y[k],0)/Y.length:null;
  const fall=mean("fall_twh"), inj=mean("injection_twh"), cap=S.cap_twh;
  const winter=se.days_to_start>0;
  const startTwh=winter&&ok(fall)?S.twh-fall:S.twh;
  const falls=Y.map(y=>y.fall_twh), lo=winter?(S.twh-Math.max(...falls))/cap*100:null, hi=winter?(S.twh-Math.min(...falls))/cap*100:null;
  const paceStart=winter&&ok(S.net_withdrawal_gwh_d)?(S.twh-S.net_withdrawal_gwh_d*se.days_to_start/1000)/cap*100:null;
  set("s4sub",`EU storage is ${S.full.toFixed(1)}% full against a 5-year norm of ${ok(S.norm)?S.norm.toFixed(1)+"%":"—"} (${fmt(S.date)}).`+
    (winter?` After an average winter from here it would be about ${(startTwh/cap*100).toFixed(0)}% on 1 April (${lo.toFixed(0)}–${hi.toFixed(0)}% over the last five winters; ${ok(paceStart)?paceStart.toFixed(0)+"% at today's pace":""}).`:""));
  const perCargo=voyage(NM.eu,0).delivered*MWH_PER_MMBTU/1e6;    // TWh per cargo
  const need=A.target/100*cap-startTwh, extra=need-inj, n=extra/perCargo;
  const maxInj=Math.max(...Y.map(y=>y.injection_twh));
  set("cBig",ok(n)?(n>0?"+"+num(n)+" extra cargoes":"No extra cargoes needed"):"—");
  set("cTxt",ok(need)?`To reach ${A.target}% on 1 November Europe must inject ${num(need)} TWh ${winter?"from 1 April":"from today"}, against ${num(inj)} TWh in an average summer (most: ${num(maxInj)} TWh). One cargo ≈ ${perCargo.toFixed(2)} TWh.`:"—");
  set("k4",ok(n)?(n>0?"+"+num(n):"0"):"—"); set("k4s","for "+A.target+"% full on 1 Nov, on an average winter");
  html("yrBody",Y.slice().sort((a,b)=>b.year-a.year).map(y=>`<tr><td>${y.year-1}–${String(y.year).slice(2)}</td><td class="num">${winter?num(y.fall_twh):"—"}</td><td class="num">${num(y.injection_twh)}</td></tr>`).join(""));
  const G=J.signal;
  if(G&&ok(G.up_share)){
    set("sigBig",`With storage this far below norm, TTF was higher a month later ${(G.up_share*100).toFixed(0)}% of the time.`);
    set("sigTxt",`Past days with a storage gap within ${G.near_pp} pp of today's (${G.gap_pp<0?"−":"+"}${Math.abs(G.gap_pp)} pp): ${(G.years||[]).join(", ")}. Median change in a month ${G.median_pct>0?"+":""}${G.median_pct}%. A model refitted every month since ${String(G.oos_from).slice(0,4)} called the direction right on ${(G.walkforward_hit*100).toFixed(0)}% of days. Of about 1,700 hypotheses we tested, this is the only one that held up.`);
  }else{$("sigBig").closest(".signal").style.display="none";}
}

// ---------------------------------------------------------------- inputs
function readInputs(){
  ["rate","cargo","speed","boil","port","canal","fee"].forEach(k=>{const v=parseFloat($(k).value);if(isFinite(v)&&v>=0)A[k]=v;});
  if(A.speed<5)A.speed=5;
}
function render(){const R=calc();netbacks(R);switching(R);flows(R);storage(R);}
function wire(){
  ["cargo","speed","boil","port","canal","fee"].forEach(k=>$(k).addEventListener("input",()=>{readInputs();render();}));
  $("rate").addEventListener("input",()=>{readInputs();$("rateR").value=A.rate;render();});
  $("rateR").addEventListener("input",()=>{$("rate").value=$("rateR").value;readInputs();render();});
  const seg=(id,cb)=>document.querySelectorAll("#"+id+" button").forEach(b=>b.onclick=()=>{document.querySelectorAll("#"+id+" button").forEach(x=>x.classList.toggle("on",x===b));cb(b.dataset.p);render();});
  seg("route",p=>A.route=p); seg("target",p=>A.target=+p);
  let rt=null; window.addEventListener("resize",()=>{clearTimeout(rt);rt=setTimeout(()=>switching(calc()),150);});
}
(async function(){
  J=await getJ("/data/lng_calc.json");
  $("loadingState").style.display="none";
  if(!J){html("mainContent",'<p class="sec-empty">Calculator data is not available right now.</p>');$("mainContent").style.display="block";return;}
  $("mainContent").style.display="block";
  wire(); render();
})();
})();
