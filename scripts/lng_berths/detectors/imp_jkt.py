"""imp_jkt: LNG carriers at the import berths of Japan, Korea and Taiwan (research stream imp_jkt, Sentinel-1 RTC VH).

Exactly the research rule (imp_jkt/code/stack.py, score.py), with the orbit stack frozen in refs/imp_jkt/<tid>.npz:
  chip = VH on the terminal's fixed 10 m UTM window, uint8 dB*4+140 (0 = no data), one relative orbit per terminal;
  transient pixel = VH > static (per-pixel p10 of the research orbit stack) + 6 dB  and  > sea + 12 dB,
  sea = nanmedian of the pass over the frozen open-water mask;
  berth: s = share of footprint pixels transient; occupied s >= 0.30, empty s <= 0.12, otherwise unreadable;
         unreadable also when < 95 % of the footprint has data;
  pass valid when every berth is readable and |sea - sea_med| <= 4 dB (sea_med frozen).
No rolling history: `store` is not used."""
import os, sys, time, warnings
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import load_config, load_ref, stac_search, sign, week_fri   # noqa: E402

STREAM = 'imp_jkt'
CFG = load_config(STREAM)
TH = CFG['thresholds']
_REF = {}


def terminals():
    return list(CFG['terminals'])


def sensors(tid):
    return [CFG['sensor']]


def _ref(tid):
    if tid not in _REF:
        z = load_ref(STREAM, tid); h, w = (int(x) for x in z['shape'])
        nb = CFG['terminals'][tid]['n_berths']
        _REF[tid] = dict(h=h, w=w, water=np.unpackbits(z['water'])[:h * w].astype(bool), sea_med=np.float32(z['sea_med'][0]),
                         idx=[z[f'idx{i}'].astype(np.int64) for i in range(nb)], static=[z[f'static{i}'] for i in range(nb)])
    return _REF[tid]


def search(tid, sensor, start, end):
    """Passes of the terminal's orbit, slices grouped by (date, relative orbit) like the research catalogue; datetime = the
    earliest slice time (seconds truncated), as in the research observations."""
    t = CFG['terminals'][tid]
    feats = stac_search(CFG['collection'], t['search_point'][0], t['search_point'][1], start, end)
    g = {}
    for f in sorted(feats, key=lambda f: f['properties']['datetime']):
        p = f['properties']
        if p.get('sat:relative_orbit') != t['orbit']:
            continue
        g.setdefault((p['datetime'][:10], p['sat:relative_orbit']), []).append(f)
    return [{'datetime': v[0]['properties']['datetime'][:19] + 'Z', 'orbit': str(o), 'items': v} for (d, o), v in sorted(g.items())]


def _read(href, G):
    """One slice on the terminal grid (float32 linear, 0 = no data). Raises after 4 failed attempts."""
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from rasterio.windows import Window
    from rasterio.transform import from_origin
    err = None
    for k in range(4):
        try:
            with rasterio.open(sign(href)) as D:
                T = D.transform
                if D.crs.to_epsg() == G['epsg'] and abs(T.a - 10) < 1e-6 and abs((G['x0'] - T.c) / 10 - round((G['x0'] - T.c) / 10)) < 1e-3 \
                        and abs((T.f - G['y0']) / 10 - round((T.f - G['y0']) / 10)) < 1e-3:
                    c, r = round((G['x0'] - T.c) / 10), round((T.f - G['y0']) / 10)
                    a = D.read(1, window=Window(c, r, G['w'], G['h']), boundless=True, fill_value=0)
                else:
                    with WarpedVRT(D, crs=f"EPSG:{G['epsg']}", transform=from_origin(G['x0'], G['y0'], 10, 10), width=G['w'], height=G['h'],
                                   resampling=Resampling.nearest, src_nodata=0, nodata=0) as V:
                        a = V.read(1)
            return np.where(np.isfinite(a) & (a > 0), a, 0).astype(np.float32)
        except Exception as e:
            err = e; time.sleep(5 * (k + 1))
    raise RuntimeError(f'imp_jkt read failed: {str(err)[:150]}')


def fetch(tid, sensor, group):
    G = CFG['terminals'][tid]['grid']; acc = None
    for it in group['items']:
        href = it.get('assets', {}).get(CFG['asset'], {}).get('href')
        if not href:
            continue
        a = _read(href, G)
        acc = a if acc is None else np.where(acc > 0, acc, a)
        if (acc > 0).mean() > TH['full_coverage']:
            break
    if acc is None or (acc > 0).mean() < TH['min_pass_coverage']:
        return None
    return np.where(acc > 0, np.clip(np.round(10 * np.log10(np.maximum(acc, 1e-6)) * 4 + 140), 1, 255), 0).astype(np.uint8)


def detect(tid, sensor, chip, group, store):
    R = _ref(tid)
    A = np.asarray(chip).reshape(R['h'], R['w'])
    V = np.where(A > 0, (A.astype(np.float32) - 140) / 4, np.nan).ravel()
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        sea = np.float32(np.nanmedian(V[R['water']]))
    ts, tsea = np.float32(TH['d_static_db']), sea + np.float32(TH['d_sea_db'])
    occ, ss = [], []
    for idx, st in zip(R['idx'], R['static']):
        v = V[idx]
        cov = np.isfinite(v).mean()
        s = float(((v > st + ts) & (v > tsea)).mean()); ss.append(round(s, 2))
        occ.append(None if cov < TH['min_footprint_coverage'] else 1 if s >= TH['occupied_share'] else 0 if s <= TH['empty_share'] else None)
    notes = []
    if abs(float(sea) - R['sea_med']) > TH['sea_tolerance_db']:
        notes.append('sea_abnormal')
    if None in occ:
        notes.append('berth_unreadable')
    valid = not notes
    return {'valid': valid, 'berths_total': len(occ), 'berths_occupied': int(sum(occ)) if valid else None,
            'berth_detail': ''.join('x' if v is None else str(v) for v in occ), 'notes': ';'.join(notes),
            'scores': ' '.join(map(str, ss)), 'sea_db': round(float(sea), 1)}


def _valid(s):
    return s.astype(str).str.lower().isin(['true', '1', '1.0'])


def weekly(obs):
    """Research score.py: per terminal and W-FRI week, mean of berths_occupied over the valid passes (3 decimals),
    every week from 2019-01-04 to the last week with an observation (empty = no valid pass)."""
    import pandas as pd
    o = obs[obs.terminal_id.isin(CFG['terminals'])].copy()
    cols = ['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes']
    if o.empty:
        return pd.DataFrame(columns=cols)
    o['week'] = week_fri(o.datetime_utc)
    v = o[_valid(o.valid)].copy(); v['berths_occupied'] = pd.to_numeric(v.berths_occupied).astype(float)
    g = v.groupby(['terminal_id', 'week']).berths_occupied.agg(['mean', 'size'])
    weeks = pd.date_range('2019-01-04', max(o.week.max(), '2019-01-04'), freq='W-FRI').strftime('%Y-%m-%d')
    out = []
    for tid in sorted(o.terminal_id.unique()):
        x = g.loc[tid] if tid in g.index.get_level_values(0) else pd.DataFrame(columns=['mean', 'size'])
        x = x.reindex(weeks)
        out.append(pd.DataFrame({'week': weeks, 'terminal_id': tid, 'berths_occupied_mean': x['mean'].astype(float).round(3).values,
                                 'valid_passes': x['size'].fillna(0).astype(int).values}))
    return pd.concat(out, ignore_index=True)[cols]
