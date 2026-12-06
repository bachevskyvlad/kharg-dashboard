"""One-time replacement of the anchorage history (workflow anchorage_load.yml, workflow_dispatch only).

Input: a bundle built from the recount 2017 → today (bundle.json.gz: {"obs": [rv_anchorage_obs rows], "ships": [rv_anchorage_ships rows]})
and window.tar.gz (observation JSON of the last 40 days per port, to seed the daily run).

--dry-run (default): print what would be deleted and written, change nothing.
--apply: 1) backup CSV of the old tables -> scripts/backups/anchorage/ (committed by the workflow),
         2) delete all rows of the old tables anchorage_queue, anchorage_ships, anchorage_daily, anchorage_blobs,
         3) write the new rows to rv_anchorage_obs / rv_anchorage_ships (status 'auto'; rows already reviewed are kept),
         4) upload the observation window to Storage (bucket anchorage-obs), 5) export site/data/anchorage.json."""
import os, sys, json, gzip, csv, tarfile, argparse, collections, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C
import export_site

OLD = ['anchorage_queue', 'anchorage_ships', 'anchorage_daily', 'anchorage_blobs']

ap = argparse.ArgumentParser()
ap.add_argument('--bundle', required=True); ap.add_argument('--window', required=True)
ap.add_argument('--apply', action='store_true', help='really delete and write (default: dry run)')
ap.add_argument('--backup-only', action='store_true', help='only write the backup CSV of the old tables (the workflow commits it, then runs --apply)')
a = ap.parse_args()
db = C.DB()
B = json.load(gzip.open(a.bundle)); obs, ships = B['obs'], B['ships']
ids = {r['obs_id'] for r in obs}
assert all(s['obs_id'] in ids for s in ships), 'ship rows without an observation'

# summary
old_n = {}
for t in OLD:
    rows = db.get_all(f'{t}?select=date')
    old_n[t] = (len(rows), min((r['date'] for r in rows), default=None), max((r['date'] for r in rows), default=None))
reviewed = {r['obs_id'] for r in db.get_all('rv_anchorage_obs?status=neq.auto&select=obs_id')}
by = collections.defaultdict(lambda: collections.Counter())
for r in obs: by[r['port']][r['date'][:4]] += 1
print('УДАЛИТЬ (старые таблицы рейда):')
for t, (n, d0, d1) in old_n.items(): print(f'  {t}: {n} строк, {d0} … {d1}')
print(f'ЗАПИСАТЬ: rv_anchorage_obs {len(obs)} снимков, rv_anchorage_ships {len(ships)} танкеров; уже проверенных и потому нетронутых: {len(ids & reviewed)}')
for p in C.PORTS:
    c = by[p]; ds = sorted(r['date'] for r in obs if r['port'] == p)
    print(f'  {C.PORT_EN[p]}: {sum(c.values())} снимков, {ds[0] if ds else "-"} … {ds[-1] if ds else "-"}; по годам ' + ' '.join(f'{y}:{n}' for y, n in sorted(c.items())))
win = tarfile.open(a.window); names = [m for m in win.getmembers() if m.isfile() and m.name.endswith('.json')]
print(f'ОКНО для ежедневного запуска: {len(names)} файлов наблюдений → Storage {C.BUCKET}')
if not (a.apply or a.backup_only):
    print('DRY RUN: ничего не изменено'); sys.exit()

# 1. backup old tables (also written again right before --apply deletes them)
os.makedirs(C.BACKUP, exist_ok=True); ts = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d_%H%M%S')
for t in OLD:
    rows = db.get_all(f'{t}?select=*&order=date')
    if not rows: continue
    keys = sorted({k for r in rows for k in r})
    with gzip.open(os.path.join(C.BACKUP, f'{ts}_old_{t}.csv.gz'), 'wt', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=keys); w.writeheader(); [w.writerow(r) for r in rows]
    print(f'бэкап {t}: {len(rows)} строк')
if a.backup_only: sys.exit()
# 2. delete old rows
for t in OLD:
    db.req('DELETE', f'{t}?date=gte.1900-01-01', prefer='return=minimal'); print(f'удалено: {t}')
# 3. write new rows (reviewed observations stay as they are)
obs_w = [r for r in obs if r['obs_id'] not in reviewed]; keep = {r['obs_id'] for r in obs_w}
for i in range(0, len(obs_w), 500):
    db.req('POST', 'rv_anchorage_obs?on_conflict=obs_id', obs_w[i:i + 500], 'resolution=merge-duplicates,return=minimal')
sh_w = [s for s in ships if s['obs_id'] in keep]
for i in range(0, len(sh_w), 1000):
    db.req('POST', 'rv_anchorage_ships?on_conflict=obs_id,n', sh_w[i:i + 1000], 'resolution=merge-duplicates,return=minimal')
print(f'записано: {len(obs_w)} снимков, {len(sh_w)} танкеров')
# 4. observation window
db.ensure_bucket()
for m in names:
    p, name = m.name.split('/')[-2:]
    db.upsert_file(f'{p}/{name}', win.extractfile(m).read())
print(f'окно загружено: {len(names)} файлов')
# 5. site data
print(export_site.main())
