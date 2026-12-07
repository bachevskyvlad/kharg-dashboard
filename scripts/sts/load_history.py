"""One-time load of the STS history (workflow sts_load.yml, workflow_dispatch only).

Input: bundle.json.gz ({"obs": [rv_sts_obs rows], "pairs": [rv_sts_pairs rows]}) from make_bundle.py and window.tar.gz
(observation JSON of the last 40 days per zone, to seed the daily run).
--dry-run (default): print what would be written, change nothing.
--backup-only: backup CSV of the rows already in rv_sts_* -> scripts/backups/sts/ (the workflow commits it before --apply).
--apply: write rows (status 'auto'; rows already reviewed are kept), upload the window to Storage (bucket sts-obs), export sts.json."""
import os, sys, json, gzip, csv, tarfile, argparse, collections, urllib.parse, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C
import export_site

ap = argparse.ArgumentParser()
ap.add_argument('--bundle', required=True); ap.add_argument('--window', required=True)
ap.add_argument('--apply', action='store_true'); ap.add_argument('--backup-only', action='store_true')
a = ap.parse_args()
db = C.DB()
B = json.load(gzip.open(a.bundle)); obs, pairs = B['obs'], B['pairs']
ids = {r['obs_id'] for r in obs}
assert all(s['obs_id'] in ids for s in pairs), 'pair rows without an observation'
have = db.get_all('rv_sts_obs?select=obs_id,status&order=obs_id')
reviewed = {r['obs_id'] for r in have if r['status'] != 'auto'}
by = collections.defaultdict(collections.Counter)
for r in obs: by[r['zone']][r['date'][:4]] += 1
print(f'СЕЙЧАС в rv_sts_obs: {len(have)} строк (проверенных {len(reviewed)})')
print(f'ЗАПИСАТЬ: rv_sts_obs {len(obs)} снимков, rv_sts_pairs {len(pairs)} кандидатов; проверенные не трогаются: {len(ids & reviewed)}')
for p in C.PORTS:
    c = by[p]; r = [x for x in obs if x['zone'] == p]
    print(f"  {C.PORT_EN[p]}: {len(r)} снимков, кандидатов {sum(x['n_pairs'] for x in r)} (+{sum(x['n_pairs_cloud'] for x in r)} у облаков); по годам "
          + ' '.join(f'{y}:{n}' for y, n in sorted(c.items())))
win = tarfile.open(a.window); names = [m for m in win.getmembers() if m.isfile() and m.name.endswith('.json')]
print(f'ОКНО для ежедневного запуска: {len(names)} файлов → Storage {C.BUCKET}')
if not (a.apply or a.backup_only):
    print('DRY RUN: ничего не изменено'); sys.exit()
if a.backup_only:
    if have:
        C.backup(db.get_all('rv_sts_obs?select=*&order=obs_id'), db.get_all('rv_sts_pairs?select=*&order=obs_id,n'), 'before_history_load')
        print('бэкап записан')
    else: print('таблицы пустые, бэкап не нужен')
    sys.exit()
obs_w = [r for r in obs if r['obs_id'] not in reviewed]; keep = [r['obs_id'] for r in obs_w]
for i in range(0, len(keep), 80):
    q = ','.join(urllib.parse.quote(x, safe='') for x in keep[i:i + 80])
    db.req('DELETE', f'rv_sts_pairs?obs_id=in.({q})', prefer='return=minimal')
for i in range(0, len(obs_w), 500):
    db.req('POST', 'rv_sts_obs?on_conflict=obs_id', obs_w[i:i + 500], 'resolution=merge-duplicates,return=minimal')
ks = set(keep); pw = [s for s in pairs if s['obs_id'] in ks]
for i in range(0, len(pw), 1000):
    db.req('POST', 'rv_sts_pairs?on_conflict=obs_id,n', pw[i:i + 1000], 'resolution=merge-duplicates,return=minimal')
print(f'записано: {len(obs_w)} снимков, {len(pw)} кандидатов')
db.ensure_bucket()
for m in names:
    p, name = m.name.split('/')[-2:]
    db.upsert_file(f'{p}/{name}', win.extractfile(m).read())
print(f'окно загружено: {len(names)} файлов')
print(export_site.main())
