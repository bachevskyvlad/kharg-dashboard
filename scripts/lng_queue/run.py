"""LNG-queue step of pipeline.yml: LNG-carrier-size ships waiting at anchor off 21 EU LNG import terminals, counted on Sentinel-1.

Port of research/lng_price/streams/r8_queues (fetch.py + detect.py + series.py). Polygons, grids, static masks and thresholds are
frozen in config.json + static_masks.npz; nothing is derived from the scenes of the run.
  1. Planetary Computer STAC (sentinel-1-rtc only, never CDSE): passes over each anchorage box from the last stored pass minus
     recheck_days (20) to today; items grouped into passes by 10-minute bucket and relative orbit, as in the research;
  2. per pass: server-side crop of VV on the frozen 10 m UTM grid (PC data API, dB floored at -8), slices mosaicked;
  3. ships = bright 8-connected components off the static mask (peak >= 0 dB, >= 6 px), apparent length from second moments after a
     3x3 opening; n_lng = 250-370 m. Pass valid if >= 95 % of the polygon has data and clutter < site median + 0.004;
  4. merge into state/obs.csv(.gz) by (site, time, orbit): history is never dropped, a re-checked pass replaces its old row;
  5. site/data/lng_queue.json: weekly means per valid pass (W-FRI), 2019-(last full year) norm, latest 14-day value.
Region totals use only valid passes and only weeks / windows where every site of the region has a valid pass; no gap filling.
Nothing is written when no pass is new or changed, so the pipeline does not commit and deploy for nothing.
Env: PC_SDK_SUBSCRIPTION_KEY (required inside GitHub Actions, optional locally: PC works anonymously), LNG_QUEUE_WORK (crop cache).
usage: python scripts/lng_queue/run.py [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--dry-run] [--workers N]"""
import os, sys, io, json, gzip, time, argparse, tempfile, threading, collections, datetime as dt
import urllib.request, urllib.parse, urllib.error
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(ROOT, 'site', 'data', 'lng_queue.json')
STATE_DIR = os.path.join(HERE, 'state'); STATE_CSV = os.path.join(STATE_DIR, 'obs.csv'); STATE_GZ = STATE_CSV + '.gz'
WORK = os.environ.get('LNG_QUEUE_WORK') or os.path.join(tempfile.gettempdir(), 'lng_queue')
CFG = json.load(open(os.path.join(HERE, 'config.json'), encoding='utf-8'))
SITES = {s['id']: s for s in CFG['sites']}
REGION_SITES = {r: [s['id'] for s in CFG['sites'] if s['region'] == r] for r in CFG['regions'] if r != 'eu'}
REGION_SITES['eu'] = [s['id'] for s in CFG['sites']]
COLS = ['site', 'time', 'orbit', 'platform', 'covp', 'clutter', 'valid', 'n_tg', 'n100', 'n200', 'n250', 'n_lng', 'item']
FL = int(round((CFG['floor_db'] + 35) * 4))                  # u8 of the -8 dB floor = 108
U_0 = int(round((CFG['ship_peak_db'] + 35) * 4))             # 0 dB = 140
LNG_LO, LNG_HI = CFG['lng_len_m']
UA = {'User-Agent': 'Mozilla/5.0 (OilRadar pipeline)'}
STAT = collections.Counter(); LOCK = threading.Lock()


def headers():
    """PC subscription key as a header (never in a URL, never printed)."""
    k = os.environ.get('PC_SDK_SUBSCRIPTION_KEY', '')
    return {**UA, 'Ocp-Apim-Subscription-Key': k} if k else dict(UA)


# ── Planetary Computer ────────────────────────────────────────────────────────
def retry(f, n=6, base=4):
    err = None
    for k in range(n):
        try: return f()
        except urllib.error.HTTPError as e:
            err = e
            if e.code in (400, 404, 422) and k >= 1: raise
            time.sleep(min(60, base * 2 ** k))
        except Exception as e:
            err = e; time.sleep(min(60, base * 2 ** k))
    raise err


def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {'Content-Type': 'application/json', **headers()})
    return retry(lambda: json.load(urllib.request.urlopen(req, timeout=120)))


def stac_s1(box, start, end):
    """all sentinel-1-rtc items intersecting the box, one search per calendar year (research lib.stac_s1)."""
    lon0, lat0, lon1, lat1 = box
    out = []; a = dt.date.fromisoformat(start); b = dt.date.fromisoformat(end)
    poly = {'type': 'Polygon', 'coordinates': [[[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]]}
    while a <= b:
        e = min(b, dt.date(a.year, 12, 31))
        body = {'collections': [CFG['collection']], 'intersects': poly, 'datetime': f'{a}T00:00:00Z/{e}T23:59:59Z', 'limit': 500}
        url = CFG['stac'] + '/search'
        while True:
            r = post(url, body); out += r['features']
            nx = [l for l in r.get('links', []) if l['rel'] == 'next']
            if not nx or not r['features']: break
            body = nx[0].get('body', body); url = nx[0]['href']
            if nx[0].get('method', 'POST') == 'GET':
                r2 = retry(lambda: json.load(urllib.request.urlopen(urllib.request.Request(url, headers=headers()), timeout=120)))
                out += r2['features']; break
        a = e + dt.timedelta(days=1)
    return out


def passes(items):
    """10-minute bucket per relative orbit (research fetch.catalogue): key YYYYmmddTHHM_<orbit>."""
    g = collections.defaultdict(list)
    for i in items:
        p = i['properties']; t = p['datetime']
        key = t[:16].replace('-', '').replace(':', '')[:-1] + f"_{p.get('sat:relative_orbit')}"
        g[key].append(dict(id=i['id'], dt=t))
    return [dict(key=k, items=sorted(v, key=lambda x: x['dt'])) for k, v in sorted(g.items())]


def crop_png(site, item_id, grid, timeout=150):
    """PNG bytes of one crop (research lib.crop_vv request), cached in WORK by site and item."""
    f = os.path.join(WORK, site, f"{item_id}_{grid['x0']:.0f}_{grid['y1']:.0f}_{grid['w']}x{grid['h']}.png")
    if os.path.exists(f): return open(f, 'rb').read()
    e = grid['crs'].split(':')[1]; r = grid['res']
    b = (grid['x0'], grid['y1'] - grid['h'] * r, grid['x0'] + grid['w'] * r, grid['y1'])
    lin = 10 ** (CFG['floor_db'] / 10)
    q = dict(collection=CFG['collection'], item=item_id, coord_crs=f'epsg:{e}', dst_crs=f'epsg:{e}', resampling='nearest',
             expression=f"where(vv_b1>{lin:.5f},10*log10(vv_b1),{CFG['floor_db']})", rescale='-35,28.75')
    url = f"{CFG['data_api_crop']}/{b[0]},{b[1]},{b[2]},{b[3]}/{grid['w']}x{grid['h']}.png?" + urllib.parse.urlencode(q)
    d = retry(lambda: urllib.request.urlopen(urllib.request.Request(url, headers=headers()), timeout=timeout).read())
    os.makedirs(os.path.dirname(f), exist_ok=True); tmp = f'{f}.{os.getpid()}.{threading.get_ident()}.tmp'
    open(tmp, 'wb').write(d); os.replace(tmp, f)
    return d


def crop_vv(site, item_id, grid, tile=2000):
    """uint8 (h, w): dB*4+140, floor value where VV <= -8 dB, 0 = no data. The data API caps one crop at 2048 px: larger grids in tiles."""
    from PIL import Image
    w, h, r = grid['w'], grid['h'], grid['res']
    if w > tile or h > tile:
        out = np.zeros((h, w), np.uint8)
        for r0 in range(0, h, tile):
            for c0 in range(0, w, tile):
                hh = min(tile, h - r0); ww = min(tile, w - c0)
                sub = dict(grid, x0=grid['x0'] + c0 * r, y1=grid['y1'] - r0 * r, w=ww, h=hh)
                out[r0:r0 + hh, c0:c0 + ww] = crop_vv(site, item_id, sub, tile)
        return out
    im = np.array(Image.open(io.BytesIO(crop_png(site, item_id, grid))))
    if im.ndim == 2: v, m = im, np.ones(im.shape, bool)
    else: v, m = im[..., 0], im[..., -1] > 0
    v = np.maximum(v.astype(np.uint8), 1); v[~m] = 0
    return v


# ── frozen geometry ───────────────────────────────────────────────────────────
_GEO = {}; _GEO_LOCK = threading.Lock()


def geo(site):
    """(polygon mask, polygon dilated 5 px, static mask) on the frozen grid; the polygon pixel count must match the research."""
    with _GEO_LOCK:
        if site in _GEO: return _GEO[site]
        from matplotlib.path import Path
        from rasterio.warp import transform
        from scipy import ndimage as ndi
        s = SITES[site]; g = s['grid']; h, w = g['h'], g['w']
        pm = np.zeros((h, w), bool)
        yy, xx = np.mgrid[0:h, 0:w]; pts = np.c_[xx.ravel() + .5, yy.ravel() + .5]
        for p in s['polygons']:
            lo, la = zip(*p)
            xs, ys = transform('EPSG:4326', g['crs'], list(lo), list(la))
            c = (np.array(xs) - g['x0']) / g['res']; r = (g['y1'] - np.array(ys)) / g['res']
            pm |= Path(np.c_[c, r]).contains_points(pts).reshape(h, w)
        if int(pm.sum()) != s['poly_px']:
            raise RuntimeError(f"{site}: polygon has {int(pm.sum())} px, frozen {s['poly_px']} (geometry library drift)")
        pmd = ndi.binary_dilation(pm, np.ones((3, 3), bool), iterations=CFG['poly_dilate_px'])
        st = np.zeros(h * w, bool); st[STATIC[site]] = True
        _GEO[site] = (pm, pmd, st.reshape(h, w))
        return _GEO[site]


STATIC = dict(np.load(os.path.join(HERE, 'static_masks.npz')))


# ── detection (research fetch.save + detect.comps) ────────────────────────────
def detect(site, acc):
    """(covp, clutter, lengths) of one mosaicked pass, or None when < 5 % of the polygon has data."""
    from scipy import ndimage as ndi
    pm, pmd, st = geo(site); S3 = np.ones((3, 3), bool)
    covp = float((acc[pm] > 0).mean())
    if covp < CFG['skip_cover_below']: return None
    n_floor = int(((acc > FL) & pm).sum())
    thr = FL
    for t in CFG['sparse_thresholds_u8']:                    # rough sea: the research kept only the brightest pixels
        thr = t
        if ((acc > t) & pmd).sum() <= CFG['sparse_cap_px']: break
    img = np.where((acc > thr) & pmd, acc, 0).astype(np.uint8)
    use = pm & ~st
    if covp < .999: use &= ~((acc == 0) & pmd)
    above = (img > max(FL, thr)) & use
    b = ndi.binary_closing(above, S3) & use | above
    lab, n = ndi.label(b, S3)
    Ls = []; in_ship = 0
    for j, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None: continue
        m = lab[sl] == j; npx = int(m.sum())
        v = img[sl][m]; pk = int(v.max())
        if npx < CFG['ship_min_px'] or pk < U_0: continue
        mo = ndi.binary_opening(m, S3)
        mm = mo if mo.sum() >= 4 else m
        ys, xs = np.nonzero(mm)
        if len(ys) < 3: continue
        ev = np.linalg.eigh(np.cov(np.vstack([xs, ys])))[0]
        Ls.append(round(10 * np.sqrt(12 * max(ev[1], 0)) + 10))
        in_ship += int((v > max(FL, thr)).sum())
    npoly = int(use.sum())
    clutter = ((int(above.sum()) - in_ship) if thr <= FL else n_floor) / max(npoly, 1)
    return covp, clutter, np.array(Ls, float)


def job(arg):
    """One pass at one site -> obs row, or None (no data / not readable). One bad pass never stops the step."""
    site, p = arg; s = SITES[site]
    try:
        pm = geo(site)[0]; acc = None; used = []
        for it in p['items'][:CFG['items_per_pass_max']]:
            try: v = crop_vv(site, it['id'], s['grid'])
            except Exception as e:
                with LOCK: STAT['crop_err'] += 1
                print(f"  {site} {it['id']}: crop failed ({e!r:.120})", flush=True); continue
            used.append(it['id'])
            acc = v if acc is None else np.where(acc == 0, v, acc)
            if (acc[pm] > 0).mean() > CFG['pass_cover_stop']: break
        if acc is None:
            with LOCK: STAT['pass_err'] += 1
            return None
        r = detect(site, acc)
        if r is None:
            with LOCK: STAT['no_cover'] += 1
            return None
        covp, cl, Ls = r
        d, orb = p['key'].split('_')
        cl = round(cl, 5)
        with LOCK: STAT['ok'] += 1
        return dict(site=site, time=f'{d[:4]}-{d[4:6]}-{d[6:8]}T{d[9:11]}:{d[11:12]}0', orbit=int(orb), platform=used[0][:3],
                    covp=round(covp, 3), clutter=cl, valid=int(covp >= CFG['valid_cover_min'] and cl < s['clutter_median'] + CFG['clutter_add']),
                    n_tg=len(Ls), n100=int((Ls >= 100).sum()), n200=int((Ls >= 200).sum()), n250=int((Ls >= 250).sum()),
                    n_lng=int(((Ls >= LNG_LO) & (Ls <= LNG_HI)).sum()), item=used[0])
    except Exception as e:
        with LOCK: STAT['pass_err'] += 1
        print(f"  {site} {p['key']}: skipped ({e!r:.200})", flush=True); return None


# ── state ─────────────────────────────────────────────────────────────────────
def load_state():
    f = STATE_GZ if os.path.exists(STATE_GZ) else STATE_CSV
    if not os.path.exists(f): sys.exit('FATAL: no state (scripts/lng_queue/state/obs.csv[.gz]); it is seeded from the research, see README')
    return pd.read_csv(f, dtype={'time': str, 'item': str, 'platform': str})[COLS]


def state_text(O):
    O = O[COLS].sort_values(['time', 'site', 'orbit']).reset_index(drop=True)
    return O.to_csv(index=False)


def save_state(txt):
    """gzip when the csv passes 3 MB (it did at the seed: 26k rows)."""
    os.makedirs(STATE_DIR, exist_ok=True)
    if len(txt) > 3e6:
        tmp = STATE_GZ + '.tmp'
        with gzip.GzipFile(tmp, 'wb', mtime=0) as g: g.write(txt.encode())
        os.replace(tmp, STATE_GZ)
        if os.path.exists(STATE_CSV): os.remove(STATE_CSV)
    else:
        tmp = STATE_CSV + '.tmp'; open(tmp, 'w').write(txt); os.replace(tmp, STATE_CSV)
        if os.path.exists(STATE_GZ): os.remove(STATE_GZ)


def merge(old, new):
    """new rows replace old rows of the same (site, time, orbit); nothing is dropped."""
    if not len(new): return old.copy()
    N = pd.DataFrame(new)[COLS]
    k = lambda D: D.site + '|' + D.time + '|' + D.orbit.astype(str)
    return pd.concat([old[~k(old).isin(set(k(N)))], N], ignore_index=True)


# ── outputs ───────────────────────────────────────────────────────────────────
def fri(d):
    """Friday that ends the week (Sat..Fri) of each date."""
    if isinstance(d, pd.Series):
        d = pd.to_datetime(d).dt.normalize(); return d + pd.to_timedelta((4 - d.dt.weekday) % 7, unit='D')
    d = pd.Timestamp(d).normalize(); return d + pd.Timedelta(days=(4 - d.weekday()) % 7)


def rnd(x, k=2):
    return None if x is None or not np.isfinite(x) else round(float(x), k)


def build(O):
    V = O[O.valid == 1].copy(); V['t'] = pd.to_datetime(V.time); V['day'] = V.t.dt.normalize()
    # weekly: per site mean n_lng over its valid passes in the week; region = sum, only when every site of the region has one
    V['wk'] = fri(V.day)
    W = V.groupby(['wk', 'site']).n_lng.mean().unstack()
    weeks = pd.date_range(fri(pd.Timestamp('2019-01-01')), W.index.max(), freq='7D')
    W = W.reindex(weeks)
    reg = {r: W.reindex(columns=ss).sum(axis=1, min_count=len(ss)) for r, ss in REGION_SITES.items()}
    weekly = {'weeks': [d.strftime('%Y-%m-%d') for d in weeks]}
    for r in CFG['regions']: weekly[r] = [rnd(x) for x in reg[r].values]
    # norm: ISO week of the Friday, ISO years 2019..last full year
    last_pass = V.t.max()
    last_full = (last_pass + pd.Timedelta(days=1)).year - 1
    iso = weeks.isocalendar()
    E = pd.DataFrame({'y': iso.year.values, 'woy': iso.week.values, 'eu': reg['eu'].values})
    E = E[(E.y >= 2019) & (E.y <= last_full)].dropna()
    g = E.groupby('woy').eu
    woys = list(range(1, 54))
    mean, mn, mx = (g.mean().reindex(woys), g.min().reindex(woys), g.max().reindex(woys))
    norm = {'week_of_year': woys, 'eu_mean': [rnd(x) for x in mean], 'eu_min': [rnd(x) for x in mn], 'eu_max': [rnd(x) for x in mx]}
    # rolling: per site mean n_lng over its valid passes in the RW days ending each Friday; region = sum, only when every site of the
    # region has a valid pass in the window; windows that start before the record (2019-01-01) are null. No filling, no carry-forward.
    RW = CFG['rolling_days']; rec0 = pd.Timestamp('2019-01-01')
    days = pd.date_range(weeks[0] - pd.Timedelta(days=RW - 1), weeks[-1])
    ds = V.groupby(['day', 'site']).n_lng.agg(['sum', 'count'])
    ssum = ds['sum'].unstack().reindex(index=days, columns=list(SITES)).fillna(0).rolling(RW, min_periods=1).sum()
    scnt = ds['count'].unstack().reindex(index=days, columns=list(SITES)).fillna(0).rolling(RW, min_periods=1).sum()
    RM = (ssum / scnt).where(scnt > 0).reindex(weeks)
    RM[weeks - pd.Timedelta(days=RW - 1) < rec0] = np.nan
    rreg = {r: RM[ss].sum(axis=1, min_count=len(ss)) for r, ss in REGION_SITES.items()}
    rolling = {'window_days': RW, 'weeks': weekly['weeks']}
    for r in CFG['regions']: rolling[r] = [rnd(x) for x in rreg[r].values]
    rolling['rule'] = (f"For each Friday, each site's mean count over its valid passes in the {RW} days ending that Friday; a region is the "
                       f"sum of its sites' means, shown only when every site of the region had at least one valid pass in those {RW} "
                       "days, otherwise empty. No interpolation, no values carried forward. Windows that start before 1 Jan 2019 "
                       "(start of the record) are empty.")
    RE = pd.DataFrame({'y': iso.year.values, 'woy': iso.week.values, 'eu': rreg['eu'].values})
    RE = RE[(RE.y >= 2019) & (RE.y <= last_full)].dropna()
    rolling_norm = {'week_of_year': woys, 'eu_mean': [rnd(x) for x in RE.groupby('woy').eu.mean().reindex(woys)], 'years': f'2019–{last_full}'}
    # latest (research series.daily): newest day D with a valid pass at every site in [D-13, D]; per site the mean of its daily means
    # (passes of one day averaged first) over those 14 days; EU = sum. The research stamps this value D+2 (publication lag).
    win = CFG['window_days']; latest = None
    for D in pd.date_range(last_pass.normalize() - pd.Timedelta(days=60), last_pass.normalize())[::-1]:
        X = V[(V.day >= D - pd.Timedelta(days=win - 1)) & (V.day <= D)]
        if X.site.nunique() < len(SITES): continue
        site_val = X.groupby(['site', 'day']).n_lng.mean().groupby('site').mean()
        by = [{'id': s, 'n_lng': rnd(site_val[s]), 'pass_utc': X[X.site == s].t.max().strftime('%Y-%m-%dT%H:%MZ')} for s in SITES]
        days = pd.date_range(D - pd.Timedelta(days=win - 1), D)
        nm = [mean.get(int(w)) for w in fri(pd.Series(days)).dt.isocalendar().week]
        latest = {'date': D.strftime('%Y-%m-%d'), 'eu': rnd(site_val.sum()),
                  'eu_norm': rnd(np.mean(nm)) if all(x is not None and np.isfinite(x) for x in nm) else None, 'by_site': by}
        break
    if latest is None: sys.exit('FATAL: no 14-day window with a valid pass at every site in the last 60 days')
    sites = [{k: s[k] for k in ('id', 'name', 'region', 'country', 'lat', 'lon', 'source_url')} for s in CFG['sites']]
    method = ("On every Sentinel-1 radar pass (about every 2–4 days per site; 5–12 days in 2022–2024 after Sentinel-1B failed) we count "
              "ships of LNG-carrier size, 250–370 m long on the radar image, at anchor inside 21 official or charted waiting areas off "
              "17 EU and UK LNG import terminals. Fixed bright objects (buoys, platforms, coast) are masked once, and a pass counts only "
              "when it covers at least 95% of the waiting area and the sea is calm enough to see ships. Weekly values are the mean count "
              "per valid pass in each week (Saturday–Friday), summed over sites; a region gets a value only in weeks when every one of its "
              "sites had a valid pass, and gaps are left empty, never filled. The latest value averages each site's valid passes over the "
              f"14 days to the date shown; the norm is the {2019}–{last_full} range for the same week of the year.")
    return {'updated': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'),
            'source': 'Copernicus Sentinel-1 radar (ESA), RTC VV 10 m via Microsoft Planetary Computer; ship counts by OilRadar',
            'method': method,
            'caveat': 'Sentinel-1 counts ships of LNG-carrier size (250–370 m), not LNG carriers as such',
            'sites': sites, 'regions': CFG['regions'], 'weekly': weekly, 'norm': norm,
            'norm_years': f'2019–{last_full}', 'latest': latest, 'validation': CFG['validation'],
            'rolling': rolling, 'rolling_norm': rolling_norm}


def main():
    ap = argparse.ArgumentParser(); today = dt.datetime.now(dt.timezone.utc).date()
    ap.add_argument('--from', dest='start', help='first pass date (default: last stored pass minus recheck_days)')
    ap.add_argument('--to', default=today.isoformat()); ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--dry-run', action='store_true', help='count and print, write nothing')
    a = ap.parse_args(); t0 = time.time()
    if os.environ.get('GITHUB_ACTIONS') == 'true' and not os.environ.get('PC_SDK_SUBSCRIPTION_KEY'):
        sys.exit('FATAL: PC_SDK_SUBSCRIPTION_KEY is empty (secret not passed to the step)')
    old = load_state()
    start = a.start or (pd.Timestamp(old.time.max()).date() - dt.timedelta(days=CFG['recheck_days'])).isoformat()
    jobs, failed = [], []
    for sid, s in SITES.items():
        try: ps = passes(stac_s1(s['search_box'], start, a.to))
        except Exception as e: failed.append(sid); print(f'{sid}: search failed ({e!r:.200})', flush=True); continue
        jobs += [(sid, p) for p in ps]
    print(f'{len(jobs)} site-passes {start}..{a.to} over {len(SITES) - len(failed)} sites ({time.time() - t0:.0f} s)', flush=True)
    if len(failed) == len(SITES): sys.exit('FATAL: every STAC search failed, nothing written')
    with ThreadPoolExecutor(a.workers) as ex: res = list(ex.map(job, jobs))
    new = [r for r in res if r]
    print(f'read {len(new)} of {len(jobs)}: {dict(STAT)} ({time.time() - t0:.0f} s)', flush=True)
    if jobs and not new: sys.exit('FATAL: no pass could be read, nothing written')
    O = merge(old, new)
    txt_old, txt_new = state_text(old), state_text(O)
    if new:
        N = pd.DataFrame(new)
        k = lambda D: D.site + '|' + D.time + '|' + D.orbit.astype(str)
        known = old.set_index(k(old)); fresh = N[~k(N).isin(known.index)]
        print(f'{len(fresh)} new site-passes, {len(N) - len(fresh)} re-checked; newest {N.time.max()}', flush=True)
        for r in fresh.sort_values('time').tail(30).itertuples():
            print(f'  {r.time} {r.site:12s} valid={r.valid} n_lng={r.n_lng} covp={r.covp} clutter={r.clutter}')
    out = build(O)
    L = out['latest']
    print(f"latest {L['date']}: EU {L['eu']} LNG-size ships (norm {L['eu_norm']}, {out['norm_years']}); "
          + ' '.join(f"{b['id']}={b['n_lng']}" for b in L['by_site']))
    print('last weeks', list(zip(out['weekly']['weeks'][-4:], out['weekly']['eu'][-4:])))
    prev = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
    same_json = {k: v for k, v in prev.items() if k != 'updated'} == json.loads(json.dumps({k: v for k, v in out.items() if k != 'updated'}))
    if txt_new == txt_old and same_json:
        print(f'nothing new, files not touched ({time.time() - t0:.0f} s)'); return
    if a.dry_run: print('dry run: nothing written'); return
    if txt_new != txt_old: save_state(txt_new)
    tmp = OUT + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(out, f, separators=(',', ':'), ensure_ascii=False)
    os.replace(tmp, OUT)
    print(f'{OUT}: {len(O)} site-passes, {len(out["weekly"]["weeks"])} weeks ({time.time() - t0:.0f} s)')


if __name__ == '__main__':
    main()
