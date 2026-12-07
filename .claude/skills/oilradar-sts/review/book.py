"""ONE STS review file for all zones: greeting + summary, then a step per image that has STS candidates (west to east), each with
the zone overview (numbered pairs) and every pair on the three earlier images of the zone and now (oldest left, now right; chips
centred on the same spot, either sensor). Per pair: «✓ STS», «✗ не STS», «? не видно»; a missed pair is added by a click on the
overview. Images with no candidate are listed at the end and can be closed as OK with one tick. One button copies all lines.
Called by review.py; the page is written on the analyst's Mac, never stored in the repo."""
import os, sys, re, json, io, base64, html as H, hashlib, datetime as dt
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', '..', '..'))
sys.path.insert(0, os.path.join(REPO, 'scripts', 'sts'))
import common as C
import s2lib, count
from PIL import Image, ImageDraw

MON = ['', 'января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']
def fd(d): y, m, dd = d.split('-'); return f'{int(dd)} {MON[int(m)]}'
def lab(r): return f"{fd(r['date'])}, {r.get('time_utc') or ''} · {'радар' if r['sensor'] == 's1' else 'оптика'}"
def b64(im, q=84):
    bio = io.BytesIO(); im.save(bio, 'JPEG', quality=q); return base64.b64encode(bio.getvalue()).decode()
def ru(n, a, b, c): return a if n % 10 == 1 and n % 100 != 11 else (b if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else c)
SHORT = dict(kharg='Харк', assaluyeh='Асалуйе', lavan='Лаван', sirri='Сирри', qeshm='Кешм', bandar_abbas='Бандар-Аббас', jask='Джаск',
             chabahar='Чабахар', gwatr='Гватр')
HALF, SIZE = 60, 300            # chip = 1.2 x 1.2 km at 300 px: a 330 m pair fills about a quarter of it, neighbours stay visible


def chip(img, cx, cy, mark=True, col=(255, 210, 0)):
    if img is None: return Image.new('RGB', (SIZE, SIZE), (30, 30, 30))
    c = img.crop((cx - HALF, cy - HALF, cx + HALF, cy + HALF)).resize((SIZE, SIZE), Image.LANCZOS)
    if mark:
        d = ImageDraw.Draw(c); k = 14; m = SIZE // 2
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):     # corner ticks around the centre, never over the hulls
            x, y = m + sx * 46, m + sy * 46
            d.line([(x, y), (x - sx * k, y)], fill=col, width=2); d.line([(x, y), (x, y - sy * k)], fill=col, width=2)
    return c


def step(loc, r, hist, cache, idx):
    L = s2lib.location(loc); R_ = L['det']['event_radius_m']
    pairs = sorted([s for s in r['ships'] if s.get('n')], key=lambda s: s['n'])
    imgs = [count.scene_image(loc, x, cache) for x in hist + [r]]
    # overview: the area around the candidates (+4 km), numbered pairs; a missed pair nearby is added by a click
    im = imgs[-1].copy() if imgs[-1] is not None else Image.new('RGB', (2000, 2000)); dr = ImageDraw.Draw(im)
    pts = [(s['cx'], s['cy']) for s in pairs] or [(im.width // 2, im.height // 2)]
    xs_, ys_ = [p[0] for p in pts], [p[1] for p in pts]; M_ = 400; W_ = 1800
    x0, x1, y0, y1 = max(0, min(xs_) - M_), min(im.width, max(xs_) + M_), max(0, min(ys_) - M_), min(im.height, max(ys_) + M_)
    if x1 - x0 < 1000: c_ = (x0 + x1) // 2; x0, x1 = max(0, c_ - 500), min(im.width, c_ + 500)
    if y1 - y0 < 700: c_ = (y0 + y1) // 2; y0, y1 = max(0, c_ - 350), min(im.height, c_ + 350)
    box = (x0, y0, x1, y1); sc2 = W_ / (x1 - x0)
    R = max(14, int(30 / sc2)); lw = max(3, int(3 / sc2)); F = count.font(max(14, int(28 / sc2)))
    for g in r.get('ended', []):
        x, y = s2lib.ll2px(L, g['lon'], g['lat']); dr.rectangle([x - R, y - R, x + R, y + R], outline=(170, 170, 170), width=lw)
    for s in pairs:
        col = (255, 60, 60) if s.get('state') == 'новая' else (255, 210, 0)
        dr.ellipse([s['cx'] - R, s['cy'] - R, s['cx'] + R, s['cy'] + R], outline=col, width=lw)
        dr.text((s['cx'] + R + 4, s['cy'] - R - 6), str(s['n']), fill=col, font=F)
    ov = im.crop(box).resize((W_, int((y1 - y0) * sc2)), Image.LANCZOS)
    W, S, E, N, res, w, h = s2lib.grid(L)
    geo = dict(W=W + x0 * res, N=N - y0 * res, dlon=(x1 - x0) * res, dlat=(y1 - y0) * res)
    rows = []
    for s in pairs:
        cells = []
        for k, x in enumerate(hist):
            near = [p for p in x['ships'] if p.get('pair') and s2lib.dist_m(s, p) <= R_]
            cap = ('<span class="red">пара была</span>' if near else 'пары не было') + f" · {'радар' if x['sensor'] == 's1' else 'оптика'}"
            cx, cy = s2lib.ll2px(L, s['lon'], s['lat'])
            cells.append(f'<td><img src="data:image/jpeg;base64,{b64(chip(imgs[k], int(cx), int(cy)))}"><div class="cap">{cap}</div></td>')
        cells.append(f'<td class="now"><img src="data:image/jpeg;base64,{b64(chip(imgs[-1], s["cx"], s["cy"]))}"><div class="cap">сейчас</div></td>')
        st = s.get('state', ''); since = f' (с {fd(s["since"])})' if s.get('since') and s.get('since') != r['date'] else ''
        cl = '<br><span class="cloud">рядом облака — возможно ложная</span>' if s.get('cloud_near') else ''
        size = f'{s["len"]}×{s["wid"]} м' if r['sensor'] == 's2' else f'{s["len"]} м (радар, ширина {s["wid"]})'
        rows.append(f'''<tr data-n="{s["n"]}"><th><b>{s["n"]}</b><br>{size}<br>{s.get("place", "")}<br><span class="{'red' if st == 'новая' else ''}">{st}{since}</span>{cl}<br><span class="mut">{s["lat"]:.4f}N {s["lon"]:.4f}E</span></th>{"".join(cells)}
<td class="act"><button class="sts" data-v="sts">✓ STS (два судна борт к борту)</button><button class="no" data-v="no">✗ не STS</button><button class="uns" data-v="unsure">? не видно</button></td></tr>''')
    n = len(pairs); nc = sum(1 for s in pairs if s.get('cloud_near')); nn = sum(1 for s in pairs if s.get('state') == 'новая')
    g0 = r['regions']['count']
    note = ('Радар видит сквозь облака; пара на радаре — одно широкое яркое пятно, два корпуса обычно не разделить.' if r['sensor'] == 's1'
            else f'Ясно {g0["clear"] * 100:.0f}% зоны.' + (' <b class="red">Часть зоны под облаками.</b>' if g0['status'] == 'partial' else ''))
    text = f'<b>{n} {ru(n, "кандидат", "кандидата", "кандидатов")} STS</b>' + (f', из них {nc} рядом с облаками' if nc else '') + f'. Новых {nn}. {note}'
    meta = dict(id=C.obs_id(r), head=f"{loc} {r['date']} {r['sensor']} {(r.get('time_utc') or '0000').replace(':', '')}", geo=geo, n=n)
    sec = f'''<section class="step" id="s{idx}" data-meta='{H.escape(json.dumps(meta), quote=True)}'>
<h2>{C.PORT_RU[loc]} · {'радар Sentinel-1' if r['sensor'] == 's1' else 'оптика Sentinel-2'} · {fd(r['date'])}, {r.get('time_utc') or ''} UTC</h2>
<p class="lead">{text}</p>
<div class="verdict"><span>Снимок:</span><button class="q on" data-q="ok">✓ виден, проверяю</button><button class="q" data-q="skip">? не видно (облака, шум) — не проверять</button></div>
<p class="t">Район вокруг кандидатов (±4 км). Красный круг — новая пара (на прошлых снимках здесь её не было), жёлтый — пара стоит с прошлого снимка, серый квадрат — пара с прошлого снимка, которой больше нет. Пропущенную пару добавьте кликом по обзору (голубой круг); убрать — повторный клик или «×» под снимком.</p>
<div class="ovw" style="width:{W_}px"><img class="ov" src="data:image/jpeg;base64,{b64(ov, 85)}"></div>
<p class="t">Ниже каждый кандидат крупно (квадрат 1,2 км): слева три прошлых снимка зоны в той же точке, справа сегодняшний. STS — два корпуса вплотную, параллельно, часто разной длины. Не STS — одно широкое судно, облако, платформа, судно у причала. Если не понять — «? не видно». Клавиши: ↓/↑ кандидат, 1 STS, 2 не STS, 3 не видно.</p>
<table class="g"><thead><tr><td></td>{"".join(f"<td>{lab(x)}</td>" for x in hist)}<td class="nowh">{lab(r)} · сейчас</td><td></td></tr></thead>{"".join(rows)}</table>
</section>'''
    return sec, dict(zone=C.PORT_RU[loc], short=SHORT.get(loc, loc), lab=lab(r), n=n, nc=nc, new=nn)


def build(entries, zero, cache, out):
    """entries = [(loc, obs, hist)] with candidates; zero = ['zone YYYY-MM-DD s2 HHMM', ...] images waiting with no candidate."""
    secs, summ = [], []
    for k, (loc, r, hist) in enumerate(entries):
        s, m = step(loc, r, hist, cache, k); secs.append(s); summ.append(m)
    today = dt.date.today().isoformat()
    srows = ''.join(f"<tr><td>{m['zone']}</td><td><b>{m['n']}</b></td><td>{m['nc']}</td><td>{m['new']}</td><td class='mut'>{m['lab']}</td></tr>" for m in summ)
    tabs = ''.join(f'<button class="tab" data-i="{k}">{m["short"]}<small>{m["lab"]}</small></button>' for k, m in enumerate(summ))
    key = hashlib.sha1(','.join([C.obs_id(r) for _, r, _ in entries] + list(zero)).encode()).hexdigest()[:12]
    zero_html = ('' if not zero else
        f'<p class="zero"><label><input type="checkbox" id="oldok"> Ещё {len(zero)} {ru(len(zero), "снимок", "снимка", "снимков")} без кандидатов '
        f'(в этом файле их не показываю). Отметьте, чтобы закрыть их строками «STS OK» как есть.</label></p>'
        f'<script>const OLDER={json.dumps(zero)};</script>')
    here = os.path.dirname(os.path.realpath(__file__))
    css = open(os.path.join(here, 'book.css')).read(); js = open(os.path.join(here, 'book.js')).read()
    page = f'''<!DOCTYPE html><html lang="ru" data-key="{key}"><head><meta charset="utf-8"><title>OilRadar · STS · {fd(today)}</title><style>{css}</style></head><body>
<header><div class="brand">OilRadar · STS</div><nav>{tabs}<button class="tab" data-i="{len(summ)}">Итог</button></nav></header>
<section class="intro"><h1>Владислав, перевалки с борта на борт (STS) на {fd(today)}</h1>
<p class="lead">Девять зон в иранских водах от Харка до Гватра. Ищем два судна вплотную борт к борту — на снимке это одна широкая цель. Радар и оптика. Ниже только снимки, где автомат нашёл кандидатов; каждый кандидат крупно и на трёх прошлых снимках той же точки. Всё уже записано в базу со статусом «авто» — это кандидаты, не факты. Наружу идут только пары, которые вы отметите «✓ STS».</p>
{'<table class="sum"><tr><th>Зона</th><th>Кандидатов</th><th>Из них у облаков</th><th>Новых</th><th>Снимок (UTC)</th></tr>' + srows + '</table>' if summ else '<p class="lead">Кандидатов нет.</p>'}
<p><button class="go" data-i="0">Начать проверку{': ' + summ[0]["zone"] if summ else ''} →</button></p></section>
{"".join(secs)}
<section class="step" id="s{len(summ)}"><h2>Итог</h2><p class="lead" id="fin"></p><pre id="out" class="line"></pre>
{zero_html}<p class="t" id="cp"></p><p class="t">Пришлите эти строки боту в Telegram одним сообщением или вставьте в Claude («примени строки STS»). «STS OK» — в базе всё как есть, статус «проверено». «STS FIX» — решения по парам записываются, прежняя версия уходит в бэкап.</p></section>
<div id="bar"><span id="bt"></span><button id="prev">← назад</button><button id="next">Проверено, дальше →</button></div>
<script>{js}</script></body></html>'''
    os.makedirs(os.path.dirname(out), exist_ok=True); open(out, 'w').write(page); return out


def entries_for(obsdir, ids=None, frm=None, to=None, history=3):
    """Images with candidates (all of `ids`, or every usable image between frm and to) + the 'zone date sensor HHMM' of the rest."""
    ent, zero = [], []
    for loc in C.PORTS:
        O = count.observations(obsdir, loc, 'count')
        for i, r in enumerate(O):
            if ids is not None and C.obs_id(r) not in ids: continue
            if ids is None and not ((frm or '') <= r['date'] <= (to or '9999')): continue
            if any(s.get('n') for s in r['ships']): ent.append((loc, r, O[max(0, i - history):i]))
            else: zero.append(f"{loc} {r['date']} {r['sensor']} {(r.get('time_utc') or '0000').replace(':', '')}")
    return ent, zero
