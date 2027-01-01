"""Builds the review page (index.html) from review.py's items.json and Claude's first look (proposals.json) in the same
folder. The page is in Russian for the analyst; it is published as a private artifact (publish_files: index.html + img/).

  python scripts/lng_exports/review_page.py DIR

proposals.json: {"<terminal>|<date>": {"section": "now"|"past", "ask": "fewer"|"more"|"idle", "verdict": "...", "why": "...",
                 "event": {...reviews.json event, optional}}}
"""
import os, sys, json, html

MONTHS = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']
CHOICES = {
    'fewer': [('stopped', 'Остановка'), ('working', 'Работает'), ('unsure', 'Не ясно')],
    'idle': [('idle', 'Простой'), ('working', 'Работает'), ('unsure', 'Не ясно')],
    'more': [('restart', 'Возобновил'), ('still', 'Всё ещё стоит'), ('unsure', 'Не ясно')],
}
SENS = {'s1': 'радар', 's2': 'оптика'}


def e(x):
    return html.escape(str(x), quote=True)


def dru(d):
    y, m, dd = d[:10].split('-')
    return f'{int(dd)} {MONTHS[int(m) - 1]} {y}'


def card(it, pr):
    key = f"{it['id']}|{it['at']}"
    st = it.get('status') or {}
    B = it['berths']
    strip = it['strip']
    mx = max([B * 0.6] + [v for _, v, _ in strip if v is not None])
    bars = ''.join(
        f'<i title="{e(m)}: {"мало пролётов" if v is None else f"{v:.2f} судна на пролёт, {n} пролётов"}" '
        f'class="{"na" if v is None else ""}" style="height:{4 if v is None else max(2, v / mx * 100):.0f}%"></i>'
        for m, v, n in strip)
    first, last = (strip[0][0], strip[-1][0]) if strip else ('', '')
    seq = ''.join(f'<span class="{"on" if n > 0 else ""}" title="{e(dru(d))}, {SENS.get(s, s)}: {n}">{n}</span>' for d, s, n in it['last12'])
    groups = {'now': [], 'usual': []}
    for im in it['images']:
        det = 'детектор: —' if im['det'] is None else f"детектор: {im['det']}"
        cl = '' if im['cloud'] is None else f", облака {im['cloud']}%"
        groups[im['group']].append(
            f'<figure><button class="zoom" data-src="{e(im["src"])}" aria-label="Увеличить снимок {e(im["when"])}">'
            f'<img src="{e(im["src"])}" alt="{e(SENS.get(im["sensor"], ""))} {e(im["when"])}" loading="lazy"></button>'
            f'<figcaption>{e(dru(im["when"]))} · {SENS.get(im["sensor"], "")}{cl}<br><b>{e(det)}</b></figcaption></figure>')
    ch = CHOICES.get(pr.get('ask', 'fewer'))
    btns = ''.join(f'<button type="button" class="v{" mine" if c == pr.get("verdict") else ""}" data-k="{e(key)}" data-v="{c}">{e(t)}</button>' for c, t in ch)
    status_line = ''
    if st and pr.get('section') == 'now' and it['at'] == st_as_of:
        status_line = (f"<p class=\"facts\">За 3 недели: <b>{st['carriers_21d']}</b> судна на пролёт ({st['passes_21d']} пролётов), обычно "
                       f"<b>{st['usual']}</b>. Пустых пролётов подряд: <b>{st['empty_run']}</b>. Причалов: {B}.</p>")
    return f"""
<article class="card" id="{e(it['id'] + '-' + it['at'])}">
  <header><h2>{e(it['name'])} <small>{e(it['country'])}</small></h2><p class="when">снимки по {e(dru(it['at']))}</p></header>
  {status_line}
  <p class="why">{e(pr.get('why', ''))}</p>
  <div class="strip" aria-label="Судов у причала на пролёт по месяцам">{bars}</div>
  <p class="axis"><span>{e(first)}</span><span>судов у причала на пролёт, по месяцам</span><span>{e(last)}</span></p>
  <p class="seqh">Последние 12 пролётов, число судов у причала по счёту детектора:</p>
  <div class="seq">{seq}</div>
  <h3>Снимки за последние 4 недели</h3>
  <div class="grid">{''.join(groups['now']) or '<p class="none">Снимков нет.</p>'}</div>
  <h3>Для сравнения: снимки, где детектор видел газовоз</h3>
  <div class="grid">{''.join(groups['usual']) or '<p class="none">Таких снимков нет.</p>'}</div>
  <div class="verdict" role="group" aria-label="Ваш вывод"><span>Ваш вывод:</span>{btns}</div>
</article>"""


st_as_of = None


def main():
    global st_as_of
    d = sys.argv[1]
    items = json.load(open(os.path.join(d, 'items.json')))
    props = json.load(open(os.path.join(d, 'proposals.json')))
    st_as_of = items['as_of']
    now, past = [], []
    for it in items['items']:
        pr = props.get(f"{it['id']}|{it['at']}", {'section': 'now', 'ask': 'fewer', 'verdict': 'unsure', 'why': ''})
        (past if pr.get('section') == 'past' else now).append(card(it, pr))
    init = {k: v.get('verdict') for k, v in props.items()}
    names = {f"{it['id']}|{it['at']}": f"{it['name']} ({dru(it['at'])})" for it in items['items']}
    labels = {c: t for ch in CHOICES.values() for c, t in ch}
    page = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Проверка остановок экспорта СПГ</title>
<meta name="claude:search" content="Страница проверки для аналитика: снимки Sentinel-1 и Sentinel-2 причалов экспортных заводов СПГ, где спутниковый счёт показал меньше газовозов, чем обычно. Аналитик смотрит снимки и отмечает по каждому заводу: остановка, простой, работает или не ясно. Похоже на ленту карточек со снимками и кнопками выбора.">
<link href="https://fonts.googleapis.com/css2?family=Inter+Tight:wght@600&family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#d5dbe0,#16191c);--card:light-dark(#fff,#1f2327);--ink:light-dark(#0b0d0e,#eef1f3);--mut:light-dark(#4c5660,#9aa5ae);--line:light-dark(#b9c2c9,#343b41);--red:#e8251a;--bar:light-dark(#0b0d0e,#eef1f3)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Inter,system-ui,sans-serif;overflow-x:clip}}
main{{max-width:1240px;margin:0 auto;padding:24px 16px 120px}}
h1{{font:600 clamp(32px,5vw,48px)/1.05 'Inter Tight',Inter,sans-serif;margin:0 0 10px}}
.lead{{max-width:70ch;margin:0 0 8px}} .lead b{{color:var(--red)}}
.part{{font:600 24px/1.2 'Inter Tight',Inter,sans-serif;margin:36px 0 12px}}
.card{{background:var(--card);border:1px solid var(--line);padding:18px;margin:0 0 18px}}
.card header{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 16px;align-items:baseline}}
h2{{font:600 26px/1.1 'Inter Tight',Inter,sans-serif;margin:0}} h2 small{{font:400 15px Inter,sans-serif;color:var(--mut)}}
.when{{margin:0;color:var(--mut)}}
h3{{font-size:15px;margin:18px 0 8px}}
.facts{{margin:10px 0 0}} .why{{max-width:80ch;margin:10px 0 12px}}
.strip{{display:flex;align-items:flex-end;gap:2px;height:64px;border-bottom:1px solid var(--line)}}
.strip i{{flex:1;background:var(--bar);display:block}} .strip i.na{{background:var(--line)}}
.axis{{display:flex;justify-content:space-between;gap:8px;font-size:13px;color:var(--mut);margin:4px 0 0}}
.seqh{{font-size:13px;color:var(--mut);margin:12px 0 4px}}
.seq{{display:flex;flex-wrap:wrap;gap:4px}}
.seq span{{width:28px;height:28px;display:grid;place-items:center;border:1px solid var(--line);font-size:13px}}
.seq span.on{{background:var(--bar);color:var(--card);border-color:var(--bar)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,220px),1fr));gap:10px}}
figure{{margin:0}} figure img{{width:100%;aspect-ratio:1;display:block;background:#000}}
figcaption{{font-size:13px;line-height:1.35;margin-top:4px;color:var(--mut)}} figcaption b{{color:var(--ink);font-weight:600}}
.zoom{{all:unset;cursor:zoom-in;display:block}} .zoom:focus-visible{{outline:3px solid var(--red)}}
.none{{color:var(--mut)}}
.verdict{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:16px;padding-top:14px;border-top:1px solid var(--line)}}
.verdict span{{font-weight:600;margin-right:4px}}
button.v{{font:600 15px Inter,sans-serif;min-height:44px;padding:0 16px;border:1px solid var(--ink);background:transparent;color:var(--ink);cursor:pointer}}
button.v.on{{background:var(--ink);color:var(--card)}} button.v.mine:not(.on){{border-style:dashed}}
button.v:focus-visible,#copy:focus-visible{{outline:3px solid var(--red);outline-offset:2px}}
.dock{{position:fixed;left:0;right:0;bottom:0;background:var(--ink);color:var(--card);padding:10px 16px}}
.dock div{{max-width:1240px;margin:0 auto;display:flex;gap:12px;align-items:center;flex-wrap:wrap}}
.dock textarea{{flex:1 1 320px;font:13px/1.4 Inter,sans-serif;height:44px;resize:vertical;background:var(--card);color:var(--ink);border:0;padding:6px 8px}}
#copy{{font:600 15px Inter,sans-serif;min-height:44px;padding:0 18px;background:var(--red);color:#fff;border:0;cursor:pointer}}
dialog{{padding:0;border:0;background:#000;max-width:96vw}} dialog img{{display:block;max-width:96vw;max-height:90vh}}
dialog::backdrop{{background:rgba(0,0,0,.8)}}
</style></head><body><main>
<h1>Проверка остановок экспорта СПГ</h1>
<p class="lead">Спутник показал, что у причалов этих заводов газовозов меньше обычного. Посмотрите снимки и выберите вывод. Жёлтый кружок — причал. Я уже отметил свой вывод (он же обведён пунктиром): поменяйте, где не согласны, и пришлите ответ из нижней строки. На сайте остановкой назовём только то, что подтвердите вы.</p>
<p class="lead">Радар (Sentinel-1): газовоз у причала — яркое длинное пятно рядом с пирсом. Оптика (Sentinel-2): белый корпус длиной 250–300 м.</p>
<h2 class="part">Сейчас, по {e(dru(items['as_of']))}</h2>
{''.join(now)}
<h2 class="part">Прошлые события, для сверки</h2>
<p class="lead">Их подтверждение попадёт в список остановок на сайте.</p>
{''.join(past)}
</main>
<div class="dock"><div><textarea id="out" aria-label="Ответ для Claude" readonly></textarea><button id="copy" type="button">Скопировать ответ</button></div></div>
<dialog id="dlg"><img id="big" alt=""></dialog>
<script>
{{
const names={json.dumps(names, ensure_ascii=False)}, labels={json.dumps(labels, ensure_ascii=False)};
let pick={{}};
try{{pick=JSON.parse(localStorage.getItem('lngx-pick-{items['as_of']}')||'{{}}')}}catch(e){{pick={{}}}}
if(!Object.keys(pick).length)pick={json.dumps(init)};
const out=document.getElementById('out');
const draw=()=>{{
  document.querySelectorAll('button.v').forEach(b=>b.classList.toggle('on',pick[b.dataset.k]===b.dataset.v));
  const keys=Object.keys(names);
  out.value='Проверка экспорта: '+keys.map(k=>names[k]+' — '+(pick[k]?labels[pick[k]]:'не выбрано')).join('; ');
  try{{localStorage.setItem('lngx-pick-{items['as_of']}',JSON.stringify(pick))}}catch(e){{}}
}};
document.querySelectorAll('button.v').forEach(b=>b.addEventListener('click',()=>{{pick[b.dataset.k]=b.dataset.v;draw();}}));
document.getElementById('copy').addEventListener('click',async e=>{{
  try{{await navigator.clipboard.writeText(out.value);e.target.textContent='Скопировано';}}
  catch(x){{out.select();e.target.textContent='Выделено, скопируйте';}}
  setTimeout(()=>e.target.textContent='Скопировать ответ',2000);
}});
const dlg=document.getElementById('dlg'),big=document.getElementById('big');
document.querySelectorAll('.zoom').forEach(b=>b.addEventListener('click',()=>{{big.src=b.dataset.src;dlg.showModal();}}));
dlg.addEventListener('click',()=>dlg.close());
draw();
}}
</script>
</body></html>"""
    with open(os.path.join(d, 'index.html'), 'w') as f:
        f.write(page)
    print('wrote', os.path.join(d, 'index.html'), len(page), 'bytes;', len(now), 'now,', len(past), 'past')


if __name__ == '__main__':
    main()
