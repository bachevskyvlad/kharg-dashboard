"""imp_cn: LNG carriers at China's import berths (research stream imp_cn, Sentinel-1 RTC VV).

The research rule (imp_cn/code/s1lib.py, score.py), footprints and water mask frozen in refs/imp_cn/<tid>.npz:
  chip = VV on the site's fixed 10 m UTM grid, uint8 dB*4+140 (0 = no data), the site's main relative orbit only;
  sea = nanmedian of the pass over the frozen open-water mask; the pass is rough (invalid) unless sea < -12 dB;
  background P = per-pixel percentile 20 over the passes within 182 days of the centre of the pass's 30-day block
  (no data counted as -35 dB; fewer than 10 passes -> the 10 nearest). The research used passes on both sides; production
  can only use the past, so the window holds the stored passes up to and including this one (state/rolling/imp_cn, footprint
  pixels only, the last >= 220 days / >= 12 passes);
  bright transient = VV > max(P + 8, sea + 12, -8) dB; berth occupied when >= 30 % of its footprint is transient;
  pass valid when not rough, every footprint pixel has data, every footprint >= 8 px and on/after start-up."""
import os, sys, time, warnings, datetime as dt
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import load_config, load_ref, stac_search, sign, week_fri   # noqa: E402

STREAM = 'imp_cn'
CFG = load_config(STREAM)
TH = CFG['thresholds']
_REF, _CHIPS = {}, {}


def terminals():
    return list(CFG['terminals'])


def sensors(tid):
    return [CFG['sensor']]


def _ref(tid):
    if tid not in _REF:
        z = load_ref(STREAM, tid); h, w = (int(x) for x in z['shape'])
        idx = [z[f'idx{i}'].astype(np.int64) for i in range(CFG['terminals'][tid]['n_berths'])]
        _REF[tid] = dict(h=h, w=w, water=np.unpackbits(z['water'])[:h * w].astype(bool), idx=idx, all=np.concatenate(idx))
    return _REF[tid]


def search(tid, sensor, start, end):
    """Main-orbit passes over the site point; slices grouped by (date, orbit) and sorted by time; datetime = earliest slice,
    minutes resolution (the research key), seconds 00."""
    t = CFG['terminals'][tid]
    feats = stac_search(CFG['collection'], t['search_point'][0], t['search_point'][1], start, end)
    g = {}
    for f in feats:
        p = f['properties']
        if p.get('sat:relative_orbit') != t['orbit'] or CFG['asset'] not in f.get('assets', {}):
            continue
        g.setdefault((p['datetime'][:10], p['sat:relative_orbit']), []).append(f)
    out = []
    for (d, o), v in sorted(g.items()):
        v = sorted(v, key=lambda f: f['properties']['datetime'])
        out.append({'datetime': v[0]['properties']['datetime'][:16] + ':00Z', 'orbit': str(o), 'items': v})
    return out


def _read(href, G):
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    err = None
    for k in range(4):
        try:
            with rasterio.open(sign(href)) as D:
                with WarpedVRT(D, crs=f"EPSG:{G['epsg']}", transform=from_origin(G['x0'], G['y0'], 10, 10), width=G['w'], height=G['h'],
                               resampling=Resampling.nearest, src_nodata=D.nodata if D.nodata is not None else 0, nodata=0) as V:
                    return V.read(1)
        except Exception as e:
            err = e; time.sleep(3 * (k + 1))
    raise RuntimeError(f'imp_cn read failed: {str(err)[:150]}')


def fetch(tid, sensor, group):
    t = CFG['terminals'][tid]; key = (t['site'], group['datetime'])
    if key in _CHIPS:                                   # terminals sharing a site window (Dapeng Bay) read it once per run
        return _CHIPS[key]
    acc = None
    for it in group['items']:
        x = _read(it['assets'][CFG['asset']]['href'], t['grid'])
        x = np.where(np.isfinite(x) & (x > 0), x, 0)
        acc = x if acc is None else np.where(acc == 0, x, acc)
        if (acc > 0).all():
            break
    u = None if acc is None else np.where(acc > 0, np.clip(np.round(10 * np.log10(np.maximum(acc, 1e-6)) * 4 + 140), 1, 255), 0).astype(np.uint8)
    _CHIPS[key] = u
    return u


def _day(s):
    return int(np.datetime64(s[:10], 'D').astype(int))


def background(store, day):
    """Percentile-20 background on the footprint pixels from the stored passes (research window rule)."""
    t = store['day'].astype(int); c = (day // TH['block_days']) * TH['block_days'] + 15
    m = np.abs(t - c) <= TH['half_days']
    if m.sum() < TH['min_passes']:
        m = np.argsort(np.abs(t - c))[:TH['min_passes']]
    U = store['px'][m]
    A = U.astype(np.float32); A = np.where(A > 0, A / 4 - 35, np.nan)
    A0 = np.where(np.isfinite(A), A, np.float32(TH['nodata_db']))
    return np.percentile(A0, TH['percentile'], axis=0)


def update_store(store, day, px):
    """Add a pass (uint8 footprint pixels) and drop what the window can no longer reach."""
    if 'day' in store and len(store['day']):
        d, P = store['day'].astype(np.int32), store['px']
        keep = d != day
        d, P = np.append(d[keep], np.int32(day)), np.vstack([P[keep], px[None]])
    else:
        d, P = np.array([day], np.int32), px[None].astype(np.uint8)
    o = np.argsort(d, kind='stable'); d, P = d[o], P[o]
    keep = d >= d.max() - CFG['rolling']['keep_days']; keep[-CFG['rolling']['keep_min_passes']:] = True
    store['day'], store['px'] = d[keep], P[keep].astype(np.uint8)


def detect(tid, sensor, chip, group, store, update=True):
    R = _ref(tid); t = CFG['terminals'][tid]
    U = np.asarray(chip).reshape(-1)
    A = U.astype(np.float32); A = np.where(A > 0, A / 4 - 35, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        wv = A[R['water']]
        sea = np.float32(np.nanmedian(wv)) if np.isfinite(wv).any() else np.float32(np.nan)
    day = _day(group['datetime'])
    if update:
        update_store(store, day, U[R['all']])
    P = background(store, day)
    thr = np.maximum(np.maximum(P + np.float32(TH['d_static_db']), sea + np.float32(TH['d_sea_db'])), np.float32(TH['t_abs_db']))
    a = A[R['all']]
    Mk = (a > thr) & np.isfinite(a)
    sc, nan, k = [], [], 0
    for idx in R['idx']:
        n = len(idx); sl = slice(k, k + n); k += n
        sc.append(float(Mk[sl].mean()) if n else np.nan); nan.append(bool(np.isnan(a[sl]).any()))
    d = group['datetime'][:10]; ok_sea = bool(sea < TH['rough_sea_db'])
    valid = ok_sea and not any(nan) and d >= t['in_service_from'] and all(len(i) >= TH['min_footprint_px'] for i in R['idx'])
    occ = sum(int(x >= TH['occupied_share']) for x in sc) if valid else None
    notes = '' if valid else ('rough sea' if not ok_sea else ('before start-up' if d < t['in_service_from'] else 'no data on footprint'))
    return {'valid': valid, 'berths_total': len(R['idx']), 'berths_occupied': occ, 'berth_detail': ' '.join(f'{x:.2f}' for x in sc),
            'notes': notes, 'sea_db': round(float(sea), 1)}


def _valid(s):
    return s.astype(str).str.lower().isin(['true', '1', '1.0'])


def weekly(obs):
    """Research build.py: per terminal and W-FRI week, mean of berths_occupied over the valid passes (4 decimals), every week
    from the terminal's first valid week to the last valid week of the stream (empty = no valid pass)."""
    import pandas as pd
    cols = ['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes']
    o = obs[obs.terminal_id.isin(CFG['terminals'])].copy()
    v = o[_valid(o.valid)].copy()
    if v.empty:
        return pd.DataFrame(columns=cols)
    v['berths_occupied'] = pd.to_numeric(v.berths_occupied).astype(float)
    v['week'] = week_fri(v.datetime_utc)
    g = v.groupby(['terminal_id', 'week']).berths_occupied.agg(['mean', 'size'])
    last = v.week.max(); out = []
    for tid, x in g.groupby(level=0):
        x = x.droplevel(0)
        weeks = pd.date_range(x.index.min(), last, freq='W-FRI').strftime('%Y-%m-%d')
        x = x.reindex(weeks)
        out.append(pd.DataFrame({'week': weeks, 'terminal_id': tid, 'berths_occupied_mean': x['mean'].astype(float).round(4).values,
                                 'valid_passes': x['size'].fillna(0).astype(int).values}))
    return pd.concat(out, ignore_index=True)[cols]
