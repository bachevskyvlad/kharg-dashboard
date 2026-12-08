"""Balance page from site/data/balance.json (scripts/balance/balance.py): now per point and class, the total in the Gulf and
beyond Hormuz over time, and the feed of snapshots (newest first). Built on the analyst's Mac by the Claude task and published
as an artifact; never stored in the repo.

usage: python scripts/balance/page.py site/data/balance.json OUT.html"""
import os, sys, json, html as H, collections, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import balance as B

MON = ['', 'янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']
def fd(d): return f'{int(d[8:])} {MON[int(d[5:7])]}'


def now_table(e):
    t = e['total']; rows = []; tot = collections.Counter()
    for inside, title in ((True, 'В Заливе'), (False, 'За Ормузом')):
        sub = collections.Counter()
        rows.append(f'<tr class="grp"><td colspan="7">{title}</td></tr>')
        for p, (kind, _, name, ins, _) in B.POINTS.items():
            if ins != inside or p not in t: continue
            st = t[p]['stock']; sub.update(st)
            rows.append(f'<tr><td>{name}</td><td class="mut">{fd(t[p]["date"])}</td>' + ''.join(f'<td>{st.get(c, 0) or "·"}</td>' for c in B.CLASSES)
                        + f'<td><b>{t[p]["n"]}</b></td></tr>')
        tot.update(sub)
        rows.append(f'<tr class="sub"><td>{title}, всего</td><td></td>' + ''.join(f'<td>{sub[c]}</td>' for c in B.CLASSES) + f'<td><b>{sum(sub.values())}</b></td></tr>')
    rows.append('<tr class="sum"><td>Все 10 точек</td><td></td>' + ''.join(f'<td>{tot[c]}</td>' for c in B.CLASSES) + f'<td><b>{sum(tot.values())}</b></td></tr>')
    head = '<tr><th>Точка</th><th>Снимок</th>' + ''.join(f'<th>{B.CLS_RU[c]}</th>' for c in B.CLASSES) + '<th>Всего</th></tr>'
    return f'<table class="t">{head}{"".join(rows)}</table>'


def chart(daily, W=1100, Hh=300):
    day = {d: tuple(v) for d, v in daily.items()}
    ds = sorted(day)
    if len(ds) < 2: return ''
    d0, d1 = dt.date.fromisoformat(ds[0]), dt.date.fromisoformat(ds[-1]); span = max(1, (d1 - d0).days)
    top = max(max(v) for v in day.values()) * 1.15; L, R, T, Bm = 50, 20, 20, 30
    X = lambda d: L + (dt.date.fromisoformat(d) - d0).days / span * (W - L - R); Y = lambda v: T + (1 - v / top) * (Hh - T - Bm)
    out = [f'<svg viewBox="0 0 {W} {Hh}" class="ch">']
    for v in range(0, int(top) + 1, 10):
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="g"/><text x="{L - 8}" y="{Y(v) + 4:.1f}" class="ax" text-anchor="end">{v}</text>')
    m = d0.replace(day=1)
    while m <= d1:
        if m >= d0 and (span <= 730 or m.month == 1):
            out.append(f'<text x="{X(m.isoformat()):.1f}" y="{Hh - 8}" class="ax" text-anchor="middle">{m.year if span > 730 else fd(m.isoformat())}</text>')
        m = (m + dt.timedelta(days=32)).replace(day=1)
    for k, cls, name in ((0, 'in', 'в Заливе'), (1, 'out', 'за Ормузом')):
        pts = ' '.join(f'{X(d):.1f},{Y(day[d][k]):.1f}' for d in ds)
        out.append(f'<polyline points="{pts}" class="{cls}"/>')
        out.append(f'<text x="{X(ds[-1]) + 4:.1f}" y="{Y(day[ds[-1]][k]) - 6:.1f}" class="lb {cls}" text-anchor="end">{name} {day[ds[-1]][k]}</text>')
    out.append('</svg>')
    return ''.join(out)


DEP_JS = r'''const DEP=JSON.parse(document.getElementById('dep').textContent);const CL=['VLCC','SUEZ','AFRA','PMAX'];
const NAME={VLCC:'VLCC',SUEZ:'Suezmax',AFRA:'Aframax',PMAX:'Panamax'};const COL={VLCC:'#e8a33d',SUEZ:'#4db3ff',AFRA:'#6cc76c',PMAX:'#b58cff'};
let mode='months',span='all',port='all';const G=x=>port=='all'?x.gulf:port=='lavass'?Object.fromEntries(CL.map(c=>[c,((x.pc.lavan||{})[c]||0)+((x.pc.assaluyeh||{})[c]||0)])):(x.pc[port]||{});
function draw(){const src=DEP[mode];let ks=Object.keys(src).sort();
 if(span!='all'){const n={'1y':mode=='months'?12:52,'3y':mode=='months'?36:156}[span];ks=ks.slice(-n)}
 const W=1100,H=360,L=46,R=14,T=16,B=40,bw=(W-L-R)/ks.length;
 const tot=k=>CL.reduce((a,c)=>a+(G(src[k])[c]||0),0);const top=Math.max(5,...ks.map(tot))*1.1;
 const Y=v=>T+(1-v/top)*(H-T-B);let s=`<svg viewBox="0 0 ${W} ${H}" class="ch">`;
 const step=top>60?20:top>25?10:5;for(let v=0;v<=top;v+=step)s+=`<line x1="${L}" x2="${W-R}" y1="${Y(v)}" y2="${Y(v)}" class="g"/><text x="${L-6}" y="${Y(v)+4}" class="ax" text-anchor="end">${v}</text>`;
 ks.forEach((k,i)=>{let y0=Y(0);const x=L+i*bw;const x0=src[k];
  CL.forEach(c=>{const v=G(x0)[c]||0;if(!v)return;const y1=Y(0)-(Y(0)-Y(v));const h=Y(0)-Y(v);y0-=h;
   s+=`<rect x="${x+bw*0.08}" y="${y0}" width="${bw*0.84}" height="${h}" fill="${COL[c]}"><title>${k}: ${NAME[c]} ${v}</title></rect>`});
  const ld=port=='all'?(x0.gulf_loaded||0):0;if(ld)s+=`<circle cx="${x+bw/2}" cy="${Y(ld)}" r="${Math.min(4,bw/3)}" class="ld"><title>${k}: с причалов (гружёные) ${ld}</title></circle>`;
  const lab=mode=='months'?(k.endsWith('-01')?k.slice(0,4):''):(i%Math.ceil(ks.length/12)==0?k.slice(2,7).replace('-','.'):'');
  if(lab)s+=`<text x="${x+bw/2}" y="${H-14}" class="ax" text-anchor="middle">${lab}</text>`});
 s+='</svg>';document.getElementById('depch').innerHTML=s;
 const sum=ks.reduce((a,k)=>a+tot(k),0),ld=port=='all'?ks.reduce((a,k)=>a+(src[k].gulf_loaded||0),0):0,bey=ks.reduce((a,k)=>a+(src[k].beyond||0),0);
 const per=sum/ks.length;document.getElementById('depsum').textContent=`За выбранный период ушли ${sum}, в среднем ${per.toFixed(1)} за ${mode=='months'?'месяц':'неделю'}${port=='all'?`; из них с причалов (гружёные) ${ld}`:''}. Ушли с Джаска и Чабахара (уже за Ормузом): ${bey}.`;
 document.querySelectorAll('.sw button').forEach(b=>b.classList.toggle('on',b.dataset.m==mode||b.dataset.s==span||b.dataset.p==port))}
document.querySelectorAll('.sw button').forEach(b=>b.addEventListener('click',()=>{if(b.dataset.m)mode=b.dataset.m;if(b.dataset.s)span=b.dataset.s;if(b.dataset.p)port=b.dataset.p;draw()}));
draw();'''


CSS = '''body{margin:0;background:#0e0e0e;color:#eee;font-family:-apple-system,Helvetica,Arial,sans-serif}
main{max-width:1180px;padding:20px 24px 80px}h1{font-size:28px;margin:0 0 6px}h2{font-size:21px;margin:34px 0 10px;color:#ffd200}
p{font-size:17px;line-height:1.5;color:#ccc;max-width:1100px}.mut{color:#888}
table.t{border-collapse:collapse;font-size:16px}table.t td,table.t th{border-bottom:1px solid #2a2a2a;padding:6px 14px;text-align:right}
table.t td:first-child,table.t th:first-child{text-align:left}table.t th{color:#aaa;font-weight:500}
tr.grp td{color:#ffd200;padding-top:14px;font-weight:600}tr.sub td{color:#ccc;border-bottom:1px solid #555}tr.sum td{font-size:18px;border-top:2px solid #ffd200}
svg.ch{width:100%;height:auto;max-width:1100px}.g{stroke:#262626}.ax{fill:#888;font-size:12px}
polyline{fill:none;stroke-width:2.2}polyline.in{stroke:#ffd200}polyline.out{stroke:#4db3ff}.lb{font-size:14px;font-weight:600}.lb.in{fill:#ffd200}.lb.out{fill:#4db3ff}
.feed div{font-size:15px;padding:6px 0;border-bottom:1px solid #1e1e1e}.feed .d{color:#888;display:inline-block;min-width:70px}
.feed div.same{display:none}body.all .feed div.same{display:block;color:#888}
.sw{margin:8px 0}.sw button{font-size:15px;padding:6px 12px;margin-right:6px;background:#1c1c1c;color:#ddd;border:1px solid #444;border-radius:5px;cursor:pointer}
.sw button.on{background:#ffd200;color:#000;border-color:#ffd200}.lg span{display:inline-block;margin-right:16px;font-size:15px}.lg i{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:-1px}
circle.ld{fill:#fff;stroke:#000}.big{font-size:19px;color:#eee}
.up{color:#7c7}.dn{color:#f88}label{font-size:15px;color:#ccc;cursor:pointer}'''


def build(src, out):
    r = json.load(open(src)); ev = r['events']; last = ev[-1]
    tot, ins, outn, c = B.totals(last)
    feed = []
    for e in reversed(ev):
        ch = bool(e['arrived'] or e['departed'] or e['missing'])
        feed.append(f'<div class="{"" if ch else "same"}"><span class="d">{fd(e["date"])}</span>{H.escape(B.line(e))}</div>')
    dep = json.dumps(dict(months=r['months'], weeks=r['weeks']), separators=(',', ':')).replace('</', '<\\/')
    lg = ''.join(f'<span><i style="background:{col}"></i>{B.CLS_RU[k]}</span>' for k, col in
                 (('VLCC', '#e8a33d'), ('SUEZ', '#4db3ff'), ('AFRA', '#6cc76c'), ('PMAX', '#b58cff'))) + '<span><i style="background:#fff;border-radius:6px"></i>из них с причалов (гружёные)</span>'
    page = f'''<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>OilRadar · баланс танкеров</title><style>{CSS}</style></head><body><main>
<h1>Сколько танкеров ушло из Залива</h1>
<p class="mut">Танкеры от 220 м, ушедшие с наших точек в Заливе: рейды Харга и Бандар-Аббаса, причалы Харга, причал Лавана, буй Асалуйе. История с {fd(r["history_from"])} {r["history_from"][:4]}. Обновлено {r["generated"]}.</p>
<div class="sw"><button data-m="months">По месяцам</button><button data-m="weeks">По неделям</button>
&nbsp; <button data-s="1y">1 год</button><button data-s="3y">3 года</button><button data-s="all">Всё</button></div>
<div class="sw"><button data-p="all">Все точки в Заливе</button><button data-p="kharg">Харг</button><button data-p="bandar_abbas">Бандар-Аббас</button><button data-p="lavass">Лаван и Асалуйе</button></div>
<div class="lg">{lg}</div><div id="depch"></div><p id="depsum" class="big"></p>
<p class="mut">Ушёл = место было занято танкером и пусто на двух снимках подряд; переход с причала на рейд того же порта не считается. Через Ормуз он ушёл или в другой порт Залива — по одному кораблю не видно (без AIS). Снимков в разные годы разное число: в 2025–26 их больше, поэтому видно больше коротких стоянок.</p>
<h2>Сейчас: {tot} танкеров на 10 точках — в Заливе {ins}, за Ормузом {outn}</h2>{now_table(last)}
<h2>Сколько стоит, по дням</h2>{chart(r["daily"])}
<h2>Снимки, новые сверху</h2><p><label><input type="checkbox" onchange="document.body.classList.toggle('all',this.checked)"> показать снимки без изменений</label></p>
<div class="feed">{"".join(feed)}</div></main>
<script type="application/json" id="dep">{dep}</script><script>{DEP_JS}</script></body></html>'''
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True); open(out, 'w').write(page); return out


if __name__ == '__main__':
    print(build(sys.argv[1], sys.argv[2]))
