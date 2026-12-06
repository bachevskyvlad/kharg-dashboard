"""Pack a local recount (observation JSON from count.py) for anchorage_load.yml.
usage: python scripts/anchorage/make_bundle.py OBS_DIR OUT_DIR [--keep-days 40]
  OUT_DIR/bundle.json.gz  rv_anchorage_obs + rv_anchorage_ships rows of every usable observation (status auto)
  OUT_DIR/window.tar.gz   observation JSON of the last --keep-days days per port (seed for the daily run's dwell chain)
Prints a per-port summary. Runs on the analyst's Mac after a long recount (cheaper than Actions minutes)."""
import os, sys, json, gzip, tarfile, argparse, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

ap = argparse.ArgumentParser(); ap.add_argument('obs'); ap.add_argument('out'); ap.add_argument('--keep-days', type=int, default=C.KEEP_DAYS)
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
obs, ships, win = [], [], []
last = {}
for p in C.PORTS:
    files = C.obs_files(p, a.obs)
    for f in files:
        o = C.load_obs(f)
        if not C.usable(o): continue
        sh = C.ship_rows(o); obs.append(C.obs_row(o, sh)); ships += sh
        last[p] = max(last.get(p, ''), o['date'])
    k0 = (dt.date.fromisoformat(last[p]) - dt.timedelta(days=a.keep_days)).isoformat() if p in last else '9999'
    win += [f for f in files if os.path.basename(f)[:10] >= k0]
ids = [r['obs_id'] for r in obs]
dup = {i for i in ids if ids.count(i) > 1}
if dup: C.fatal(f'duplicate obs_id: {sorted(dup)[:5]}')
json.dump({'obs': obs, 'ships': ships}, gzip.open(os.path.join(a.out, 'bundle.json.gz'), 'wt'), ensure_ascii=False, separators=(',', ':'))
with tarfile.open(os.path.join(a.out, 'window.tar.gz'), 'w:gz') as t:
    for f in win: t.add(f, arcname=f'{os.path.basename(os.path.dirname(f))}/{os.path.basename(f)}')
for p in C.PORTS:
    r = [x for x in obs if x['port'] == p]
    print(f"{p}: {len(r)} снимков {min((x['date'] for x in r), default='-')} … {max((x['date'] for x in r), default='-')}, "
          f"танкеров в среднем {sum(x['n_total'] for x in r) / max(1, len(r)):.1f}")
print(f'bundle: {len(obs)} obs, {len(ships)} ships; window: {len(win)} files')
