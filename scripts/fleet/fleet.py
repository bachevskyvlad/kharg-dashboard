"""OilRadar · tanker fleet off Iran (skill oilradar-fleet): every tanker >= 220 m in the Iranian roadsteads and anchorages,
by class, per snapshot, and the day-to-day change of the whole fleet.

Zones (scripts/anchorage/config/locations.json, fleet=true):
  * kharg, bandar_abbas, jask, chabahar — taken as they are from rv_anchorage_obs / rv_anchorage_ships (reviewed skill);
  * bushehr, assaluyeh, lavan, kish_lengeh, sirri, qeshm, larak_east, gwatr — counted by the same detector
    (scripts/anchorage/count.py, radar S1 + optics S2), observation JSON in --obs.

Daily fleet (rv_fleet_daily): each zone keeps its latest usable snapshot (radar preferred when one is <= 6 days old, so the
series does not jump between sensors); the fleet = sum over zones. The change of a day = sum over zones that got a new
snapshot that day of (new count - that zone's previous count). Zones without a fresh snapshot add 0 to the change.

  python scripts/fleet/fleet.py --obs DIR [--from 2024-01-01] [--to YYYY-MM-DD] [--write] [--csv DIR]
Without --write: dry run (summary + CSV of the rows). Secrets only from the environment: SUPABASE_URL, SUPABASE_SERVICE_KEY."""
import os, sys, json, glob, csv, argparse, collections, datetime as dt, urllib.request, urllib.parse, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
OLD = ['kharg', 'bandar_abbas', 'jask', 'chabahar']
NEW = ['bushehr', 'assaluyeh', 'lavan', 'kish_lengeh', 'sirri', 'qeshm', 'larak_east', 'gwatr']
CLS = ['VLCC', 'SUEZ', 'AFRA', 'PMAX']
FRESH_DAYS = 6
SMOOTH, WINDOW_DAYS = 3, 12
DETECTOR = 'oilradar-fleet v4 (anchorage detector, radar only off the roadsteads, >= 800 m from land, grown hull length, sidelobe guard)'
# Validation round 1 (5 independent checkers, 50 unmarked tiles, 2026-12-09): in the 8 new zones optics gave 15 "tankers" where the
# checkers saw 1 (turbid-water edge along the coast, wakes counted as hull, a breakwater, cloud); radar gave 10 where they saw 8, and
# its misses/extras sat at the 220 m line or on the coast edge. So off the roadsteads the fleet is counted on radar only, and a target
# closer than COAST_M to static land is dropped. The 4 roadsteads keep radar + optics (reviewed by the analyst in rv_anchorage).
COAST_M = 800
# Validation round 2 (70 radar tiles): the detector found the ships but measured VLCCs at 185-190 m on a rough sea (only the brightest
# core is over its threshold), so 8 of 25 tankers fell under 220 m. Re-measure: grow the hull at background + GROW_DB around the peak,
# length = max(detector length, GROW_K * grown PCA length) when the grown blob is narrow (width <= GROW_W * length; radar crosses
# are wide). On the 62 objects of rounds 1-2: 30 tankers vs 32 seen (was 26), class right 18 vs 11.
GROW_DB, GROW_K, GROW_W = 8.0, 0.85, 0.45
# Validation round 3 (58 fresh radar tiles): bright point targets with radar sidelobe crosses were taken as 220 m hulls. v4: whether a
# target is a tanker is decided on the hull grown above max(background + 8 dB, peak - PEAK_DB) (the sidelobe arms sit ~13 dB under
# the peak), length = GROW_K * that length when it is narrow (width <= TANK_W * length), else the detector length; the class keeps
# the v3 length. Rounds 1-3, 116 objects: 47 tankers vs 48 seen by the checkers, 31 of 42 classes right.
PEAK_DB, TANK_W = 16.0, 0.35
HISTORY_FROM = '2024-01-01'
ZONE_RU = {'kharg': 'Харг', 'bushehr': 'Бушир', 'assaluyeh': 'Асалуйе', 'lavan': 'Лаван', 'kish_lengeh': 'Киш — Ленге', 'sirri': 'Сирри',
           'qeshm': 'Кешм / Хенгам', 'bandar_abbas': 'Бандар-Аббас', 'larak_east': 'Восточнее Ларака', 'jask': 'Джаск',
           'chabahar': 'Чабахар', 'gwatr': 'Гватр'}
ZONE_EN = {'kharg': 'Kharg', 'bushehr': 'Bushehr', 'assaluyeh': 'Assaluyeh', 'lavan': 'Lavan', 'kish_lengeh': 'Kish – Lengeh', 'sirri': 'Sirri',
           'qeshm': 'Qeshm / Hengam', 'bandar_abbas': 'Bandar Abbas', 'larak_east': 'East of Larak', 'jask': 'Jask',
           'chabahar': 'Chabahar', 'gwatr': 'Gwatr'}


def env(name):
    v = os.environ.get(name, '').strip()
    if not v: sys.exit(f'FATAL: {name} is empty')
    return v


class DB:
    def __init__(self, write):
        self.base = env('SUPABASE_URL').rstrip('/'); self.key = env('SUPABASE_SERVICE_KEY') if write else None
        if not write:   # dry run: read with the service key if present, else stop (no fallback keys)
            self.key = env('SUPABASE_SERVICE_KEY')

    def req(self, method, path, body=None, prefer=None):
        h = {'apikey': self.key, 'Authorization': f'Bearer {self.key}'}
        if body is not None: h['Content-Type'] = 'application/json'
        if prefer: h['Prefer'] = prefer
        r = urllib.request.Request(f'{self.base}/rest/v1/{path}', method=method, headers=h,
                                   data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(r, timeout=180) as resp:
                t = resp.read(); return json.loads(t) if t else None
        except urllib.error.HTTPError as e:
            raise RuntimeError(f'Supabase {method} {path.split("?")[0]}: HTTP {e.code} {e.read().decode()[:300]}') from None

    def get_all(self, path, page=1000):
        out, off = [], 0
        while True:
            b = self.req('GET', f'{path}&limit={page}&offset={off}'); out += b
            if len(b) < page: return out
            off += page

    def upsert(self, table, rows, key, chunk=500):
        for i in range(0, len(rows), chunk):
            self.req('POST', f'{table}?on_conflict={key}', rows[i:i + chunk], 'resolution=merge-duplicates,return=minimal')


def oid(zone, date, sensor, t): return f"{zone}_{date}_{sensor}_{(t or '0000').replace(':', '')}"


def usable(o):
    return o.get('regions', {}).get('count', {}).get('status') in ('ok', 'partial') and 'skip' not in o


_coast = {}


def grown_len(d, cx, cy, mpx, win=40, peak_db=None):
    """(PCA length, width) in m of the blob above local background + GROW_DB (and above peak - peak_db when given) containing the
    peak near (cx, cy); None if none."""
    import math, numpy as np
    from scipy import ndimage as ndi
    h, w = d.shape; y0, y1, x0, x1 = max(cy - win, 0), min(cy + win, h), max(cx - win, 0), min(cx + win, w)
    sub = np.nan_to_num(d[y0:y1, x0:x1], nan=-40)
    yy, xx = np.mgrid[y0:y1, x0:x1]; r = np.hypot(yy - cy, xx - cx)
    ring = sub[(r > 30) & (r <= win)]; bg = float(np.median(ring)) if ring.size else float(np.median(sub))
    a, b = max(cy - y0 - 4, 0), max(cx - x0 - 4, 0); c0 = sub[a:cy - y0 + 5, b:cx - x0 + 5]
    if not c0.size: return None
    py, px = np.unravel_index(np.argmax(c0), c0.shape); py += a; px += b
    thr = bg + GROW_DB if peak_db is None else max(bg + GROW_DB, float(sub[py, px]) - peak_db)
    lab, _ = ndi.label(sub > thr); k = lab[py, px]
    if not k: return None
    ys, xs = np.nonzero(lab == k)
    if len(ys) < 3: return None
    P = np.vstack([xs * mpx, ys * mpx]).astype(float); wv, ev = np.linalg.eigh(np.cov(P))
    pw = ev[:, 0] @ (P - P.mean(1, keepdims=True))
    return 4 * math.sqrt(max(wv[1], 0)) + mpx, float(pw.max() - pw.min()) + mpx


def remeasure(z, o, cache):
    """Tankers of an S1 observation with the grown length (see GROW_*), numbered north to south. Without the cached image: as counted."""
    import math, numpy as np
    from PIL import Image
    sys.path.insert(0, os.path.join(REPO, 'scripts', 'anchorage')); import s1lib, s2lib
    f = os.path.join(cache, z, f"{o['key']}_s1.png")
    cand = [s for s in o.get('ships', []) if s.get('counted') and 'count' in (s.get('regions') or []) and s.get('len', 0) >= 150]
    if not os.path.exists(f): return [dict(s) for s in o.get('ships', []) if s.get('n')]
    Image.MAX_IMAGE_PIXELS = None
    d = s1lib.dbimg(np.array(Image.open(f))); mpx = s2lib.m_per_px(s2lib.location(z))[0]; out = []
    for s in cand:
        cx, cy = int(s['cx']), int(s['cy'])
        g4 = grown_len(d, cx, cy, mpx, peak_db=PEAK_DB)
        L4 = GROW_K * g4[0] if g4 and g4[1] <= TANK_W * g4[0] else s['len']
        if math.ceil(L4 / 10) * 10 < 220: continue                       # not a tanker
        L = s['len']; g = grown_len(d, cx, cy, mpx)
        if g and g[1] <= GROW_W * g[0]: L = max(L, GROW_K * g[0])
        lr = max(220, int(math.ceil(L / 10) * 10))
        t = dict(s); t['len_grown'] = round(L); t['len_r'] = lr
        t['tcls'] = 'VLCC' if lr >= 300 else 'SUEZ' if lr >= 260 else 'AFRA' if lr >= 240 else 'PMAX'
        out.append(t)
    out.sort(key=lambda s: -s['lat'])
    for i, t in enumerate(out, 1): t['n'] = i
    return out


def coast_dist(z, cache):
    """Distance (m) of every pixel of the zone grid to static land (s1lib.static_land: S2 SCL majority, else ESA WorldCover)."""
    if z in _coast: return _coast[z]
    sys.path.insert(0, os.path.join(REPO, 'scripts', 'anchorage'))
    import numpy as np, s2lib, s1lib
    from scipy import ndimage as ndi
    L = s2lib.location(z); land = s1lib.static_land(L, cache); mx, _ = s2lib.m_per_px(L)
    _coast[z] = ndi.distance_transform_edt(~land) * mx
    return _coast[z]


DET_N = 1000      # rv_fleet_ships rows with n > DET_N: every other radar target >= 150 m (not a tanker), kept to follow ships between snapshots


def from_files(root, frm, to, cache=None, zones=NEW, det_zones=()):
    """Observation JSON -> (obs rows, ship rows, det rows). zones: the 8 new zones, radar only, targets < COAST_M from land dropped.
    det_zones (the 4 roadsteads, whose counts come from rv_anchorage): radar detections only. det rows = every other target >= 150 m on
    a usable radar snapshot (n > DET_N), so that departures can tell 'gone' from 'measured under 220 m this time'."""
    obs, ships, dets, det_obs = [], [], [], []
    cache = cache or os.path.join(root, '..', 'cache')
    for z in list(zones) + [d for d in det_zones if d not in zones]:
        only_dets = z not in zones
        for f in sorted(glob.glob(os.path.join(root, z, '*_s[12].json'))):
            o = json.load(open(f))
            if not (frm <= o['date'] <= to): continue
            reg = o.get('regions', {}).get('count', {}); u = usable(o) and o['sensor'] == 's1'
            i = oid(z, o['date'], o['sensor'], o.get('time_utc'))
            if only_dets:
                if u:
                    det_obs.append(i)
                    dets += [dict(obs_id=i, n=DET_N + k + 1, lat=round(t['lat'], 6), lon=round(t['lon'], 6), length_m=int(round(t['len'])),
                                  width_m=int(round(t.get('wid') or 0)), cls=None, motion='det', heading=None, dwell_days=None)
                             for k, t in enumerate(t for t in o['ships'] if t.get('len', 0) >= 150 and not t.get('static') and 'count' in (t.get('regions') or []))]
                continue
            tk = remeasure(z, o, cache) if u else []
            D = coast_dist(z, cache) if u else None
            near_coast = lambda t: D is not None and D[min(max(int(t['cy']), 0), D.shape[0] - 1), min(max(int(t['cx']), 0), D.shape[1] - 1)] < COAST_M
            tk = [t for t in tk if not near_coast(t)]
            if u:
                det_obs.append(i); taken = {(int(t['cx']), int(t['cy'])) for t in tk}
                dets += [dict(obs_id=i, n=DET_N + k + 1, lat=round(t['lat'], 6), lon=round(t['lon'], 6), length_m=int(round(t['len'])),
                              width_m=int(round(t.get('wid') or 0)), cls=None, motion='det', heading=None, dwell_days=None)
                         for k, t in enumerate(t for t in o['ships'] if t.get('len', 0) >= 150 and not t.get('static') and 'count' in (t.get('regions') or [])
                                               and not near_coast(t) and (int(t['cx']), int(t['cy'])) not in taken)]
            c = collections.Counter(s.get('tcls') for s in tk)
            obs.append(dict(obs_id=i, zone=z, date=o['date'], time_utc=o.get('time_utc'), sensor=o['sensor'], coverage=reg.get('cov'),
                            clear_frac=reg.get('clear'), usable=u, n_total=len(tk) if u else None,
                            **{f'n_{k.lower()}': (c[k] if u else None) for k in CLS}, n_moving=None, status='auto',
                            detector=DETECTOR if o['sensor'] == 's1' else DETECTOR + '; optics not used in this zone'))
            for s in tk:
                ships.append(dict(obs_id=i, n=s['n'], lat=round(s['lat'], 6), lon=round(s['lon'], 6), length_m=s.get('len_r'),
                                  width_m=int(round(s.get('wid') or 0)), cls=s.get('tcls'), motion=None, heading=None,
                                  dwell_days=s.get('dwell_days')))
    return obs, ships, (dets, det_obs)


def from_anchorage(db, frm, to):
    """The 4 reviewed roadsteads, copied from rv_anchorage (counts as the analyst left them)."""
    o = db.get_all(f'rv_anchorage_obs?date=gte.{frm}&date=lte.{to}&select=obs_id,port,date,time_utc,sensor,coverage,clear_frac,'
                   f'n_total,n_vlcc,n_suez,n_afra,n_pmax,status&order=obs_id')
    obs = [dict(obs_id=r['obs_id'], zone=r['port'], date=r['date'], time_utc=r['time_utc'], sensor=r['sensor'], coverage=r['coverage'],
                clear_frac=r['clear_frac'], usable=True, n_total=r['n_total'], n_vlcc=r['n_vlcc'], n_suez=r['n_suez'], n_afra=r['n_afra'],
                n_pmax=r['n_pmax'], n_moving=None, status='approved' if r['status'] != 'auto' else 'auto',
                detector='rv_anchorage (' + r['status'] + ')') for r in o]
    ships, ids = [], [r['obs_id'] for r in o]
    for k in range(0, len(ids), 25):
        q = ','.join(urllib.parse.quote(x) for x in ids[k:k + 25])
        for s in db.get_all(f'rv_anchorage_ships?obs_id=in.({q})&decision=neq.rejected&select=obs_id,n,lat,lon,length_m,width_m,cls,dwell_days&order=obs_id,n'):
            ships.append(dict(obs_id=s['obs_id'], n=s['n'], lat=s['lat'], lon=s['lon'], length_m=s['length_m'], width_m=s['width_m'],
                              cls=s['cls'], motion=None, heading=None, dwell_days=s['dwell_days']))
    return obs, ships


def spikes(obs, days=8, frac=0.3, least=5):
    """Snapshots that jump away from both neighbours while the neighbours agree (a bad pass, e.g. Bandar Abbas S1 2026-01-21:
    50 -> 18 -> 50; 2024-12-11: S2 44 -> S1 20 -> S1 49). Checked within each sensor and across both sensors of a zone.
    Kept in rv_fleet_obs, left out of the daily fleet and the site."""
    bad = set()
    for key in (lambda o: (o['zone'], o['sensor']), lambda o: o['zone']):
        by = collections.defaultdict(list)
        for o in obs:
            if o['usable'] and o['n_total'] is not None and o['obs_id'] not in bad: by[key(o)].append(o)
        for L in by.values():
            L.sort(key=lambda o: (o['date'], o['time_utc'] or ''))
            for a, b, c in zip(L, L[1:], L[2:]):
                da = (dt.date.fromisoformat(b['date']) - dt.date.fromisoformat(a['date'])).days
                dc = (dt.date.fromisoformat(c['date']) - dt.date.fromisoformat(b['date'])).days
                if da > days or dc > days: continue
                x, y, z = a['n_total'], b['n_total'], c['n_total']
                j1, j2 = y - x, y - z
                if (j1 > 0) != (j2 > 0) or 0 in (j1, j2): continue
                if min(abs(j1), abs(j2)) < max(least, frac * max(x, z)): continue
                if abs(x - z) > 0.5 * min(abs(j1), abs(j2)): continue
                bad.add(b['obs_id'])
    return bad


def daily(obs, frm, to):
    """rv_fleet_daily rows. Each zone counts as the middle (by total) of its last SMOOTH usable snapshots within WINDOW_DAYS
    (one pass more or less is detector noise: Bandar Abbas swings 40-70 between passes; a real change shows after two passes);
    with nothing that recent, its latest snapshot stands. Fleet = sum over zones; change of a day = sum of the zones' changes."""
    by = collections.defaultdict(list); bad = spikes(obs)
    for o in obs:
        if o['usable'] and o['n_total'] is not None and o['obs_id'] not in bad: by[o['zone']].append(o)
    for z in by: by[z].sort(key=lambda o: (o['date'], o['time_utc'] or ''))
    zones = sorted(by); cur = {}; out = []; prev_tot = None
    d, end = dt.date.fromisoformat(frm), dt.date.fromisoformat(to)
    idx = {z: 0 for z in zones}
    while d <= end:
        ds = d.isoformat(); fresh = []; delta = collections.Counter()
        lo = (d - dt.timedelta(days=WINDOW_DAYS)).isoformat()
        for z in zones:
            L = by[z]
            while idx[z] < len(L) and L[idx[z]]['date'] <= ds:
                if L[idx[z]]['date'] == ds: fresh.append(L[idx[z]]['obs_id'])
                idx[z] += 1
            seen = L[:idx[z]]
            if not seen: continue
            win = [o for o in seen[-SMOOTH:] if o['date'] > lo] or seen[-1:]
            pick = sorted(win, key=lambda o: (o['n_total'], o['date']))[(len(win) - 1) // 2] if len(win) != 2 else win[-1]
            old = cur.get(z)
            if old is not None and old['obs_id'] != pick['obs_id']:
                for k in ['total'] + CLS: delta[k] += (pick[f'n_{k.lower()}'] or 0) - (old[f'n_{k.lower()}'] or 0)
            cur[z] = pick
        if cur:
            row = dict(date=ds, zones_total=len(zones), zones_fresh=sum(1 for z in cur if by[z][idx[z] - 1]['date'] > (d - dt.timedelta(days=FRESH_DAYS + 1)).isoformat()),
                       fresh_obs=fresh or None, updated_at=dt.datetime.now(dt.timezone.utc).isoformat())
            for k in ['total'] + CLS:
                row[f'n_{k.lower()}'] = sum(o[f'n_{k.lower()}'] or 0 for o in cur.values())
                row[f'd_{k.lower()}'] = delta[k] if prev_tot is not None else None
            out.append(row); prev_tot = row['n_total']
        d += dt.timedelta(days=1)
    return out


def export(path, obs, dl):
    """Site JSON: the daily fleet (total and classes, change of the day) and each zone's latest usable snapshot."""
    bad = spikes(obs); obs = [o for o in obs if o['obs_id'] not in bad]
    last = {}
    for o in sorted((o for o in obs if o['usable'] and o['n_total'] is not None), key=lambda o: (o['date'], o['time_utc'] or '')):
        last[o['zone']] = o
    zones = [dict(zone=z, name_ru=ZONE_RU.get(z, z), name_en=ZONE_EN.get(z, z), date=o['date'], time_utc=o['time_utc'], sensor=o['sensor'],
                  n_total=o['n_total'], **{f'n_{k.lower()}': o[f'n_{k.lower()}'] for k in CLS}) for z, o in last.items()]
    zones.sort(key=lambda r: (OLD + NEW).index(r['zone']) if r['zone'] in OLD + NEW else 99)
    keep = ['date', 'n_total', 'n_vlcc', 'n_suez', 'n_afra', 'n_pmax', 'd_total', 'd_vlcc', 'd_suez', 'd_afra', 'd_pmax', 'zones_fresh', 'zones_total']
    series = collections.defaultdict(list)   # zone -> [[date, sensor, total, vlcc, suez, afra, pmax]], usable snapshots only
    for o in sorted((o for o in obs if o['usable'] and o['n_total'] is not None), key=lambda o: (o['date'], o['time_utc'] or '')):
        series[o['zone']].append([o['date'], o['sensor'], o['n_total']] + [o[f'n_{k.lower()}'] for k in CLS])
    js = dict(generated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC'), history_from=dl[0]['date'] if dl else None,
              zones=zones, daily=[[r[k] for k in keep] for r in dl], daily_cols=keep,
              series=series, series_cols=['date', 'sensor', 'total', 'vlcc', 'suez', 'afra', 'pmax'])
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    json.dump(js, open(path, 'w'), ensure_ascii=False, separators=(',', ':'))
    print('site json', path, len(dl), 'days')


def write_csv(d, name, rows):
    if not rows: return
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--obs', required=True); ap.add_argument('--from', dest='frm', default='2024-01-01')
    ap.add_argument('--to', default=dt.date.today().isoformat()); ap.add_argument('--write', action='store_true')
    ap.add_argument('--csv', help='write the rows as CSV here (dry run evidence / backup)')
    ap.add_argument('--export', help='write the site JSON (daily fleet + zones) here, e.g. site/data/fleet.json')
    ap.add_argument('--zones', default=','.join(NEW), help='new zones to read from --obs (empty = none)')
    ap.add_argument('--no-anchorage', action='store_true', help='do not copy the 4 roadsteads from rv_anchorage')
    ap.add_argument('--no-daily', action='store_true', help='with --write: do not rebuild rv_fleet_daily (parallel per-zone jobs)')
    ap.add_argument('--checks', help='with --write: upsert the validation rounds in DIR/round*.json into rv_fleet_checks')
    ap.add_argument('--passes', help='with --write: upsert the gate passes in this JSON (scripts/fleet/gate_passes.py) into rv_fleet_passes')
    ap.add_argument('--det-zones', default='', help='roadsteads (kharg,...) whose radar files in --obs give only the detections for tracking')
    ap.add_argument('--cache', help='count.py cache dir (static land); default OBS/../cache')
    ap.add_argument('--daily-from', help='daily series from this date (default --from); with --write it is rebuilt from rv_fleet_obs')
    a = ap.parse_args()
    db = DB(a.write)
    zs = [z for z in a.zones.split(',') if z in NEW]
    dz = [z for z in (a.det_zones or '').split(',') if z in OLD]
    o1, s1, (dets, det_obs) = from_files(a.obs, a.frm, a.to, a.cache, zs, dz)
    print('radar detections kept for tracking:', len(dets), 'on', len(det_obs), 'snapshots')
    o2, s2 = ([], []) if a.no_anchorage else from_anchorage(db, a.frm, a.to)
    obs, ships = o1 + o2, s1 + s2
    dl = daily(obs, a.frm, a.to)
    zc = collections.Counter((o['zone'], o['sensor'], o['usable']) for o in obs)
    print('obs', len(obs), 'ships', len(ships), 'daily', len(dl))
    for z in OLD + NEW:
        print(f"  {z:13s} s1 {zc[(z,'s1',True)]:4d}/{zc[(z,'s1',True)]+zc[(z,'s1',False)]:4d}  s2 {zc[(z,'s2',True)]:4d}/{zc[(z,'s2',True)]+zc[(z,'s2',False)]:4d}")
    print('spikes left out:', sorted(spikes(obs)))
    for r in dl[::30][-30:]:
        print(' ', r['date'], 'fleet', r['n_total'], 'VLCC', r['n_vlcc'], 'zones fresh', r['zones_fresh'], '/', r['zones_total'])
    if a.csv:
        write_csv(a.csv, 'rv_fleet_obs.csv', obs); write_csv(a.csv, 'rv_fleet_ships.csv', ships); write_csv(a.csv, 'rv_fleet_daily.csv', dl)
    if a.checks:
        rows = [r for f in sorted(glob.glob(os.path.join(a.checks, 'round*.json'))) for r in json.load(open(f))['rows']]
        print('validation rows', len(rows))
        if a.write: db.upsert('rv_fleet_checks', rows, 'check_id')
    if a.passes and os.path.exists(a.passes):
        P = json.load(open(a.passes)); print('gate passes', len(P))
        if a.write:
            kept = {r['pass_id'] for r in db.get_all('rv_fleet_passes?status=neq.auto&select=pass_id&order=pass_id')}
            db.upsert('rv_fleet_passes', [r for r in P if r['pass_id'] not in kept], 'pass_id')
    if not a.write:
        if a.export: export(a.export, obs, dl)
        print('dry run: nothing written'); return
    # rows a person has approved or corrected are never overwritten
    kept = {r['obs_id'] for r in db.get_all(f'rv_fleet_obs?status=neq.auto&date=gte.{a.frm}&date=lte.{a.to}&select=obs_id&order=obs_id')}
    if kept:
        print('reviewed, left as they are:', len(kept))
        obs = [o for o in obs if o['obs_id'] not in kept]; ships = [s for s in ships if s['obs_id'] not in kept]
    db.upsert('rv_fleet_obs', obs, 'obs_id')
    ids = sorted({s['obs_id'] for s in ships})
    for k in range(0, len(ids), 50):      # ships of the rewritten snapshots are replaced as a whole
        q = ','.join(urllib.parse.quote(x) for x in ids[k:k + 50])
        db.req('DELETE', f'rv_fleet_ships?obs_id=in.({q})&n=lt.{DET_N}', prefer='return=minimal')
    db.upsert('rv_fleet_ships', ships, 'obs_id,n')
    if det_obs:      # detections of a snapshot are replaced as a whole; only snapshots that exist in rv_fleet_obs (roadsteads: copied from rv_anchorage)
        have = set()
        for k in range(0, len(det_obs), 50):
            q = ','.join(urllib.parse.quote(x) for x in det_obs[k:k + 50])
            have |= {r['obs_id'] for r in db.get_all(f'rv_fleet_obs?obs_id=in.({q})&select=obs_id&order=obs_id')}
            db.req('DELETE', f'rv_fleet_ships?obs_id=in.({q})&n=gt.{DET_N}', prefer='return=minimal')
        db.upsert('rv_fleet_ships', [d for d in dets if d['obs_id'] in have], 'obs_id,n')
        print('detections written:', sum(1 for d in dets if d['obs_id'] in have), 'snapshots without a matching rv_fleet_obs row:', len(set(det_obs) - have))
    if a.no_daily: print('written: rv_fleet_obs', len(obs), 'rv_fleet_ships', len(ships)); return
    # the daily series is always rebuilt from everything in the table (incremental runs bring only the last weeks)
    d0 = a.daily_from or HISTORY_FROM
    allobs = db.get_all(f'rv_fleet_obs?date=gte.{d0}&select=obs_id,zone,date,time_utc,sensor,usable,n_total,n_vlcc,n_suez,n_afra,n_pmax&order=obs_id')
    dl = daily(allobs, d0, a.to)
    db.upsert('rv_fleet_daily', dl, 'date')
    if a.export: export(a.export, allobs, dl)
    print('written: rv_fleet_obs', len(obs), 'rv_fleet_ships', len(ships), 'rv_fleet_daily', len(dl))
    if os.environ.get('TG_OUTBOX', '').strip() and dl: print(tg_queue(dl))


MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']


def tg_queue(dl):
    """Queue the fleet message in TG_OUTBOX (scripts/tg_outbox.py sends it with anchorage, berths and STS)."""
    import time
    t = dl[-1]; by = {r['date']: r for r in dl}
    def ago(n):
        r = by.get((dt.date.fromisoformat(t['date']) - dt.timedelta(days=n)).isoformat()); return t['n_total'] - r['n_total'] if r else None
    sg = lambda x: '0' if not x else f'{x:+d}'.replace('-', '−')
    d = dt.date.fromisoformat(t['date'])
    text = (f"Танкеры в иранских водах на {d.day} {MONTHS[d.month - 1]}: {t['n_total']} "
            f"(VLCC {t['n_vlcc']}, Suezmax {t['n_suez']}, Aframax {t['n_afra']}, Panamax {t['n_pmax']}).\n"
            f"За день {sg(t['d_total'])}, за неделю {sg(ago(7))}, за месяц {sg(ago(30))}. "
            f"Свежие снимки в {t['zones_fresh']} зонах из {t['zones_total']}.\n"
            f"Вкладка Fleet: https://app.oilradar.io/product/dashboard.html")
    box = os.environ['TG_OUTBOX'].strip(); os.makedirs(box, exist_ok=True)
    json.dump({'text': text, 'photo': None}, open(os.path.join(box, str(time.time_ns()) + '.json'), 'w'), ensure_ascii=False)
    return 'telegram: в очереди\n' + text


if __name__ == '__main__':
    main()
