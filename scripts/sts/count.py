"""STS fork of scripts/anchorage/count.py: find ship-to-ship pairs (two hulls alongside = one wide blob) on Sentinel-2 and Sentinel-1
in the Iranian zones of config/locations.json, number them and chain them into events across both sensors.
(The text below is the anchorage usage; --location all = every zone.)

usage:
  python3 count.py --location kharg --date 2026-12-05 --out DIR [--sensor s2|s1|both]
  python3 count.py --location kharg --from 2026-09-06 --to 2026-12-06 --out DIR --sensor both [--workers 5] [--calibrate] [--rebuild-static]
  --location all  = every daily location (kharg, bandar_abbas, jask, chabahar); jask_dbbox (old-DB box, comparison only) must be named

Writes, per location and observation (files keyed by date + sensor, so S1 and S2 on one day do not collide):
  DIR/<loc>/<date>_s2.json, <date>_s1.json   sensor, time, status per region, counts, every ship (lat, lon, len, wid, class,
                                              number, state 'стоит'/'новый' against the previous observation of EITHER sensor)
  DIR/<loc>/<date>_<sensor>_overview.jpg      S2 true colour / S1 grayscale dB, numbered circles (yellow = was there before, red = new,
                                              grey square = left since the previous observation)
  DIR/cache/<loc>/...                         downloaded scenes, reused on reruns
S1 extras: --rebuild-static recomputes config/<loc>_s1_static.json (bright points fixed within 50 m on >=80% of passes);
--calibrate refits the S1 length correction (S2 length = a * S1 raw + b) on S1/S2 ships within +-1 day and 700 m and
stores it in config/locations.json -> detector_s1.len_cal; the fit report goes to DIR/<loc>/s1_calibration.json.
A rerun skips observations whose JSON exists (use --force to recount from the cache)."""
import os, sys, json, math, argparse, datetime as dt
from concurrent.futures import ProcessPoolExecutor, as_completed
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import s2lib, s1lib

THR = dict(n100=100, n150=150, n220=220, n250=250, n290=290, n300=300)
TCLS = [('VLCC', 300), ('SUEZ', 260), ('AFRA', 240), ('PMAX', 220)]   # by length rounded UP to 10 m


def len_r(m):
    """Length rounded UP to the next 10 m: 279 -> 280, 281 -> 290, 280 -> 280."""
    return int(math.ceil(round(m, 1) / 10.0) * 10)


def tcls(lr):
    return next((c for c, lo in TCLS if lr >= lo), None)
CFG = os.path.join(s2lib.SKILL, 'config', 'locations.json')


def counts(ships, region):
    # >=150 m thresholds count only 'counted' ships (same set that gets numbered); n100 also takes 100-150 m detections
    c = {k: sum(1 for s in ships if region in s['regions'] and v <= s['len'] and (s.get('counted') or v < 150) and not s.get('pair') and not s.get('static'))
         for k, v in THR.items()}
    c['sts_pair_candidates'] = sum(1 for s in ships if region in s['regions'] and s.get('pair'))  # not in the counts
    c['vlcc'] = c['n300']; c['suez_afra'] = c['n220'] - c['n300']; c['small'] = c['n150'] - c['n220']
    return c


def fpath(out, loc, key, sensor): return os.path.join(out, loc, f'{key}_{sensor}.json')


# ---------- S2 ----------
def one_s2(loc, date, out, cache, force=False):
    f = fpath(out, loc, date, 's2')
    if os.path.exists(f) and not force: return json.load(open(f))
    L = s2lib.location(loc)
    meta, S = s2lib.load_scene(L, date, cache)
    tl = meta.get('tiles') or []
    plat = sorted({'sentinel-2' + t[2].lower() for t in tl if t.startswith('S2')})
    res = dict(location=loc, date=date, key=date, sensor='s2', time_utc=meta.get('time_utc'), platform=','.join(plat) or None, orbit=None,
               tiles=tl, regions=meta.get('regions', {}),
               detector={k: L['det'][k] for k in ('len_min', 'len_max', 'wid_max', 'contrast_min', 'core_frac', 'dedupe_m', 'ratio_min', 'field_radius_m', 'field_max', 'pair')},
               automatic=True, validated=False)
    if S is None:
        res.update(skip=meta.get('skip'), ships=[], counts={})
    else:
        ships = s2lib.detect(L, S)
        res['ships'] = ships
        dd = L['det']
        for k, g in res['regions'].items():  # cumulus fields that SCL called water also hide ships
            g['cumulus'] = S['field_frac'][k]; g['clear'] = round(max(0.0, g['clear'] - g['cumulus']), 3)
            g['status'] = 'ok' if g['cov'] >= dd['date_ok']['cov'] and g['clear'] >= dd['date_ok']['clear'] else \
                ('partial' if g['cov'] >= dd['date_ok']['cov'] and g['clear'] >= dd['date_partial']['clear'] else 'skip')
        res['counts'] = {k: counts(ships, k) for k in L['regions']}
    os.makedirs(os.path.dirname(f), exist_ok=True); json.dump(res, open(f, 'w'), ensure_ascii=False)
    return res


# ---------- S1 ----------
def one_s1(loc, key, out, cache, force=False):
    """Raw S1 pass: coverage per region + every bright blob. Ships/counts are filled by finalize_s1 (static mask + calibration)."""
    f = fpath(out, loc, key, 's1')
    if os.path.exists(f) and not force: return json.load(open(f))
    L = s2lib.location(loc); d = key[:10]
    P = s1lib.search_passes(L, d, d)[key]
    meta, q = s1lib.load_pass(L, key, P, cache)
    regs = s2lib.region_masks(L); has = q > 0; c = s1lib.s1cfg()
    reg = {k: dict(cov=round(float(has[m].mean()), 3), clear=1.0) for k, m in regs.items()}
    for g in reg.values(): g['status'] = 'ok' if g['cov'] >= c['status_cov'] else 'skip'
    res = dict(location=loc, date=d, key=key, sensor='s1', time_utc=meta['time_utc'], orbit=meta['orbit'], platform=meta['platform'],
               direction=meta['direction'], tiles=meta['tiles'], polarisation='VV', regions=reg, automatic=True, validated=False,
               detector={k: c[k] for k in ('thr_db', 'thr_sigma', 'min_px', 'dedupe_m', 'len_min', 'len_max', 'static_radius_m', 'static_frac')})
    if all(g['status'] == 'skip' for g in reg.values()):
        res.update(skip='pass does not cover the location', blobs=[], ships=[], counts={})
    else:
        res['blobs'] = s1lib.detect_s1(L, q, s1lib.exclusion_s1(L, cache), regs)
    os.makedirs(os.path.dirname(f), exist_ok=True); json.dump(res, open(f, 'w'), ensure_ascii=False)
    return res


def s1_files(out, loc):
    d0 = os.path.join(out, loc)
    return sorted(os.path.join(d0, x) for x in os.listdir(d0) if x.endswith('_s1.json')) if os.path.isdir(d0) else []


def static_file(loc): return os.path.join(s2lib.SKILL, 'config', f'{loc}_s1_static.json')


def build_static(loc, out):
    c = s1lib.s1cfg(); P = {}
    for f in s1_files(out, loc):
        r = json.load(open(f))
        if 'skip' not in r: P[r['key']] = r['blobs']
    if len(P) < 8: return None
    st = s1lib.static_targets(P, c['static_radius_m'], c['static_frac'])
    json.dump(dict(location=loc, n_passes=len(P), radius_m=c['static_radius_m'], min_frac=c['static_frac'], points=st,
                   built=dt.date.today().isoformat()), open(static_file(loc), 'w'), indent=1)
    return st


def static_s2_file(loc): return os.path.join(s2lib.SKILL, 'config', f'{loc}_s2_static.json')


def build_static_s2(loc, out, radius=150, frac=0.5, min_obs=20):
    """Pair-shaped targets at the same spot (within radius m) on >= frac of the clear S2 images: jetties, platforms, moored
    barges. Floating storage that sits for most of the history is masked too (it is not a transfer event)."""
    P = {}
    for r in observations(out, loc, 'count'):
        if r['sensor'] == 's2' and r['regions']['count'].get('status') == 'ok':
            P[r['key']] = [s for s in r['ships'] if s.get('pair')]
    if len(P) < min_obs: return None
    st = s1lib.static_targets(P, radius, frac)
    json.dump(dict(location=loc, n_images=len(P), radius_m=radius, min_frac=frac, points=st, built=dt.date.today().isoformat()),
              open(static_s2_file(loc), 'w'), indent=1)
    return st


def finalize_s1(loc, out, start=None):
    L = s2lib.location(loc); c = s1lib.s1cfg()
    sf = static_file(loc); static = json.load(open(sf))['points'] if os.path.exists(sf) else []
    for f in s1_files(out, loc):
        if start and os.path.basename(f)[:10] < start: continue   # incremental run: earlier passes are final
        r = json.load(open(f))
        if 'skip' in r: continue
        ships = []
        for b in r['blobs']:
            s = dict(b); s['static'] = any(s2lib.dist_m(s, p) <= c['static_radius_m'] for p in static)
            s['len'] = int(round(s1lib.calibrate(L, b['len_raw']))); s['wid'] = b['wid_raw']
            pc = c['pair']; s['pair'] = (not s['static']) and b['len_raw'] >= pc['len_raw_min'] and pc['wid_raw'][0] <= b['wid_raw'] <= pc['wid_raw'][1] \
                and b.get('len_core', 10 ** 4) >= pc.get('len_core_min', 0)
            s['cloud_near'] = False
            s['counted'] = bool(c['len_min'] <= s['len'] <= c['len_max']) and not s['static'] and not s['pair']
            s['cls'] = 'неподвижная цель' if s['static'] else ('STS-пара?' if s['pair'] else s2lib.cls(L, s['len']))
            if s['len'] >= 100 or s['static']: ships.append(s)
        r['ships'] = sorted(ships, key=lambda s: -s['lat'])
        r['len_cal'] = s1lib.len_cal(L); r['n_static_masked'] = sum(s['static'] for s in ships)
        r['counts'] = {k: counts([s for s in r['ships'] if s['len'] <= c['len_max']], k) for k in L['regions']}
        json.dump(r, open(f, 'w'), ensure_ascii=False)


def calibrate_s1(loc, out):
    """Fit S2 length = a * S1 raw length + b on the same ships (S1 non-static blob vs S2 counted ship, +-1 day, <= 700 m)."""
    L = s2lib.location(loc); c = s1lib.s1cfg(); d0 = os.path.join(out, loc)
    sf = static_file(loc); static = json.load(open(sf))['points'] if os.path.exists(sf) else []
    S2 = {}
    for x in os.listdir(d0):
        if x.endswith('_s2.json'):
            r = json.load(open(os.path.join(d0, x)))
            if 'skip' not in r and r['regions'].get('count', {}).get('status') == 'ok': S2[r['date']] = r
    X, Y, used = [], [], []
    for f in s1_files(out, loc):
        r = json.load(open(f))
        if 'skip' in r: continue
        d = dt.date.fromisoformat(r['date'])
        near = [k for k in S2 if abs((dt.date.fromisoformat(k) - d).days) <= 1]
        if not near: continue
        k2 = min(near, key=lambda k: abs((dt.date.fromisoformat(k) - d).days))
        b = [x for x in r['blobs'] if x['len_raw'] >= 60 and not any(s2lib.dist_m(x, p) <= c['static_radius_m'] for p in static)]
        s2 = [s for s in S2[k2]['ships'] if s['counted']]
        pr, _, _ = s2lib.match(b, s2, 700)  # calibration pairs: same ship within 700 m
        for i, j, _ in pr: X.append(b[i]['len_raw']); Y.append(s2[j]['len'])
        used.append([r['key'], k2, len(pr)])
    if len(X) < 20: return None
    x, y = np.array(X, float), np.array(Y, float)
    keep = np.ones(len(x), bool)
    for _ in range(3):                                   # drop gross mismatches (wrong ship matched), refit
        a, b0 = np.polyfit(x[keep], y[keep], 1); r_ = y - (a * x + b0); keep = np.abs(r_) <= 3 * max(r_[keep].std(), 10)
    a, b0 = np.polyfit(x[keep], y[keep], 1); res = y[keep] - (a * x[keep] + b0); raw = y[keep] - x[keep]
    rep = dict(location=loc, n_pairs=int(len(x)), n_used=int(keep.sum()), a=round(float(a), 3), b=round(float(b0), 1),
               raw_bias_m=round(float(np.mean(-raw)), 1), raw_sd_m=round(float(np.std(raw)), 1),
               cal_bias_m=round(float(np.mean(res)), 1), cal_sd_m=round(float(np.std(res)), 1), cal_medabs_m=round(float(np.median(np.abs(res))), 1),
               corr=round(float(np.corrcoef(x[keep], y[keep])[0, 1]), 2), pass_pairs=used,
               points=[[int(p), int(q)] for p, q in zip(x, y)])
    # own correction only when the fit is solid; otherwise the location uses the shared ('default') one
    rep['applied'] = rep['n_used'] >= 40 and rep['corr'] >= 0.9
    cfg = json.load(open(CFG)); lc = cfg['detector_s1'].setdefault('len_cal', {})
    if rep['applied']: lc[loc] = [rep['a'], rep['b']]
    else: lc.pop(loc, None)
    json.dump(cfg, open(CFG, 'w'), ensure_ascii=False, indent=1)
    json.dump(rep, open(os.path.join(d0, 's1_calibration.json'), 'w'), indent=1)
    return rep


def calibrate_shared(out):
    """Pooled fit over every DIR/<loc>/s1_calibration.json -> detector_s1.len_cal.default (used where a port has no solid own fit)."""
    X, Y = [], []
    for loc in sorted(os.listdir(out)):
        f = os.path.join(out, loc, 's1_calibration.json')
        if os.path.exists(f):
            for p, q in json.load(open(f))['points']: X.append(p); Y.append(q)
    if len(X) < 50: return None
    x, y = np.array(X, float), np.array(Y, float); keep = np.ones(len(x), bool)
    for _ in range(3):
        a, b0 = np.polyfit(x[keep], y[keep], 1); r_ = y - (a * x + b0); keep = np.abs(r_) <= 3 * max(r_[keep].std(), 10)
    a, b0 = np.polyfit(x[keep], y[keep], 1)
    cfg = json.load(open(CFG)); cfg['detector_s1'].setdefault('len_cal', {})['default'] = [round(float(a), 3), round(float(b0), 1)]
    json.dump(cfg, open(CFG, 'w'), ensure_ascii=False, indent=1)
    return [round(float(a), 3), round(float(b0), 1), int(keep.sum())]


# ---------- states across sensors ----------
def main_region(L):
    return 'count' if 'count' in L['regions'] else next(iter(L['regions']))


def usable(r, reg):
    return r.get('regions', {}).get(reg, {}).get('status') in ('ok', 'partial') and 'skip' not in r


def observations(out, loc, reg=None):
    """All observations of a location (only usable ones if reg is given), both sensors, in time order."""
    d0 = os.path.join(out, loc); obs = []
    for x in os.listdir(d0) if os.path.isdir(d0) else []:
        if x.endswith('_s1.json') or x.endswith('_s2.json'):
            r = json.load(open(os.path.join(d0, x)))
            if reg is None or usable(r, reg): r['_file'] = os.path.join(d0, x); obs.append(r)
    return sorted(obs, key=lambda r: (r['date'], r.get('time_utc') or ''))


def place(L, s):
    P = L.get('places') or []
    return min(P, key=lambda p: s2lib.dist_m(s, p))['name'] if P else L['name']


def states(loc, out, start=None, first=None):
    """STS pairs of each usable observation (both sensors, time order): n = 1.. north to south inside the zone; each pair joins
    the EVENT of a pair within event_radius_m on any usable observation of the last event_gap_days (either sensor; S1 sits
    ~360 m off S2, inside the radius), else starts a new event (event_id = <zone>-<date>-<sensor>-<n>). state: 'новая' (first
    seen) / 'продолжается'; 'since' = first date of the event; 'ended' = pairs of the previous usable observation with no pair
    near them now. Single hulls are kept in 'ships' for the image, not numbered.
    Only OPTICS (S2) starts an event. A radar (S1) pair only continues an event whose last S2 sighting is within event_gap_days;
    otherwise it is a radar candidate: numbered after the event pairs with state 'радар', no event_id, not counted (common.recount)
    unless the analyst confirms it. Reason: at S1 resolution one VLCC looks like two hulls (2025-26: 12 of 176 S1 pairs real).
    When optics starts an event, radar pairs at that spot on the images of the previous event_gap_days join it (the pair was
    already there: the event starts on the radar date), back to the first clear S2 image that shows no pair there. A clear S2
    image (status ok) with no pair near an open event closes it: radar can no longer continue it (one hull left behind)."""
    L = s2lib.location(loc); reg = main_region(L); d = L['det']; R = d['event_radius_m']; gap = d['event_gap_days']
    sf = static_s2_file(loc); st2 = json.load(open(sf))['points'] if os.path.exists(sf) else []
    man = L.get('static_pairs', [])                                                # analyst-rejected structures (jetty...), any sensor
    pairs = lambda r: [s for s in r['ships'] if s.get('pair') and reg in s['regions'] and not s.get('static_pair')]
    evp = lambda r: [s for s in pairs(r) if s.get('event_id')]                     # pairs that belong to an event
    recent = []; prev = None; last_s2 = {}; closed = set(); fof = {}                # event_id -> last S2 date; closed events
    clear_s2 = lambda r: r['sensor'] == 's2' and r['regions'][reg].get('status') == 'ok'
    within = lambda d0, q: (d0 - dt.date.fromisoformat(q['date'])).days <= gap

    def close(r, cur, d0):                                                          # clear optics, no pair near an open event
        if not clear_s2(r): return
        for q in recent:
            if not within(d0, q): break
            for p in evp(q):
                if not any(s2lib.dist_m(p, s) <= R for s in cur): closed.add(p['event_id'])

    for r in observations(out, loc):
        f = r.pop('_file')
        if start and r['date'] < start:
            if usable(r, reg):
                d0 = dt.date.fromisoformat(r['date']); close(r, evp(r), d0)
                prev = r; recent = ([r] + recent)[:8]
                if r['sensor'] == 's2':
                    for p in evp(r): last_s2[p['event_id']] = r['date']
            continue
        r.setdefault('key', r['date']); r.setdefault('orbit', None)
        part = r['sensor'] == 's2' and r.get('regions', {}).get('count', {}).get('status') == 'partial'
        for s in r['ships']:
            s['n'] = None
            for k in ('event_id', 'since', 'state', 'place', 'match', 'radar_only'): s.pop(k, None)
            if r['sensor'] == 's2' and 'contrast' in s:                             # pair test from the stored shape (re-tunable)
                P_ = d['pair']; Ln, Wd = s['len'], s['wid']
                s['pair'] = bool(P_['len'][0] <= Ln <= P_['len'][1] and P_['wid'][0] <= Wd <= P_['wid'][1]
                                 and P_['ratio'][0] <= Ln / max(Wd, 1) <= P_['ratio'][1] and s['contrast'] >= P_['contrast_min']
                                 and s2lib.pair_texture_ok(d, s))
            if s.get('pair'):
                s['static_pair'] = any(s2lib.dist_m(s, p) <= 150 for p in st2) \
                    or any(s2lib.dist_m(s, p) <= p['r_m'] for p in man)            # jetty / platform (S1 has its own static mask)
                if part: s['cloud_near'] = True                                     # cloud-broken image: cumulus mimics pairs
        if 'skip' not in r:
            lm = s1lib.s1cfg()['len_max'] if r['sensor'] == 's1' else 10 ** 6
            r['counts'] = {k: counts([s for s in r['ships'] if s['len'] <= lm or s.get('pair')], k) for k in L['regions']}
        if not usable(r, reg):
            r.update(n_pairs=None, n_pairs_cloud=None, n_new=None, ended=[], prev=None)
            json.dump(r, open(f, 'w'), ensure_ascii=False); continue
        d0 = dt.date.fromisoformat(r['date']); s1 = r['sensor'] == 's1'
        ev, radar = [], []
        for s in sorted(pairs(r), key=lambda s: -s['lat']):
            s['place'] = place(L, s); src = None
            for q in recent:
                if (d0 - dt.date.fromisoformat(q['date'])).days > gap: break
                cand = [(s2lib.dist_m(s, p), p) for p in evp(q)]
                cand = [t for t in cand if t[0] <= R]
                if cand: src = min(cand, key=lambda t: t[0])[1]; break
            if src and src['event_id'] in closed: src = None
            if src and s1 and (d0 - dt.date.fromisoformat(last_s2.get(src['event_id'], '1900-01-01'))).days > gap: src = None
            if src:
                s['event_id'] = src['event_id']; s['since'] = src['since']; s['state'] = 'продолжается'
                s['match'] = dict(date=q['date'], sensor=q['sensor'], d=round(s2lib.dist_m(s, src))); ev.append(s)
            elif s1:
                s['state'] = 'радар'; s['radar_only'] = True; radar.append(s)
            else:
                s['event_id'] = f"{loc}-{r['date']}-{r['sensor']}-{len(ev) + 1}"; s['since'] = r['date']; s['state'] = 'новая'
                ev.append(s); back = []; pt = s
                for q in recent:                                                    # radar saw the pair before optics did
                    if not within(d0, q): break
                    near = [p for p in pairs(q) if s2lib.dist_m(pt, p) <= R]
                    if clear_s2(q) and not near: break
                    rad = [p for p in near if p.get('radar_only')]
                    if q['sensor'] == 's1' and rad and id(q) in fof:                 # (not before --states-from)
                        p = min(rad, key=lambda p: s2lib.dist_m(pt, p)); back.append((q, p)); pt = p
                for k_, (q, p) in enumerate(reversed(back)):
                    p.pop('radar_only', None); p['event_id'] = s['event_id']; p['since'] = back[-1][0]['date']
                    p['state'] = 'новая' if k_ == 0 else 'продолжается'
                    q['n_pairs'] += 1; q['n_radar_only'] = q.get('n_radar_only', 1) - 1; q['n_new'] += k_ == 0
                    json.dump(q, open(fof[id(q)], 'w'), ensure_ascii=False)
                if back: s['since'] = back[-1][0]['date']; s['state'] = 'продолжается'
        for k, s in enumerate(ev + radar, 1): s['n'] = k
        if not s1:
            for s in ev: last_s2[s['event_id']] = r['date']
        cur = ev; close(r, cur, d0)
        r['ended'] = [dict(lat=p['lat'], lon=p['lon'], event_id=p.get('event_id')) for p in (evp(prev) if prev else [])
                      if not any(s2lib.dist_m(p, s) <= R for s in cur)]
        r['prev'] = dict(date=prev['date'], sensor=prev['sensor'], key=prev.get('key')) if prev else None
        r['n_pairs'] = len(cur); r['n_pairs_cloud'] = sum(1 for s in cur if s.get('cloud_near'))
        r['n_new'] = sum(1 for s in cur if s['state'] == 'новая'); r['n_radar_only'] = len(radar)
        r['n_ships'] = r['counts'].get(reg, {}).get('n150')
        json.dump(r, open(f, 'w'), ensure_ascii=False); prev = r; recent = ([r] + recent)[:8]; fof[id(r)] = f


# ---------- overview ----------
def font(size):
    """Helvetica on the Mac, DejaVu on the GitHub runner, PIL's default as the last resort."""
    from PIL import ImageFont
    for f in ('/System/Library/Fonts/Helvetica.ttc', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'):
        if os.path.exists(f): return ImageFont.truetype(f, size)
    return ImageFont.load_default(size=size)


def scene_image(loc, r, cache):
    """RGB PIL image of the observation on the location grid: S2 true colour, S1 grayscale dB."""
    from PIL import Image
    if r['sensor'] == 's2':
        fj = os.path.join(cache, loc, f"{r['date']}.jpg")
        return Image.open(fj).convert('RGB') if os.path.exists(fj) else None
    fq = os.path.join(cache, loc, f"{r['key']}_s1.png")
    if not os.path.exists(fq): return None
    return Image.fromarray(s1lib.gray(np.array(Image.open(fq)))).convert('RGB')


def overview(loc, r, out, cache, width=1800):
    from PIL import Image, ImageDraw, ImageFont
    L = s2lib.location(loc)
    if 'skip' in r: return None
    im = scene_image(loc, r, cache)
    if im is None: return None
    dr = ImageDraw.Draw(im)
    sc = width / im.width; R = int(16 / sc); F = font(int(17 / sc))
    for k, p in L['regions'].items():
        pp = [s2lib.ll2px(L, x, y) for x, y in p]
        dr.line(pp + [pp[0]], fill=(255, 210, 0) if k == 'count' else (0, 230, 255), width=max(2, int(2 / sc)))
    for g in r.get('ended', []):
        x, y = s2lib.ll2px(L, g['lon'], g['lat']); dr.rectangle([x - R, y - R, x + R, y + R], outline=(170, 170, 170), width=max(2, int(2 / sc)))
    for s in r['ships']:
        if not s.get('n'): continue      # STS pairs only
        col = (255, 60, 60) if s.get('state') == 'новая' else (255, 210, 0)
        x, y = s['cx'], s['cy']; dr.ellipse([x - R, y - R, x + R, y + R], outline=col, width=max(3, int(2.5 / sc)))
        dr.text((x + R + 2, y - R), str(s['n']) + ('?' if s.get('cloud_near') else ''), fill=col, font=F)
    im = im.resize((width, int(im.height * sc)), Image.LANCZOS)
    fo = os.path.join(out, loc, f"{r['key']}_{r['sensor']}_overview.jpg"); im.save(fo, quality=85); return fo


def migrate_s1_names(out, loc, cache=None):
    """Older runs keyed an S1 pass by <date> when it was the only pass of that date in the search; the key is now always
    <date>_<HHMM>. Rename the observation, its overview and cached scene, and fix 'key' inside."""
    d0 = os.path.join(out, loc)
    if not os.path.isdir(d0): return 0
    n = 0
    for x in sorted(os.listdir(d0)):
        if not (len(x) == 18 and x.endswith('_s1.json') and x[:4].isdigit()): continue
        f = os.path.join(d0, x); r = json.load(open(f)); new = f"{r['date']}_{(r.get('time_utc') or '0000').replace(':', '')}"
        if os.path.exists(os.path.join(d0, new + '_s1.json')): os.remove(f); n += 1; continue
        old = r.get('key') or r['date']; r['key'] = new
        json.dump(r, open(os.path.join(d0, new + '_s1.json'), 'w'), ensure_ascii=False); os.remove(f); n += 1
        if os.path.exists(os.path.join(d0, old + '_s1_overview.jpg')):
            os.rename(os.path.join(d0, old + '_s1_overview.jpg'), os.path.join(d0, new + '_s1_overview.jpg'))
        c0 = os.path.join(cache, loc) if cache else None
        if c0 and os.path.exists(os.path.join(c0, old + '_s1.png')):
            os.rename(os.path.join(c0, old + '_s1.png'), os.path.join(c0, new + '_s1.png'))
            m = os.path.join(c0, old + '_s1.meta.json')
            if os.path.exists(m):
                mm = json.load(open(m)); mm['key'] = new; json.dump(mm, open(os.path.join(c0, new + '_s1.meta.json'), 'w')); os.remove(m)
    return n


def migrate_s2_names(out, loc):
    """Older runs wrote <date>.json for S2; rename to <date>_s2.json."""
    d0 = os.path.join(out, loc)
    if not os.path.isdir(d0): return
    for x in os.listdir(d0):
        if len(x) == 15 and x.endswith('.json') and x[:4].isdigit():
            r = json.load(open(os.path.join(d0, x))); r['sensor'] = 's2'; r['key'] = r['date']
            json.dump(r, open(os.path.join(d0, x[:10] + '_s2.json'), 'w'), ensure_ascii=False); os.remove(os.path.join(d0, x))
        elif len(x) == 23 and x.endswith('_overview.jpg') and x[:4].isdigit():
            os.rename(os.path.join(d0, x), os.path.join(d0, x[:10] + '_s2_overview.jpg'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--location', required=True); ap.add_argument('--date'); ap.add_argument('--from', dest='start'); ap.add_argument('--to', dest='end')
    ap.add_argument('--out', required=True); ap.add_argument('--cache'); ap.add_argument('--workers', type=int, default=5)
    ap.add_argument('--sensor', default='s2', choices=['s2', 's1', 'both'])
    ap.add_argument('--force', action='store_true'); ap.add_argument('--no-overview', action='store_true')
    ap.add_argument('--calibrate', action='store_true'); ap.add_argument('--rebuild-static', action='store_true')
    ap.add_argument('--states-from', help='incremental: recompute states only from this date (earlier files seed the chain)')
    ap.add_argument('--first', help='date of the first observation of the series (for since_first) in incremental runs')
    a = ap.parse_args()
    cfg = s2lib.config()['locations']
    locs = [k for k, v in cfg.items() if v.get('daily')] if a.location == 'all' else a.location.split(',')
    start, end = (a.date, a.date) if a.date else (a.start, a.end or dt.date.today().isoformat())
    out = os.path.abspath(a.out); cache = os.path.abspath(a.cache or os.path.join(out, 'cache'))
    sensors = ['s2', 's1'] if a.sensor == 'both' else [a.sensor]
    cat = s2lib.catalog()

    def run(jobs):
        with ProcessPoolExecutor(a.workers) as ex:
            fut = {ex.submit(one_s2 if s == 's2' else one_s1, loc, k, out, cache, a.force): (s, loc, k) for s, loc, k in jobs}
            for f in as_completed(fut):
                s, loc, k = fut[f]
                try:
                    r = f.result(); reg = main_region(s2lib.location(loc)); st = r['regions'].get(reg, {})
                    print(s, loc, k, st.get('status'), st.get('cov'), st.get('clear'), r.get('counts', {}).get(reg, {}).get('n150', len(r.get('blobs', []))), flush=True)
                except Exception as e:
                    print(s, loc, k, 'ERROR', repr(e)[:300], flush=True)
    # phase 1: S2 (its SCL cache feeds the static land mask of the S1 path)
    if 's2' in sensors:
        jobs = []
        for loc in locs:
            migrate_s2_names(out, loc); migrate_s1_names(out, loc, cache)
            ds = sorted(s2lib.search_dates(s2lib.location(loc), start, end, cat)); print(loc, len(ds), 'S2 dates', flush=True); jobs += [('s2', loc, d) for d in ds]
        run(jobs)
    # phase 2: S1 (only passes whose footprint covers the main region)
    if 's1' in sensors:
        jobs = []
        for loc in locs:
            L = s2lib.location(loc); P = s1lib.search_passes(L, start, end, cat)
            orb = sorted({(e['orbit'], e['direction'], e['time'][:4] + '0') for e in P.values()})
            print(loc, len(P), 'S1 passes, orbits', orb, flush=True); jobs += [('s1', loc, k) for k in sorted(P)]
            s1lib.static_land(L, cache)   # build the static land mask once, before the workers start
        run(jobs)
    for loc in locs:
        migrate_s2_names(out, loc); migrate_s1_names(out, loc, cache)
        if 's1' in sensors:
            if a.rebuild_static or not os.path.exists(static_file(loc)):
                st = build_static(loc, out); print(loc, 'static S1 targets', None if st is None else len(st))
            if a.calibrate:
                rep = calibrate_s1(loc, out)
                print(loc, 'S1 length calibration', None if rep is None else {k: v for k, v in rep.items() if k not in ('points', 'pass_pairs')})
    if 's1' in sensors and a.calibrate: print('shared S1 length calibration [a, b, n]', calibrate_shared(out))
    for loc in locs:
        if 's2' in sensors and (a.rebuild_static or not os.path.exists(static_s2_file(loc))):
            st = build_static_s2(loc, out); print(loc, 'static S2 pair-shaped targets', None if st is None else len(st))
        if 's1' in sensors: finalize_s1(loc, out, a.states_from)
        states(loc, out, a.states_from, a.first)
        if not a.no_overview:
            for r in observations(out, loc):
                if r['sensor'] in sensors and start <= r['date'] <= end: overview(loc, r, out, cache)
    print('done', out)


if __name__ == '__main__':
    main()
