"""Tankers leaving Iran: every tanker >= 220 m in Iranian coastal waters, counted on each radar pass; the change by class between
passes is the number of tankers that left (minus) or came (plus).

Iranian coastal waters (config/iran_waters.geojson, 42 300 km2) = sea nearer to Iran than to any other country, from the Iraqi
border to the Pakistani border: within 22 km of the coast at 49.2-52.9E (Kharg, Bushehr, Assaluyeh) and east of 57.4E (Jask,
Chabahar), where the anchorages reach past 15 km; within 15 km elsewhere, where international lanes run inside 22 km. Abu Musa and
Farur are left out. Supabase keeps every tanker of the 22 km strip; the zone is applied when the series is built (recount). The radar reads the 22 km strip in 60 tiles of 0.5 degree
(scripts/coast/strip.py -> config/locations.json); only tankers inside iran_waters are counted. A ship that moves along the coast stays inside the strip, so only ships that
leave Iranian waters (or come in) change the count.

Detector: Sentinel-1 radar only (scripts/anchorage/count.py with LOCATIONS_JSON = config/locations.json), tanker length as in
oilradar-fleet v4 (scripts/fleet/fleet.py remeasure: grown hull, sidelobe guard), targets closer than 800 m to land dropped.
One pass covers ~250 km of coast, so the whole coast is assembled from the passes of several days: each tile counts as the middle of
its last three passes within 12 days (fleet.daily); the coast = sum of the tiles; a day's change = sum of the tiles' changes.

  python scripts/coast/coast.py --count --tiles all --from 2026-12-01 --to 2026-12-09 --out W/out --cache W/cache   # radar passes
  python scripts/coast/coast.py --obs W/out --cache W/cache --tiles all --from ... --to ... --write                  # tankers -> Supabase
  python scripts/coast/coast.py --daily --write --export site/data/fleet.json [--tg]                                   # coast + change
Supabase: rv_fleet_obs / rv_fleet_ships (zone = coast_<lon>_<lat>, status auto; reviewed rows untouched), rv_fleet_daily."""
import os, sys, json, glob, time, math, argparse, subprocess, collections, datetime as dt, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
os.environ.setdefault('LOCATIONS_JSON', os.path.join(HERE, 'config', 'locations.json'))
sys.path.insert(0, os.path.join(REPO, 'scripts', 'fleet')); import fleet
TILES = sorted(json.load(open(os.environ['LOCATIONS_JSON']))['locations'])
CLS = fleet.CLS
COAST_M = 800
WATERS = os.path.join(HERE, 'config', 'iran_waters.geojson')
_inside = None


def inside(lon, lat):
    """True when the point lies in Iranian coastal waters (config/iran_waters.geojson)."""
    global _inside
    if _inside is None:
        from shapely.geometry import shape, Point
        from shapely.prepared import prep
        m = prep(shape(json.load(open(WATERS))['geometry'])); _inside = lambda x, y: m.contains(Point(x, y))
    return _inside(lon, lat)
HISTORY_FROM = '2024-01-01'
DETECTOR = 'oilradar-coast v3 (22 km strip, 60 tiles, zone iran_waters applied in the daily series, Sentinel-1 only, fleet v4 tanker length, >= 800 m from land)'
MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']


def pick_tiles(s):
    if s in (None, '', 'all'): return TILES
    if '/' in s:                                  # group i/n of the tiles (GitHub matrix)
        i, n = map(int, s.split('/')); return TILES[i::n]
    return [t for t in s.split(',') if t in TILES]


def count(tiles, frm, to, out, cache, workers=4):
    cmd = [sys.executable, os.path.join(REPO, 'scripts', 'anchorage', 'count.py'), '--location', ','.join(tiles), '--sensor', 's1',
           '--from', frm, '--to', to, '--out', out, '--cache', cache, '--workers', str(workers), '--no-overview', '--states-from', frm]
    for attempt in range(4):   # the Planetary Computer catalogue sometimes does not answer for a few minutes (STACError)
        r = subprocess.run(cmd, capture_output=True, text=True)
        print(r.stdout[-3000:], r.stderr[-1500:], flush=True)
        if 'STACError' not in r.stdout + r.stderr or attempt == 3: return r.returncode
        print(f'catalogue did not answer, retry {attempt + 1} in {90 * (attempt + 1)} s', flush=True); time.sleep(90 * (attempt + 1))


def from_files(root, cache, tiles, frm, to):
    """Radar JSON of the tiles -> (rv_fleet_obs rows, rv_fleet_ships rows)."""
    obs, ships = [], []
    for z in tiles:
        D = None
        for f in sorted(glob.glob(os.path.join(root, z, '*_s1.json'))):
            o = json.load(open(f))
            if not (frm <= o['date'] <= to) or 'ships' not in o and 'skip' not in o: continue
            reg = o.get('regions', {}).get('count', {}); u = fleet.usable(o)
            tk = fleet.remeasure(z, o, cache) if u else []
            if u and tk:
                D = D if D is not None else fleet.coast_dist(z, cache)
                tk = [t for t in tk if D[min(max(int(t['cy']), 0), D.shape[0] - 1), min(max(int(t['cx']), 0), D.shape[1] - 1)] >= COAST_M]
            for i, t in enumerate(tk, 1): t['n'] = i
            c = collections.Counter(t['tcls'] for t in tk); i = fleet.oid(z, o['date'], 's1', o.get('time_utc'))
            obs.append(dict(obs_id=i, zone=z, date=o['date'], time_utc=o.get('time_utc'), sensor='s1', coverage=reg.get('cov'),
                            clear_frac=reg.get('clear'), usable=u, n_total=len(tk) if u else None,
                            **{f'n_{k.lower()}': (c[k] if u else None) for k in CLS}, n_moving=None, status='auto', detector=DETECTOR))
            ships += [dict(obs_id=i, n=t['n'], lat=round(t['lat'], 6), lon=round(t['lon'], 6), length_m=t['len_r'],
                           width_m=int(round(t.get('wid') or 0)), cls=t['tcls'], motion=None, heading=None, dwell_days=None) for t in tk]
    return obs, ships


def write_obs(db, obs, ships):
    if not obs: return
    frm, to = min(o['date'] for o in obs), max(o['date'] for o in obs)
    kept = {r['obs_id'] for r in db.get_all(f'rv_fleet_obs?zone=like.coast_*&status=neq.auto&date=gte.{frm}&date=lte.{to}&select=obs_id&order=obs_id')}
    obs = [o for o in obs if o['obs_id'] not in kept]; ships = [s for s in ships if s['obs_id'] not in kept]
    db.upsert('rv_fleet_obs', obs, 'obs_id')
    ids = sorted({o['obs_id'] for o in obs})
    for k in range(0, len(ids), 50):      # ships of a rewritten snapshot are replaced as a whole
        q = ','.join(urllib.parse.quote(x) for x in ids[k:k + 50])
        db.req('DELETE', f'rv_fleet_ships?obs_id=in.({q})', prefer='return=minimal')
    db.upsert('rv_fleet_ships', ships, 'obs_id,n')
    print('written: rv_fleet_obs', len(obs), 'rv_fleet_ships', len(ships), 'reviewed left as they are', len(kept))


def recount(db, allobs):
    """Count each snapshot again from its tankers, keeping only those inside Iranian coastal waters (the rows hold the whole
    22 km strip)."""
    sh = db.get_all('rv_fleet_ships?obs_id=like.coast*&select=obs_id,lat,lon,cls&order=obs_id,n')
    c = collections.defaultdict(collections.Counter)
    for r in sh:
        if inside(r['lon'], r['lat']): c[r['obs_id']][r['cls']] += 1
    out = 0
    for o in allobs:
        if not o['usable']: continue
        k = c.get(o['obs_id'], collections.Counter()); n = sum(k.values()); out += (o['n_total'] or 0) - n
        o['n_total'] = n
        for x in CLS: o[f'n_{x.lower()}'] = k[x]
    print('tankers outside Iranian coastal waters dropped', out, 'of', len(sh))


def changes(dl):
    """Change by class per week (Monday) and month = sum of the daily changes (d_*: each tile's change between its passes), so a tile
    that enters the series does not count as tankers coming in."""
    if not dl: return dict(cols=['period', 'vlcc', 'suez', 'afra', 'pmax'], weekly=[], monthly=[], last_date=None)
    wk, mo = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for r in dl:
        if r['d_total'] is None: continue
        d = dt.date.fromisoformat(r['date']); m = (d - dt.timedelta(days=d.weekday())).isoformat()
        for k in CLS: wk[m][k] += r[f'd_{k.lower()}'] or 0; mo[r['date'][:7]][k] += r[f'd_{k.lower()}'] or 0
    first = dt.date.fromisoformat(dl[0]['date']); w0 = (first - dt.timedelta(days=first.weekday()) + dt.timedelta(days=7)).isoformat()
    row = lambda p, c: [p] + [c[k] for k in CLS]
    return dict(cols=['period', 'vlcc', 'suez', 'afra', 'pmax'], weekly=[row(p, wk[p]) for p in sorted(wk) if p >= w0],
                monthly=[row(p, mo[p]) for p in sorted(mo) if p > dl[0]['date'][:7]], last_date=dl[-1]['date'])


def export(path, dl):
    js = dict(generated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC'), history_from=dl[0]['date'] if dl else None,
              tiles=len(TILES), area_km2=42300, exits=changes(dl))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    json.dump(js, open(path, 'w'), ensure_ascii=False, separators=(',', ':'))
    print('site json', path, len(js['exits']['weekly']), 'weeks'); return js


def tg_queue(ex):
    """Queue the weekly message in TG_OUTBOX (scripts/tg_outbox.py sends it with anchorage, berths and STS)."""
    if not ex['weekly']: return 'telegram: nothing to send'
    today = dt.datetime.now(dt.timezone.utc).date(); mon = today - dt.timedelta(days=today.weekday())
    W = {r[0]: r[1:] for r in ex['weekly']}; wk = lambda k: W.get((mon - dt.timedelta(days=7 * k)).isoformat())
    last = wk(1)
    if last is None: return 'telegram: last week not complete'
    four = [sum(x) for x in zip(*[wk(k) or [0, 0, 0, 0] for k in range(1, 5)])]
    sg = lambda v: f'{v:+d}'.replace('-', '−') if v else '0'
    cls = lambda v: f"VLCC {sg(v[0])}, Suezmax {sg(v[1])}, Aframax {sg(v[2])}, Panamax {sg(v[3])}"
    d0, d1 = mon - dt.timedelta(days=7), mon - dt.timedelta(days=1)
    text = (f"Танкеры в водах Ирана, изменение за неделю {d0.day} {MONTHS[d0.month - 1]} – {d1.day} {MONTHS[d1.month - 1]}: {cls(last)}.\n"
            f"За 4 недели: {cls(four)}. Минус — ушли из иранских вод, плюс — пришли.\n"
            f"Вкладка Leaving Iran: https://app.oilradar.io/product/dashboard.html")
    box = os.environ['TG_OUTBOX'].strip(); os.makedirs(box, exist_ok=True)
    json.dump({'text': text, 'photo': None}, open(os.path.join(box, str(time.time_ns()) + '.json'), 'w'), ensure_ascii=False)
    return 'telegram: в очереди\n' + text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--tiles', default='all'); ap.add_argument('--from', dest='frm'); ap.add_argument('--to')
    ap.add_argument('--count', action='store_true', help='run the radar count for the tiles (writes --out, --cache)')
    ap.add_argument('--out'); ap.add_argument('--cache'); ap.add_argument('--obs', help='radar JSON folder -> tankers')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--daily', action='store_true', help='rebuild the coast and its changes from every coast snapshot in Supabase')
    ap.add_argument('--write', action='store_true'); ap.add_argument('--export'); ap.add_argument('--tg', action='store_true')
    a = ap.parse_args()
    to = a.to or dt.datetime.now(dt.timezone.utc).date().isoformat(); frm = a.frm or HISTORY_FROM
    tiles = pick_tiles(a.tiles)
    if a.count: count(tiles, frm, to, a.out, a.cache, a.workers)
    db = fleet.DB(a.write)
    if a.obs:
        obs, ships = from_files(a.obs, a.cache or os.path.join(a.obs, '..', 'cache'), tiles, frm, to)
        u = [o for o in obs if o['usable']]
        print('snapshots', len(obs), 'usable', len(u), 'tankers', len(ships), dict(collections.Counter(s['cls'] for s in ships)))
        if a.write: write_obs(db, obs, ships)
    if a.daily:
        allobs = db.get_all(f'rv_fleet_obs?zone=like.coast_*&sensor=eq.s1&date=gte.{HISTORY_FROM}'
                            '&select=obs_id,zone,date,time_utc,sensor,usable,n_total,n_vlcc,n_suez,n_afra,n_pmax&order=obs_id')
        recount(db, allobs)
        dl = fleet.daily(allobs, HISTORY_FROM, to)
        print('coast snapshots', len(allobs), 'days', len(dl), 'tiles', len({o['zone'] for o in allobs}))
        for r in dl[::30][-12:]: print(' ', r['date'], {k: r[f'n_{k.lower()}'] for k in ['total'] + CLS}, 'tiles fresh', r['zones_fresh'])
        if a.write: db.upsert('rv_fleet_daily', dl, 'date')
        js = export(a.export, dl) if a.export else dict(exits=changes(dl))
        for r in js['exits']['monthly'][-12:]: print('  month', r)
        if a.tg and os.environ.get('TG_OUTBOX', '').strip(): print(tg_queue(js['exits']))


if __name__ == '__main__':
    main()
