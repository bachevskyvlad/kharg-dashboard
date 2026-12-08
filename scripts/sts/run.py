"""STS step of pipeline.yml: ship-to-ship pairs (two hulls alongside) in 9 Iranian zones, Kharg to Gwatr, radar + optics.

  1. (the analyst's 'STS OK/FIX' lines from Telegram are routed here by the anchorage step: it reads the bot for all skills and
     sends STS lines to sts_review.yml, so the steps never consume each other's replies);
  2. restore the last 40 days of observation JSON from Storage (bucket sts-obs) to continue the event chain;
  3. count new Sentinel-1 (radar) and Sentinel-2 (optics) scenes per zone (count.py, Planetary Computer, no key);
  4. write new observations to rv_sts_obs / rv_sts_pairs with status 'auto' (reviewed rows are never overwritten);
  5. keep the observation JSON window in Storage; chips of the newest pairs for the site (public bucket anchorage_snapshots, sts/);
  6. Telegram: pairs per zone and the link to the review page (built in Claude on the Mac, skill oilradar-sts);
  7. export site/data/sts.json from rv_sts_daily / rv_sts_pairs (export_site.py).
usage: python scripts/sts/run.py [--ports kharg,...] [--to YYYY-MM-DD] [--no-telegram] [--dry-run]"""
import os, sys, json, argparse, subprocess, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C
import export_site

ap = argparse.ArgumentParser()
ap.add_argument('--ports', default=','.join(C.PORTS)); ap.add_argument('--to'); ap.add_argument('--no-telegram', action='store_true')
ap.add_argument('--dry-run', action='store_true', help='count and print, write nothing (no DB, no Storage, no Telegram, no export)')
a = ap.parse_args()
ports = [p for p in C.PORTS if p in a.ports.split(',')]
today = dt.date.fromisoformat(a.to) if a.to else dt.datetime.now(dt.timezone.utc).date()
db = C.DB(); tg = not (a.no_telegram or a.dry_run); log = []
if not any(db.first_date(p) for p in ports):            # the history is loaded once by sts_load.yml (after the analyst's go)
    print('sts: rv_sts_obs is empty — history not loaded yet, step skipped'); sys.exit(0)
if not a.dry_run: db.ensure_bucket()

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
    starts[p] = start.isoformat()
    cmd = [sys.executable, os.path.join(C.HERE, 'count.py'), '--location', p, '--sensor', 'both', '--from', starts[p], '--to', today.isoformat(),
           '--out', C.OBS, '--cache', C.CACHE, '--workers', '3', '--states-from', starts[p]]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stdout[-2000:], flush=True)
    if r.returncode:
        log.append(f'{C.PORT_RU[p]}: счёт не удался ({((r.stderr.strip().splitlines() or ["?"])[-1])[:200]})'); failed.add(p); continue
    # 4. write
    for f in C.obs_files(p):
        o = C.load_obs(f)
        if o['date'] < starts[p] or not C.usable(o): continue
        pairs = C.pair_rows(o); row = C.obs_row(o, pairs); cur, cur_pairs = db.get(row['obs_id'])
        if cur and cur['status'] != 'auto': continue                       # reviewed: never overwrite
        same = cur and all(cur.get(k) == row[k] for k in ('n_ships', 'n_pairs', 'n_pairs_cloud', 'n_new')) \
            and [(x['n'], x['event_id'], x['state']) for x in cur_pairs] == [(x['n'], x['event_id'], x['state']) for x in pairs]
        if same: continue
        if not a.dry_run and not db.write(row, pairs): continue            # reviewed in the meantime
        written.append((o, row, not cur))

# 5. Storage window + chips of the newest pairs for the site
def chip(o, s, half_m=700, size=320):
    import count, s2lib
    im = count.scene_image(o['location'], o, C.CACHE)
    if im is None: return None
    L = s2lib.location(o['location']); mx, my = s2lib.m_per_px(L)
    x, y = s2lib.ll2px(L, s['lon'], s['lat']); hx, hy = half_m / mx, half_m / my
    import io
    c = im.crop((int(x - hx), int(y - hy), int(x + hx), int(y + hy))).resize((size, size))
    b = io.BytesIO(); c.save(b, 'JPEG', quality=85); return b.getvalue()

if not a.dry_run:
    keep_from = (today - dt.timedelta(days=C.KEEP_DAYS)).isoformat()
    for p in ports:
        if p in failed: continue                                           # never seed the next run with half-made files
        for f in C.obs_files(p):
            name = os.path.basename(f)
            if name[:10] >= starts[p]: db.upsert_file(f'{p}/{name}', open(f, 'rb').read())
        old = [f'{p}/{x["name"]}' for x in db.list_files(p) if x.get('id') and x['name'][:10] < keep_from]
        db.remove(old)
    try:
        sys.path.insert(0, C.HERE)
        try: snap = json.loads(db._req('GET', f'{db.base}/storage/v1/object/public/anchorage_snapshots/sts/snapshots.json', raw=True))
        except Exception: snap = {'chips': []}
        have = {c['file'] for c in snap['chips']}
        for o, row, _ in sorted(written, key=lambda t: (t[0]['date'], t[0].get('time_utc') or '')):
            for s in o['ships']:
                if not s.get('n') or s.get('cloud_near'): continue
                name = f"sts/{row['obs_id']}_{s['n']}.jpg"
                if name in have: continue
                data = chip(o, s)
                if not data: continue
                db.upsert_file(name, data, 'image/jpeg', bucket='anchorage_snapshots')
                snap['chips'].append(dict(file=name, zone=o['location'], date=o['date'], sensor=o['sensor'], place=s.get('place'),
                                          lat=s['lat'], lon=s['lon'], event_id=s.get('event_id'), obs_id=row['obs_id'], n=s['n']))
        snap['chips'] = sorted(snap['chips'], key=lambda c: c['date'])[-24:]
        db.upsert_file('sts/snapshots.json', json.dumps(snap).encode(), bucket='anchorage_snapshots')
    except Exception as e: log.append(f'site chips: {e}')

# 6. message
def fd(d): d = dt.date.fromisoformat(d); return f"{d.day} {['','янв','фев','мар','апр','мая','июн','июл','авг','сен','окт','ноя','дек'][d.month]}"
msg = [f'OilRadar · STS (борт к борту) · {fd(today.isoformat())}']
new = [x for x in written if x[2]]
for p in ports:
    ws = [(o, r) for o, r, n in new if o['location'] == p]
    if not ws: continue
    np_ = sum(r['n_pairs'] for _, r in ws); nc = sum(r['n_pairs_cloud'] for _, r in ws); nn = sum(r['n_new'] for _, r in ws)
    if np_ or nc:
        msg.append(f"{C.PORT_RU[p]}: пар {np_} (новых {nn})" + (f", ещё {nc} рядом с облаками" if nc else '')
                   + ' · ' + ', '.join(f"{C.SENSOR_RU[o['sensor']]} {fd(o['date'])}" for o, _ in ws))
if len(msg) == 1: msg.append('Новых пар нет.' if new else 'Новых снимков нет.')
pend = db.pending() if not a.dry_run else []
msg.append((f'Новых снимков: {len(new)}, записаны в Supabase со статусом «авто», глазами не проверены. Это кандидаты, не факты.' if new else '')
           + (f' Ждут проверки: {len(pend)}.' if pend else ''))
if pend and C.REVIEW_URL: msg.append(f'Проверка STS (страница обновится в ближайшие полчаса): {C.REVIEW_URL}')
text = '\n'.join(x for x in msg if x.strip()); print(text, flush=True)
if tg and any(r['n_pairs'] for _, r, n in new if n):
    log.append(C.tg_send(text))

# 7. site data
if not a.dry_run: log.append(export_site.main())
for x in log: print(x, flush=True)
