"""imp_sam: LNG carriers at import berths of India, Pakistan, Bangladesh, Kuwait, Egypt (research stream imp_sam).

Reproduces research/lng_price/streams/imp_sam/code/{fetch,score,weekly}.py:
  grid    fixed 10 m UTM window per terminal (frozen in config/imp_sam.json)
  pixels  signed COG reads onto the grid (rasterio WarpedVRT, bilinear).
          S2 B08: up to 3 items of the date (sorted by nodata %), the best-covered one (>= 0.6) kept,
                  u8 = clip((DN - offset) / 20, 1, 255) (truncated), offset 1000 from baseline 04.00.
          S1 RTC VV (+VH at Dahej): slices of one (date, orbit) merged until >= 95 % filled (>= 60 % needed),
                  u8 = clip((10 log10(lin) + 35) * 4, 1, 255) (truncated), 0 = no data.
  rule    footprint berths: share of the frozen footprint brighter than the local water ring
          (S2: ring median + max(360 DN, p90 - p10); S1: max(ring median + 9 dB, -14 dB)).
          S2 ship >= 0.38, unsure 0.22-0.38; not readable when the ring is not water-like (median > typical + 700 DN or
          spread > 900 DN) or the pier next to the berth does not stand out by 400 DN (haze).
          S1 ship >= 0.5, unsure 0.25-0.5; not readable when the ring median >= -11 dB; a ship call with VH share < 0.2 is dropped.
          area berths (FSRUs on turret buoys / shared jetty): bright area touching the largest blob in a disk vs the
          FSRU-alone reference = 30th percentile of the areas within 120 days (production: the past 120 days, kept in
          `store`), floored at 0.8 x the whole-period value (frozen). Ship >= 1.7x (S2) / 1.5x (S1), empty <= 1.3x.
Every history-derived mask and number (rings, typical ring median, footprints, pier masks, disks, floors) is frozen in
refs/imp_sam/<terminal>.npz by build/build_imp_sam.py from the research cache."""
import os, sys, json
import numpy as np
from scipy import ndimage as ndi

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as C

STREAM = 'imp_sam'
CFG = C.load_config(STREAM)
ONE_SIDED = True          # production: rolling references use the past only (validation may switch to centred windows)
_REF = {}


def terminals():
    return list(CFG['terminals'])


def sensors(tid):
    return list(CFG['terminals'][tid]['sensors'])


def _T(tid):
    return CFG['terminals'][tid]


def ref(tid):
    if tid not in _REF:
        _REF[tid] = C.load_ref(STREAM, tid)
    return _REF[tid]


def mask(tid, key):
    r = ref(tid); n = _T(tid)['grid']['n']
    return np.unpackbits(r[key])[:n * n].reshape(n, n).astype(bool)


def ref_orbits(tid):
    return sorted({k.split('_')[1] for k in ref(tid) if k.startswith('s1_') and k.endswith('_ring')})


# ---------------------------------------------------------------------------------------------------------- search
def search(tid, sensor, start, end):
    T = _T(tid); out = []
    if sensor == 's2':
        F = C.stac_search('sentinel-2-l2a', T['lon'], T['lat'], start, end, query={'eo:cloud_cover': {'lte': T['s2_maxcc']}})
        by = {}
        for f in F:
            by.setdefault(f['properties']['datetime'][:10], []).append(f)
        for d, v in sorted(by.items()):
            v = sorted(v, key=lambda f: f['properties'].get('s2:nodata_pixel_percentage') or 0)
            out.append({'datetime': _iso(v[0]['properties']['datetime']), 'orbit': None, 'items': v})
    else:
        F = C.stac_search('sentinel-1-rtc', T['lon'], T['lat'], start, end)
        orbs = set(T.get('s1_search_orbits') or ref_orbits(tid))    # research fetch: terminals.json s1_orbits when set
        by = {}
        for f in F:
            o = str(f['properties']['sat:relative_orbit'])
            if o not in orbs:
                continue
            by.setdefault((f['properties']['datetime'][:10], o), []).append(f)
        for (d, o), v in sorted(by.items()):
            v = sorted(v, key=lambda f: f['properties']['datetime'])
            out.append({'datetime': _iso(min(f['properties']['datetime'] for f in v)), 'orbit': o, 'items': v})
    return out


def _iso(s):
    return s[:19] + 'Z'


# ---------------------------------------------------------------------------------------------------------- pixels
def _grid(tid):
    from rasterio.transform import from_origin
    g = _T(tid)['grid']
    return f"EPSG:{g['epsg']}", from_origin(g['x0'], g['y0'], 10, 10), (g['n'], g['n'])


def read_grid(href, tid, resampling='bilinear', tries=4):
    """research lib.read_grid: warp a COG onto the terminal grid; float32, NaN = no data."""
    import time, rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    crs, tr, shp = _grid(tid); err = None
    for k in range(tries):
        try:
            with rasterio.open(C.sign(href)) as D:
                nod = D.nodata if D.nodata is not None else 0
                with WarpedVRT(D, crs=crs, transform=tr, width=shp[1], height=shp[0],
                               resampling=getattr(Resampling, resampling), src_nodata=nod, nodata=nod) as V:
                    a = V.read(1).astype(np.float32)
            a[(a == nod) | ~np.isfinite(a)] = np.nan
            return a
        except Exception as e:
            err = e; time.sleep(3 * (k + 1))
    raise RuntimeError(str(err)[:200])


def fetch(tid, sensor, group):
    items = group['items']
    if sensor == 's2':
        best = None
        for f in items[:3]:
            try:
                a = read_grid(f['assets']['B08']['href'], tid)
            except Exception as e:
                print(f'  {STREAM} {tid} s2 read fail {f["id"]}: {str(e)[:80]}', flush=True); continue
            off = 1000 if float(f['properties'].get('s2:processing_baseline', 0) or 0) >= 4 else 0
            ok = np.isfinite(a) & (a > 0)
            u = np.where(ok, np.clip((a - off) / 20, 1, 255), 0).astype(np.uint8)
            c = ok.mean()
            if best is None or c > best[0]:
                best = (c, u, f)
            if c > .95:
                break
        if best is None or best[0] < .6:
            return None
        group['datetime'] = _iso(best[2]['properties']['datetime'])      # research: the datetime of the item kept
        return best[1]
    pols = _T(tid).get('s1_pols', ['vv'])
    acc = {'vv': None, 'vh': None}
    for f in items:
        for p in pols:
            if p not in f['assets']:
                continue
            try:
                a = read_grid(f['assets'][p]['href'], tid)
            except Exception as e:
                print(f'  {STREAM} {tid} s1 read fail {f["id"]} {p}: {str(e)[:80]}', flush=True); continue
            acc[p] = a if acc[p] is None else np.where(np.isfinite(acc[p]), acc[p], a)
        if acc['vv'] is not None and np.isfinite(acc['vv']).mean() > .95:
            break
    if acc['vv'] is None or np.isfinite(acc['vv']).mean() < .6:
        return None
    if acc['vh'] is None:
        acc['vh'] = np.full_like(acc['vv'], np.nan)
    enc = lambda a: np.where(np.isfinite(a) & (a > 0), np.clip((10 * np.log10(np.maximum(a, 1e-5)) + 35) * 4, 1, 255), 0).astype(np.uint8)
    return np.stack([enc(acc['vv']), enc(acc['vh'])])


# ---------------------------------------------------------------------------------------------------------- rule
def _hull_area(x, th, disk):
    m = disk & (x > th)
    lab, k = ndi.label(m)
    if k == 0:
        return 0.
    big = lab == 1 + np.argmax(ndi.sum(m, lab, range(1, k + 1)))
    keep = np.isin(lab, np.unique(lab[ndi.binary_dilation(big, iterations=2) & m]))
    return float(keep.sum())


def _days(t_ns):
    """research: (T_ - T_i).dt.days -> floor of the difference in days"""
    return np.floor_divide(t_ns, 86400 * 10 ** 9)


AREA_WIN = 120         # research: FSRU-alone reference = p30 of the finite areas within 120 days
KEEP_DAYS = 2 * AREA_WIN + 2


def _area_ref(store, key, t_ns, A_now, good_now, win=AREA_WIN):
    """30th percentile of the finite areas within `win` days (past only in production); the current pass included.
    Every pass is kept (area or NaN, readability flag) for KEEP_DAYS so that revise() can re-score it later."""
    tk, ak, gk = key + '_t', key + '_a', key + '_g'
    T = store.get(tk, np.zeros(0, np.int64)); A = store.get(ak, np.zeros(0, np.float32)); G = store.get(gk, np.zeros(0, bool))
    keep = T != t_ns
    T, A, G = T[keep], A[keep], G[keep]
    T = np.append(T, np.int64(t_ns)); A = np.append(A, np.float32(A_now)); G = np.append(G, bool(good_now))
    o = np.argsort(T, kind='stable'); T, A, G = T[o], A[o], G[o]
    d = _days(T - t_ns)
    w = (np.abs(d) <= win) & np.isfinite(A)
    if ONE_SIDED:
        w &= T <= t_ns
    r = float(np.percentile(A[w].astype(np.float64), 30)) if w.sum() >= 5 else np.nan
    if ONE_SIDED:      # prune: entries older than two windows are final and never needed again
        k2 = _days(T - T.max()) >= -KEEP_DAYS
        T, A, G = T[k2], A[k2], G[k2]
    store[tk], store[ak], store[gk] = T.astype(np.int64), A.astype(np.float32), G.astype(bool)
    return r


def _area_call(b, A_i, ref_i, floor, good_i, sensor):
    if not b.get('fsru_min'):
        ref_i = max(ref_i, floor) if ref_i == ref_i else floor
    if np.isnan(A_i):
        return None, ('cloud/glint' if sensor == 's2' else 'bright sea') if not good_i else 'nodata'
    if np.isnan(ref_i):
        return None, 'no reference'
    sc = A_i / max(ref_i, 1)
    if A_i < b.get('min_px', 60):
        return 0, 'nothing at buoy'
    if b.get('fsru_min') and ref_i < b['fsru_min']:
        return 0, 'no FSRU'
    if sc >= (1.7 if sensor == 's2' else 1.5):
        return 1, ''
    if sc <= 1.3:
        return 0, ''
    return None, 'unsure'


def berth_calls(tid, sensor, chip, group, store):
    """{berth id: (occ 0/1/None, quality)} for the berths that have a footprint on this sensor / orbit."""
    T = _T(tid); r = ref(tid); out = {}
    t_ns = int(np.datetime64(group['datetime'].rstrip('Z'), 'ns').astype(np.int64))
    if sensor == 's2':
        a = chip.astype(np.float32) * 20; a[chip == 0] = np.nan
        for b in T['berths']:
            bid = b['id']; pre = f's2_{bid}'
            if pre + '_ring' not in r:
                continue
            R = mask(tid, pre + '_ring'); w = a[R]
            if np.isnan(w).mean() > .05 or w.size < 50:
                s = None
            else:
                lo, med, hi = np.nanpercentile(w, [10, 50, 90]); s = (med, hi - lo)
            typ = float(r[pre + '_typ'])
            good = s is not None and s[0] <= typ + 700 and s[1] <= 900
            thr = s[0] + max(360, s[1]) if s is not None else np.inf
            if b.get('type') == 'area':
                disk = mask(tid, pre + '_disk')
                A = _hull_area(a, thr, disk) if good and not np.isnan(a[disk]).mean() > .02 else np.nan
                rf = _area_ref(store, pre, t_ns, A, good)
                out[bid] = _area_call(b, A, rf, float(r[pre + '_floor']), good, 's2')
                continue
            fp = mask(tid, pre + '_fp'); pier = mask(tid, pre + '_pier')
            if s is None or np.isnan(a[fp]).any():
                out[bid] = (None, 'nodata'); continue
            sc = float((a[fp] > thr).mean())
            pv = np.nanmedian(a[pier]) - s[0] if pier.any() else 9999
            if not good: out[bid] = (None, 'cloud/glint')
            elif pv < 400: out[bid] = (None, 'haze')
            elif .22 < sc < .38: out[bid] = (None, 'unsure')
            else: out[bid] = (int(sc >= .38), '')
        return out
    o = str(group['orbit'])
    V = chip[0].astype(np.float32) / 4 - 35; V[chip[0] == 0] = np.nan
    H = chip[1].astype(np.float32) / 4 - 35; H[chip[1] == 0] = np.nan
    import warnings
    for b in T['berths']:
        bid = b['id']; pre = f's1_{o}_{bid}'
        if pre + '_ring' not in r:
            continue
        R = mask(tid, pre + '_ring')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            rm = np.nanmedian(V[R]) if R.any() else np.nan
            rmh = np.nanmedian(H[R]) if R.any() else np.nan
        good = bool(rm < -11)
        thr = np.maximum(rm + 9, -14); thrh = np.maximum(rmh + 7, -22)
        if b.get('type') == 'area':
            disk = mask(tid, pre + '_disk')
            A = _hull_area(V, thr, disk) if good and not np.isnan(V[disk]).mean() > .02 else np.nan
            rf = _area_ref(store, pre, t_ns, A, good)
            out[bid] = _area_call(b, A, rf, float(r[pre + '_floor']), good, 's1')
            continue
        if pre + '_fp' not in r:
            continue
        fp = mask(tid, pre + '_fp')
        if np.isnan(V[fp]).any() or np.isnan(rm):
            out[bid] = (None, 'nodata'); continue
        sc = float((V[fp] > thr).mean()); sch = float((H[fp] > thrh).mean())
        if not good: out[bid] = (None, 'bright sea')
        elif .25 < sc < .5: out[bid] = (None, 'unsure')
        else:
            v, q = int(sc >= .5), ''
            if v == 1 and sch < .2 and np.isfinite(H[fp]).all():
                v, q = None, 'vh disagrees'
            out[bid] = (v, q)
    return out


def _row(T, calls, date):
    rows = []
    for b in T['berths']:
        if b.get('exclude') or b['id'] not in calls:
            continue
        if date < (b.get('from') or T['from']) or date >= (b.get('to') or '2099-01-01'):
            continue
        rows.append((b['id'],) + tuple(calls[b['id']]))
    if not rows:
        return None
    nb = len(rows); nr = sum(v is not None for _, v, _ in rows)
    return {'valid': bool(nr == nb), 'berths_total': nb, 'berths_occupied': int(sum(v for _, v, _ in rows)) if nr == nb else None,
            'berth_detail': ';'.join(f"{b}={'' if v is None else int(v)}" for b, v, _ in rows),
            'notes': ';'.join(sorted({q for _, _, q in rows} - {''}))}


def detect(tid, sensor, chip, group, store):
    """One pass -> row (research weekly.py: berths in service on that date; valid = every one readable).
    Returns None when no berth of the terminal is in service or has a footprint on this sensor / orbit."""
    return _row(_T(tid), berth_calls(tid, sensor, chip, group, store), group['datetime'][:10])


def revise(tid, store):
    """Optional engine hook for the area-mode terminals (Moheshkhali, Ain Sokhna; every berth area-mode).
    The research reference is centred (+-120 days); at run time only the past exists, so detect() gives a provisional call.
    revise() re-scores every pass kept in `store` (last 242 days) with the centred window over what has arrived since:
    a pass older than 120 days gets exactly the research call. Returns [{'sensor', 'orbit', 'datetime', <detect() fields>}]
    for the passes of the last 125 days (older ones are final), to overwrite the stored rows of the same terminal / sensor /
    datetime. Pixels are not needed (areas are in the store)."""
    T = _T(tid); r = ref(tid); out = []
    if not T['berths'] or any(b.get('type') != 'area' for b in T['berths'] if not b.get('exclude')):
        return out
    fams = sorted({k.rsplit('_', 2)[0] if k.startswith('s2_') else '_'.join(k.split('_')[:2]) for k in store if k.endswith('_t')})
    for fam in fams:                       # 's2' or 's1_<orbit>'
        sensor = 's2' if fam == 's2' else 's1'
        orbit = None if fam == 's2' else fam.split('_')[1]
        per = {}
        for b in T['berths']:
            key = f"{fam}_{b['id']}"
            if key + '_t' not in store:
                continue
            Tt, A, G = store[key + '_t'], store[key + '_a'].astype(np.float64), store[key + '_g']
            for i, t in enumerate(Tt):
                if _days(Tt.max() - t) > AREA_WIN + 5:
                    continue
                w = (np.abs(_days(Tt - t)) <= AREA_WIN) & np.isfinite(A)
                rf = float(np.percentile(A[w], 30)) if w.sum() >= 5 else np.nan
                per.setdefault(int(t), {})[b['id']] = _area_call(b, A[i], rf, float(r[key + '_floor']), bool(G[i]), sensor)
        for t, calls in sorted(per.items()):
            iso = str(np.datetime64(t, 'ns'))[:19] + 'Z'
            row = _row(T, calls, iso[:10])
            if row is not None:
                out.append(dict(sensor=sensor, orbit=orbit, datetime=iso, **row))
    return out


# ---------------------------------------------------------------------------------------------------------- weekly
def weekly(obs):
    """research weekly.py: mean berths occupied over the valid passes of the W-FRI week, n = valid passes (3 decimals).
    Weeks without a valid pass are left out (the research file carries them as empty rows)."""
    import pandas as pd
    O = obs[obs.terminal_id.isin(terminals())] if 'stream' not in obs else obs[(obs.stream == STREAM) & obs.terminal_id.isin(terminals())]
    V = O[O.valid.astype(str).str.lower().isin(['true', '1', '1.0'])].copy()
    V['berths_occupied'] = V.berths_occupied.astype(float)
    V['week'] = C.week_fri(V.datetime_utc)
    W = V.groupby(['week', 'terminal_id']).agg(berths_occupied_mean=('berths_occupied', 'mean'),
                                               valid_passes=('berths_occupied', 'size')).reset_index()
    W['berths_occupied_mean'] = W.berths_occupied_mean.round(3)
    return W[['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes']]
