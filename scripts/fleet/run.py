"""Fleet step of pipeline.yml (skill oilradar-fleet): every tanker >= 220 m in 12 Iranian zones, refreshed on each new image.

  1. count the last 10 days of Sentinel-1 radar (optics are not used there, validation round 1) in the 8 zones the anchorage step does not cover
     (scripts/anchorage/count.py, the same detector; the S1 static masks come from scripts/anchorage/config/<zone>_s1_static.json);
  2. scripts/fleet/fleet.py: those snapshots + the 4 roadsteads from rv_anchorage_obs -> rv_fleet_obs / rv_fleet_ships (status auto,
     reviewed rows untouched), the whole daily series rebuilt into rv_fleet_daily, site/data/fleet.json.
usage: python scripts/fleet/run.py [--days 10] [--to YYYY-MM-DD] [--dry-run]"""
import os, sys, time, subprocess, argparse, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, '..', '..')
NEW = ['bushehr', 'assaluyeh', 'lavan', 'kish_lengeh', 'sirri', 'qeshm', 'larak_east', 'gwatr']

ap = argparse.ArgumentParser(); ap.add_argument('--days', type=int, default=10); ap.add_argument('--to'); ap.add_argument('--dry-run', action='store_true')
a = ap.parse_args()
to = dt.date.fromisoformat(a.to) if a.to else dt.datetime.now(dt.timezone.utc).date()
frm = (to - dt.timedelta(days=a.days)).isoformat()
work = os.environ.get('FLEET_WORK') or os.path.join(ROOT, '.fleet_work')
out, cache = os.path.join(work, 'out'), os.path.join(work, 'cache')
cmd = [sys.executable, os.path.join(ROOT, 'scripts', 'anchorage', 'count.py'), '--location', ','.join(NEW), '--sensor', 's1',
       '--from', frm, '--to', to.isoformat(), '--out', out, '--cache', cache, '--workers', '4', '--no-overview', '--states-from', frm]
for attempt in range(4):   # the Planetary Computer catalogue sometimes does not answer for a few minutes (STACError)
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stdout[-2500:], r.stderr[-1500:], flush=True)
    if 'STACError' not in r.stdout + r.stderr or attempt == 3: break
    print(f'catalogue did not answer, retry {attempt + 1} in {90 * (attempt + 1)} s', flush=True); time.sleep(90 * (attempt + 1))
cmd = [sys.executable, os.path.join(HERE, 'fleet.py'), '--obs', out, '--from', frm, '--to', to.isoformat(),
       ] + ([] if a.dry_run else ['--write', '--export', os.path.join(ROOT, 'site', 'data', 'fleet.json')])
sys.exit(subprocess.run(cmd).returncode)
