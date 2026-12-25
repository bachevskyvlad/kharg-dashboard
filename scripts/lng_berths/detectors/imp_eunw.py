"""imp_eunw: LNG carriers at the import jetties of NW Europe, the UK and the Baltic (research stream
research/lng_price/streams/imp_eunw, frozen 2026-12-25).

Pixels: one fixed 10 m window per terminal in its UTM zone (config grid), cut on the server by the Planetary Computer data
API (/item/crop, nearest resampling, PNG, rescale), exactly like the research fetch:
  S1  sentinel-1-rtc  expression 10*log10(vv_b1), rescale -35..28.75 -> uint8 v = dB*4+140, then 0.5 dB steps (v//2*2, >= 2);
      slices of one pass (same relative orbit, same 10-minute bucket) are merged; a pass with < 50 % window cover is skipped.
  S2  sentinel-2-l2a  eo:cloud_cover < 40 %, one date = the first item (fewest no-data pixels) with > 98 % window cover:
      expression B08_b1-<offset>;SCL_b1 (offset 1000 from processing baseline 04.00), rescale 0..5100 -> uint8 = refl*1e4/20.
Rule (research score.py):
  S1  background = per-pixel 20th percentile of full-cover passes of the same relative orbit (all orbits when the orbit is
      rare); transient = VV more than 7 dB above the background and above -4 dB; a berth is occupied when > 30 % of its
      frozen footprint is transient; valid when the footprint is fully covered and the open-water reference (frozen
      never-transient water mask) is darker than -9 dB.
  S2  background = per-pixel 20th percentile of the clear dates; transient = B08 > background + 0.05 and > 0.08
      reflectance; valid when SCL cloud/shadow/cirrus covers < 10 % of the window and < 5 % of a 30-120 m ring around the
      berths.
Deviation from the research (unavoidable in production): the research background used passes within +-180 days of a
90-day block centre (past and future); here only the past is known, so the window is the 180 days up to the pass itself
(10 / 6 most recent same-orbit passes when the window holds fewer). The footprint values of those passes are kept in the
rolling store; nothing else of the history is needed (water mask and footprints are frozen in refs/imp_eunw/<tid>.npz).
"""
import os, sys, datetime as dt, collections
import numpy as np, pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import load_config, load_ref, http, read_png, stac_search, PC_DATA  # noqa: E402

STREAM = 'imp_eunw'
CFG = load_config(STREAM)
TH = CFG['thresholds']
_REF = {}


def terminals():
    return list(CFG['terminals'])


def sensors(tid):
    return list(CFG['terminals'][tid]['sensors'])


# ---------------------------------------------------------------- catalogue
def _ts(s):
    return pd.Timestamp(s).tz_convert('UTC') if pd.Timestamp(s).tzinfo else pd.Timestamp(s, tz='UTC')


def _fmt(ts):
    return ts.strftime('%Y-%m-%dT%H:%M:%SZ')


def search(tid, sensor, start, end):
    t = CFG['terminals'][tid]
    if t.get('to'):
        end = min(end, t['to'])
    if end < start:
        return []
    if sensor == 's1':
        items = stac_search('sentinel-1-rtc', t['search_lon'], t['search_lat'], start, end)
        g = collections.defaultdict(list)
        for i in items:
            ts = _ts(i['properties']['datetime'])
            key = ts.strftime('%Y%m%dT%H%M')[:-1] + f"_{i['properties']['sat:relative_orbit']}"   # 10-min bucket per orbit
            g[key].append(i)
        out = []
        for key, its in g.items():
            out.append(dict(datetime=_fmt(min(_ts(i['properties']['datetime']) for i in its)),
                            orbit=str(its[0]['properties']['sat:relative_orbit']), items=its, key=key))
    elif sensor == 's2':
        items = stac_search('sentinel-2-l2a', t['lon'], t['lat'], start, end, query={'eo:cloud_cover': {'lt': 40}})
        g = collections.defaultdict(list)
        for i in items:
            g[_ts(i['properties']['datetime']).strftime('%Y%m%d')].append(i)
        out = []
        for key, its in g.items():
            its = sorted(its, key=lambda i: i['properties'].get('s2:nodata_pixel_percentage', 0))
            out.append(dict(datetime=_fmt(_ts(its[0]['properties']['datetime'])), orbit=None, items=its, key=key))
    else:
        raise ValueError(sensor)
    return sorted(out, key=lambda x: x['datetime'])


# ---------------------------------------------------------------- pixels
def _crop(collection, item_id, g, expression, rescale):
    """Research pc_crop(): PNG render of the window, returns (bands, h, w) uint8 and the valid mask (alpha > 0)."""
    import urllib.parse
    x0, y0, w, h, res = g['x0'], g['y0'], g['w'], g['h'], g['res']
    b = (float(x0), float(y0 - h * res), float(x0 + w * res), float(y0))
    crs = f"EPSG:{g['epsg']}"
    q = dict(collection=collection, item=item_id, coord_crs=crs, dst_crs=crs, resampling='nearest', expression=expression,
             rescale=rescale)
    url = f'{PC_DATA}/item/crop/{b[0]},{b[1]},{b[2]},{b[3]}/{w}x{h}.png?' + urllib.parse.urlencode(q, doseq=True)
    im = read_png(http(url, timeout=90, tries=5))
    if im.ndim == 2:
        return im[None], np.ones(im.shape, bool)
    return np.moveaxis(im[..., :-1], -1, 0), im[..., -1] > 0


def fetch(tid, sensor, group):
    g = CFG['terminals'][tid]['grid']
    if sensor == 's1':
        acc = None
        for it in group['items']:
            if 'vv' not in it.get('assets', {}):
                continue
            try:
                a, m = _crop('sentinel-1-rtc', it['id'], g, '10*log10(vv_b1)', '-35,28.75')
            except Exception:
                continue
            a = np.maximum(a.astype(np.uint8), 1); a[:, ~m] = 0
            acc = a if acc is None else np.where(acc == 0, a, acc)
            if (acc[0] > 0).mean() > .98:
                break
        if acc is None or (acc[0] > 0).mean() < .5:
            return None
        return np.where(acc > 0, np.maximum(acc // 2 * 2, 2), 0).astype(np.uint8)[0]
    if sensor == 's2':
        for it in group['items']:
            off = 1000 if float(it['properties'].get('s2:processing_baseline', 0) or 0) >= 4 else 0
            try:
                a, m = _crop('sentinel-2-l2a', it['id'], g, f'B08_b1-{off};SCL_b1', ['0,5100', '0,255'])
            except Exception:
                continue
            if m.mean() > .98:
                a = a.astype(np.uint8); a[:, ~m] = 0
                return a
        return None
    raise ValueError(sensor)


# ---------------------------------------------------------------- rule
def ref(tid):
    if tid not in _REF:
        r = load_ref(STREAM, tid)
        h, w = (int(x) for x in r['shape'])
        water = np.unpackbits(r['water_bits'])[:h * w].reshape(h, w).astype(bool)
        lab = np.zeros(h * w, np.uint8); lab[r['fp_idx']] = r['fp_lab']; lab = lab.reshape(h, w)
        from scipy import ndimage as ndi
        near = ndi.binary_dilation(lab > 0, iterations=12) & ~ndi.binary_dilation(lab > 0, iterations=3)
        _REF[tid] = dict(shape=(h, w), fp_idx=r['fp_idx'].astype(np.int64), fp_lab=r['fp_lab'], water=water, near=near,
                         own_orbits=set(int(o) for o in r['own_orbits']), nb=int(r['fp_lab'].max()))
    return _REF[tid]


def _days(sec):
    return np.floor_divide(np.asarray(sec, np.int64), 86400)


def _add(store, p, sec, orbit, vals, keep_d, keep_n):
    """Append one pass (footprint values) to the store unless already there; prune to the window + the keep_n latest per orbit."""
    t = store.get(p + 't', np.zeros(0, np.int64)); o = store.get(p + 'orb', np.zeros(0, np.int16))
    v = store.get(p + 'px', np.zeros((0, len(vals)), np.uint8))
    if (t == sec).any():
        return
    t = np.append(t, np.int64(sec)); o = np.append(o, np.int16(orbit)); v = np.vstack([v, vals[None].astype(np.uint8)])
    keep = _days(t) >= _days(t.max()) - keep_d
    for oo in np.unique(o):
        io = np.where(o == oo)[0]; keep[io[np.argsort(t[io])[-keep_n:]]] = True
    srt = np.argsort(t[keep], kind='mergesort')
    store[p + 't'], store[p + 'orb'], store[p + 'px'] = t[keep][srt], o[keep][srt], v[keep][srt]


def _background(store, p, sec, orbit, n_min, own):
    """p20 of the stored passes of the window [t-180 d, t] (same orbit unless the orbit is rare); fewer than n_min -> the n_min
    most recent. Returns uint8 footprint background or None."""
    t = store.get(p + 't')
    if t is None or not len(t):
        return None
    o, v = store[p + 'orb'], store[p + 'px']
    past = t <= sec
    sel = past & ((o == orbit) if own else True)
    src = np.where(sel & (_days(t) >= _days(sec) - TH['half_win_d']))[0]
    if len(src) < n_min:
        cand = np.where(sel)[0]
        src = cand[np.argsort(np.abs(t[cand] - sec), kind='mergesort')[:n_min]]
    if not len(src):
        return None
    k = int(0.2 * (len(src) - 1))
    return np.partition(v[src], k, axis=0)[k]


def detect(tid, sensor, chip, group, store):
    t = CFG['terminals'][tid]; R = ref(tid)
    ts = _ts(group['datetime']); sec = int(ts.timestamp())
    nb = R['nb']; lab = R['fp_lab']
    if tuple(chip.shape[-2:]) != R['shape']:
        return dict(valid=False, berths_total=nb, berths_occupied=None, berth_detail='', notes='other window size')
    if sensor == 's1':
        a = chip if chip.ndim == 2 else chip[0]
        orbit = int(float(group['orbit']))
        full = bool((a > 0).all())
        vals = a.reshape(-1)[R['fp_idx']]
        if full:
            _add(store, 's1_', sec, orbit, vals, TH['store_days'], TH['s1_min_src'])
        o = store.get('s1_orb', np.zeros(0, np.int16)); tt = store.get('s1_t', np.zeros(0, np.int64))
        own = orbit in R['own_orbits'] or int(((o == orbit) & (tt <= sec)).sum()) >= TH['s1_own_orbit_min']
        bg = _background(store, 's1_', sec, orbit, TH['s1_min_src'], own)
        live = [bf is None or ts >= pd.Timestamp(bf, tz='UTC') for bf in t['berth_from']]
        cover = bool((vals > 0).all())
        wm = R['water'] & (a > 0)
        wdb = float(np.median(a[wm]) / 4 - 35) if wm.sum() > 50 else np.nan
        if bg is None:
            return dict(valid=False, berths_total=sum(live), berths_occupied=None, berth_detail='', notes='no background yet')
        T = (vals.astype(np.int16) - bg.astype(np.int16) > TH['exc_db'] * 4) & (vals > (TH['abs_db'] + 35) * 4)
        sh = [float(T[lab == b + 1].mean()) for b in range(nb)]
        valid = bool(cover and np.isfinite(wdb) and wdb < TH['water_max_db'])
        occ = [int(s > TH['occ_share']) if lv else 0 for s, lv in zip(sh, live)]
        return dict(valid=valid, berths_total=int(sum(live)), berths_occupied=int(sum(occ)) if valid else None,
                    berth_detail='|'.join(map(str, occ)) if valid else '',
                    notes='' if valid else ('partial window' if not cover else 'bright water (wind/ice)'))
    if sensor == 's2':
        B, L = chip[0], chip[1]
        cl = np.isin(L, TH['s2_cloud_scl'])
        clear = bool(cl.mean() < .10 and (cl & R['near']).sum() < .05 * R['near'].sum())
        vals = B.reshape(-1)[R['fp_idx']]
        sh = [0.0] * nb
        if clear:
            _add(store, 's2_', sec, 0, vals, TH['store_days'], TH['s2_min_src'])
            bg = _background(store, 's2_', sec, 0, TH['s2_min_src'], True)
            T = (vals.astype(np.int16) - bg.astype(np.int16) > TH['s2_exc']) & (vals > TH['s2_abs'])
            sh = [float(T[lab == b + 1].mean()) for b in range(nb)]
        occ = [int(x > TH['occ_share']) for x in sh]
        return dict(valid=clear, berths_total=nb, berths_occupied=int(sum(occ)) if clear else None,
                    berth_detail='|'.join(map(str, occ)) if clear else '',
                    notes='' if clear else 'cloud/shadow on or near berths')
    raise ValueError(sensor)


# ---------------------------------------------------------------- weekly
def weekly(obs):
    """Research weekly.py: terminal week value = mean berths_occupied over the valid passes (S1 and S2) of the W-FRI week,
    valid_passes = their number; every week from the terminal's start (or 2019-01-04) to the last week of the data, empty
    weeks have no value and 0 passes."""
    o = obs[(obs.stream == STREAM) if 'stream' in obs else slice(None)]
    o = o[o.terminal_id.isin(CFG['terminals'])].copy()
    cols = ['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes']
    if o.empty:
        return pd.DataFrame(columns=cols)
    ts = pd.to_datetime(o.datetime_utc, utc=True).dt.tz_localize(None)
    o['week'] = (ts.dt.normalize() + pd.to_timedelta((4 - ts.dt.weekday) % 7, unit='D'))
    last = o.week.max()
    v = o[o.valid.astype(str).str.lower().isin(['1', '1.0', 'true'])].copy()
    v['occ'] = pd.to_numeric(v.berths_occupied)
    tw = v.groupby(['terminal_id', 'week']).occ.agg(['mean', 'size'])
    weeks = pd.date_range('2019-01-04', last, freq='W-FRI')
    rows = []
    for k in sorted(o.terminal_id.unique()):
        t = CFG['terminals'][k]
        w0 = pd.Timestamp(t['from']); w1 = pd.Timestamp(t['to']) if t.get('to') else last
        for w in weeks:
            if w < w0 or w - pd.Timedelta(days=6) > w1:
                continue
            if (k, w) in tw.index:
                r = tw.loc[(k, w)]; rows.append((w.strftime('%Y-%m-%d'), k, round(float(r['mean']), 3), int(r['size'])))
            else:
                rows.append((w.strftime('%Y-%m-%d'), k, np.nan, 0))
    return pd.DataFrame(rows, columns=cols)
