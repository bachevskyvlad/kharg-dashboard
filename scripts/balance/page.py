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


def chart(ev, W=1100, Hh=300):
    day = {}
    for e in ev:
        ins = sum(n for p, n in e['total_n'].items() if B.POINTS[p][3]); out = sum(n for p, n in e['total_n'].items() if not B.POINTS[p][3])
        if len(e['total_n']) == len(B.POINTS): day[e['date']] = (ins, out)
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
        if m >= d0: out.append(f'<text x="{X(m.isoformat()):.1f}" y="{Hh - 8}" class="ax" text-anchor="middle">{fd(m.isoformat())}</text>')
        m = (m + dt.timedelta(days=32)).replace(day=1)
    for k, cls, name in ((0, 'in', 'в Заливе'), (1, 'out', 'за Ормузом')):
        pts = ' '.join(f'{X(d):.1f},{Y(day[d][k]):.1f}' for d in ds)
        out.append(f'<polyline points="{pts}" class="{cls}"/>')
        out.append(f'<text x="{X(ds[-1]) + 4:.1f}" y="{Y(day[ds[-1]][k]) - 6:.1f}" class="lb {cls}" text-anchor="end">{name} {day[ds[-1]][k]}</text>')
    out.append('</svg>')
    return ''.join(out)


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
.up{color:#7c7}.dn{color:#f88}label{font-size:15px;color:#ccc;cursor:pointer}'''


def build(src, out):
    r = json.load(open(src)); ev = r['events']; last = ev[-1]
    tot, ins, outn, c = B.totals(last)
    feed = []
    for e in reversed(ev):
        ch = bool(e['arrived'] or e['departed'] or e['missing'])
        feed.append(f'<div class="{"" if ch else "same"}"><span class="d">{fd(e["date"])}</span>{H.escape(B.line(e))}</div>')
    page = f'''<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>OilRadar · баланс танкеров</title><style>{CSS}</style></head><body><main>
<h1>Баланс танкеров: {tot} на 10 точках</h1>
<p class="mut">Танкеры от 220 м на 4 рейдах и 6 точках погрузки. По каждому снимку: сколько стоит, кто пришёл, кто ушёл. Обновлено {r["generated"]}.</p>
<p>Сейчас в Заливе {ins}, за Ормузом {outn}: VLCC {c["VLCC"]}, Suezmax {c["SUEZ"]}, Aframax {c["AFRA"]}, Panamax {c["PMAX"]}.</p>
<h2>Сейчас, по последнему снимку каждой точки</h2>{now_table(last)}
<h2>Всего по дням</h2>{chart(ev)}
<p class="mut">Ушедший танкер нельзя проследить до другой точки: без AIS совпадение по классу и датам не лучше случайного. «Не видно на снимке» — пропал на одном снимке, следующий снимок решит, ушёл ли он. «Мелькнул» — виден один раз: прошёл мимо.</p>
<h2>Снимки, новые сверху</h2><p><label><input type="checkbox" onchange="document.body.classList.toggle('all',this.checked)"> показать снимки без изменений</label></p>
<div class="feed">{"".join(feed)}</div></main></body></html>'''
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True); open(out, 'w').write(page); return out


if __name__ == '__main__':
    print(build(sys.argv[1], sys.argv[2]))
