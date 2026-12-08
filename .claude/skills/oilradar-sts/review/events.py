"""STS review page, ONE CARD PER EVENT (what the dashboard counts): only events that are not cloud-only, each shown on every image
where the pair was seen (S2 optics and S1 radar), oldest left. One decision per event: «✓ STS», «✗ не STS», «? не видно» (click
the same button again to undo). The page turns the decisions into the usual 'STS FIX <zone> <date> <sensor> <HHMM> | sts:.. | no:..'
lines, one per image the events touch (apply_review.py / sts_review.yml unchanged). Written on the analyst's Mac, never in the repo.

  events.py OBS_DIR CACHE OUT [--from D] [--to D]"""
import os, sys, json, html as H, argparse, collections, datetime as dt
HERE = os.path.dirname(os.path.realpath(__file__)); sys.path.insert(0, HERE)
import book
from book import C, count, fd, b64, chip, ru, SHORT

SIZE = 360


def collect(obsdir, frm=None, to=None, ids=None, radar=False):
    """[(zone, event_id, [(obs, pair), ...])] of counted events (not cloud-only) seen between frm and to (or on images in ids).
    radar=True (daily review): a radar-only pair that has no event yet gets its own one-image card (key 'radar-<obs_id>-<n>')."""
    out = []
    for loc in C.PORTS:
        ev = collections.defaultdict(list)
        for r in count.observations(obsdir, loc, 'count'):
            for s in r['ships']:
                if s.get('n') and s.get('event_id'): ev[s['event_id']].append((r, s))
                elif radar and s.get('n') and not s.get('static_pair'): ev[f"radar-{C.obs_id(r)}-{s['n']}"].append((r, s))
        for k, v in ev.items():
            if all(s.get('cloud_near') for _, s in v): continue
            if ids is not None and not any(C.obs_id(r) in ids for r, _ in v): continue
            if ids is None and not any((frm or '') <= r['date'] <= (to or '9999') for r, _ in v): continue
            out.append((loc, k, v))
    return sorted(out, key=lambda e: (e[2][0][0]['date'], e[0]))


def fetch_missing(events, cache):
    """Scene images pruned from the cache (history.py deletes them to save disk) are downloaded again for the cards only;
    the observation JSON is not touched. Returns how many were fetched."""
    import s1lib, s2lib
    n = 0
    for loc, _, v in events:
        L = s2lib.location(loc)
        for r, _ in v:
            if count.scene_image(loc, r, cache) is not None: continue
            if r['sensor'] == 's1':
                P = s1lib.search_passes(L, r['date'], r['date']).get(r['key'])
                if P: s1lib.load_pass(L, r['key'], P, cache); n += 1
            else:
                for x in ('.meta.json', '.scl.png', '.jpg'):
                    f = os.path.join(cache, loc, r['date'] + x)
                    if os.path.exists(f): os.remove(f)
                s2lib.load_scene(L, r['date'], cache); n += 1
    return n


def needed(events):
    return sorted({(loc, r['key'], r['sensor']) for loc, _, v in events for r, _ in v})


def head(r): return f"{r['location']} {r['date']} {r['sensor']} {(r.get('time_utc') or '0000').replace(':', '')}"


def card(i, loc, k, v, cache, pre=None):
    d0, d1 = v[0][0]['date'], v[-1][0]['date']
    span = fd(d0) + ('' if d0 == d1 else ' – ' + fd(d1)) + ' ' + d1[:4]
    cells = []
    for r, s in v:
        img = count.scene_image(loc, r, cache)
        c = chip(img, s['cx'], s['cy']).resize((SIZE, SIZE))
        size = f"{s['len']:.0f}×{s['wid']:.0f} м" if r['sensor'] == 's2' else f"{s['len']:.0f} м"
        cells.append(f'<figure><img src="data:image/jpeg;base64,{b64(c)}"><figcaption>{fd(r["date"])}, {r.get("time_utc") or ""} · '
                     f'{"радар" if r["sensor"] == "s1" else "оптика"} · {size}{" · облака рядом" if s.get("cloud_near") else ""}</figcaption></figure>')
    s0 = v[-1][1]
    refs = [[head(r), s['n']] for r, s in v]
    why = (f'<p class="why">Claude: {H.escape(pre["why"])}</p>' if pre and pre.get('why') else '')
    dpre = f' data-pre="{pre["v"]}"' if pre and pre.get('v') else ''
    return (f'<article class="ev" id="e{i}"{dpre} data-refs=\'{H.escape(json.dumps(refs), quote=True)}\'>'
            f'<h2><span class="num">{i + 1}</span> {C.PORT_RU[loc]} · {span} · {len(v)} {ru(len(v), "снимок", "снимка", "снимков")}'
            f'<span class="mut"> {s0.get("place", "")} · {s0["lat"]:.4f}N {s0["lon"]:.4f}E</span></h2>'
            f'{why}<div class="row">{"".join(cells)}</div>'
            f'<div class="act"><button data-v="sts">1 · ✓ STS</button><button data-v="no">2 · ✗ не STS</button>'
            f'<button data-v="unsure">3 · ? не видно</button></div></article>')


CSS = '''body{margin:0;background:#0e0e0e;color:#eee;font-family:-apple-system,Helvetica,Arial,sans-serif}
header{position:sticky;top:0;z-index:5;background:#000;border-bottom:1px solid #333;padding:10px 24px;display:flex;gap:24px;align-items:center}
.brand{font-weight:700;color:#ffd200;font-size:18px}#prog{font-size:16px;color:#ccc}
.intro{padding:20px 24px}.intro h1{font-size:28px;margin:0 0 10px}.intro p{font-size:18px;line-height:1.5;max-width:1200px;color:#ccc}
table.sum{border-collapse:collapse;font-size:17px;margin:10px 0}table.sum td,table.sum th{border:1px solid #333;padding:6px 14px;text-align:left}
article.ev{border-top:1px solid #333;padding:14px 24px 18px}article.ev.cur{background:#151515}
article.ev h2{font-size:22px;margin:0 0 10px;color:#ffd200;font-weight:600}.num{display:inline-block;min-width:34px;color:#000;background:#ffd200;border-radius:4px;text-align:center;margin-right:8px}
.mut{color:#888;font-size:14px;font-weight:400}.why{color:#f9a;font-size:15px;margin:0 0 8px}
.row{display:flex;gap:10px;flex-wrap:wrap}figure{margin:0}figure img{display:block;width:360px;height:360px}
figcaption{font-size:13px;color:#aaa;margin-top:4px;max-width:360px}
.act{margin-top:12px;display:flex;gap:10px}.act button{font-size:18px;padding:10px 18px;border-radius:6px;border:1px solid #444;background:#1c1c1c;color:#eee;cursor:pointer}
.act button.on[data-v=sts]{background:#1f6f2a;border-color:#3c3}.act button.on[data-v=no]{background:#7a1f1f;border-color:#f55}.act button.on[data-v=unsure]{background:#555;border-color:#aaa}
article.ev.d-sts h2::after{content:"  ✓ STS";color:#6f6}article.ev.d-no h2::after{content:"  ✗ не STS";color:#f77}article.ev.d-unsure h2::after{content:"  ? не видно";color:#bbb}
#fin{padding:20px 24px 80px;border-top:2px solid #ffd200}#fin pre{background:#000;border:1px solid #333;padding:12px;white-space:pre-wrap;font-size:13px;max-height:400px;overflow:auto}
#fin button{font-size:18px;padding:10px 18px;background:#ffd200;border:0;border-radius:6px;cursor:pointer;margin-right:10px}'''

JS = r'''const K='sts-ev-'+document.documentElement.dataset.key;const D=JSON.parse(localStorage.getItem(K)||'{}');
const E=[...document.querySelectorAll('article.ev')];let cur=0;
if(localStorage.getItem(K)===null)E.forEach((e,i)=>{if(e.dataset.pre)D[i]=e.dataset.pre});
function paint(){E.forEach((e,i)=>{const v=D[i];e.className='ev'+(i==cur?' cur':'')+(v?' d-'+v:'');
 e.querySelectorAll('.act button').forEach(b=>b.classList.toggle('on',b.dataset.v==v))});
 const n=Object.keys(D).length;document.getElementById('prog').textContent=`Проверено ${n} из ${E.length}`;lines()}
function set(i,v){if(D[i]==v)delete D[i];else D[i]=v;localStorage.setItem(K,JSON.stringify(D));paint()}
function go(i){cur=Math.max(0,Math.min(E.length-1,i));E[cur].scrollIntoView({behavior:'smooth',block:'start'});paint()}
E.forEach((e,i)=>{e.addEventListener('click',()=>{cur=i;paint()});e.querySelectorAll('.act button').forEach(b=>b.addEventListener('click',ev=>{ev.stopPropagation();cur=i;const was=D[i]==b.dataset.v;set(i,b.dataset.v);if(!was&&i<E.length-1)setTimeout(()=>go(i+1),250)}))});
document.addEventListener('keydown',ev=>{const m={'1':'sts','2':'no','3':'unsure'}[ev.key];
 if(m){const was=D[cur]==m;set(cur,m);if(!was&&cur<E.length-1)setTimeout(()=>go(cur+1),250);ev.preventDefault()}
 else if(ev.key=='ArrowDown'||ev.key=='j'){go(cur+1);ev.preventDefault()}else if(ev.key=='ArrowUp'||ev.key=='k'){go(cur-1);ev.preventDefault()}});
function lines(){const by={};E.forEach((e,i)=>{const v=D[i];if(!v)return;JSON.parse(e.dataset.refs).forEach(([h,n])=>{(by[h]=by[h]||{sts:[],no:[],unsure:[]})[v].push(n)})});
 const R=document.getElementById('rest');const L=Object.keys(by).sort().map(h=>'STS FIX '+h+['sts','no','unsure'].filter(k=>by[h][k].length).map(k=>' | '+k+':'+by[h][k].sort((a,b)=>a-b).join(',')).join(''));
 if(R&&R.checked)JSON.parse(R.dataset.heads).forEach(h=>L.push('STS OK '+h));
 document.getElementById('out').textContent=L.join('\n');const n=Object.keys(D).length;
 document.getElementById('fs').textContent=`Решено событий: ${n} из ${E.length}. Строк: ${L.length}.`+(n<E.length?' Нерешённые события в строки не попадают — они останутся как есть.':'')}
document.getElementById('copy').addEventListener('click',()=>{navigator.clipboard.writeText(document.getElementById('out').textContent);document.getElementById('copy').textContent='Скопировано'});
const RB=document.getElementById('rest');if(RB)RB.addEventListener('change',lines);
paint();'''


def chips(events, cache, outdir):
    """One JPEG per event (all its images side by side) for Claude's look before the page: e01_<event_id>.jpg."""
    from PIL import Image
    os.makedirs(outdir, exist_ok=True); [os.remove(os.path.join(outdir, f)) for f in os.listdir(outdir) if f.endswith('.jpg')]
    for i, (loc, k, v) in enumerate(events):
        ims = [chip(count.scene_image(loc, r, cache), s['cx'], s['cy']).resize((300, 300)) for r, s in v[:6]]
        sheet = Image.new('RGB', (300 * len(ims) + 10 * (len(ims) - 1), 300), (0, 0, 0))
        for j, im in enumerate(ims): sheet.paste(im.convert('RGB'), (j * 310, 0))
        sheet.save(os.path.join(outdir, f'e{i + 1:02d}_{k}.jpg'), quality=85)
    return outdir


def build(events, cache, out, title, screen=None, daily=False, rest=()):
    """screen = {event_id: {'keep': bool, 'why': str}} from Claude's look: rejected events go last, pre-marked «не STS» with the
    reason (one click undoes it); kept events go first, undecided."""
    import hashlib
    screen = screen or {}
    events = sorted(events, key=lambda e: screen.get(e[1], {}).get('keep', True) is False)
    key = hashlib.sha1(','.join(k for _, k, _ in events).encode()).hexdigest()[:12]
    pre = {k: ({'v': 'no', 'why': screen[k].get('why', '')} if screen[k].get('keep') is False else {'why': screen[k].get('why', '')})
           for _, k, _ in events if k in screen}
    cards = ''.join(card(i, loc, k, v, cache, pre.get(k)) for i, (loc, k, v) in enumerate(events))
    heads = H.escape(json.dumps(sorted(rest)), quote=True)
    restp = (f'<p><label><input type="checkbox" id="rest" data-heads="{heads}"> Остальные снимки без пар ({len(rest)}) — '
             f'всё верно, закрыть строками STS OK</label></p>' if rest else '')
    by = collections.Counter(loc for loc, _, _ in events)
    rows = ''.join(f'<tr><td>{C.PORT_RU[p]}</td><td>{by[p]}</td></tr>' for p in C.PORTS if by[p])
    page = f'''<!DOCTYPE html><html lang="ru" data-key="{key}"><head><meta charset="utf-8"><title>OilRadar · STS · {H.escape(title)}</title><style>{CSS}</style></head><body>
<header><div class="brand">OilRadar · STS</div><div id="prog"></div></header>
<section class="intro"><h1>Владислав, {'проверка STS' if daily else 'события STS'} {H.escape(title)}</h1>
<p>{'Claude уже посмотрел каждое событие: похожие на STS идут первыми, остальные внизу и заранее отмечены «не STS» с причиной (один клик снимает отметку). ' if screen else ''}{'Новые пары, которые ждут проверки' if daily else 'Здесь только то, что на сайте считается перевалкой'}: {len(events)} {ru(len(events), "событие", "события", "событий")}. Каждое событие — одна карточка: все снимки, где пара видна (слева раньше, справа позже), квадрат 1,2 км, пара в центре.
Одно решение на всё событие: <b>1</b> — STS (два судна борт к борту), <b>2</b> — не STS (одно судно, облако, платформа), <b>3</b> — не видно. Повторный клик снимает решение. ↓/↑ — следующее / предыдущее. Решения сохраняются в браузере.</p>
<table class="sum"><tr><th>Зона</th><th>Событий</th></tr>{rows}</table></section>
{cards}
<section id="fin"><h2>Итог</h2>{restp}<p id="fs"></p><p><button id="copy">Скопировать строки</button></p><pre id="out"></pre>
<p class="mut">Пришлите строки в Claude («примени строки STS»). «не STS» убирает событие с сайта, «STS» подтверждает, «не видно» оставляет как есть.</p></section>
<script>{JS}</script></body></html>'''
    os.makedirs(os.path.dirname(out), exist_ok=True); open(out, 'w').write(page); return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('obs'); ap.add_argument('cache'); ap.add_argument('out')
    ap.add_argument('--from', dest='frm'); ap.add_argument('--to'); ap.add_argument('--list-images', action='store_true')
    a = ap.parse_args()
    ev = collect(a.obs, a.frm, a.to)
    if a.list_images: print(json.dumps(needed(ev))); sys.exit()
    t = 'с ' + fd(a.frm) + ' ' + a.frm[:4] if a.frm else ''
    print(build(ev, a.cache, a.out, t), '| событий:', len(ev))
