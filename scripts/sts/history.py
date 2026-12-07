"""STS history recount on the analyst's Mac (repo is private: Actions minutes cost money). Newest quarter first, so recent years are
ready early; each zone-quarter is a count.py call (one process per zone can run in parallel) (both sensors, no overview), run twice so transient download errors are retried.
After each zone-year the scene images are deleted (a full history of images would take ~200 GB); only observation JSON stays,
plus static_land.png and the last 3 SCL masks per zone (the S1 land mask). Observation JSON keeps every pair-shaped blob with
its shape, so pair thresholds can be re-tuned later without images (count.states re-tests them).
At the end one pass over everything rebuilds the static masks (S1 bright points, S2 pair-shaped structures) and the event chain.

usage: python3 scripts/sts/history.py --out ~/OilRadar/sts/obs --cache ~/OilRadar/sts/cache [--from 2017-01-01] [--to YYYY-MM-DD]
       [--zones kharg,...] [--workers 4] [--final-only]
Progress: one line per zone-year in OUT/history.log; a rerun continues where it stopped (existing JSON is skipped)."""
import os, sys, glob, argparse, subprocess, datetime as dt, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common as C

ap = argparse.ArgumentParser()
ap.add_argument('--out', required=True); ap.add_argument('--cache', required=True)
ap.add_argument('--from', dest='start', default='2017-01-01'); ap.add_argument('--to', default=dt.date.today().isoformat())
ap.add_argument('--zones', default=','.join(C.PORTS)); ap.add_argument('--workers', default='4')
ap.add_argument('--final-only', action='store_true')
ap.add_argument('--chunk-months', type=int, default=3, help='months per count.py call; images are deleted after each chunk (disk)')
a = ap.parse_args()
out, cache = os.path.expanduser(a.out), os.path.expanduser(a.cache)
zones = [z for z in C.PORTS if z in a.zones.split(',')]
LOG = os.path.join(out, 'history.log'); os.makedirs(out, exist_ok=True)


def log(msg):
    line = f'{dt.datetime.now():%Y-%m-%d %H:%M} {msg}'; print(line, flush=True); open(LOG, 'a').write(line + '\n')


def prune(z):
    d0 = os.path.join(cache, z)
    if not os.path.isdir(d0): return
    for f in glob.glob(os.path.join(d0, '*.jpg')) + glob.glob(os.path.join(d0, '*_s1.png')): os.remove(f)
    for f in sorted(glob.glob(os.path.join(d0, '*.scl.png')))[:-3]: os.remove(f)


def run(z, frm, to, extra=()):
    cmd = [sys.executable, os.path.join(HERE, 'count.py'), '--location', z, '--sensor', 'both', '--from', frm, '--to', to,
           '--out', out, '--cache', cache, '--workers', a.workers, '--no-overview', *extra]
    r = subprocess.run(cmd, capture_output=True, text=True)
    err = sum(1 for l in r.stdout.splitlines() if ' ERROR ' in l)
    return r.returncode, err, (r.stderr.strip().splitlines() or [''])[-1][:200]


def chunks(start, end, months):
    """(from, to) windows of `months` calendar months, newest first."""
    y, m = int(end[:4]), (int(end[5:7]) - 1) // months * months + 1
    while True:
        a0 = f'{y}-{m:02d}-01'; m2, y2 = m + months, y
        if m2 > 12: m2 -= 12; y2 += 1
        b0 = (dt.date(y2, m2, 1) - dt.timedelta(days=1)).isoformat()
        yield max(start, a0), min(end, b0)
        if a0 <= start: return
        m -= months
        if m < 1: m += 12; y -= 1


if not a.final_only:
    for frm, to in chunks(a.start, a.to, a.chunk_months):
        for z in zones:
            t = time.time()
            for attempt in (1, 2):
                rc, err, tail = run(z, frm, to)
                if rc == 0 and err == 0: break
            n = len([f for f in C.obs_files(z, out) if frm <= os.path.basename(f)[:10] <= to])
            log(f'{z} {frm[:7]}..{to[:7]}: {n} снимков, ошибок {err}, {"OK" if rc == 0 else "СБОЙ " + tail}, {int(time.time() - t) // 60} мин')
            prune(z)
log('финальный проход: маски неподвижных целей и цепочка событий')
for z in zones:
    rc, err, tail = run(z, a.start, a.to, ['--rebuild-static'])
    log(f'{z} финал: {"OK" if rc == 0 else "СБОЙ " + tail}')
    prune(z)
log('готово')
