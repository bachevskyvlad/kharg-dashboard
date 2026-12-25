"""exp_afam: LNG carriers at the loading berths of Africa, Trinidad and Peru (Bonny, Arzew, Trinidad, Idku, Soyo, Punta Europa,
Peru LNG, GTA Gimi FLNG), Sentinel-1 RTC VV at 20 m, as in research stream exp_afam (code/afam_s1_fetch.py, code/score.py).

Pixels: PC sentinel-1-rtc VV, first COG overview (20 m), nearest, onto a fixed 20 m UTM window; u8 q = (dB + 35) * 4, 0 = no data;
  slices of one pass (same relative orbit, same UTC hour) merged in item-id order; a pass with < 50 % data is dropped.
  Only the research orbits of each site; passes of one orbit thinned to >= 11 days apart (date difference), chained from the
  last stored pass (Trinidad orbit 164: every pass).
Rule: static level of a pixel = 10th percentile (np.partition, no data = -50 dB) of the passes of the same orbit within +-183 days
  (at least the 12 nearest); transient pixel = >= 5 dB above it and >= -6 dB. Berth footprint and the open-water ring are frozen
  per orbit from the research record (refs/exp_afam/<tid>.npz). Per berth: share of the footprint transient >= 0.5 -> occupied
  (then the transient object must be at least min_len long), <= 0.35 -> empty, else not decided; not readable when > 10 % of the
  footprint has no data or the water ring is brighter than -10 dB. A pass is valid when every berth is decided.
Production can only use the past: the rolling percentile uses the stored passes of the last 183 days (state/rolling/exp_afam,
  pixels within 25.5 px of each berth, u8), which is what the research did for its newest passes."""
import os, sys, time, datetime as dt, collections
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import load_config, load_ref, load_store, stac_search, sign, week_fri  # noqa: E402

STREAM = 'exp_afam'
CFG = load_config(STREAM)
T = CFG['terminals']
RES = CFG['res_m']
D_DB, A_DB, OCC, EMPTY, WIN_D = CFG['D_DB'], CFG['A_DB'], CFG['OCC'], CFG['EMPTY'], CFG['WIN_D']
_REF = {}


def terminals():
    return list(T)


def sensors(tid):
    return ['s1_rtc_vv20m']


# ── grid and pixels (research sites.py / afam_s1_fetch.py) ────────────────────────────────────────────────────────────────
def grid(tid):
    from pyproj import Transformer
    c = T[tid]; lat, lon, hw, hh = c['lat'], c['lon'], c['half_w_m'], c['half_h_m']
    e = (32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1
    x, y = Transformer.from_crs(4326, e, always_xy=True).transform(lon, lat)
    x0 = int((x - hw) // RES * RES); y0 = int((y + hh) // RES * RES)
    return e, x0, y0, int(2 * hw / RES), int(2 * hh / RES)


def read_one(href, g):
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    e, x0, y0, w, h = g
    with rasterio.open(sign(href), overview_level=0) as D:          # overview 0 = 20 m
        with WarpedVRT(D, crs=f'EPSG:{e}', transform=from_origin(x0, y0, RES, RES), width=w, height=h,
                       resampling=Resampling.nearest, src_nodata=0, nodata=0) as V:
            a = V.read(1)
    a = np.where(np.isfinite(a) & (a > 0), a, 0).astype(np.float32)
    return np.where(a > 0, np.clip(np.round((10 * np.log10(np.maximum(a, 1e-6)) + 35) * 4), 1, 255), 0).astype(np.uint8)


# ── catalogue ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _hours(s):
    return int(np.datetime64(s[:13]).astype('datetime64[h]').astype(np.int64))


def search(tid, sensor, start, end):
    """Passes of the site's research orbits, slices merged by (UTC hour, orbit), thinned per orbit to >= thin days apart, the
    chain continuing from the passes already stored (state/rolling/exp_afam/<tid>.npz). Stored passes are returned too (the engine
    drops them as duplicates); unstored passes older than the newest stored pass of their orbit were thinned out: dropped."""
    c = T[tid]
    items = stac_search('sentinel-1-rtc', c['lon'], c['lat'], start, end)
    orbs = {int(o): v for o, v in c['orbits'].items()}
    by = collections.defaultdict(list)
    for i in items:
        o = i['properties'].get('sat:relative_orbit')
        if o is None or int(o) not in orbs:
            continue
        p = i['properties']['datetime']
        by[(p[:4] + p[5:7] + p[8:10] + 'T' + p[11:13], int(o))].append(i)
    st = load_store(STREAM, tid)
    stored = collections.defaultdict(set)
    if st:
        for hh, o in zip(st['hours'], st['orbit']):
            stored[int(o)].add(int(hh))
    out, last = [], {}
    for (key, o), v in sorted(by.items(), key=lambda e: (e[0][0], e[0][1])):
        h = _hours(f'{key[:4]}-{key[4:6]}-{key[6:8]}T{key[9:11]}')
        d = dt.date(int(key[:4]), int(key[4:6]), int(key[6:8]))
        S = stored[o]
        if h in S:
            keep = True
        elif S and h < max(S):
            keep = False
        else:
            if o not in last and S:          # chain continues from the newest stored pass of the orbit
                last[o] = np.datetime64(max(S), 'h').astype('datetime64[D]').astype(object)
            thin = orbs[o]['thin_days']
            keep = (not thin) or (o not in last) or (d - last[o]).days >= thin
        if keep:
            last[o] = d
            out.append({'datetime': f'{key[:4]}-{key[4:6]}-{key[6:8]}T{key[9:11]}:00:00Z', 'orbit': str(o),
                        'items': sorted(v, key=lambda i: i['id'])})
    return out


def fetch(tid, sensor, group):
    g = grid(tid); acc = None
    for it in group['items']:
        if 'vv' not in it['assets']:
            continue
        a = None
        for k in range(4):
            try:
                a = read_one(it['assets']['vv']['href'], g); break
            except Exception:
                time.sleep(3 * (k + 1))
        if a is None:
            continue
        acc = a if acc is None else np.where(acc == 0, a, acc)
        if (acc > 0).mean() > .995:
            break
    if acc is None or (acc > 0).mean() < .5:
        return None
    return acc


# ── rule ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def ref(tid):
    if tid not in _REF:
        r = load_ref(STREAM, tid); h, w = (int(v) for v in r['shape'])
        unpack = lambda a: np.unpackbits(a)[:h * w].reshape(h, w).astype(bool)
        R = dict(shape=(h, w), P=r['P'].astype(np.int64), orb={})
        for o in r['orbits']:
            o = int(o)
            R['orb'][o] = dict(t0=int(r[f'o{o}_t0']),
                               M=[unpack(r[f'o{o}_M{j}']) for j in range(len(T[tid]['berths']))],
                               ring=[unpack(r[f'o{o}_ring{j}']) for j in range(len(T[tid]['berths']))])
        _REF[tid] = R
    return _REF[tid]


def _decode(q):
    q = q.astype(np.float32)
    return np.where(q > 0, q / 4 - 35, np.nan)


def length(Tk, M, cx, cy):
    """research score.length: rectangle-equivalent major axis (m) of the transient object(s) touching the footprint."""
    from scipy import ndimage as ndi
    yy, xx = np.mgrid[:Tk.shape[0], :Tk.shape[1]]
    lab, n = ndi.label(ndi.binary_closing(Tk, iterations=1) & ((yy - cy) ** 2 + (xx - cx) ** 2 <= (450 / RES) ** 2))
    ids = [j for j in np.unique(lab[M]) if j > 0]
    if not ids:
        return 0
    py, px_ = np.nonzero(np.isin(lab, ids))
    if len(py) < 3:
        return RES * len(py)
    ev = np.linalg.eigvalsh(np.cov(np.vstack([px_, py])))
    return int(round(RES * (12 * ev[-1]) ** .5 + RES))


def _stack(store, o):
    if not store or 'hours' not in store:
        return np.zeros(0, np.int64), None
    q = store['orbit'] == o
    return store['hours'][q].astype(np.int64), store['vals'][q]


def transient(tid, o, q_chip, h_now, store):
    """T of the current pass on the P pixels: rolling 10th percentile over the stored passes of the same orbit within +-183 days
    (+ the pass itself; at least the 12 nearest)."""
    R = ref(tid); t0 = R['orb'][o]['t0']; P = R['P']
    hs, vals = _stack(store, o)
    cur = q_chip.ravel()[P]
    same = (hs == h_now)
    if same.any():                     # the pass is already in the store (re-run): use it once
        keep = ~same; hs, vals = hs[keep], vals[keep]
    H = np.concatenate([hs, [h_now]]); V = np.vstack([vals, cur[None]]) if vals is not None and len(vals) else cur[None]
    d = (H - t0) // 24; di = (h_now - t0) // 24
    q = np.nonzero(np.abs(d - di) <= WIN_D)[0]
    if len(q) < 12:
        q = np.argsort(np.abs(d - di))[:12]
    Af = _decode(V[q]); Af = np.nan_to_num(Af, nan=-50).astype(np.float32)
    k = int(.1 * (len(q) - 1)); sl = np.partition(Af, k, axis=0)[k]
    Ai = _decode(cur)
    with np.errstate(invalid='ignore'):
        return (Ai - sl >= D_DB) & (Ai >= A_DB)


def detect(tid, sensor, chip, group, store):
    c = T[tid]; R = ref(tid); o = int(group['orbit']); h, w = R['shape']
    h_now = _hours(group['datetime'])
    A = _decode(chip)
    tp = transient(tid, o, chip, h_now, store)
    Tk = np.zeros(h * w, bool); Tk[R['P']] = tp; Tk = Tk.reshape(h, w)
    day = group['datetime'][:10]; start = c['start']
    occ, note = [], []
    for j, b in enumerate(c['berths']):
        if day < b.get('from', start) or day > b.get('to', '9999'):
            occ.append(None); continue
        M, ring = R['orb'][o]['M'][j], R['orb'][o]['ring'][j]; cx, cy = b['px']
        if M.sum() < 4 or np.isnan(A[M]).mean() > .1:
            occ.append(None); note.append(f"{b['id']}:nodata"); continue
        wat = np.nanmedian(A[ring]) if ring.sum() > 20 else np.nan
        if not np.isfinite(wat) or wat > A_DB - 4:
            occ.append(None); note.append(f"{b['id']}:bright_sea"); continue
        s = float(Tk[M].mean())
        o1 = 1 if s >= OCC else 0 if s <= EMPTY else None
        if o1 == 1:
            L = length(Tk, M, cx, cy)
            if L < b.get('min_len', 0):
                o1 = 0; note.append(f"{b['id']}:short{L}")
        occ.append(o1)
        if EMPTY < s < OCC:
            note.append(f"{b['id']}:unsure{s:.2f}")
    act = [x for x, b in zip(occ, c['berths']) if not (day < b.get('from', start) or day > b.get('to', '9999'))]
    valid = len(act) > 0 and None not in act
    # rolling store: add this pass, keep the last 190 days of each orbit (at least its last 12 passes)
    if store is not None:
        hs = store.get('hours', np.zeros(0, np.int64)).astype(np.int64); ob = store.get('orbit', np.zeros(0, np.int16))
        vs = store.get('vals', np.zeros((0, len(R['P'])), np.uint8))
        keep = ~((hs == h_now) & (ob == o))
        hs, ob, vs = np.append(hs[keep], h_now), np.append(ob[keep], o).astype(np.int16), np.vstack([vs[keep], chip.ravel()[R['P']][None]])
        sel = np.ones(len(hs), bool)
        for oo in np.unique(ob):
            m = np.nonzero(ob == oo)[0]; m = m[np.argsort(hs[m])]
            old = hs[m] < hs[m].max() - 190 * 24
            old[-12:] = False
            sel[m[old]] = False
        order = np.lexsort((hs[sel], ob[sel]))
        store['hours'] = hs[sel][order]; store['orbit'] = ob[sel][order]; store['vals'] = vs[sel][order]
    return {'valid': bool(valid), 'berths_total': len(act), 'berths_occupied': int(sum(act)) if valid else None,
            'berth_detail': ''.join('x' if x is None else str(x) for x in occ), 'notes': ';'.join(note)}


# ── weekly (research aggregate.py): mean over valid passes of the W-FRI week, 3 decimals; every week of the terminal's
#    measured period is listed (no valid pass -> NaN, valid_passes 0) ─────────────────────────────────────────────────────
def weekly(obs):
    import pandas as pd
    O = obs[obs.terminal_id.isin(T)].copy()
    if O.empty:
        return pd.DataFrame(columns=['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes'])
    O['week'] = week_fri(O.datetime_utc)
    v = O.valid.astype(str).str.lower().isin(['true', '1', '1.0'])
    V = O[v].copy(); V['berths_occupied'] = V.berths_occupied.astype(float)
    end = O.week.max()
    out = []
    for tid, g in O.groupby('terminal_id'):
        start = max(T[tid]['start'], g.datetime_utc.min()[:10])
        first = week_fri(pd.Series([start])).iloc[0]
        wk = pd.date_range(first, end, freq='W-FRI').strftime('%Y-%m-%d')
        s = V[V.terminal_id == tid].groupby('week').berths_occupied.agg(['mean', 'count']).reindex(wk)
        out.append(pd.DataFrame({'week': wk, 'terminal_id': tid, 'berths_occupied_mean': s['mean'].round(3).values,
                                 'valid_passes': s['count'].fillna(0).astype(int).values}))
    return pd.concat(out, ignore_index=True)
