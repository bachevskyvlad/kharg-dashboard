"""Berths step of pipeline.yml: tankers at 6 Iranian loading points (Kharg Sea Island, T-head, SE pier; Lavan jetty; Jask SPM; Assaluyeh SPM).

  1. (the analyst's OK/FIX lines from Telegram are routed here by the anchorage step: it reads the bot and sends berth lines
     to berths_review.yml, so the two steps never consume each other's replies);
  2. restore the last 40 days of observation JSON from Storage (bucket berths-obs) to continue the visit chain;
  3. count new Sentinel-1 (radar) and Sentinel-2 (optics) scenes per berth (count.py, Planetary Computer, no key);
  4. write new observations to rv_berth_obs / rv_berth_ships with status 'auto' (reviewed rows are never overwritten);
  5. keep the observation JSON window in Storage;
  6. Telegram: numbers per berth and the link to the review page (built in Claude on the Mac, skill oilradar-berths);
  7. export site/data/berths.json from rv_berth_daily (export_site.py).
usage: python scripts/berths/run.py [--ports lavan_jetty,...] [--to YYYY-MM-DD] [--no-telegram] [--dry-run]"""
import os, sys, json, argparse, subprocess, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C
import apply_review, export_site

ap = argparse.ArgumentParser()
ap.add_argument('--ports', default=','.join(C.PORTS)); ap.add_argument('--to'); ap.add_argument('--no-telegram', action='store_true')
ap.add_argument('--dry-run', action='store_true', help='count and print, write nothing (no DB, no Storage, no Telegram, no export)')
a = ap.parse_args()
ports = [p for p in C.PORTS if p in a.ports.split(',')]
today = dt.date.fromisoformat(a.to) if a.to else dt.datetime.now(dt.timezone.utc).date()
db = C.DB(); tg = not (a.no_telegram or a.dry_run); log = []
if not any(db.first_date(p) for p in ports):            # the history is loaded once by berths_load.yml (after the analyst's go)
    print('berths: rv_berth_obs is empty — history not loaded yet, step skipped'); sys.exit(0)
if not a.dry_run: db.ensure_bucket()

applied = []   # 1. Telegram lines are routed by the anchorage step (see the docstring)

# 2. restore the observation window
for p in ports:
    os.makedirs(os.path.join(C.OBS, p), exist_ok=True)
    try: files = db.list_files(p)
    except RuntimeError as e:
        if not a.dry_run: raise
        files = []; print(f'storage: {e}')
    for f in files:
        if f.get('id') is None: continue
        open(os.path.join(C.OBS, p, f['name']), 'wb').write(db.download(f'{p}/{f["name"]}'))

# 3. count
written, starts, failed = [], {}, set()
fresh_from = (today - dt.timedelta(days=2)).isoformat()
for p in ports:
    for f in C.obs_files(p):                       # a scene of the last 2 days that was missing / partial may be complete now
        o = C.load_obs(f)
        if o['date'] >= fresh_from and o.get('regions', {}).get('count', {}).get('status') != 'ok': os.remove(f)
    have = [C.load_obs(f)['date'] for f in C.obs_files(p)]
    start = (dt.date.fromisoformat(max(have)) - dt.timedelta(days=3)) if have else today - dt.timedelta(days=10)
    starts[p] = start.isoformat(); first = db.first_date(p) or starts[p]
    cmd = [sys.executable, os.path.join(C.HERE, 'count.py'), '--location', p, '--sensor', 'both', '--from', starts[p], '--to', today.isoformat(),
           '--out', C.OBS, '--cache', C.CACHE, '--workers', '4', '--states-from', starts[p], '--first', first]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stdout[-3000:], flush=True)
    if r.returncode:
        log.append(f'{C.PORT_RU[p]}: счёт не удался ({((r.stderr.strip().splitlines() or ["?"])[-1])[:200]})'); failed.add(p); continue
    # 4. write
    for f in C.obs_files(p):
        o = C.load_obs(f)
        if o['date'] < starts[p] or not C.usable(o): continue
        ships = C.ship_rows(o); row = C.obs_row(o, ships); cur, cur_ships = db.get(row['obs_id'])
        if cur and cur['status'] != 'auto': continue                       # reviewed: never overwrite
        same = cur and all(cur.get(k) == row[k] for k in ('n_total', 'n_vlcc', 'n_suez', 'n_afra', 'n_pmax', 'n_small', 'n_new', 'n_gone', 'n_long')) \
            and [(s['n'], s['length_m'], s['state'], s['since']) for s in cur_ships] == [(s['n'], s['length_m'], s['state'], s['since']) for s in ships]
        if same: continue
        if not a.dry_run and not db.write(row, ships): continue            # reviewed in the meantime
        written.append((o, row, not cur))

# 5. Storage window + site snapshots
if not a.dry_run:
    keep_from = (today - dt.timedelta(days=C.KEEP_DAYS)).isoformat()
    for p in ports:
        if p in failed: continue                                           # never seed the next run with half-made files
        for f in C.obs_files(p):
            name = os.path.basename(f)
            if name[:10] >= starts[p]: db.upsert_file(f'{p}/{name}', open(f, 'rb').read())
        old = [f'{p}/{x["name"]}' for x in db.list_files(p) if x.get('id') and x['name'][:10] < keep_from]
        db.remove(old)
    # the latest numbered image of each berth for the site (public bucket anchorage_snapshots, folder berths/)
    try:
        try: snap = json.loads(db._req('GET', f'{db.base}/storage/v1/object/public/anchorage_snapshots/berths/snapshots.json', raw=True))
        except Exception: snap = {}
        changed = False
        for p in ports:
            if p in failed: continue
            obs = [o for o in map(C.load_obs, C.obs_files(p)) if C.usable(o) and os.path.exists(o['_file'][:-5] + '_overview.jpg')]
            if not obs: continue
            o = max(obs, key=lambda o: (o['date'], o.get('time_utc') or ''))
            name = f"berths/{p}_{o['date']}_{o['sensor']}.jpg"
            if (snap.get(p) or {}).get('file') == name: continue
            db.upsert_file(name, open(o['_file'][:-5] + '_overview.jpg', 'rb').read(), 'image/jpeg', bucket='anchorage_snapshots')
            snap[p] = {'file': name, 'date': o['date'], 'sensor': o['sensor'], 'tankers': sum(1 for s in o['ships'] if s.get('n'))}
            changed = True
        if changed: db.upsert_file('berths/snapshots.json', json.dumps(snap).encode(), bucket='anchorage_snapshots')
    except Exception as e: log.append(f'site snapshots: {e}')

# 6. message
def fd(d): d = dt.date.fromisoformat(d); return f"{d.day} {['','янв','фев','мар','апр','мая','июн','июл','авг','сен','окт','ноя','дек'][d.month]}"
def plural(n, one, few, many):
    n = abs(n) % 100
    return many if 11 <= n <= 14 else one if n % 10 == 1 else few if n % 10 in (2, 3, 4) else many
msg = [f'OilRadar · причалы и буи · {fd(today.isoformat())}']; photo = None
for p in ports:
    rows = db.req('GET', f'rv_berth_obs?berth=eq.{p}&select=*&order=date.desc,time_utc.desc&limit=1')
    if not rows: msg.append(f'{C.PORT_RU[p]}: снимков нет'); continue
    lr = rows[0]; fresh = any(r['obs_id'] == lr['obs_id'] for _, r, _ in written)
    parts = [f"{C.CLS_RU[k]} {lr[c]}" for k, c in (('VLCC', 'n_vlcc'), ('SUEZ', 'n_suez'), ('AFRA', 'n_afra'), ('PMAX', 'n_pmax'), ('SMALL', 'n_small')) if lr.get(c)]
    msg.append(f"{C.PORT_RU[p]}: {lr['n_total']} {plural(lr['n_total'], 'танкер', 'танкера', 'танкеров')}"
               f"{' (' + ', '.join(parts) + ')' if parts else ''}, новых {lr['n_new'] or 0}, ушло {lr['n_gone'] or 0}. "
               f"{C.SENSOR_RU[lr['sensor']]} {fd(lr['date'])} {lr['time_utc'] or ''} UTC"
               f"{'' if lr['status'] == 'auto' else ', проверено'}{'' if fresh else ', нового снимка нет'}")
pend = db.pending() if not a.dry_run else []
new = [x for x in written if x[2]]
msg.append((f'Новых снимков: {len(new)}, записаны в Supabase со статусом «авто», глазами не проверены.' if new else 'Новых снимков нет.')
           + (f' Ждут проверки: {len(pend)}.' if pend else ' Всё проверено.'))
if pend: msg.append(f'Проверка (страница обновится в ближайшие полчаса): {C.REVIEW_URL}')
if applied: msg.append('\n'.join(applied))
text = '\n'.join(msg); print(text, flush=True)
if tg and (new or applied):
    last = max((o for o, _, n in written if n), key=lambda o: (o['date'], o.get('time_utc') or ''), default=None)
    ov = last and last['_file'][:-5] + '_overview.jpg'
    log.append(C.tg_send(text, ov if ov and os.path.exists(ov) else None))

# 7. site data
if not a.dry_run: log.append(export_site.main())
for x in log: print(x, flush=True)
