"""One-time replacement of the berths history (workflow berths_load.yml, workflow_dispatch only).

Input: a bundle built from the recount 2017 → today (bundle.json.gz: {"obs": [rv_berth_obs rows], "ships": [rv_berth_ships rows]})
and window.tar.gz (observation JSON of the last 40 days per berth, to seed the daily run).

--dry-run (default): print what would be deleted and written, change nothing.
--apply: 1) backup CSV of the old tables and of the current rv_berth_obs / rv_berth_ships rows of every berth in the bundle
            -> scripts/backups/berths/ (--backup-only; the workflow commits it in a step before),
         2) write the new rows to rv_berth_obs / rv_berth_ships (status 'auto'; rows already reviewed are kept),
         3) delete all rows of the old table berth_occupancy (berth_v5),
         4) upload the observation window to Storage (bucket berths-obs), 5) export site/data/berths.json."""
import os, sys, json, gzip, csv, tarfile, argparse, collections, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C
import export_site

OLD = ['berth_occupancy']

ap = argparse.ArgumentParser()
ap.add_argument('--bundle', required=True); ap.add_argument('--window', required=True)
ap.add_argument('--apply', action='store_true', help='really delete and write (default: dry run)')
ap.add_argument('--backup-only', action='store_true', help='only write the backup CSV of the old tables (the workflow commits it, then runs --apply)')
a = ap.parse_args()
db = C.DB()
ORDER = {'berth_occupancy': 'date,orbit,berth'}
def count_rows(t):
    h = {'apikey': db.key, 'Authorization': f'Bearer {db.key}', 'Prefer': 'count=exact', 'Range': '0-0'}
    import urllib.request, urllib.error
    try:
        with urllib.request.urlopen(urllib.request.Request(f'{db.base}/rest/v1/{t}?select=*', headers=h), timeout=60) as r:
            return int(r.headers['Content-Range'].split('/')[-1])
    except urllib.error.HTTPError as e:
        if e.code == 404: return None      # old table already dropped
        raise
B = json.load(gzip.open(a.bundle)); obs, ships = B['obs'], B['ships']
ids = {r['obs_id'] for r in obs}
assert all(s['obs_id'] in ids for s in ships), 'ship rows without an observation'
BERTHS = sorted({r['berth'] for r in obs})
OLD = [t for t in OLD if count_rows(t) is not None]
cur_obs = {b: db.get_all(f'rv_berth_obs?berth=eq.{b}&select=*&order=obs_id') for b in BERTHS}

# summary
old_n = {}
for t in OLD:
    lo = db.req('GET', f'{t}?select=date&order=date.asc&limit=1'); hi = db.req('GET', f'{t}?select=date&order=date.desc&limit=1')
    old_n[t] = (count_rows(t), lo[0]['date'] if lo else None, hi[0]['date'] if hi else None)
reviewed = {r['obs_id'] for r in db.get_all('rv_berth_obs?status=neq.auto&select=obs_id')}
by = collections.defaultdict(lambda: collections.Counter())
for r in obs: by[r['berth']][r['date'][:4]] += 1
print('УДАЛИТЬ (старая таблица причалов berth_v5):')
for t, (n, d0, d1) in old_n.items(): print(f'  {t}: {n} строк, {d0} … {d1}')
print(f'ЗАПИСАТЬ: rv_berth_obs {len(obs)} снимков, rv_berth_ships {len(ships)} танкеров; уже проверенных и потому нетронутых: {len(ids & reviewed)}')
for b in BERTHS:
    have = {r['obs_id'] for r in cur_obs[b]}; new = {r['obs_id'] for r in obs if r['berth'] == b}
    print(f'  {b}: в базе {len(have)} снимков; перезапишется {len(have & new - reviewed)}, добавится {len(new - have)}, '
          f'останется как есть (проверены) {len(have & new & reviewed)}, есть только в базе {len(have - new)}')
for p in C.PORTS:
    c = by[p]; ds = sorted(r['date'] for r in obs if r['berth'] == p)
    print(f'  {C.PORT_EN[p]}: {sum(c.values())} снимков, {ds[0] if ds else "-"} … {ds[-1] if ds else "-"}; по годам ' + ' '.join(f'{y}:{n}' for y, n in sorted(c.items())))
win = tarfile.open(a.window); names = [m for m in win.getmembers() if m.isfile() and m.name.endswith('.json')]
print(f'ОКНО для ежедневного запуска: {len(names)} файлов наблюдений → Storage {C.BUCKET}')
if not (a.apply or a.backup_only):
    print('DRY RUN: ничего не изменено'); sys.exit()

# 1. backup old tables (also written again right before --apply deletes them)
os.makedirs(C.BACKUP, exist_ok=True); ts = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d_%H%M%S')
for t in OLD:
    rows = db.get_all(f'{t}?select=*&order={ORDER[t]}')
    n = count_rows(t)
    if len(rows) != n: C.fatal(f'backup {t}: read {len(rows)} rows, table has {n} — stop, nothing deleted')
    if not rows: continue
    keys = sorted({k for r in rows for k in r})
    with gzip.open(os.path.join(C.BACKUP, f'{ts}_old_{t}.csv.gz'), 'wt', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=keys); w.writeheader(); [w.writerow(r) for r in rows]
    print(f'бэкап {t}: {len(rows)} строк')
if a.backup_only:   # current rows of the berths being replaced (CLAUDE.md §C: backup CSV committed before any write)
    for b in BERTHS:
        ro = cur_obs[b]; rs = db.get_all(f'rv_berth_ships?obs_id=like.{b}_*&select=*&order=obs_id,n')
        for name, rows in (('obs', ro), ('ships', rs)):
            if not rows: continue
            keys = sorted({k for r in rows for k in r})
            with gzip.open(os.path.join(C.BACKUP, f'{ts}_load_{b}_{name}.csv.gz'), 'wt', newline='') as fh:
                w = csv.DictWriter(fh, fieldnames=keys); w.writeheader(); [w.writerow(r) for r in rows]
            print(f'бэкап rv_berth_{name} {b}: {len(rows)} строк')
    sys.exit()
# 2. write new rows (reviewed observations stay as they are); stale ship rows of the same observations go first
obs_w = [r for r in obs if r['obs_id'] not in reviewed]; keep = [r['obs_id'] for r in obs_w]
import urllib.parse
for i in range(0, len(keep), 80):
    q = ','.join(urllib.parse.quote(x, safe='') for x in keep[i:i + 80])
    db.req('DELETE', f'rv_berth_ships?obs_id=in.({q})', prefer='return=minimal')
for i in range(0, len(obs_w), 500):
    db.req('POST', 'rv_berth_obs?on_conflict=obs_id', obs_w[i:i + 500], 'resolution=merge-duplicates,return=minimal')
ks = set(keep); sh_w = [s for s in ships if s['obs_id'] in ks]
for i in range(0, len(sh_w), 1000):
    db.req('POST', 'rv_berth_ships?on_conflict=obs_id,n', sh_w[i:i + 1000], 'resolution=merge-duplicates,return=minimal')
print(f'записано: {len(obs_w)} снимков, {len(sh_w)} танкеров')
# 3. delete the old tables' rows (only after the new rows are in)
for t in OLD:
    key = 'date'
    db.req('DELETE', f'{t}?{key}=not.is.null', prefer='return=minimal')
    db.req('DELETE', f'{t}?{key}=is.null', prefer='return=minimal')
    print(f'удалено: {t} (осталось {count_rows(t)})')
# 4. observation window
db.ensure_bucket()
for m in names:
    p, name = m.name.split('/')[-2:]
    db.upsert_file(f'{p}/{name}', win.extractfile(m).read())
print(f'окно загружено: {len(names)} файлов')
# 5. site data
print(export_site.main())
