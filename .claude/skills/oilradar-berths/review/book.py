"""ONE review file for all berths: greeting + summary, then a step per observation (Kharg ×3 → Lavan → Jask → Assaluyeh),
each with the overview and every tanker on the two earlier observations and now (oldest left, now right). Each history chip is
centred on the nearest ship of that observation within same_ship_m (anchor swing / radar position error), with the offset written.
At the end one button copies all decision lines (one per observation) for the task chat.
Called by review.py (which decides what to show); the page is written on the analyst's Mac, never stored in the repo."""
import os, sys, re, json, io, base64, html as H, argparse, datetime as dt
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', '..', '..'))
sys.path.insert(0, os.path.join(REPO, 'scripts', 'berths'))   # count.py, s2lib.py, common.py live in the repo's production code
import common as C
import s2lib, count
from PIL import Image, ImageDraw, ImageFont

MON = ['', 'января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']
def fd(d): y, m, dd = d.split('-'); return f'{int(dd)} {MON[int(m)]}'
def lab(r): return f"{fd(r['date'])}, {r.get('time_utc') or ''} · {'радар' if r['sensor'] == 's1' else 'оптика'}"
def b64(im, q=84):
    bio = io.BytesIO(); im.save(bio, 'JPEG', quality=q); return base64.b64encode(bio.getvalue()).decode()
def ru(n, a, b, c): return a if n % 10 == 1 and n % 100 != 11 else (b if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else c)
HALF, SIZE = 40, 300            # chip = 0.8 x 0.8 km shown at 300 px (a VLCC fills about half of it)
FONT = '/System/Library/Fonts/Helvetica.ttc'


def chip(img, cx, cy, sensor, found=True):
    if img is None: return Image.new('RGB', (SIZE, SIZE), (30, 30, 30))
    c = img.crop((cx - HALF, cy - HALF, cx + HALF, cy + HALF)).resize((SIZE, SIZE), Image.LANCZOS)
    d = ImageDraw.Draw(c); k = 14; m = SIZE // 2; col = (255, 210, 0) if found else (255, 90, 90)
    for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):         # corner ticks around the centre, never over the hull
        x, y = m + sx * 38, m + sy * 38
        d.line([(x, y), (x - sx * k, y)], fill=col, width=2); d.line([(x, y), (x, y - sy * k)], fill=col, width=2)
    return c


def dwell(s):
    d = s.get('dwell_days')
    if d is None: return ''
    if s.get('since_first'): return f'стоит не меньше {d // 7} нед. (с {fd(s["since"])})'
    if d < 7: return 'стоит меньше недели' if s.get('state') == 'стоит' else 'пришёл сейчас'
    return f'стоит {d // 7} нед. (с {fd(s["since"])})'


def step(loc, r, hist, cache, idx):
    L = s2lib.location(loc); reg = count.main_region(L); dmax = L['det']['same_ship_m']
    ships = sorted([s for s in r['ships'] if s.get('n')], key=lambda s: s['n'])
    seq = hist + [r]                                             # oldest -> now
    imgs = [count.scene_image(loc, x, cache) for x in seq]
    pools = [[s for s in x['ships'] if s.get('counted') and not s.get('pair') and not s.get('static')] for x in hist]
    # overview
    im = imgs[-1].copy() if imgs[-1] is not None else Image.new('RGB', (2000, 2000)); dr = ImageDraw.Draw(im)
    pts = L['regions'][reg]; xs = [s2lib.ll2px(L, x, y)[0] for x, y in pts]; ys = [s2lib.ll2px(L, x, y)[1] for x, y in pts]
    PAD = 30                                                     # 300 m around the berth zone: close enough to see the hull
    box = (max(0, int(min(xs)) - PAD), max(0, int(min(ys)) - PAD), min(im.width, int(max(xs)) + PAD), min(im.height, int(max(ys)) + PAD))
    W_ = int(max(1300, min(1800, 1500 * (box[2] - box[0]) / (box[3] - box[1])))); sc = W_ / (box[2] - box[0])
    R = max(4, int(16 / sc)); lw = max(1, int(2.5 / sc)); F = count.font(max(8, int(22 / sc)))   # small berth zones are upscaled
    pp = list(zip(xs, ys)); dr.line(pp + [pp[0]], fill=(255, 210, 0), width=lw)
    for g in r.get('gone', []):
        x, y = s2lib.ll2px(L, g['lon'], g['lat']); dr.rectangle([x - R, y - R, x + R, y + R], outline=(170, 170, 170), width=lw)
    for s in ships:
        col = (255, 60, 60) if s.get('state') == 'новый' else (255, 210, 0)
        dr.ellipse([s['cx'] - R, s['cy'] - R, s['cx'] + R, s['cy'] + R], outline=col, width=lw)
        dr.text((s['cx'] + R + 3, s['cy'] - R - 4), str(s['n']), fill=col, font=F)
    ov = im.crop(box).resize((W_, int((box[3] - box[1]) * sc)), Image.LANCZOS)
    W, S, E, N, res, _, _ = s2lib.grid(L)
    geo = dict(W=W + box[0] * res, N=N - box[1] * res, dlon=(box[2] - box[0]) * res, dlat=(box[3] - box[1]) * res)
    # rows
    rows = []
    for s in ships:
        cells = []
        for k, x in enumerate(hist):
            near = sorted(((s2lib.dist_m(s, p), p) for p in pools[k]), key=lambda t: t[0])
            near = [t for t in near if t[0] <= dmax]
            if near:
                d, p = near[0]; c = chip(imgs[k], p['cx'], p['cy'], x['sensor'])
                cap = f'в {d:.0f} м от нынешней точки' if d >= 60 else 'на том же месте'
            else:
                c = chip(imgs[k], s['cx'], s['cy'], x['sensor'], found=False); cap = '<span class="red">в 1 км судна не было</span>'
            cells.append(f'<td><img src="data:image/jpeg;base64,{b64(c)}"><div class="cap">{cap}</div></td>')
        cells.append(f'<td class="now"><img src="data:image/jpeg;base64,{b64(chip(imgs[-1], s["cx"], s["cy"], r["sensor"]))}"><div class="cap">сейчас</div></td>')
        cl = C.CLS_RU.get(s.get('tcls'), '?')
        ln = f'{s["len_r"]} м' + (f' <span class="mut">(замер {s["len"]}{"×" + str(s["wid"]) if r["sensor"] == "s2" else ""})</span>')
        st = s.get('state', ''); stc = 'red' if st == 'новый' else ''
        dw = dwell(s)
        rows.append(f'''<tr data-n="{s["n"]}"><th><b>{s["n"]}</b><br>{ln}<br>{cl}<br><span class="{stc}">{st}</span><br><span class="dw">{dw}</span><br><span class="mut">{s["lat"]:.4f}N {s["lon"]:.4f}E</span></th>{"".join(cells)}
<td class="act"><button class="ok on" data-v="ok">✓ танкер</button><button class="no" data-v="no">✗ не танкер</button>
<select><option value="">класс верно</option><option value="VLCC">VLCC (от 300 м)</option><option value="SUEZ">Suezmax (260–290 м)</option><option value="AFRA">Aframax (240–250 м)</option><option value="PMAX">Panamax (220–230 м)</option><option value="SMALL">малый (150–210 м)</option><option value="STS">STS-пара (2 танкера)</option></select></td></tr>''')
    nl = sum((s.get('dwell_days') or 0) >= 28 for s in ships)
    n = len(ships); nv = sum(s.get('tcls') == 'VLCC' for s in ships); ncl = {c: sum(s.get('tcls') == c for s in ships) for c in ('SUEZ', 'AFRA', 'PMAX', 'SMALL')}; nnew = sum(s.get('state') == 'новый' for s in ships); ng = len(r.get('gone', []))
    p0 = hist[-1] if hist else None; pn = sum(1 for s in p0['ships'] if s.get('n')) if p0 else None
    g0 = r['regions'][reg]
    note = ('Радар видит сквозь облака; длина пересчитана к оптике, точность около ±20 м.' if r['sensor'] == 's1'
            else f'Ясно {g0["clear"] * 100:.0f}% зоны причала.' + (' <b class="red">Часть зоны под облаками.</b>' if g0['status'] == 'partial' else ''))
    text = (f'<b>{n} {ru(n, "танкер", "танкера", "танкеров")}</b>: VLCC {nv}, Suezmax {ncl["SUEZ"]}, Aframax {ncl["AFRA"]}, Panamax {ncl["PMAX"]}, малых {ncl["SMALL"]}.' +
            (f' На прошлом снимке ({lab(p0)}) было {pn}. Новых {nnew}, ушли {ng}.' if p0 else '') + f' {note}')
    meta = dict(id=C.obs_id(r), head=f"{loc} {r['date']} {r['sensor']} {(r.get('time_utc') or '0000').replace(':', '')}", geo=geo, n=n)
    sec = f'''<section class="step" id="s{idx}" data-meta='{H.escape(json.dumps(meta), quote=True)}'>
<h2>{C.PORT_RU[loc]} · {'радар Sentinel-1' if r['sensor'] == 's1' else 'оптика Sentinel-2'} · {fd(r['date'])}, {r.get('time_utc') or ''} UTC</h2>
<p class="lead">{text}</p>
<div class="verdict"><span>Снимок:</span><button class="q on" data-q="ok">✓ виден, проверяю</button><button class="q" data-q="skip">? не видно (облака, шум) — не проверять</button></div>
<p class="t">Жёлтый контур — зона причала (буя). Жёлтый круг: танкер стоял и на прошлом снимке. Красный: новый (пришёл под погрузку). Серый квадрат: ушёл (погрузка закончена). Клик по пустому месту на обзоре добавляет пропущенный танкер (голубой круг); убрать — повторный клик по кругу или «×» в списке под снимком.</p>
<div class="ovw" style="width:{W_}px"><img class="ov" src="data:image/jpeg;base64,{b64(ov, 85)}"></div>
<p class="t">«Стоит» — сколько место у причала непрерывно занято судном похожей длины (пропуск одного-двух снимков не рвёт цепочку). Это оценка по снимкам: смену одного танкера другим на том же месте без AIS не отличить.</p>
<p class="t">Ниже каждый танкер: слева самый ранний из четырёх снимков, справа сегодняшний. Прошлые кадры отцентрованы на ближайшее судно в радиусе 1 км (у буя судно разворачивается, радар чуть смещает точку); подпись говорит, на сколько. У каждого судна три решения: «✓ танкер» (по умолчанию), «✗ не танкер» и другой класс в списке. Пропущенный танкер — клик по нему на обзоре. Клавиши: ↓/↑ судно, 1 танкер, 2 не танкер.</p>
<table class="g"><thead><tr><td></td>{"".join(f"<td>{lab(x)}</td>" for x in hist)}<td class="nowh">{lab(r)} · сейчас</td><td></td></tr></thead>{"".join(rows)}</table>
{'' if rows else '<p class="empty">Танкеров у причала не найдено. Если на обзоре выше танкер есть — кликните по нему: появится «+1», выберите класс. Если пусто — всё верно, жмите «Проверено, дальше».</p>'}
</section>'''
    summ = dict(port=C.PORT_RU[loc], lab=lab(r), n=n, nv=nv, prev=pn, new=nnew, gone=ng, long=nl, **ncl)
    return sec, summ


def build(entries, cache, out, older=()):
    secs, summ = [], []
    for k, (loc, r, hist) in enumerate(entries):
        s, m = step(loc, r, hist, cache, k); secs.append(s); summ.append(m)
    today = dt.date.today().isoformat()
    srows = ''.join(f"<tr><td>{m['port']}</td><td><b>{m['n']}</b></td><td>{m['nv']}</td><td>{m['SUEZ']}</td><td>{m['AFRA']}</td><td>{m['PMAX']}</td><td>{m['SMALL']}</td><td>{'' if m['prev'] is None else m['prev']}</td>"
                    f"<td>{m['new']}</td><td>{m['gone']}</td><td class='mut'>{m['lab']}</td></tr>" for m in summ)
    tabs = ''.join(f'<button class="tab" data-i="{k}">{m["port"]}<small>{m["lab"]}</small></button>' for k, m in enumerate(summ))
    import hashlib
    key = hashlib.sha1(','.join(C.obs_id(r) for _, r, _ in entries).encode()).hexdigest()[:12]   # saved decisions belong to THIS set of images
    old_html = ('' if not older else
        f'<p class="t"><label><input type="checkbox" id="oldok"> Ещё {len(older)} старых непроверенных снимков (их нет в этом файле, '
        f'новее снимки уже проверяете здесь). Отметьте, чтобы закрыть их строками «OK» как есть.</label></p>'
        f'<script>const OLDER={json.dumps([' '.join(re.match(r'^(.*)_(\d{4}-\d{2}-\d{2})_(s[12])_(\d{4})$', o).groups()) for o in older])};</script>')
    css = open(os.path.join(os.path.dirname(os.path.realpath(__file__)), 'book.css')).read()
    js = open(os.path.join(os.path.dirname(os.path.realpath(__file__)), 'book.js')).read()
    page = f'''<!DOCTYPE html><html lang="ru" data-key="{key}"><head><meta charset="utf-8"><title>OilRadar · причалы и буи · {fd(today)}</title><style>{css}</style></head><body>
<header><div class="brand">OilRadar · причалы и буи</div><nav>{tabs}<button class="tab" data-i="{len(summ)}">Итог</button></nav></header>
<section class="intro"><h1>Владислав, погрузка у причалов и буёв на {fd(today)}</h1>
<p class="lead">Шесть точек погрузки: Харг (Sea Island, T-head, юго-восточный пирс), Лаван, буи Джаска и Асалуйе. Считаем танкеры от 150 м у причала или буя: судно там = идёт погрузка. Длину округляем вверх до 10 м, класс — по округлённой длине: малый 150–210, Panamax 220–230, Aframax 240–250, Suezmax 260–290, VLCC от 300 м. У каждого танкера — четыре последних снимка: новый он или стоял. Числа уже записаны в базу со статусом «авто»; ниже их надо подтвердить глазами, причал за причалом.</p>
<table class="sum"><tr><th>Причал</th><th>Танкеров</th><th>VLCC</th><th>Suezmax</th><th>Aframax</th><th>Panamax</th><th>Малых</th><th>На прошлом снимке</th><th>Новых</th><th>Ушли</th><th>Снимок (UTC)</th></tr>{srows}</table>
<p><button class="go" data-i="0">Начать проверку: {summ[0]["port"] if summ else ""} →</button></p></section>
{"".join(secs)}
<section class="step" id="s{len(summ)}"><h2>Итог</h2><p class="lead" id="fin"></p><pre id="out" class="line"></pre>
{old_html}<p class="t" id="cp"></p><p class="t">Пришлите эти строки боту в Telegram одним сообщением или вставьте в Claude («примени строки»). «OK» — числа в базе остаются как есть, статус «проверено». «FIX» — строки в базе перезаписываются, прежняя версия уходит в бэкап.</p></section>
<div id="bar"><span id="bt"></span><button id="prev">← назад</button><button id="next">Проверено, дальше →</button></div>
<script>{js}</script></body></html>'''
    open(out, 'w').write(page); return out


def latest_entries(obsdir, ports, ids=None, history=3, per_port=2):
    out = []
    for loc in ports:
        O = count.observations(obsdir, loc, 'count')
        if not O: continue
        pick = [r for r in O if C.obs_id(r) in ids][-per_port:] if ids else [O[-1]]   # newest waiting ones only
        for r in pick:
            i = O.index(r); out.append((loc, r, O[max(0, i - history):i]))
    return out
