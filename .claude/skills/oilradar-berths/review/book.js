const steps=[...document.querySelectorAll('section.step')];const intro=document.querySelector('section.intro');
const tabs=[...document.querySelectorAll('.tab')];const KEY='oilradar_book_'+document.documentElement.dataset.key;
const ST={};let cur=-1,row=0;const seen=new Set();
steps.forEach((s,i)=>{if(!s.dataset.meta)return;const m=JSON.parse(s.dataset.meta);ST[i]={m,D:{},added:[],q:'ok'};
 s.querySelectorAll('.verdict .q').forEach(b=>b.onclick=()=>setq(i,b.dataset.q));
 s.querySelectorAll('tr[data-n]').forEach(r=>{const n=r.dataset.n;ST[i].D[n]={v:'ok',c:''};
  r.querySelectorAll('button').forEach(b=>b.onclick=()=>{setv(i,n,b.dataset.v)});r.querySelector('select').onchange=e=>{ST[i].D[n].c=e.target.value;save();bar()}});
 const ov=s.querySelector('.ov'),w=s.querySelector('.ovw');ov.onclick=e=>{const b=ov.getBoundingClientRect(),fx=(e.clientX-b.left)/b.width,fy=(e.clientY-b.top)/b.height,A=ST[i].added;
  const j=A.findIndex(p=>Math.hypot((p.fx-fx)*b.width,(p.fy-fy)*b.height)<14);if(j>=0)A.splice(j,1);else A.push({fx,fy,lat:+(m.geo.N-fy*m.geo.dlat).toFixed(5),lon:+(m.geo.W+fx*m.geo.dlon).toFixed(5)});marks(i);save();bar()}});
function setq(i,q){ST[i].q=q;steps[i].classList.toggle('skip',q=='skip');steps[i].querySelectorAll('.verdict .q').forEach(b=>b.classList.toggle('on',b.dataset.q==q));save();bar()}
function setv(i,n,v){ST[i].D[n].v=v;const r=steps[i].querySelector(`tr[data-n="${n}"]`);r.classList.toggle('rej',v=='no');r.querySelector('.ok').classList.toggle('on',v=='ok');r.querySelector('.no').classList.toggle('on',v=='no');save();bar()}
function marks(i){const w=steps[i].querySelector('.ovw');w.querySelectorAll('.addm').forEach(e=>e.remove());const A=ST[i].added;
 A.forEach((p,k)=>{const d=document.createElement('div');d.className='addm';d.style.left=p.fx*100+'%';d.style.top=p.fy*100+'%';d.textContent='+'+(k+1);w.appendChild(d)});
 let L=steps[i].querySelector('.addl');if(!L){L=document.createElement('div');L.className='addl';w.after(L)}
 L.innerHTML=A.length?'<b>Добавлены вручную:</b> '+A.map((p,k)=>`<span>+${k+1} ${p.lat.toFixed(4)}N ${p.lon.toFixed(4)}E <select data-k="${k}"><option value="">класс?</option><option>VLCC</option><option value="SUEZ">Suezmax</option><option value="AFRA">Aframax</option><option value="PMAX">Panamax</option><option value="SMALL">малый</option><option value="STS">STS-пара</option></select> <button class="del" data-k="${k}" title="убрать">×</button></span>`).join(' ')+' <button class="delall">убрать все</button>':'';
 L.querySelectorAll('select').forEach(x=>{x.value=A[+x.dataset.k].c||'';x.onchange=()=>{A[+x.dataset.k].c=x.value;save();bar()}});
 L.querySelectorAll('button.del').forEach(x=>x.onclick=()=>{A.splice(+x.dataset.k,1);marks(i);save();bar()});
 const da=L.querySelector('button.delall');if(da)da.onclick=()=>{A.length=0;marks(i);save();bar()}}
function total(i){const S=ST[i];return Object.values(S.D).reduce((a,x)=>a+(x.v!='ok'?0:(x.c=='STS'?2:1)),0)+S.added.reduce((a,p)=>a+(p.c=='STS'?2:1),0)}
function line(i){if(ST[i].q=='skip')return null;const S=ST[i],ks=Object.keys(S.D).map(Number).sort((a,b)=>a-b),no=ks.filter(k=>S.D[k].v=='no'),cl=ks.filter(k=>S.D[k].v=='ok'&&S.D[k].c).map(k=>k+'='+S.D[k].c);
 if(!no.length&&!cl.length&&!S.added.length)return 'OK '+S.m.head;const p=['FIX '+S.m.head];if(no.length)p.push('no:'+no.join(','));if(cl.length)p.push('cls:'+cl.join(','));
 if(S.added.length)p.push('add:'+S.added.map(a=>a.lat.toFixed(5)+','+a.lon.toFixed(5)+(a.c?'='+a.c:'')).join(';'));return p.join(' | ')}
function bar(){const b=document.getElementById('bt'),nx=document.getElementById('next');
 if(cur<0){b.textContent='Сначала сводка, потом причал за причалом.';nx.textContent='Начать →';return}
 if(ST[cur]){const S=ST[cur],no=Object.values(S.D).filter(x=>x.v=='no').length,c=Object.values(S.D).filter(x=>x.v=='ok'&&x.c).length;
  b.innerHTML=S.q=='skip'?'Снимок не проверяется: строки не будет, в базе остаётся «авто».':`Танкеров после правок: <b>${total(cur)}</b> (авто ${S.m.n}) · отклонено ${no} · класс исправлен ${c} · добавлено ${S.added.length}`;nx.textContent=(cur+1<steps.length-1?'Проверено, дальше →':'Проверено, к итогу →')}
 else{b.textContent='';nx.textContent='Скопировать строки';}}
function go(i){cur=i;intro.classList.toggle('on',i<0);steps.forEach((s,k)=>s.classList.toggle('on',k==i));tabs.forEach((t,k)=>{t.classList.toggle('cur',k==i);t.classList.toggle('done',seen.has(k))});
 row=0;sel(true);if(i==steps.length-1)fin();window.scrollTo(0,0);bar()}
function rows(){return cur>=0?[...steps[cur].querySelectorAll('tr[data-n]')]:[]}
function sel(q){const R=rows();R.forEach(r=>r.classList.remove('sel'));if(!R.length)return;row=Math.max(0,Math.min(R.length-1,row));R[row].classList.add('sel');if(!q)R[row].scrollIntoView({block:'center'})}
function fin(){const ks=Object.keys(ST).map(Number);const sk=ks.filter(k=>ST[k].q=='skip').length;const L=ks.map(line).filter(Boolean);const oc=document.getElementById('oldok');if(oc&&oc.checked&&typeof OLDER!='undefined')OLDER.forEach(h=>L.push('OK '+h));document.getElementById('out').textContent=L.join('\n');
 const nf=L.filter(x=>x.startsWith('FIX')).length;document.getElementById('fin').innerHTML=`Проверено снимков: ${ks.filter(k=>seen.has(k)).length} из ${ks.length}. Без правок: ${L.length-nf}, с правками: ${nf}`+(sk?`, не видно (пропущены): ${sk}`:'')+'.'+(ks.some(k=>!seen.has(k))?' <span class="red">Не все причалы открыты — их строки будут «OK» по умолчанию.</span>':'')}
function copyTxt(t){const f=()=>{const x=document.createElement('textarea');x.value=t;document.body.appendChild(x);x.select();let ok=false;try{ok=document.execCommand('copy')}catch(e){}x.remove();return ok};
 if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t).then(()=>true,()=>f());return Promise.resolve(f())}
document.getElementById('next').onclick=()=>{if(cur>=0&&ST[cur])seen.add(cur);if(cur<steps.length-1)go(cur+1);else{const t=document.getElementById('out').textContent;copyTxt(t).then(ok=>{document.getElementById('cp').textContent=ok?'Скопировано в буфер обмена.':'Выделите строки выше и скопируйте вручную.'})}save()};
document.getElementById('prev').onclick=()=>{if(cur>=0)go(cur-1)};
tabs.forEach(t=>t.onclick=()=>go(+t.dataset.i));document.querySelectorAll('button.go').forEach(b=>b.onclick=()=>go(+b.dataset.i));
document.addEventListener('keydown',e=>{if(e.target.tagName=='SELECT'||!ST[cur])return;const R=rows();if(!R.length)return;const n=R[row].dataset.n;
 if(e.key=='ArrowDown'){row++;sel();e.preventDefault()}if(e.key=='ArrowUp'){row--;sel();e.preventDefault()}if(e.key=='1')setv(cur,n,'ok');if(e.key=='2')setv(cur,n,'no')});
function save(){try{localStorage.setItem(KEY,JSON.stringify({S:Object.fromEntries(Object.entries(ST).map(([k,v])=>[k,{D:v.D,added:v.added,q:v.q}])),seen:[...seen]}))}catch(e){}}
try{const s=JSON.parse(localStorage.getItem(KEY)||'null');if(s){Object.entries(s.S).forEach(([k,v])=>{if(ST[k]&&ST[k].m){ST[k].added=v.added||[];if(v.q)setq(+k,v.q);marks(+k);Object.entries(v.D).forEach(([n,x])=>{if(!(n in ST[k].D))return;ST[k].D[n]=x;if(x.v=='no')setv(+k,n,'no');const q=steps[k].querySelector(`tr[data-n="${n}"] select`);if(q)q.value=x.c||''})}});(s.seen||[]).forEach(x=>seen.add(x))}}catch(e){}
const oc0=document.getElementById('oldok');if(oc0)oc0.onchange=fin;
go(-1)
