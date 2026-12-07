"""Sentinel-1 (radar) path of the anchorage skill: Planetary Computer sentinel-1-rtc (VV, gamma0, no key),
read onto the same 0.0001 deg grid as S2, static land mask, ship detection in dB, static-target mask, S1->S2 length calibration.
Detection follows the old DB family: pixel brighter than local median background + max(10 dB, 5 sigma)."""
import os, json, math, numpy as np
from scipy import ndimage as ndi
from PIL import Image
import s2lib
from s2lib import grid, m_per_px, px2ll, ll2px, region_masks, dist_m, SKILL

Image.MAX_IMAGE_PIXELS = None
DB0, DBQ = -35.0, 4.0       # cache quantisation: uint8 q = (dB + 35) * 4, 0 = no data; 0.25 dB steps, -35..+28.75 dB


def s1cfg():
    return s2lib.config()['detector_s1']


def search_passes(L, start, end, cat=None, min_cov=None):
    """{key: dict(items, date, time, orbit, platform, direction, fp_cov)} for every S1 RTC pass touching the frame.
    key = 'YYYY-MM-DD' (or 'YYYY-MM-DD_HHMM' when two passes fall on one date).
    fp_cov = share of the main region (count, else the first region) inside the pass footprint; passes below min_cov
    (default detector_s1.status_cov = 0.95) are dropped before any download (e.g. Bandar Abbas orbit 93 covers 40%)."""
    from shapely.geometry import shape, Polygon
    from shapely.ops import unary_union
    cat = cat or s2lib.catalog(); g = {}
    min_cov = s1cfg()['status_cov'] if min_cov is None else min_cov
    if L.get('count_regions'): poly = unary_union([Polygon(L['regions'][k]) for k in L['count_regions']])
    else: poly = Polygon(L['regions']['count'] if 'count' in L['regions'] else next(iter(L['regions'].values())))
    for it in cat.search(collections=["sentinel-1-rtc"], bbox=L['bbox'], datetime=f'{start}/{end}').items():
        p = it.properties; k = (it.datetime.strftime('%Y-%m-%d'), p.get('sat:relative_orbit'))
        e = g.setdefault(k, dict(items=[], date=k[0], orbit=k[1], platform=p.get('platform'), direction=p.get('sat:orbit_state'), time=it.datetime.strftime('%H:%M')))
        e['items'].append(it); e['time'] = min(e['time'], it.datetime.strftime('%H:%M'))
    for e in g.values():
        e['fp_cov'] = round(unary_union([shape(i.geometry) for i in e['items']]).intersection(poly).area / poly.area, 3)
    g = {k: e for k, e in g.items() if e['fp_cov'] >= min_cov}
    # key = date_HHMM always: the key must not change when a second pass of the same date shows up in a later search
    return {f"{d}_{e['time'].replace(':', '')}": e for (d, o), e in sorted(g.items())}


def mosaic_rtc(L, items, asset='vv'):
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.transform import from_bounds
    from rasterio.enums import Resampling
    W, S, E, N, r, w, h = grid(L); T = from_bounds(W, S, E, N, w, h); acc = None
    for it in items:
        with rasterio.open(it.assets[asset].href) as src:
            with WarpedVRT(src, crs='EPSG:4326', transform=T, width=w, height=h, resampling=Resampling.bilinear) as v:
                a = v.read(1).astype(np.float32)
        a[~np.isfinite(a) | (a <= 0)] = 0
        if acc is None: acc = a
        else:
            m = (acc <= 0) & (a > 0); acc[m] = a[m]
    return acc


def static_land(L, cache):
    """Land that does not move: majority of clear-S2 SCL land (classes 2/4/5/7, big components) over cached S2 dates;
    falls back to ESA WorldCover (Planetary Computer 'esa-worldcover', any class except 80 water) when < 3 S2 scenes are cached.
    Cached as cache/<loc>/static_land.png."""
    f = os.path.join(cache, L['key'], 'static_land.png')
    if os.path.exists(f): return np.array(Image.open(f)) > 0
    W, S, E, N, r, w, h = grid(L); d0 = os.path.join(cache, L['key'])
    scls = sorted(x for x in os.listdir(d0) if x.endswith('.scl.png')) if os.path.isdir(d0) else []
    if len(scls) >= 3:
        acc = np.zeros((h, w), np.uint16); n = np.zeros((h, w), np.uint16)
        for x in scls:
            scl = np.array(Image.open(os.path.join(d0, x)))
            if scl.shape != (h, w): continue
            land = ndi.binary_closing(np.isin(scl, [2, 4, 5, 7]), iterations=2); lab, k = ndi.label(land)
            land = np.isin(lab, 1 + np.nonzero(ndi.sum(land, lab, range(1, k + 1)) >= 5000)[0]) if k else np.zeros_like(land)
            seen = (scl > 0) & ~np.isin(scl, [3, 8, 9, 10]); acc += land & seen; n += seen
        land = (acc >= 0.5 * np.maximum(n, 1)) & (n > 0)
    else:
        cat = s2lib.catalog(); its = list(cat.search(collections=['esa-worldcover'], bbox=L['bbox']).items())
        L2 = dict(L); m = s2lib.mosaic(L2, its[:4], 'map', True)[0]
        land = (m != 80) & (m != 0)
    os.makedirs(d0, exist_ok=True); Image.fromarray((land * 255).astype(np.uint8)).save(f)
    return land


def exclusion_s1(L, cache):
    """Static land + land_buffer_m, plus the location's exclusion file (same as the S2 path)."""
    from rasterio.features import rasterize
    from rasterio.transform import from_bounds
    W, S, E, N, r, w, h = grid(L); mx, my = m_per_px(L)
    land = static_land(L, cache)
    dist = ndi.distance_transform_edt(~land[::2, ::2]) * 2 * mx
    excl = np.kron(dist <= L.get('land_buffer_m', 500), np.ones((2, 2), bool))[:h, :w]
    fp = os.path.join(SKILL, 'config', f"{L['key']}_s1_static_px.png")
    if os.path.exists(fp):                 # jetty, trestle, buoy: bright on most passes (built by count.py --rebuild-static)
        sp = np.array(Image.open(fp)) > 0
        if sp.shape == (h, w): excl |= ndi.binary_dilation(sp, iterations=1)
    if L.get('exclusions'):
        g = json.load(open(os.path.join(SKILL, 'config', L['exclusions'])))
        excl |= rasterize([(f['geometry'], 1) for f in g['features']], out_shape=(h, w), transform=from_bounds(W, S, E, N, w, h)).astype(bool)
    return excl


def load_pass(L, key, P, cache):
    """Download (or read from cache) one S1 pass: VV dB on the S2 grid. Cache: cache/<loc>/<key>_s1.png (+ .meta.json)."""
    d0 = os.path.join(cache, L['key']); os.makedirs(d0, exist_ok=True)
    fq, fm = os.path.join(d0, f'{key}_s1.png'), os.path.join(d0, f'{key}_s1.meta.json')
    if os.path.exists(fm) and os.path.exists(fq):
        meta = json.load(open(fm)); q = np.array(Image.open(fq))
    else:
        vv = mosaic_rtc(L, P['items'], 'vv'); has = vv > 0
        db = np.where(has, 10 * np.log10(np.maximum(vv, 1e-7)), DB0)
        q = np.where(has, np.clip(np.round((db - DB0) * DBQ), 1, 255), 0).astype(np.uint8)
        meta = dict(location=L['key'], key=key, date=P['date'], time_utc=P['time'], orbit=P['orbit'], platform=P['platform'],
                    direction=P['direction'], tiles=[i.id for i in P['items']], polarisation='VV', product='sentinel-1-rtc gamma0')
        Image.fromarray(q).save(fq); json.dump(meta, open(fm, 'w'))
    return meta, q


def dbimg(q):
    return np.where(q > 0, q.astype(np.float32) / DBQ + DB0, np.nan)


def gray(q, lo=-25.0, hi=5.0):
    """Display stretch for SAR: dB lo..hi -> 0..255 grayscale (no data black)."""
    d = dbimg(q); g = np.clip((d - lo) / (hi - lo), 0, 1) * 255
    return np.where(np.isfinite(d), g, 0).astype(np.uint8)


def detect_s1(L, q, excl, regs):
    """All bright blobs inside the regions (raw: no static mask, no calibration). Length/width by PCA of the bright core."""
    c = s1cfg(); h, w = q.shape; mx, my = m_per_px(L)
    has = q > 0; d = dbimg(q)
    sea = ndi.binary_erosion(has, iterations=30) & ~excl
    small = d[::4, ::4]; sm = sea[::4, ::4]
    med = np.nanmedian(small[sm]) if sm.any() else -20
    fill = np.where(sm, small, med)
    bgs = ndi.median_filter(fill, size=15)
    clip = np.minimum(fill, bgs + 6)                               # bright ships do not inflate sigma
    m1 = ndi.uniform_filter(clip, 15); m2 = ndi.uniform_filter(clip * clip, 15)
    sig = np.sqrt(np.maximum(m2 - m1 * m1, 0))
    thr_s = bgs + np.maximum(c['thr_db'], c['thr_sigma'] * sig)
    B = np.kron(bgs, np.ones((4, 4), np.float32))[:h, :w]; TH = np.kron(thr_s, np.ones((4, 4), np.float32))[:h, :w]
    dd = np.where(sea, d - B, 0)
    det = sea & (np.nan_to_num(d, nan=-99) > TH)
    lab, n = ndi.label(ndi.binary_closing(det)); out = []
    anyreg = np.zeros((h, w), bool)
    for m in regs.values(): anyreg |= m
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        ys, xs = np.nonzero(lab[sl] == i)
        if len(ys) < c['min_px'] or len(ys) > 3000: continue
        ys = ys + sl[0].start; xs = xs + sl[1].start
        cy, cx = int(ys.mean()), int(xs.mean())
        if not anyreg[cy, cx]: continue
        v = dd[ys, xs]; pk = float(v.max())
        core = det[ys, xs]                                             # bright core = pixels over the threshold (no closing fill)
        if core.sum() >= 3: ys, xs = ys[core], xs[core]
        if len(ys) >= 2:
            P = np.vstack([xs * mx, ys * my]); cv = np.cov(P); wv, ev = np.linalg.eigh(cv)
            Ln = 4 * math.sqrt(max(wv[1], 0)) + mx; Wd = 4 * math.sqrt(max(wv[0], 0)) + mx
            pr = ev[:, 1] @ (P - P.mean(1, keepdims=True)); Lp = float(pr.max() - pr.min()) + mx
        else: Ln = Wd = Lp = mx
        cy, cx = int(ys.mean()), int(xs.mean()); lat, lon = px2ll(L, cx, cy)
        out.append(dict(lat=round(lat, 5), lon=round(lon, 5), len_raw=round(Ln), len_ptp=round(Lp), wid_raw=round(Wd), px=int((lab[sl] == i).sum()),
                        peak_db=round(pk, 1), cx=cx, cy=cy, regions=[k for k, m in regs.items() if m[cy, cx]]))
    out.sort(key=lambda s: -s['px']); keep = []
    for s in out:                                                       # sidelobes / split hulls
        if all(dist_m(s, k) > c['dedupe_m'] for k in keep): keep.append(s)
    return keep


def static_targets(passes, radius=50, frac=0.8):
    """Points that are bright at the same spot (within radius m) on >= frac of the passes: platforms, buoys, wrecks."""
    allp = [(k, b) for k, bl in passes.items() for b in bl]; cl = []
    for k, b in allp:
        for c in cl:
            if dist_m(b, c) < radius and k not in c['keys']:
                c['keys'].add(k); n = len(c['keys']); c['lat'] += (b['lat'] - c['lat']) / n; c['lon'] += (b['lon'] - c['lon']) / n; break
        else: cl.append(dict(lat=b['lat'], lon=b['lon'], keys={k}))
    N = len(passes)
    return [dict(lat=round(c['lat'], 5), lon=round(c['lon'], 5), frac=round(len(c['keys']) / N, 2)) for c in cl if N and len(c['keys']) >= frac * N]


def len_cal(L):
    """[a, b] of the S1 length correction: own fit, else the fit of L['len_cal_from'], else 'default' (shared), else none."""
    lc = s1cfg().get('len_cal', {})
    return lc.get(L['key']) or lc.get(L.get('len_cal_from', '')) or lc.get('default') or [1.0, 0.0]


def calibrate(L, length):
    a, b = len_cal(L)
    return a * length + b


def build_static_px(L, cache):
    """Pixels brighter than static_px_db on >= static_px_frac of the cached passes OF ONE ORBIT = fixed structures
    (jetty, trestle, buoy; their sidelobes differ by look direction, so each orbit is counted on its own and the masks are united).
    Ships at a berth stay less often than that, so they are kept. Saved as config/<loc>_s1_static_px.png."""
    c = s1cfg(); d0 = os.path.join(cache, L['key'])
    fs = sorted(x for x in os.listdir(d0) if x.endswith('_s1.png')) if os.path.isdir(d0) else []
    acc, n, shape = {}, {}, None
    for x in fs:
        q = np.array(Image.open(os.path.join(d0, x)))
        shape = shape or q.shape
        if q.shape != shape: continue
        fm = os.path.join(d0, x.replace('_s1.png', '_s1.meta.json'))
        orb = json.load(open(fm)).get('orbit') if os.path.exists(fm) else None
        if orb not in acc: acc[orb] = np.zeros(shape, np.uint16); n[orb] = np.zeros(shape, np.uint16)
        d = dbimg(q); ok = q > 0; acc[orb] += ok & (np.nan_to_num(d, nan=-99) > c.get('static_px_db', -6.0)); n[orb] += ok
    if not acc: return None
    sp = np.zeros(shape, bool)
    for o in acc:
        sp |= (acc[o] >= c.get('static_px_frac', 0.6) * np.maximum(n[o], 1)) & (n[o] >= 8)
    Image.fromarray((sp * 255).astype(np.uint8)).save(os.path.join(SKILL, 'config', f"{L['key']}_s1_static_px.png"))
    return int(sp.sum())
