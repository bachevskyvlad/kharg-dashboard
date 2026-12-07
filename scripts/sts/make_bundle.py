"""Pack a local STS recount (observation JSON from count.py) for sts_load.yml.
usage: python scripts/sts/make_bundle.py OBS_DIR OUT_DIR [--keep-days 40]
  OUT_DIR/bundle.json.gz  rv_sts_obs + rv_sts_pairs rows of every usable observation (status auto)
  OUT_DIR/window.tar.gz   observation JSON of the last --keep-days days per zone (seed for the daily run's event chain)
Runs on the analyst's Mac after the long recount (cheaper than Actions minutes)."""
import os, sys, json, gzip, tarfile, argparse, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

ap = argparse.ArgumentParser(); ap.add_argument('obs'); ap.add_argument('out'); ap.add_argument('--keep-days', type=int, default=C.KEEP_DAYS)
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
obs, pairs, win, last = [], [], [], {}
for p in C.PORTS:
    files = C.obs_files(p, a.obs)
    for f in files:
        o = C.load_obs(f)
        if not C.usable(o): continue
        pr = C.pair_rows(o); obs.append(C.obs_row(o, pr)); pairs += pr
        last[p] = max(last.get(p, ''), o['date'])
    k0 = (dt.date.fromisoformat(last[p]) - dt.timedelta(days=a.keep_days)).isoformat() if p in last else '9999'
    win += [f for f in files if os.path.basename(f)[:10] >= k0]
ids = [r['obs_id'] for r in obs]
dup = {i for i in ids if ids.count(i) > 1}
if dup: C.fatal(f'duplicate obs_id: {sorted(dup)[:5]}')
json.dump({'obs': obs, 'pairs': pairs}, gzip.open(os.path.join(a.out, 'bundle.json.gz'), 'wt'), ensure_ascii=False, separators=(',', ':'))
with tarfile.open(os.path.join(a.out, 'window.tar.gz'), 'w:gz') as t:
    for f in win: t.add(f, arcname=f'{os.path.basename(os.path.dirname(f))}/{os.path.basename(f)}')
for p in C.PORTS:
    r = [x for x in obs if x['zone'] == p]
    print(f"{p}: {len(r)} снимков {min((x['date'] for x in r), default='-')} … {max((x['date'] for x in r), default='-')}, "
          f"кандидатов {sum(x['n_pairs'] for x in r)} (+{sum(x['n_pairs_cloud'] for x in r)} у облаков)")
print(f'bundle: {len(obs)} obs, {len(pairs)} pairs; window: {len(win)} files')
