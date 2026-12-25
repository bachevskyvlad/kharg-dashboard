"""imp_eus: LNG carriers at southern-European and Turkish import berths (research stream research/lng_price/streams/imp_eus).

Pixels (research fetch.py): Planetary Computer sentinel-2-l2a B08 (scene cloud <= 30 %, one group per date) and sentinel-1-rtc
VH (one group per hour and relative orbit), read at 20 m into the site window (decimated read with average resampling on the
same UTM zone, else a warped VRT), up to 3 items per group, the item with the best coverage kept, < 60 % coverage = no data.
uint8 encoding: S2 round((DN - offset) / 20) (offset 1000 from processing baseline 04.00), S1 round((dB + 35) * 5); 0 = no data.

Decision (research stack.py / score.py, everything history-derived frozen in refs/imp_eus/<terminal>.npz):
  S2  scene valid when < 5 % no data and the frozen open water is dark and uniform (median < 900, p90 - p10 < 700);
      ship pixel = brighter than water median + max(700, spread) and 600 above the frozen 25th-percentile reference, on
      pixels whose reference is < 900. Jetty berth occupied when >= 35 % of the frozen footprint is ship.
      FSRU sites (kind 'count'): bright pixels (same threshold, no reference) counted in a disk; occupied when count >= thr_s2.
  S1  (only barcelona, cartagena, sagunto, sines, adriatic) pass valid when >= 95 % of the window has data, its relative orbit
      was calibrated (>= 8 valid research passes) and the frozen open water is darker than -19 dB (median);
      ship pixel = above -17 dB and 5 dB above the frozen per-orbit 25th percentile (reference < -20 dB); occupied >= 35 %.
  A pass is valid when every berth of the terminal was readable."""
import os, json, collections
import numpy as np, pandas as pd

import common as C

STREAM = 'imp_eus'
CFG = C.load_config(STREAM)
P = CFG['params']; OCC = CFG['occ']; RES = CFG['res_m']
_REF = {}


def terminals():
    return sorted(CFG['terminals'])


def sensors(tid):
    return list(CFG['terminals'][tid]['sensors'])


def ref(tid):
    if tid not in _REF:
        _REF[tid] = C.load_ref(STREAM, tid)
    return _REF[tid]


# ── catalogue ────────────────────────────────────────────────────────────────
def search(tid, sensor, start, end):
    T = CFG['terminals'][tid]; lon, lat = T['site_point_lonlat']; ep = T['grid']['epsg']
    if sensor == 's1':
        F = C.stac_search('sentinel-1-rtc', lon, lat, start, end)
        g = collections.defaultdict(list)
        for i in F:
            g[(i['properties']['datetime'][:13], i['properties']['sat:relative_orbit'])].append(i)
        out = []
        for k, v in g.items():
            v = [i for i in v if 'vh' in i['assets']]
            if not v:
                continue
            dt = min(i['properties']['datetime'] for i in v)
            out.append({'datetime': dt[:19] + 'Z', 'orbit': str(k[1]), 'items': v})
    else:
        F = C.stac_search('sentinel-2-l2a', lon, lat, start, end, query=CFG['s2_query'])
        g = collections.defaultdict(list)
        for i in F:
            g[i['properties']['datetime'][:10]].append(i)
        out = []
        for d, v in g.items():
            # research order: items on the site's UTM zone first (research read 'proj:epsg'; PC now serves 'proj:code', so in
            # the research run this key was the same for every item), then the smallest no-data share
            v = sorted(v, key=lambda i: (i['properties'].get('proj:epsg') != ep, i['properties'].get('s2:nodata_pixel_percentage') or 0))
            v = [i for i in v if 'B08' in i['assets']]
            if not v:
                continue
            out.append({'datetime': v[0]['properties']['datetime'][:19] + 'Z', 'orbit': str(v[0]['properties'].get('sat:relative_orbit')),
                        'items': v})
    out.sort(key=lambda p: p['datetime'])
    return out


# ── pixels ───────────────────────────────────────────────────────────────────
def _grid(tid):
    G = CFG['terminals'][tid]['grid']
    return G['x0'], G['y0'], G['n'], G['epsg']


def read20(href, tid):
    """Research fetch.read20: window of the site grid at 20 m (decimated read on the same CRS, else warped)."""
    import rasterio
    from rasterio.windows import Window
    from rasterio.enums import Resampling
    x0, y0, n, ep = _grid(tid)
    with rasterio.open(href) as D:
        if D.crs.to_epsg() == ep:
            T = D.transform; c, r = (x0 - T.c) / T.a, (T.f - y0) / -T.e; f = RES / T.a
            c0, r0 = max(0, c), max(0, r); c1, r1 = min(D.width, c + n * f), min(D.height, r + n * f)
            out = np.zeros((n, n), np.float32)
            if c1 <= c0 or r1 <= r0: return out
            oc0, or0 = int(round((c0 - c) / f)), int(round((r0 - r) / f)); oc1, or1 = int(round((c1 - c) / f)), int(round((r1 - r) / f))
            if oc1 <= oc0 or or1 <= or0: return out
            a = D.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), out_shape=(or1 - or0, oc1 - oc0), resampling=Resampling.average)
            out[or0:or1, oc0:oc1] = a; return out
        from rasterio.vrt import WarpedVRT
        from rasterio.transform import from_origin
        with WarpedVRT(D, crs=f'EPSG:{ep}', transform=from_origin(x0, y0, RES, RES), width=n, height=n, resampling=Resampling.average,
                       src_nodata=0, nodata=0) as V:
            return V.read(1).astype(np.float32)


def fetch(tid, sensor, group):
    import time
    best = None
    for k, it in enumerate(group['items'][:CFG['max_items']]):
        href = it['assets']['vh' if sensor == 's1' else 'B08']['href']
        a = None
        for t in range(4):
            try:
                a = read20(C.sign(href), tid); break
            except Exception:
                time.sleep(3 * (t + 1))
        if a is None:
            continue
        v = (a > 0).mean()
        if sensor == 's1':
            u = np.where(a > 0, np.clip(np.round((10 * np.log10(np.maximum(a, 1e-6)) + 35) * 5), 1, 255), 0)
        else:
            base = float(it['properties'].get('s2:processing_baseline', '0') or 0)
            off = 1000 if base >= 4 else 0
            u = np.where(a > 0, np.clip(np.round((a - off) / 20), 1, 255), 0)
        if best is None or v > best[0]:
            best = (v, u.astype(np.uint8), it['id'])
        if v > CFG['coverage_stop']:
            break
    if best is None or best[0] < CFG['coverage_min']:
        return None
    group['used_item'] = best[2]
    return best[1]


# ── decision ─────────────────────────────────────────────────────────────────
def _unpack(bits, shape):
    return np.unpackbits(bits)[:int(shape[0]) * int(shape[1])].reshape(int(shape[0]), int(shape[1])).astype(bool)


def _s2(tid, A, R):
    T = CFG['terminals'][tid]
    X = A.astype(np.float32) * 20; nod = A == 0
    water = _unpack(R['s2_water'], R['s2_shape'])
    ok = bool(nod.mean() < .05)
    W = X[water]; lo, med, hi = np.percentile(W, [10, 50, 90])
    ok = ok and bool((med < 900) & (hi - lo < 700))
    thr = med + np.maximum(P['s2_min'], hi - lo)
    flat = X.ravel(); occ, sc = [], []
    for j, b in enumerate(T['berths']):
        if b.get('kind') == 'count':
            wb = _unpack(R['s2_water_b'], R['s2_shape'])
            if wb.sum() < 50:
                s = 0.0
            else:
                lo2, med2, hi2 = np.percentile(X[wb], [10, 50, 90]); thr2 = med2 + np.maximum(P['s2_min'], hi2 - lo2)
                yy, xx = np.mgrid[:X.shape[0], :X.shape[1]]
                Mk = (yy - b['xy'][1]) ** 2 + (xx - b['xy'][0]) ** 2 <= b['r'] ** 2
                Bm = (X > thr2) & ok
                s = Bm[Mk].sum() / b.get('thr_s2', 60) * OCC
        else:
            idx = R[f's2_fp_{j}']; p25 = R[f's2_p25_{j}']; x = flat[idx]
            F = (x > thr) & (x > p25 + P['s2_rel']) & (p25 < 900) & ok
            s = F.mean()
        sc.append(float(s)); occ.append(int(s >= OCC) if ok else None)
    return occ, sc, ok


def _s1(tid, A, R, orbit):
    T = CFG['terminals'][tid]
    if int(orbit) not in T['s1_orbits']:
        return [None] * len(T['berths']), [], False, 'orbit not calibrated in research'
    D = np.where(A > 0, A / 5. - 35, np.nan).astype(np.float32)
    ok = bool((A > 0).mean() >= .95)
    water = _unpack(R['s1_water'], R['s1_shape'])
    if water.sum() > 50:
        wm = np.nanmedian(D[water]); ok = ok and bool(wm < -19)
    flat = D.ravel(); occ, sc = [], []
    for j, b in enumerate(T['berths']):
        idx = R[f's1_fp_{orbit}_{j}']; p25 = R[f's1_p25_{orbit}_{j}']; x = flat[idx]
        F = (x > P['s1_abs']) & (x > p25 + P['s1_rel']) & (p25 < -20) & ok
        s = F.mean(); sc.append(float(s)); occ.append(int(s >= OCC) if ok else None)
    return occ, sc, ok, ''


def detect(tid, sensor, chip, group, store):
    R = ref(tid); T = CFG['terminals'][tid]
    note = ''
    if chip is None:
        occ, sc, ok, note = [None] * len(T['berths']), [], False, 'no data'
    elif sensor == 's2':
        occ, sc, ok = _s2(tid, chip, R)
    else:
        occ, sc, ok, note = _s1(tid, chip, R, group.get('orbit'))
    valid = all(o is not None for o in occ)
    if not valid and not note:
        note = 'berth not readable (cloud/haze, swath edge, rough water)'
    return {'valid': bool(valid), 'berths_total': len(T['berths']), 'berths_occupied': int(sum(occ)) if valid else None,
            'berth_detail': ''.join('.' if o is None else str(o) for o in occ),
            'notes': (note + ' ' if note else '') + 'scores ' + ','.join(f'{s:.3f}' for s in sc)}


# ── weekly (research build.weekly) ───────────────────────────────────────────
def weekly(obs):
    O = obs[obs.terminal_id.isin(CFG['terminals'])].copy()
    if O.empty:
        return pd.DataFrame(columns=['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes'])
    O['valid'] = O.valid.astype(str).str.lower().isin(['true', '1', '1.0'])
    O['week'] = C.week_fri(O.datetime_utc)
    end = pd.Timestamp(O.week.max())
    V = O[O.valid]
    W = V.groupby(['terminal_id', 'week']).agg(value=('berths_occupied', 'mean'), n_obs=('berths_occupied', 'size')).reset_index()
    rows = []
    for t, g in W.groupby('terminal_id'):
        isf = pd.Timestamp(CFG['terminals'][t]['in_service_from'])
        wk = pd.date_range(max(pd.Timestamp('2019-01-04'), isf + pd.Timedelta(days=(4 - isf.weekday()) % 7)), end, freq='W-FRI')
        g = g.set_index(pd.to_datetime(g.week)).reindex(wk)
        for w, r in g.iterrows():
            rows.append((w.strftime('%Y-%m-%d'), t, np.nan if pd.isna(r.value) else round(float(r.value), 3),
                         0 if pd.isna(r.n_obs) else int(r.n_obs)))
    return pd.DataFrame(rows, columns=['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes'])
