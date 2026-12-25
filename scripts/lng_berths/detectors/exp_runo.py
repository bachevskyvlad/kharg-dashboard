"""exp_runo: LNG carriers at the Russian and Norwegian export berths (Yamal LNG / Sabetta, Sakhalin-2 / Prigorodnoye,
Hammerfest, Vysotsk, Portovaya), Sentinel-1 cross-pol, as in research stream exp_runo (code/fetch.py, code/detect.py).

Pixels (fetch.py): one item per pass (relative orbit x UTC hour), the first item of the pass whose footprint (shrunk by 0.02 deg)
  contains the site; Ob Bay from PC sentinel-1-grd EW HV, read in radar geometry and put on a fixed 40 m UTM grid with the scene
  GCPs (thin-plate spline, nearest), u8 = 20*log10(DN)*3; IW sites from PC sentinel-1-rtc VH, first COG overview (20 m),
  nearest, u8 = dB*4+140; 0 = no data. A chip with <= 50 % data is dropped. Passes are capped per W-FRI week (Ob Bay 4,
  Sakhalin 7, others 2; evenly spread over the week's passes), so a week is processed once it is complete (Friday + 3 days).
Rule (detect.py): transient pixel = dB above the 20th percentile of the same relative orbit (Sabetta, Vysotsk, Portovaya: per
  ice / open-water season) by D1 = 6 dB AND above the scene's water/ice median by D2 = 10 dB. A berth holds a ship when >= 30 %
  of its footprint is transient. A pass is not valid when the control water/ice area has >= fa transient pixels or the footprint
  has no data. The percentiles, water mask, footprints and control area are frozen from the research record
  (refs/exp_runo/<tid>.npz; thresholds stored as the smallest u8 code that passes `x > S + D1`, which is exact)."""
import os, sys, time, datetime as dt, collections
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import load_config, load_ref, stac_search, sign, week_fri  # noqa: E402

STREAM = 'exp_runo'
CFG = load_config(STREAM)
T = CFG['terminals']
ALIASES = {v['site']: k for k, v in T.items()}          # research observations use the site key (sabetta, prigorodnoye, ...)
_REF = {}


def terminals():
    return list(T)


def sensors(tid):
    return [T[tid]['sensor']]


# ── grid and pixels (research common.py / fetch.py) ───────────────────────────────────────────────────────────────────────
def utm_epsg(lat, lon):
    return (32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1


def grid(tid):
    from pyproj import Transformer
    from rasterio.transform import from_origin
    c = T[tid]; lat, lon, half, res = c['lat'], c['lon'], c['half_m'], c['res_m']
    epsg = utm_epsg(lat, lon); x, y = Transformer.from_crs(4326, epsg, always_xy=True).transform(lon, lat)
    x0 = round((x - half) / res) * res; y0 = round((y + half) / res) * res; n = int(round(2 * half / res))
    return f'EPSG:{epsg}', from_origin(x0, y0, res, res), n, n


def read_gcp(href, crs, Tr, w, h):
    import rasterio
    from rasterio.transform import GCPTransformer
    from rasterio.windows import Window
    from pyproj import Transformer
    err = None
    for k in range(4):
        try:
            with rasterio.open(sign(href)) as D:
                gc, gcrs = D.gcps
                xs = Tr.c + (np.arange(w) + .5) * Tr.a; ys = Tr.f + (np.arange(h) + .5) * Tr.e; X, Y = np.meshgrid(xs, ys)
                lon, lat = Transformer.from_crs(crs, gcrs, always_xy=True).transform(X.ravel(), Y.ravel())
                r, c = GCPTransformer(gc, tps=True).rowcol(lon, lat, op=lambda v: v)
                r = np.asarray(r).reshape(h, w); c = np.asarray(c).reshape(h, w)
                r0, c0 = int(np.floor(r.min())) - 1, int(np.floor(c.min())) - 1
                r1, c1 = int(np.ceil(r.max())) + 2, int(np.ceil(c.max())) + 2
                if r1 < 0 or c1 < 0 or r0 > D.height or c0 > D.width:
                    return None
                a = D.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), boundless=True, fill_value=0).astype(np.float32)
            out = a[np.clip(np.round(r - r0).astype(int), 0, a.shape[0] - 1), np.clip(np.round(c - c0).astype(int), 0, a.shape[1] - 1)]
            out[out <= 0] = np.nan
            return out
        except Exception as e:
            err = e; time.sleep(3 * k + 2)
    raise RuntimeError(str(err)[:200])


def read_ovr(href, crs, Tr, w, h):
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    err = None
    for k in range(4):
        try:
            with rasterio.open(sign(href), overview_level=0) as D:
                with WarpedVRT(D, crs=crs, transform=Tr, width=w, height=h, nodata=0, src_nodata=0, resampling=Resampling.nearest) as V:
                    a = V.read(1).astype(np.float32)
            a[~np.isfinite(a) | (a <= 0)] = np.nan
            return a
        except Exception as e:
            err = e; time.sleep(3 * k + 2)
    raise RuntimeError(str(err)[:200])


def enc(a, grd):
    if a is None:
        return None
    with np.errstate(divide='ignore', invalid='ignore'):
        v = 20 * np.log10(a) * 3 if grd else 10 * np.log10(a) * 4 + 140
    return np.where(np.isfinite(v), np.clip(np.round(v), 1, 255), 0).astype(np.uint8)


def decode(u, grd):
    x = u.astype(np.float32); x[u == 0] = np.nan
    return x / 3 if grd else (x - 140) / 4


# ── catalogue ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _fri(d):
    return d + dt.timedelta(days=(4 - d.weekday()) % 7)


def search(tid, sensor, start, end):
    """Passes of complete W-FRI weeks (Friday + 3 days <= end) overlapping [start, end], capped per week like the research."""
    from shapely.geometry import shape, Point
    c = T[tid]; grd = c['collection'] == 'sentinel-1-grd'
    s0, e0 = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    q0 = s0 - dt.timedelta(days=(s0.weekday() - 5) % 7)            # Saturday that opens the week of `start`
    items = stac_search(c['collection'], c['anchor']['lon'], c['anchor']['lat'], q0.isoformat(), e0.isoformat())
    if grd:
        items = [i for i in items if i['properties'].get('sar:instrument_mode') == c['mode']]
    passes = collections.defaultdict(list)
    for i in items:
        passes[(i['properties']['datetime'][:13], str(i['properties'].get('sat:relative_orbit')))].append(i)
    P = Point(c['lon'], c['lat']); sel = []
    for key, its in sorted(passes.items()):
        its = [i for i in its if shape(i['geometry']).buffer(-0.02).contains(P)]
        if its:
            sel.append((key, its[0]))
    byw = collections.defaultdict(list)
    for key, it in sel:
        byw[_fri(dt.date.fromisoformat(key[0][:10]))].append((key, it))
    out = []
    for w, L in sorted(byw.items()):
        if w + dt.timedelta(days=3) > e0:
            continue                                                  # week not complete yet: the cap needs all its passes
        if len(L) > c['cap_per_week']:
            idx = np.round(np.linspace(0, len(L) - 1, c['cap_per_week'])).astype(int); L = [L[j] for j in idx]
        for key, it in L:
            d = it['properties']['datetime'][:19]
            if start <= d[:10] <= end:
                out.append({'datetime': d + 'Z', 'orbit': key[1], 'items': [it]})
    return out


def fetch(tid, sensor, group):
    c = T[tid]; grd = c['collection'] == 'sentinel-1-grd'; it = group['items'][0]
    pol = next((p for p in c['pols'] if p in it['assets']), None)
    if pol != c['pols'][0]:
        return None                       # research label/statistics are for the first polarisation only (never missing 2019-2026)
    crs, Tr, w, h = grid(tid)
    a = read_gcp(it['assets'][pol]['href'], crs, Tr, w, h) if grd else read_ovr(it['assets'][pol]['href'], crs, Tr, w, h)
    u = enc(a, grd)
    if u is None or (u > 0).mean() <= .5:
        return None
    return u


# ── rule ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def ref(tid):
    if tid not in _REF:
        r = load_ref(STREAM, tid); shp = tuple(int(v) for v in r['shape'])
        unpack = lambda k: np.unpackbits(r[k])[:shp[0] * shp[1]].reshape(shp).astype(bool)
        keys = [str(k) for k in r['thr_keys']]
        _REF[tid] = dict(shape=shp, W=unpack('W'), ctrl=unpack('ctrl'), fps=[unpack(f'fp{i}') for i in range(int(r['n_fp']))],
                         pix=r['pix'].astype(np.int64), thr={k: r['thr'][j] for j, k in enumerate(keys)},
                         orbit_n={str(o): int(n) for o, n in zip(r['orbits'], r['orbit_n'])})
    return _REF[tid]


def threshold(tid, orbit, month):
    c = T[tid]; R = ref(tid)
    season = 'ice' if (c['season'] and month in c['ice_months']) else 'open'
    for k in (f'o{orbit}_{season}', f'o{orbit}_all' if R['orbit_n'].get(str(orbit), 0) >= 8 else None, 'glob'):
        if k and k in R['thr']:
            return R['thr'][k], season
    return R['thr']['glob'], season


def detect(tid, sensor, chip, group, store=None):
    from scipy import ndimage as ndi
    c = T[tid]; R = ref(tid); grd = c['collection'] == 'sentinel-1-grd'
    x = decode(chip, grd); h, w = R['shape']
    bg = np.nanmedian(x[R['W']])
    thr, season = threshold(tid, group['orbit'], int(group['datetime'][5:7]))
    cs = chip.ravel()[R['pix']]; xs = x.ravel()[R['pix']]
    with np.errstate(invalid='ignore'):
        tp = (thr > 0) & (cs >= thr) & (xs > bg + np.float32(c['D2']))
    Tm = np.zeros(h * w, bool); Tm[R['pix']] = tp; Tm = Tm.reshape(h, w)
    ctrl, fps = R['ctrl'], R['fps']
    fa = float(Tm[ctrl].mean()) if ctrl.any() else np.nan
    sh = [float(Tm[fp].mean()) if fp.any() else np.nan for fp in fps]
    nod = any(np.isnan(x[fp]).any() for fp in fps)
    valid = bool((not nod) and fa < c['fa'])
    occ = [int(s >= c['occ']) for s in sh]
    lab, n = ndi.label(Tm & ctrl); sz = ndi.sum(np.ones_like(lab), lab, range(1, n + 1)) if n else np.array([])
    return {'valid': valid, 'berths_total': len(fps), 'berths_occupied': int(sum(occ)) if valid else None,
            'berth_detail': ';'.join(f'{s:.2f}' for s in sh),
            'notes': '' if valid else ('no data on berth' if nod else 'clutter in control area'),
            'anchorage_vessels': int((sz >= c['minpx']).sum()) if valid else None,
            'season': season, 'water_bg_db': round(float(bg), 1), 'ctrl_false_alarm': round(fa, 4)}


# ── weekly (research build.py): mean over the valid passes of the W-FRI week, n = passes; empty weeks absent ──────────────
def weekly(obs):
    import pandas as pd
    O = obs.copy()
    O['terminal_id'] = O.terminal_id.map(lambda k: ALIASES.get(k, k))
    O = O[O.terminal_id.isin(T)]
    v = O.valid.astype(str).str.lower().isin(['true', '1', '1.0'])
    O = O[v & O.berths_occupied.notna()].copy()
    O['week'] = week_fri(O.datetime_utc)
    g = O.groupby(['terminal_id', 'week']).berths_occupied.agg(['mean', 'size']).reset_index()
    return pd.DataFrame({'week': g.week, 'terminal_id': g.terminal_id, 'berths_occupied_mean': g['mean'].astype(float).round(4),
                         'valid_passes': g['size'].astype(int)})
