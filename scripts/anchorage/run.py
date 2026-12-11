"""Anchorage step of pipeline.yml: tankers at anchor on 4 Iranian roadsteads (Kharg, Bandar Abbas with Larak and Hormuz, Jask, Chabahar).

  1. the analyst's OK/FIX replies to the bot in TG_CHAT are sent on to anchorage_review.yml (backup committed there first);
  2. restore the last 40 days of observation JSON from Storage (bucket anchorage-obs) to continue the dwell chain;
  3. count new Sentinel-1 (radar) and Sentinel-2 (optics) scenes per port (count.py, Planetary Computer, no key);
  4. write new observations to rv_anchorage_obs / rv_anchorage_ships with status 'auto' (reviewed rows are never overwritten);
  5. keep the observation JSON window in Storage, refresh the Kharg snapshots for the site (bucket anchorage_snapshots);
  6. Telegram: numbers per port; the review page itself is built in Claude, not here (skill oilradar-tankers-at-anchor);
  7. export site/data/anchorage.json from rv_anchorage_daily (export_site.py).
usage: python scripts/anchorage/run.py [--ports kharg,...] [--to YYYY-MM-DD] [--no-telegram] [--dry-run]"""
import os, sys, re, json, argparse, subprocess, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C
import apply_review, export_site
BERTHS = {'kharg_sea_island', 'kharg_east_t_head', 'kharg_southeast_pier', 'lavan_jetty', 'jask_spm', 'assaluyeh_spm'}

ap = argparse.ArgumentParser()
ap.add_argument('--ports', default=','.join(C.PORTS)); ap.add_argument('--to'); ap.add_argument('--no-telegram', action='store_true')
ap.add_argument('--dry-run', action='store_true', help='count and print, write nothing (no DB, no Storage, no Telegram, no export)')
a = ap.parse_args()
ports = [p for p in C.PORTS if p in a.ports.split(',')]
today = dt.date.fromisoformat(a.to) if a.to else dt.datetime.now(dt.timezone.utc).date()
db = C.DB(); tg = not (a.no_telegram or a.dry_run); log = []
if not a.dry_run: db.ensure_bucket()

# 1. analyst's lines from Telegram -> anchorage_review.yml (it commits the backup before writing; CLAUDE.md §C)
applied = []
if tg:
    msgs, mark_read = C.tg_replies()
    lines = [l for m in msgs for l in apply_review.decision_lines(m)]
    sts = [l.strip() for m in msgs for l in m.splitlines() if re.match(r'\s*STS\s+(OK|FIX)\s', l, re.I)]   # skill oilradar-sts
    berth = lambda l: l.split()[1].lower() in BERTHS          # berth lines (skill oilradar-berths) go to berths_review.yml
    ok = True
    for part, wf in (([l for l in lines if not berth(l)], 'anchorage_review.yml'), ([l for l in lines if berth(l)], 'berths_review.yml'),
                     (sts, 'sts_review.yml')):
        if not part: continue
        ok_, info = C.dispatch_review(part, wf); ok &= ok_; applied.append(info)
    if ok: mark_read()
log += applied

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
recheck_from = (today - dt.timedelta(days=C.REVIEW_DAYS)).isoformat()
S1 = json.load(open(os.path.join(C.HERE, 'config', 'locations.json')))['detector_s1']
for p in ports:
    for f in C.obs_files(p):                       # a scene of the last 2 days that was missing / partial may be complete now
        o = C.load_obs(f)
        if o['date'] >= fresh_from and o.get('regions', {}).get('count', {}).get('status') != 'ok': os.remove(f)
    stale = []                                      # radar scenes still under review that an older detector setting counted: count again
    for f in C.obs_files(p):
        o = C.load_obs(f); det = o.get('detector')
        if o['sensor'] == 's1' and 'skip' not in o and o['date'] >= recheck_from and isinstance(det, dict) \
                and any(det.get(k) != S1.get(k) for k in ('thr_db', 'thr_sigma', 'rough_db', 'calm_db', 'grow_db', 'grow_peak_db')):
            os.remove(f); stale.append(o['date'])
    have = [C.load_obs(f)['date'] for f in C.obs_files(p)]
    start = (dt.date.fromisoformat(max(have)) - dt.timedelta(days=3)) if have else today - dt.timedelta(days=10)
    if stale: start = min(start, dt.date.fromisoformat(min(stale)))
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
        same = cur and all(cur.get(k) == row[k] for k in ('n_total', 'n_vlcc', 'n_suez', 'n_afra', 'n_pmax', 'n_new', 'n_gone', 'n_long')) \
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
    kh = [o for o, _, _ in written if o['location'] == 'kharg']
    if kh:
        o = max(kh, key=lambda o: (o['date'], o.get('time_utc') or '')); ov = o['_file'][:-5] + '_overview.jpg'
        if os.path.exists(ov):
            try: snap = json.loads(db._req('GET', f'{db.base}/storage/v1/object/public/anchorage_snapshots/snapshots.json', raw=True))
            except Exception: snap = {}
            name = f"kharg_{o['date']}_{o['sensor']}.jpg"
            if (snap.get('latest') or {}).get('file') != name:
                db.upsert_file(name, open(ov, 'rb').read(), 'image/jpeg', bucket='anchorage_snapshots')
                snap = {'previous': snap.get('latest') or {'file': name, 'date': o['date']}, 'latest': {'file': name, 'date': o['date']},
                        'sensor': o['sensor'], 'note': 'Numbered tankers >= 220 m (yellow = at anchor before, red = new)'}
                db.upsert_file('snapshots.json', json.dumps(snap).encode(), bucket='anchorage_snapshots')

# 6. message
def fd(d): d = dt.date.fromisoformat(d); return f"{d.day} {['','янв','фев','мар','апр','мая','июн','июл','авг','сен','окт','ноя','дек'][d.month]}"
def plural(n, one, few, many):
    n = abs(n) % 100
    return many if 11 <= n <= 14 else one if n % 10 == 1 else few if n % 10 in (2, 3, 4) else many
msg = [f'OilRadar · рейды · {fd(today.isoformat())}']; photo = None
for p in ports:
    rows = db.req('GET', f'rv_anchorage_obs?port=eq.{p}&select=*&order=date.desc,time_utc.desc&limit=2')
    if not rows: msg.append(f'{C.PORT_RU[p]}: снимков нет'); continue
    lr, pr = rows[0], (rows[1] if len(rows) > 1 else None); fresh = any(r['obs_id'] == lr['obs_id'] for _, r, _ in written)
    d = '' if not pr else (f", было {pr['n_total']}" if pr['n_total'] != lr['n_total'] else ', без изменений')
    msg.append(f"{C.PORT_RU[p]}: {lr['n_total']} {plural(lr['n_total'], 'танкер', 'танкера', 'танкеров')} "
               f"(VLCC {lr['n_vlcc']}, Suezmax {lr['n_suez']}, Aframax {lr['n_afra']}, Panamax {lr['n_pmax']}), "
               f"стоят ≥4 нед. {lr['n_long']}{d}. {C.SENSOR_RU[lr['sensor']]} {fd(lr['date'])} {lr['time_utc'] or ''} UTC"
               f"{'' if lr['status'] == 'auto' else ', проверено'}{'' if fresh else ', нового снимка нет'}")
pend = db.pending() if not a.dry_run else []
new = [x for x in written if x[2]]
msg.append((f'Новых снимков: {len(new)}, записаны в Supabase со статусом «авто», глазами не проверены.' if new else 'Новых снимков нет.')
           + (f' Ждут проверки: {len(pend)}. Проверка (страница обновится в ближайшие полчаса): {C.REVIEW_URL}' if pend else ' Всё проверено.'))
if applied: msg.append('\n'.join(applied))
text = '\n'.join(msg); print(text, flush=True)
if tg and (new or applied):
    last = max((o for o, _, n in written if n), key=lambda o: (o['date'], o.get('time_utc') or ''), default=None)
    ov = last and last['_file'][:-5] + '_overview.jpg'
    log.append(C.tg_send(text, ov if ov and os.path.exists(ov) else None))

# 7. site data
if not a.dry_run: log.append(export_site.main())
for x in log: print(x, flush=True)
