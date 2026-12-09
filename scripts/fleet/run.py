"""Fleet step of pipeline.yml: tankers leaving Iran (scripts/coast/coast.py).

  1. count the last DAYS days of Sentinel-1 radar over the Iranian coastal strip (60 tiles of the 22 km strip; only
     tankers within 15 km of Iran, Abu Musa and Farur lanes left out, are kept) and write the tankers >= 220 m by class to rv_fleet_obs / rv_fleet_ships;
  2. rebuild the coast (each tile = middle of its last three passes within 12 days) into rv_fleet_daily and the change by class per
     week and month into site/data/fleet.json; queue the weekly Telegram message (Mondays).
usage: python scripts/fleet/run.py [--days 14] [--to YYYY-MM-DD] [--dry-run]"""
import os, sys, subprocess, argparse, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, '..', '..')
COAST = os.path.join(ROOT, 'scripts', 'coast', 'coast.py')

ap = argparse.ArgumentParser(); ap.add_argument('--days', type=int, default=14); ap.add_argument('--to'); ap.add_argument('--dry-run', action='store_true')
a = ap.parse_args()
to = dt.date.fromisoformat(a.to) if a.to else dt.datetime.now(dt.timezone.utc).date()
frm = (to - dt.timedelta(days=a.days)).isoformat()
work = os.environ.get('FLEET_WORK') or os.path.join(ROOT, '.fleet_work')
out, cache = os.path.join(work, 'out'), os.path.join(work, 'cache')
W = [] if a.dry_run else ['--write']
r1 = subprocess.run([sys.executable, COAST, '--count', '--tiles', 'all', '--from', frm, '--to', to.isoformat(), '--out', out, '--cache', cache,
                     '--obs', out, '--workers', '6'] + W).returncode
tg = ['--tg'] if to.weekday() == 0 and not a.dry_run else []          # the weekly message goes out on Mondays
r2 = subprocess.run([sys.executable, COAST, '--daily', '--to', to.isoformat(), '--export', os.path.join(ROOT, 'site', 'data', 'fleet.json')] + W + tg).returncode
sys.exit(r1 or r2)
