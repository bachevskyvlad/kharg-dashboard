"""imp_seal: LNG carriers at import berths of SE Asia and Latin America (research stream imp_seal).

Reproduces research/lng_price/streams/imp_seal/code/{common,fetch,stack,score,build}.py:
  grid    fixed 10 m UTM window per terminal (frozen in config/imp_seal.json)
  pixels  PC data API server-side crop (/item/bbox, nearest, nodata 0) onto the grid.
          S1 RTC VV: slices of one (hour, relative orbit) merged until > 98 % filled (>= 50 % needed); only the orbit(s) the
                  research kept; u8 = clip(dB * 4 + 140, 1, 255), 0 = no data. Pass time = the hour (research key).
          S2 L2A B08 (scene cloud < 30 %): items of the date by cloud cover, merged until > 98 % filled (>= 50 % needed),
                  offset 1000 removed from baseline 04.00; u8 = clip(DN / 20, 1, 255) (truncated).
  rule    footprint berths: share of the frozen footprint bright (S1 > -8 dB; S2 > ring median + max(400, 1.5 (p90 - p10)));
          S1 ship > 0.35, unsure 0.2-0.5, not readable when the ring median > -12 dB or its p95 > -8 dB;
          S2 ship > 0.40, unsure 0.25-0.55, not readable when the ring median > s2_max_water or spread > s2_max_spread.
          Pixels bright on > 85 % of the passes within 60 days (FSRU / long-parked ship) are removed for that pass
          (research: +-60 days; production: the past 60 days, kept in `store`); a berth losing > 60 % of its footprint
          is 'static' and not counted on that pass.
          area mode (FSRU with carrier alongside, Guanabara / Bahia / Sergipe / Lampung): bright area of the blobs touching
          the mooring point inside a circle vs the FSRU-alone area (median over all valid research passes, frozen):
          >= 1.6x ship, < 0.7x FSRU away (0), 1.3-1.6x or > 3x dropped.
Every history-derived mask and number (footprints, rings, clear-scene threshold, FSRU-alone areas) is frozen in
refs/imp_seal/<terminal>.npz by build/build_imp_seal.py from the research cache."""
import os, sys, io, time, urllib.parse
import numpy as np
from scipy import ndimage as ndi

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common as C

STREAM = 'imp_seal'
CFG = C.load_config(STREAM)
ONE_SIDED = True          # production: the 60-day static mask uses the past only (validation may switch to centred)
THR = {'s1': .35, 's2': .40}
UNSURE = {'s1': (.2, .5), 's2': (.25, .55)}
S1_BRIGHT_DB = -8.0
S2_BRIGHT_DN = 400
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
    n = _T(tid)['grid']['n']
    return np.unpackbits(ref(tid)[key])[:n * n].reshape(n, n).astype(bool)


# ---------------------------------------------------------------------------------------------------------- search
def search(tid, sensor, start, end):
    T = _T(tid); out = []
    if sensor == 's1':
        F = C.stac_search('sentinel-1-rtc', T['lon'], T['lat'], start, end)
        keep = set(str(o) for o in T['s1_orbits'])
        g = {}
        for f in F:
            o = str(f['properties']['sat:relative_orbit'])
            if o not in keep:
                continue
            g.setdefault((f['properties']['datetime'][:16].replace(':', ''), o), []).append(f)   # 'YYYY-MM-DDTHHMM'
        g2 = {}
        for (k, o), v in sorted(g.items()):
            g2.setdefault((k[:13], o), []).extend(v)                                              # slices of one pass
        for (k, o), v in sorted(g2.items()):
            out.append({'datetime': f'{k}:00:00Z', 'orbit': o, 'items': v})
    else:
        F = C.stac_search('sentinel-2-l2a', T['lon'], T['lat'], start, end, query={'eo:cloud_cover': {'lt': 30}})
        g = {}
        for f in F:
            g.setdefault(f['properties']['datetime'][:10], []).append(f)
        for d, v in sorted(g.items()):
            out.append({'datetime': f"{d}T{v[0]['properties']['datetime'][11:16]}:00Z", 'orbit': None, 'items': v})
    return out


# ---------------------------------------------------------------------------------------------------------- pixels
def _crop(collection, item_id, asset, tid):
    """(data float32, valid bool) on the terminal grid, or None (research fetch.crop)."""
    import rasterio, urllib.error
    g = _T(tid)['grid']; crs = f"EPSG:{g['epsg']}"; w = h = g['n']
    x0, y0 = g['x0'], g['y0']; x1, y1 = x0 + w * 10, y0 - h * 10
    url = f"{C.PC_DATA}/item/bbox/{x0},{y1},{x1},{y0}/{w}x{h}.tif?" + urllib.parse.urlencode(
        dict(collection=collection, item=item_id, assets=asset, coord_crs=crs, dst_crs=crs, nodata=0, resampling='nearest'))
    for k in range(5):
        try:
            b = C.http(url, tries=1, timeout=120)
            with rasterio.open(io.BytesIO(b)) as D:
                a = D.read()
            return a[0].astype(np.float32), a[-1] > 0
        except urllib.error.HTTPError as e:
            if e.code in (404, 424, 500) and k >= 1:
                return None
            time.sleep(3 * (k + 1) + (20 if e.code == 429 else 0))
        except Exception:
            time.sleep(3 * (k + 1))
    return None


def fetch(tid, sensor, group):
    items = group['items']; acc = None
    if sensor == 's1':
        for it in items:
            r = _crop('sentinel-1-rtc', it['id'], 'vv', tid)
            if r is None:
                continue
            a = np.where(r[1], r[0], 0)
            acc = a if acc is None else np.where(acc > 0, acc, a)
            if (acc > 0).mean() > .98:
                break
        if acc is None or (acc > 0).mean() < .5:
            return None
        db = 10 * np.log10(np.maximum(acc, 1e-6))
        return np.where(acc > 0, np.clip(db * 4 + 140, 1, 255), 0).astype(np.uint8)
    for it in sorted(items, key=lambda i: i['properties'].get('eo:cloud_cover', 100)):
        r = _crop('sentinel-2-l2a', it['id'], 'B08', tid)
        if r is None:
            continue
        off = 1000 if float(it['properties'].get('s2:processing_baseline', '0')) >= 4 else 0
        a = np.where(r[1] & (r[0] > 0), np.maximum(r[0] - off, 1), 0)
        acc = a if acc is None else np.where(acc > 0, acc, a)
        if (acc > 0).mean() > .98:
            break
    if acc is None or (acc > 0).mean() < .5:
        return None
    return np.where(acc > 0, np.clip(acc / 20, 1, 255), 0).astype(np.uint8)


# ---------------------------------------------------------------------------------------------------------- rolling static
def _day(dt_iso):
    return int(np.datetime64(dt_iso[:10], 'D').astype(np.int64))


def _static_share(store, key, day, bits_now, nbits, min_n, include_now=True, win=60):
    """Per footprint pixel: share of passes within `win` days (past only in production) on which it was bright.
    Adds the current pass to the store (idempotent by day+key) and prunes. Returns (share array or None if < min_n)."""
    tk, bk = key + '_t', key + '_bits'
    T = store.get(tk, np.zeros(0, np.int64)); Bt = store.get(bk, np.zeros((0, (nbits + 7) // 8), np.uint8))
    if include_now:
        keep = T != day
        T, Bt = T[keep], Bt[keep]
        T = np.append(T, np.int64(day)); Bt = np.vstack([Bt, np.packbits(bits_now)[None]])
    o = np.argsort(T, kind='stable'); T, Bt = T[o], Bt[o]
    q = np.abs(T - day) <= win
    if ONE_SIDED:
        q &= T <= day
    share = None
    if q.sum() >= min_n:
        share = np.unpackbits(Bt[q], axis=1)[:, :nbits].mean(0)
    if ONE_SIDED:
        k2 = T >= day - (win + 1)
        T, Bt = T[k2], Bt[k2]
    store[tk], store[bk] = T.astype(np.int64), Bt.astype(np.uint8)
    return share


# ---------------------------------------------------------------------------------------------------------- rule
def _s1_calls(tid, chip, group, store):
    T = _T(tid); o = str(group['orbit']); r = ref(tid); P = T['berths']
    if f's1_{o}_0_fp' not in r:
        return None
    D = np.where(chip > 0, (chip.astype(np.float32) - 140) / 4, np.nan)
    B = D > S1_BRIGHT_DB
    day = _day(group['datetime'])
    # one static share per terminal pass (all footprint pixels of all berths, stored together)
    M0s = [mask(tid, f's1_{o}_{b}_fp') for b in range(len(P))]
    allfp = np.logical_or.reduce(M0s)
    sh = _static_share(store, f's1_{o}', day, B[allfp], int(allfp.sum()), 4)
    st = np.zeros(D.shape, bool)
    if sh is not None:
        st[allfp] = sh > .85
    occ, sc, notes = [], [], []
    for b, M0 in enumerate(M0s):
        R = mask(tid, f's1_{o}_{b}_ring')
        if M0.sum() < 15: occ.append(None); sc.append(None); notes.append('nofp'); continue
        M = M0 & ~st
        if M.sum() < .4 * M0.sum(): occ.append(None); sc.append(None); notes.append('static'); continue
        x = D[M]; w = D[R]
        if np.isnan(x).mean() > .05 or R.sum() < 30: occ.append(None); sc.append(None); notes.append('edge'); continue
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            sea = np.nanmedian(w); s = float(np.nanmean(x > S1_BRIGHT_DB)); p95 = np.nanpercentile(w, 95)
        if sea > -12 or p95 > S1_BRIGHT_DB: occ.append(None); sc.append(round(s, 2)); notes.append('sea'); continue
        lo, hi = UNSURE['s1']
        if lo < s < hi: occ.append(None); sc.append(round(s, 2)); notes.append('unsure'); continue
        occ.append(int(s > THR['s1'])); sc.append(round(s, 2)); notes.append('')
    return occ, sc, notes


def _s2_calls(tid, chip, group, store):
    T = _T(tid); r = ref(tid); P = T['berths']
    if 's2_0_fp' not in r:
        return None
    A = chip; dn = A.astype(np.float32) * 20
    lo20 = np.percentile(dn[dn > 0], 20) if (dn > 0).any() else 1e9
    cov = (A > 0).mean()
    clear = bool((lo20 < float(r['s2_clear_thr'])) & (cov > .98))
    Bc = dn > (lo20 + S2_BRIGHT_DN + 200)
    day = _day(group['datetime'])
    M0s = [mask(tid, f's2_{b}_fp') for b in range(len(P))]
    allfp = np.logical_or.reduce(M0s)
    # co_spec: the research observations were scored without the S2 60-day static mask (scores match only that way)
    sh = _static_share(store, 's2', day, Bc[allfp], int(allfp.sum()), 3, include_now=clear) if T.get('s2_static', True) else None
    st = np.zeros(dn.shape, bool)
    if sh is not None:
        st[allfp] = sh > .85
    occ, sc, notes = [], [], []
    for b, M0 in enumerate(M0s):
        R = mask(tid, f's2_{b}_ring')
        if M0.sum() < 15 or R.sum() < 30: occ.append(None); sc.append(None); notes.append('nofp'); continue
        M = M0 & ~st
        if M.sum() < .4 * M0.sum(): occ.append(None); sc.append(None); notes.append('static'); continue
        w = dn[R]; x = dn[M]
        if (x == 0).mean() > .02 or (w == 0).mean() > .05: occ.append(None); sc.append(None); notes.append('edge'); continue
        p10, base, p90 = np.percentile(w, [10, 50, 90]); s = float((x > base + max(S2_BRIGHT_DN, 1.5 * (p90 - p10))).mean())
        if base > T.get('s2_max_water', 1200) or p90 - p10 > T.get('s2_max_spread', 350):
            occ.append(None); sc.append(round(s, 2)); notes.append('cloud'); continue
        lo, hi = UNSURE['s2']
        if lo < s < hi: occ.append(None); sc.append(round(s, 2)); notes.append('unsure'); continue
        occ.append(int(s > THR['s2'])); sc.append(round(s, 2)); notes.append('')
    return occ, sc, notes


def _spm_calls(tid, sensor, chip):
    T = _T(tid); r = ref(tid); key = f'spm_{sensor}_single'
    if key not in r:
        return None
    x0, y0 = T['spm']; R = T.get('spm_r', 32); ratio = T.get('spm_ratio', 1.6); n = chip.shape[-1]
    yy, xx = np.mgrid[:n, :n]; d = np.hypot(xx - x0, yy - y0); Cm = d <= R; ring = (d > R + 8) & (d <= R + 30)
    import warnings
    if sensor == 's1':
        V = np.where(chip > 0, (chip.astype(np.float32) - 140) / 4, np.nan); Bm = V > T.get('spm_s1_db', 0.0)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', RuntimeWarning)
            sea = np.nanmedian(V[ring])
        ok = bool((sea < -12) & (np.isnan(V[Cm]).mean() < .02))
    else:
        dn = chip.astype(np.float32) * 20; base = np.median(dn[ring]); sp = np.subtract(*np.percentile(dn[ring], [90, 10]))
        Bm = dn > (base + max(S2_BRIGHT_DN, 0) + 1.5 * sp)
        ok = bool((base < T.get('s2_max_water', 1200)) & (sp < T.get('s2_max_spread', 350)) & ((chip[Cm] == 0).mean() < .02))
    core = d <= T.get('spm_core', 8)
    lab, k = ndi.label(Bm & Cm); area = 0
    if k:
        keep = np.setdiff1d(np.unique(lab[core & (lab > 0)]), [0]); area = np.isin(lab, keep).sum() if len(keep) else 0
    single = float(r[key]); r_ = area / single
    if not ok or area <= 20: occ, note = None, ('cloud' if sensor == 's2' else 'sea') if not ok else 'nofsru'
    elif r_ < .7: occ, note = 0, 'bare'
    elif 1.3 < r_ < ratio or r_ > T.get('spm_max_ratio', 3.0): occ, note = None, 'unsure'
    else: occ, note = int(r_ >= ratio), ''
    return [occ], [round(float(r_), 2)], [note]


def detect(tid, sensor, chip, group, store):
    """One pass -> row (research score.run). None when the terminal has no frozen footprint for this sensor / orbit."""
    T = _T(tid); P = T['berths']
    if 'spm' in T:
        res = _spm_calls(tid, sensor, chip)
    elif sensor == 's1':
        res = _s1_calls(tid, chip, group, store)
    else:
        res = _s2_calls(tid, chip, group, store)
    if res is None:
        return None
    occ0, sc, notes = res
    d = group['datetime'][:10]; fr = T.get('from_b', [None] * len(P)); to = T.get('to_b', [None] * len(P))
    act = [(fr[b] is None or d >= fr[b]) and (to[b] is None or d < to[b]) and notes[b] != 'static' for b in range(len(P))]
    occ = [o if a else None for o, a in zip(occ0, act)]
    need = [b for b in range(len(P)) if act[b]]
    valid = bool(need) and all(occ0[b] is not None for b in need)
    return {'valid': valid, 'berths_total': len(need), 'berths_occupied': int(sum(occ0[b] for b in need)) if valid else None,
            'berth_detail': '|'.join('' if o is None else str(o) for o in occ), 'notes': '|'.join(notes)}


# ---------------------------------------------------------------------------------------------------------- weekly
def weekly(obs):
    """research build.py: mean berths occupied over the valid observations of the W-FRI week, n = valid passes (3 decimals)."""
    O = obs[obs.terminal_id.isin(terminals())] if 'stream' not in obs else obs[(obs.stream == STREAM) & obs.terminal_id.isin(terminals())]
    V = O[O.valid.astype(str).str.lower().isin(['true', '1', '1.0'])].copy()
    V['berths_occupied'] = V.berths_occupied.astype(float)
    V['week'] = C.week_fri(V.datetime_utc)
    W = V.groupby(['week', 'terminal_id']).agg(berths_occupied_mean=('berths_occupied', 'mean'),
                                               valid_passes=('berths_occupied', 'size')).reset_index()
    W['berths_occupied_mean'] = W.berths_occupied_mean.round(3)
    return W[['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes']]
