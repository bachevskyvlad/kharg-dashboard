"""exp_meap: LNG export berths of the Middle East and Asia-Pacific (research/lng_price/streams/exp_meap).

Ras Laffan  not measured here: rows are converted pass by pass from site/data/lng_qatar.json (production qatar step),
            exactly as the stream's qatar_convert.py did.
S1          sentinel-1-rtc VV, one chip per (date, relative orbit) on the site's fixed 10 m UTM grid (nearest; read through
            the PC data API crop endpoint, pixel-identical to the research WarpedVRT read, which is the fallback),
            uint8 = round((dB + 40) * 4), 0 = no data; slices of the same pass fill each other's gaps (stop at 98 % filled),
            a pass under 50 % filled is skipped. Transient pixel = VV > -8 dB and > 5 dB above the frozen per-orbit
            10th percentile, only where that percentile is water (< -14 dB). Share s of the berth footprint that is
            transient: ship if s >= 0.40, empty if s <= 0.15, else not readable; not readable when the orbit has no frozen
            background (< 12 research passes), > 5 % of the footprint has no data, or the open-water ring median > -11 dB.
            A berth built later reads 'x' before its start date.
S2          the earlier study's B08 method (lng_data/code/berths.py) that the stream used for S2 from Dec 2023: the item
            window +-half_m around the prior site centre on the tile's own 10 m grid, DN/20 (offset removed), best of up
            to 3 items of the date by coverage. Ship if > half of the footprint is brighter than ring median + max(18,
            p90 - p10); not readable when ring median >= 110, spread >= 32, >= 20 % of the jetty pixels have no data, or
            0.35 < s < 0.6. Pass time = date + 10:30 local solar time (the stream's convention).
Weekly      sum over a terminal's berths of the mean 1/0 over the readable passes of the week (S1 + S2 + Ras Laffan
            conversion); empty when a berth in service had no readable pass (build.py)."""
import os, json, threading, collections, datetime as dt
import numpy as np, pandas as pd
from common import stac_search, sign, load_config, load_ref, crop_bytes, read_tif, ROOT

STREAM = 'exp_meap'
_CFG = None
_REF = {}
_CHIPS = collections.OrderedDict()
_LOCK = threading.Lock()


def cfg():
    global _CFG
    if _CFG is None:
        _CFG = load_config(STREAM)
    return _CFG


def ref(tid):
    if tid not in _REF:
        _REF[tid] = load_ref(STREAM, tid)
    return _REF[tid]


def terminals():
    return list(cfg()['terminals'])


def sensors(tid):
    return list(cfg()['terminals'][tid]['sensors'])


# ───────────────────────────────────────────────────────────────── search
def _qatar_passes():
    with open(os.path.join(ROOT, cfg()['raslaffan']['source'])) as f:
        return json.load(f)['passes']


_SEARCH = {}


def _stac(collection, lon, lat, start, end, query=None):
    """STAC search, memoised within a run (several terminals share one site window)."""
    k = (collection, lon, lat, start, end, json.dumps(query, sort_keys=True))
    with _LOCK:
        if k in _SEARCH:
            return _SEARCH[k]
    F = stac_search(collection, lon, lat, start, end, query=query)
    with _LOCK:
        _SEARCH[k] = F
    return F


def search(tid, sensor, start, end):
    T = cfg()['terminals'][tid]
    if T.get('source') == 'lng_qatar':
        out = []
        for p in _qatar_passes():
            if start <= p[0] <= end and p[2] == sensor:
                out.append(dict(datetime=f'{p[0]}T{p[1]}:00Z', orbit=None, items=[], qatar=p))
        return out
    if sensor == 's1':
        G = cfg()['s1_sites'][T['site']]
        F = _stac('sentinel-1-rtc', G['lon'], G['lat'], start, end)
        g = collections.defaultdict(list)
        for i in F:
            if 'vv' in i['assets']:
                g[(i['properties']['datetime'][:10], str(i['properties'].get('sat:relative_orbit')))].append(i)
        out = []
        for (d, o), v in sorted(g.items()):
            t = pd.Timestamp(v[0]['properties']['datetime'])
            out.append(dict(datetime=t.strftime('%Y-%m-%dT%H:%M:00Z'), orbit=o, items=v))
        return out
    if sensor == 's2':
        P = cfg()['s2_sites'][T['s2_site']]
        F = _stac('sentinel-2-l2a', P['center_lon'], P['center_lat'], start, end, query={'eo:cloud_cover': {'lte': P['maxcc']}})
        g = collections.defaultdict(list)
        for i in F:
            g[i['properties']['datetime'][:10]].append(i)
        out = []
        for d, v in sorted(g.items()):
            v = sorted(v, key=lambda f: f['properties'].get('s2:nodata_pixel_percentage') or 0)
            t = pd.Timestamp(d, tz='UTC') + pd.Timedelta(hours=10.5 - P['time_lon'] / 15)
            out.append(dict(datetime=t.strftime('%Y-%m-%dT%H:%M:00Z'), orbit=None, items=v))
        return out
    raise ValueError(sensor)


# ───────────────────────────────────────────────────────────────── pixels
def _s1_window(href, G):
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    with rasterio.open(href) as D:
        with WarpedVRT(D, crs=G['crs'], transform=from_origin(G['x0'], G['y0'], 10, 10), width=G['w'], height=G['h'],
                       resampling=Resampling.nearest, nodata=0, src_nodata=D.nodata if D.nodata is not None else 0) as V:
            a = V.read(1).astype(np.float32)
    a[~np.isfinite(a)] = 0
    return a


def _retry(f, n=4):
    import time
    for k in range(n):
        try:
            return f()
        except Exception:
            if k == n - 1:
                raise
            time.sleep(3 * (k + 1))


def _s1_crop(it, G):
    """Same window through the PC data API (server-side, nearest): pixel-identical to the WarpedVRT read (checked on
    11 passes at 4 sites), ~20x less traffic."""
    epsg = int(G['crs'].split(':')[1])
    bbox = (G['x0'], G['y0'] - G['h'] * 10, G['x0'] + G['w'] * 10, G['y0'])
    a = read_tif(crop_bytes('sentinel-1-rtc', it['id'], bbox, epsg, G['w'], G['h'], assets='vv', resampling='nearest',
                            return_mask='false', nodata=0, tries=4))[0]
    a[~np.isfinite(a)] = 0
    return a


def _fetch_s1(site, group):
    G = cfg()['s1_sites'][site]; acc = None
    for it in group['items']:
        try:
            a = _s1_crop(it, G)
        except Exception:
            try:
                a = _retry(lambda: _s1_window(sign(it['assets']['vv']['href']), G))
            except Exception:
                continue
        u = np.where(a > 0, np.clip(np.round((10 * np.log10(np.maximum(a, 1e-5)) + 40) * 4), 1, 255), 0).astype(np.uint8)
        acc = u if acc is None else np.where(acc == 0, u, acc)
        if (acc > 0).mean() > .98:
            break
    if acc is None or (acc > 0).mean() < .5:
        return None
    return acc


def _s2_offset(it):
    return 1000 if float(it['properties'].get('s2:processing_baseline') or 0) >= 4 else 0


def _s2_window(it, P):
    """B08 window +-half_m around the prior centre on the item's own grid (rasterio from_bounds, rounded), as uint8 DN/20.
    Read server-side through the PC data API on exactly that pixel grid (nearest), offset removed."""
    from rasterio.warp import transform
    from rasterio.windows import from_bounds
    from rasterio.transform import Affine
    epsg = int(it['properties']['proj:epsg']) if 'proj:epsg' in it['properties'] else int(str(it['properties']['proj:code']).split(':')[1])
    b8 = it['assets']['B08']; tr = Affine(*b8['proj:transform'][:6])
    (x,), (y,) = transform('EPSG:4326', f'EPSG:{epsg}', [P['center_lon']], [P['center_lat']])
    h = P['half_m']
    w = from_bounds(x - h, y - h, x + h, y + h, tr).round_offsets().round_lengths()
    c0, r0, W, H = int(w.col_off), int(w.row_off), int(w.width), int(w.height)
    X0, Y0 = tr.c + c0 * tr.a, tr.f + r0 * tr.e
    bbox = (X0, Y0 - H * 10, X0 + W * 10, Y0)
    a = read_tif(_retry(lambda: crop_bytes('sentinel-2-l2a', it['id'], bbox, epsg, W, H, assets='B08', resampling='nearest',
                                           return_mask='false', nodata=0)))[0]
    a = np.where(np.isfinite(a), a, 0)
    off = _s2_offset(it)
    a = np.where(a > 0, np.maximum(a - off, 1), 0)   # = Earth Search v1 harmonised B08 (checked pixel for pixel): 0 only = no data
    cover = float((a > 0).mean())
    return np.clip(a // 20, 0, 255).astype(np.uint8), (epsg, X0, Y0, W, H), cover


def _fetch_s2(site, group):
    P = cfg()['s2_sites'][site]; best = None
    for it in group['items'][:3]:
        try:
            x, g, c = _s2_window(it, P)
        except Exception:
            continue
        if best is None or c > best[0]:
            best = (c, x, g, it['id'])
        if c > .995:
            break
    if best is None or best[0] < .5:
        return None
    h, w = P['stack_shape']
    x = best[1]
    if x.shape[0] < h or x.shape[1] < w:
        return None
    # the research stacked every date (also items of the neighbouring UTM zone) cropped to the common shape
    return x[:h, :w]


def fetch(tid, sensor, group):
    T = cfg()['terminals'][tid]
    if T.get('source') == 'lng_qatar':
        return np.array([255 if o is None else int(o) for o in group['qatar'][4]], np.uint8)
    site = T['site'] if sensor == 's1' else T['s2_site']
    key = (sensor, site, group['datetime'], tuple(i['id'] for i in group['items']))
    with _LOCK:
        if key in _CHIPS:
            return _CHIPS[key]
    a = _fetch_s1(site, group) if sensor == 's1' else _fetch_s2(site, group)
    with _LOCK:
        _CHIPS[key] = a
        while len(_CHIPS) > 64:
            _CHIPS.popitem(last=False)
    return a


# ───────────────────────────────────────────────────────────────── decisions
def detect_s1(tid, u, orbit, date):
    """u: uint8 chip (h, w) of the S1 site grid; returns per-berth flags (1, 0, None, 'x') and scores."""
    T = cfg()['terminals'][tid]; R = ref(tid); S = cfg()['s1_rules']
    X = u.astype(np.float32).ravel() / 4 - 40; X[u.ravel() == 0] = np.nan
    use = str(orbit) in set(str(o) for o in R['s1_use_orbits'])
    flags, ss = [], []
    for j in range(len(T['berths'])):
        fp, ring = R[f's1_fp_{j}'], R[f's1_ring_{j}']
        x = X[fp]
        if not use or fp.size < 8 or np.isnan(x).mean() > .05:
            flags.append(None); ss.append(np.nan); continue
        if ring.size > 30:
            r = X[ring]; rw = np.median(r[~np.isnan(r)]) if (~np.isnan(r)).any() else np.nan
        else:
            rw = np.nan
        if not np.isfinite(rw) or rw > S['water_max_db']:
            flags.append(None); ss.append(np.nan); continue
        frm = T['berth_from'][j]
        if frm and date < frm:
            flags.append('x'); ss.append(np.nan); continue
        k = f's1_bg_{j}_{orbit}'
        if k in R:
            bg = R[k]
            with np.errstate(invalid='ignore'):
                tr = (x > S['abs_db']) & (x - bg > S['delta_db']) & (bg < S['bg_water_db'])
            s = float(tr.mean())
        else:
            s = 0.0   # research: no background for this orbit after the berth's start -> never transient
        ss.append(round(s, 3))
        flags.append(1 if s >= S['ship'] else 0 if s <= S['empty'] else None)
    return flags, ss


def detect_s2(tid, u):
    T = cfg()['terminals'][tid]; R = ref(tid); S = cfg()['s2_rules']
    A = u.astype(np.float32).ravel(); flags, ss = [], []
    for j in range(len(T['berths'])):
        M, ring, lp = R[f's2_fp_{j}'], R[f's2_ring_{j}'], R[f's2_lp_{j}']
        W = A[ring]; base = np.median(W); sp = np.percentile(W, 90) - np.percentile(W, 10)
        thr = base + max(S['thr'], sp); s = float((A[M] > thr).mean()); zero = float((A[lp] == 0).mean()) if lp.size else np.nan
        ok = bool(base < S['base_max'] and sp < S['spread_max'] and zero < S['zero_max'] and not S['unsure'][0] < s < S['unsure'][1])
        ss.append(round(s, 3)); flags.append(int(s > .5) if ok else None)
    return flags, ss


def detect(tid, sensor, chip, group, store):
    T = cfg()['terminals'][tid]
    date = group['datetime'][:10]
    if T.get('source') == 'lng_qatar':
        flags = [None if v == 255 else int(v) for v in chip]; notes = 'production scripts/qatar/run.py (site/data/lng_qatar.json)'
    elif sensor == 's1':
        flags, ss = detect_s1(tid, chip, group['orbit'], date)
        notes = 's=' + ','.join('' if np.isnan(x) else f'{x:.2f}' for x in ss)
    else:
        flags, ss = detect_s2(tid, chip)
        notes = 'S2 B08 (lng_data/code/berths.py method); time approx; s=' + ','.join(f'{x:.2f}' for x in ss)
    rd = [f for f in flags if f in (0, 1)]
    return dict(valid=bool(rd), berths_total=len(flags), berths_occupied=(sum(rd) if rd else None),
                berth_detail=''.join('-' if f is None else str(f) for f in flags), notes=notes)


# ───────────────────────────────────────────────────────────────── weekly
def _flags(v, nb):
    if isinstance(v, str):
        s = v.strip()
        if s.replace('.', '', 1).isdigit() and set(s.split('.')[-1]) <= {'0'} and '.' in s:
            s = s.split('.')[0]
        return s.zfill(nb) if s.isdigit() else s
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ''
    return str(int(v)).zfill(nb)


def weekly(obs):
    """build.py: per terminal-week, sum over berths of the mean 1/0 over readable passes; NaN (row dropped) when a berth
    in service had no readable pass; berths reading 'x' in every pass of the week contribute 0."""
    o = obs[obs.terminal_id.isin(terminals())].copy()
    o['t'] = pd.to_datetime(o.datetime_utc, utc=True)
    o = o[o.t >= '2019-01-01']
    o = o[o.valid.astype(str).str.lower().isin(['true', '1', '1.0'])]
    o['week'] = o.t.dt.tz_convert(None).dt.to_period('W-FRI').dt.end_time.dt.strftime('%Y-%m-%d')
    o['nb'] = o.berths_total.astype(int)
    o['fl'] = [_flags(v, nb) for v, nb in zip(o.berth_detail, o.nb)]
    rows = []
    for (tid, wk), g in o.groupby(['terminal_id', 'week']):
        nb = int(g.nb.iloc[0]); fl = g.fl.values; m = []; bad = False
        for i in range(nb):
            if all(len(f) > i and f[i] == 'x' for f in fl):
                continue
            v = [int(f[i]) for f in fl if len(f) > i and f[i] in '01']
            if not v:
                bad = True; break
            m.append(np.mean(v))
        if not bad:
            rows.append((wk, tid, round(float(sum(m)), 3), int(len(g))))
    return pd.DataFrame(rows, columns=['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes'])
