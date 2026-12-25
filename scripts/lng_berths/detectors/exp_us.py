"""exp_us: LNG carriers at North American export berths (Sentinel-1 RTC + Sentinel-2 L2A), production port of
research/lng_price/streams/exp_us (fetch.py, detect.py, aggregate.py). Footprints, rings and static masks are frozen in
refs/exp_us/<terminal>.npz (made by build/build_exp_us.py from the research stacks); boxes and thresholds in config/exp_us.json.

S2 (B08, 10 m): a berth has a ship when > 0.5 of its footprint is brighter than the open-water ring (median + max(20 DN/20,
  p90 - p10)); not readable when the box surroundings have no data (> 2 %), SCL cloud covers > 10 % of the ring, the ring is hazy
  (median > 45 or p90 - p10 > 18, in DN/20) or the share is in 0.27..0.73.
S1 (VV, 10 m): a berth has a ship when > 0.5 of its footprint is at or above -6 dB; not readable when the footprint has no data or
  the ring median is above -10 dB (rough water). A pass counts only when every berth in service was readable."""
import os, sys, collections
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import stac_search, crop_bytes, read_tif, load_config, load_ref, week_fri

STREAM = 'exp_us'
CFG = load_config(STREAM)
TH = CFG['thresholds']
_REF = {}


def terminals():
    return list(CFG['terminals'])


def sensors(tid):
    return list(CFG['terminals'][tid]['sensors'])


# ---------------------------------------------------------------- search (fetch.py: groups)
def _iso(t):
    return pd.Timestamp(t).tz_convert('UTC').strftime('%Y-%m-%dT%H:%M:%SZ') if pd.Timestamp(t).tzinfo else \
        pd.Timestamp(t).strftime('%Y-%m-%dT%H:%M:%SZ')


def search(tid, sensor, start, end):
    T = CFG['terminals'][tid]
    if sensor == 's1':
        F = stac_search('sentinel-1-rtc', T['lon'], T['lat'], start, end)
        g = collections.defaultdict(list)
        for f in F:
            g[(f['properties']['datetime'][:10], f['properties'].get('sat:relative_orbit'))].append(f)
    else:
        F = stac_search('sentinel-2-l2a', T['lon'], T['lat'], start, end, query={'eo:cloud_cover': {'lte': 70}})
        g = collections.defaultdict(list)
        for f in F:
            g[(f['properties']['datetime'][:10], 0)].append(f)
        for v in g.values():
            v.sort(key=lambda f: f['id'][-15:], reverse=True)       # newest processing first
    out = []
    for (d, orb), its in sorted(g.items()):
        tm = min(f['properties']['datetime'] for f in its)
        out.append({'datetime': _iso(tm), 'orbit': (str(orb) if sensor == 's1' and orb is not None else None), 'items': its})
    return out


# ---------------------------------------------------------------- fetch (fetch.py: job, lib.crop)
def _crop(collection, item_id, assets, G):
    w, h, res = G['w'], G['h'], G['res']
    bbox = (G['x0'], G['y0'] - h * res, G['x0'] + w * res, G['y0'])
    b = crop_bytes(collection, item_id, bbox, G['epsg'], w, h, fmt='tif', assets=assets, return_mask='false')
    return read_tif(b)


def _to_u8_db(lin):
    db = 10 * np.log10(np.maximum(lin, 1e-6))
    u = np.clip(np.round(db * 4 + 140), 1, 255).astype(np.uint8); u[~np.isfinite(lin)] = 0
    return u


def _s2_offset(f):
    return 1000 if float(f['properties'].get('s2:processing_baseline') or 0) >= 4 else 0


def fetch(tid, sensor, group):
    """uint8 chip [2, h, w] in the research cache encoding, or None when the window has < 30 % data (research: .bad)."""
    G = CFG['terminals'][tid]['grid']; acc = None
    for f in group['items'][:CFG['search']['max_items_per_group']]:
        if sensor == 's1':
            a = _crop('sentinel-1-rtc', f['id'], ['vv', 'vh'], G)
        else:
            a = _crop('sentinel-2-l2a', f['id'], ['B08', 'SCL'], G)
            a[0] = np.where(a[0] > 0, np.maximum(a[0] - _s2_offset(f), 1), 0)
        a[~np.isfinite(a)] = 0
        acc = a if acc is None else np.where(acc[:1] == 0, a, acc)
        if (acc[0] > 0).mean() > .99:
            break
    if acc is None or (acc[0] > 0).mean() < CFG['search']['min_window_coverage']:
        return None
    if sensor == 's1':
        return np.stack([_to_u8_db(np.where(acc[i] > 0, acc[i], np.nan)) for i in (0, 1)])
    b = np.clip(np.round(acc[0] / 20), 0, 255); b[(acc[0] > 0) & (b == 0)] = 1
    return np.stack([b.astype(np.uint8), np.clip(acc[1], 0, 255).astype(np.uint8)])


# ---------------------------------------------------------------- detect (detect.py)
def _ref(tid):
    if tid not in _REF:
        R = load_ref(STREAM, tid); h, w = (int(x) for x in R['shape']); n = h * w
        _REF[tid] = {k: np.unpackbits(v)[:n].reshape(h, w).astype(bool) for k, v in R.items() if k not in ('shape', 's1_orbits')}
        _REF[tid]['_orbits'] = set(int(o) for o in R['s1_orbits'])
    return _REF[tid]


def _total(tid, date, occ):
    berths = CFG['terminals'][tid]['berths']
    v = [o for o, B in zip(occ, berths) if not B.get('from') or date >= B['from']]
    return sum(v) if v and None not in v else None


def detect(tid, sensor, chip, group, store=None):
    T = CFG['terminals'][tid]; R = _ref(tid); nb = len(T['berths']); occ, q = [], []
    if sensor == 's2':
        x, scl = chip[0].astype(np.int16), chip[1]
        for i in range(nb):
            m, ring, near = R[f's2_m_{i}'], R[f's2_ring_{i}'], R[f's2_near_{i}']
            if (x[near] == 0).mean() > TH['s2_nodata_near_max']: occ.append(None); q.append('nodata'); continue
            if np.isin(scl[ring], TH['s2_cloud_scl']).mean() > TH['s2_cloud_ring_max']: occ.append(None); q.append('cloud'); continue
            wv = x[ring]; lo, base, hi = np.percentile(wv, [10, 50, 90])
            if base > TH['s2_haze_base_max'] or hi - lo > TH['s2_haze_spread_max']: occ.append(None); q.append('haze'); continue
            s = float((x[m] > base + max(TH['s2_min_dn_over_water'], hi - lo)).mean())
            if TH['s2_unsure'][0] < s < TH['s2_unsure'][1]: occ.append(None); q.append(f'unsure{s:.2f}'); continue
            occ.append(int(s > TH['s2_ship_share'])); q.append(f'{s:.2f}')
    else:
        vv, vh = chip[0], chip[1]
        orb = group.get('orbit')
        key = str(int(float(orb))) if orb not in (None, '') and int(float(orb)) in R['_orbits'] else 'all'
        for i in range(nb):
            m, ring = R[f's1_m_{key}_{i}'], R[f's1_ring_{i}']
            if m.sum() < TH['s1_min_footprint_px']: occ.append(None); q.append('static'); continue
            if (vv[m] == 0).any(): occ.append(None); q.append('nodata'); continue
            if ring.sum() < TH['s1_min_ring_px'] or np.median(vv[ring]) > TH['s1_water_max_u8']: occ.append(None); q.append('rough'); continue
            s = float((vv[m] >= TH['s1_ship_u8']).mean()); sh = float((vh[m] >= TH['s1_ship_u8'] - 7 * 4).mean())
            occ.append(int(s > TH['s1_ship_share'])); q.append(f'{s:.2f}/{sh:.2f}')
    date = group['datetime'][:10]
    tot = _total(tid, date, occ)
    bt = sum(1 for B in T['berths'] if not B.get('from') or date >= B['from'])
    return {'valid': tot is not None, 'berths_total': bt, 'berths_occupied': tot,
            'berth_detail': ''.join('.' if o is None else str(o) for o in occ), 'notes': ' '.join(q)}


# ---------------------------------------------------------------- weekly (aggregate.py: weekly + complete_weeks)
def _valid(v):
    return v.astype(str).str.lower().isin(['true', '1', '1.0'])


def weekly(obs):
    O = obs[obs.terminal_id.isin(CFG['terminals'])].copy()
    if O.empty:
        return pd.DataFrame(columns=['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes'])
    t = pd.to_datetime(O.datetime_utc, utc=True)
    svc = O.terminal_id.map(lambda k: CFG['terminals'][k]['in_service_from'])
    O['week'] = week_fri(t).values
    V = O[_valid(O.valid) & (t.dt.strftime('%Y-%m-%d') >= svc) & O.berths_occupied.notna()]
    g = V.groupby(['terminal_id', 'week']).berths_occupied
    W = pd.DataFrame({'berths_occupied_mean': g.mean().round(3), 'valid_passes': g.size()}).reset_index()
    out = []
    for k, x in W.groupby('terminal_id'):          # every week from the first to the last observed one; empty = not observed
        idx = pd.date_range(x.week.min(), x.week.max(), freq='W-FRI').strftime('%Y-%m-%d')
        x = x.set_index('week').reindex(idx); x.index.name = 'week'
        x['terminal_id'] = k; x['valid_passes'] = x.valid_passes.fillna(0).astype(int)
        out.append(x.reset_index())
    return pd.concat(out)[['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes']].sort_values(['terminal_id', 'week']).reset_index(drop=True)
