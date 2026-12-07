"""Shared Sentinel-2 code for the anchorage skill: STAC search, tile mosaic, SCL clear fraction,
land/water mask, ship detection, ship matching between dates.
Detector lineage: coast/sts/year/ba_year.py -> atlas/review_mock.py detect(), with the fixes listed in SKILL.md."""
import os, json, math, numpy as np
from scipy import ndimage as ndi
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
os.environ.update(GDAL_HTTP_MAX_RETRY='5', GDAL_HTTP_RETRY_DELAY='3', GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR')
SKILL = os.path.dirname(os.path.abspath(__file__))   # config/ sits next to the code
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"


def config():
    return json.load(open(os.path.join(SKILL, 'config', 'locations.json')))


def location(key):
    c = config(); L = dict(c['locations'][key]); L['key'] = key; L['det'] = {**c['detector'], **L.get('detector', {})}; return L   # per-berth overrides


def grid(L):
    W, S, E, N = L['bbox']; r = L['det']['res_deg']
    return W, S, E, N, r, int(round((E - W) / r)), int(round((N - S) / r))


def m_per_px(L):
    W, S, E, N, r, w, h = grid(L)
    return r * 111320 * math.cos(math.radians((S + N) / 2)), r * 111320


def px2ll(L, cx, cy):
    W, S, E, N, r, w, h = grid(L); return N - (cy + .5) * r, W + (cx + .5) * r


def ll2px(L, lon, lat):
    W, S, E, N, r, w, h = grid(L); return (lon - W) / r, (N - lat) / r


def catalog():
    import pystac_client, planetary_computer as pc
    return pystac_client.Client.open(STAC, modifier=pc.sign_inplace)


def search_dates(L, start, end, cat=None):
    """{date: [items]} of all S2 L2A acquisitions touching the frame."""
    cat = cat or catalog()
    by = {}
    for it in cat.search(collections=["sentinel-2-l2a"], bbox=L['bbox'], datetime=f'{start}/{end}').items():
        by.setdefault(it.datetime.strftime('%Y-%m-%d'), []).append(it)
    return by


def mosaic(L, items, asset, nearest):
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.transform import from_bounds
    from rasterio.enums import Resampling
    W, S, E, N, r, w, h = grid(L); T = from_bounds(W, S, E, N, w, h); acc = None
    for it in items:
        with rasterio.open(it.assets[asset].href) as src:
            with WarpedVRT(src, crs='EPSG:4326', transform=T, width=w, height=h, nodata=0,
                           resampling=Resampling.nearest if nearest else Resampling.bilinear) as v:
                a = v.read()
        if acc is None: acc = a
        else:
            m = (acc.max(0) <= 1) & (a.max(0) > 1); acc[:, m] = a[:, m]  # PC fills swath gaps with 1, not 0
    return acc


def poly_mask(L, pts):
    from rasterio.features import rasterize
    from rasterio.transform import from_bounds
    W, S, E, N, r, w, h = grid(L)
    return rasterize([({'type': 'Polygon', 'coordinates': [list(pts) + [pts[0]]]}, 1)], out_shape=(h, w),
                     transform=from_bounds(W, S, E, N, w, h)).astype(bool)


def region_masks(L):
    m = {k: poly_mask(L, p) for k, p in L['regions'].items()}
    if L.get('count_regions'):          # a site with several berths: 'count' = any of them
        m['count'] = np.logical_or.reduce([m[k] for k in L['count_regions']])
    return m


def cloud_mask(L, scl):
    """SCL 3/8/9/10, minus components < cloud_min_px: bright ship decks are often labelled cloud."""
    d = L['det']; cloud = np.isin(scl, d['cloud_classes']); lab, n = ndi.label(cloud)
    if n:
        sz = ndi.sum(cloud, lab, range(1, n + 1)); cloud = np.isin(lab, 1 + np.nonzero(sz >= d['cloud_min_px'])[0])
    return cloud


def exclusion_mask(L, scl):
    """Land from SCL (big components only, so ships are not 'land'), buffered land_buffer_m, plus any static exclusion file."""
    from rasterio.features import rasterize
    from rasterio.transform import from_bounds
    W, S, E, N, r, w, h = grid(L); mx, my = m_per_px(L)
    land = ndi.binary_closing(np.isin(scl, [2, 4, 5, 7]), iterations=2); lab, n = ndi.label(land)
    land = np.isin(lab, 1 + np.nonzero(ndi.sum(land, lab, range(1, n + 1)) >= 5000)[0]) if n else np.zeros_like(land)
    dist = ndi.distance_transform_edt(~land[::2, ::2]) * 2 * mx
    excl = np.kron(dist <= L.get('land_buffer_m', 500), np.ones((2, 2), bool))[:h, :w]
    if L.get('exclusions'):
        g = json.load(open(os.path.join(SKILL, 'config', L['exclusions'])))
        excl = excl | rasterize([(f['geometry'], 1) for f in g['features']], out_shape=(h, w),
                                transform=from_bounds(W, S, E, N, w, h)).astype(bool)
    return excl


def region_stats(L, has, cloud, excl, regs):
    d = L['det']; out = {}
    for k, m in regs.items():
        cov = float(has[m].mean()); sea = m & has & ~excl; cf = float(cloud[sea].mean()) if sea.any() else 1.0
        clear = 1 - cf
        st = 'ok' if cov >= d['date_ok']['cov'] and clear >= d['date_ok']['clear'] else \
             ('partial' if cov >= d['date_ok']['cov'] and clear >= d['date_partial']['clear'] else 'skip')
        out[k] = dict(cov=round(cov, 3), clear=round(clear, 3), status=st)
    return out


def stretch(rgb, has):
    x = rgb.astype(np.float32); lo, hi = np.percentile(x[:, has], [1, 99.9]) if has.any() else (0, 255)
    return (np.clip((x - lo) / (hi - lo + 1e-6), 0, 1) ** 0.75 * 255).astype(np.uint8).transpose(1, 2, 0), (float(lo), float(hi))


def load_scene(L, date, cache, items=None, cat=None):
    """Download (or read from cache) one date: SCL, stretched true colour, masks, per-region clear stats.
    Cache: cache/<loc>/<date>.scl.png, <date>.jpg, <date>.meta.json. A date where every region is 'skip'
    after the SCL screen is cached without the true-colour image."""
    d0 = os.path.join(cache, L['key']); os.makedirs(d0, exist_ok=True)
    fm, fs, fj = (os.path.join(d0, f'{date}{x}') for x in ('.meta.json', '.scl.png', '.jpg'))
    regs = region_masks(L)
    if os.path.exists(fm):
        meta = json.load(open(fm))
        if meta.get('skip'): return meta, None
        scl = np.array(Image.open(fs)); img = np.array(Image.open(fj).convert('RGB'))
    else:
        items = items if items is not None else search_dates(L, date, date, cat).get(date, [])
        meta = dict(location=L['key'], date=date, tiles=[i.id for i in items],
                    time_utc=items[0].datetime.strftime('%H:%M') if items else None)
        if not items:
            meta['skip'] = 'no S2 item'; json.dump(meta, open(fm, 'w')); return meta, None
        scl = mosaic(L, items, 'SCL', True)[0]
        scl[scl == 1] = 0  # SCL 1 'saturated/defective' fills swath gaps on PC: treat as no data
        has = scl > 0; cloud = cloud_mask(L, scl); excl = exclusion_mask(L, scl)
        st = region_stats(L, has, cloud, excl, regs)
        if all(v['status'] == 'skip' for v in st.values()):
            meta.update(skip='cloud or no data (SCL screen)', regions=st); json.dump(meta, open(fm, 'w')); return meta, None
        rgb = mosaic(L, items, 'visual', False)
        scl[rgb.sum(0) <= 3] = 0
        img, meta['stretch'] = stretch(rgb, scl > 0); del rgb
        Image.fromarray(scl).save(fs); Image.fromarray(img).save(fj, quality=90)
        img = np.array(Image.open(fj).convert('RGB'))   # count on the cached JPEG, so a re-run gives the same lengths
        json.dump(meta, open(fm, 'w'))
    has = scl > 0; cloud = cloud_mask(L, scl); excl = exclusion_mask(L, scl)
    meta['regions'] = region_stats(L, has, cloud, excl, regs)
    fp = os.path.join(SKILL, 'config', f"{L['key']}_s2_static_px.png")
    static = (np.array(Image.open(fp)) > 0) if os.path.exists(fp) else None
    if static is not None and static.shape != has.shape: static = None
    return meta, dict(img=img, scl=scl, has=has, cloud=cloud, excl=excl, regs=regs, static=static)


def cls(L, length):
    for name, lo in L['det']['classes']:
        if length >= lo: return name
    return 'меньше 150 м'


def detect(L, S):
    """Bright compact blobs over the local water background inside the counting regions.
    Returns ships (len >= keep_len_min) with lat/lon/len/wid/px/contrast/regions; 'counted' = len_min <= len <= len_max."""
    d = L['det']; img = S['img']; h, w = img.shape[:2]; mx, my = m_per_px(L)
    g = img.astype(np.float32).mean(2)
    has_e = ndi.binary_erosion(S['has'], iterations=30)                  # swath-edge artefacts
    sea = has_e & ~S['excl'] & ~ndi.binary_dilation(S['cloud'], iterations=10)
    small = g[::4, ::4]; sm = sea[::4, ::4]
    fill = np.where(sm, small, np.median(small[sm]) if sm.any() else 0)     # land/cloud do not pull the background
    bgs = ndi.median_filter(fill, size=15)
    B = np.kron(bgs, np.ones((4, 4), np.float32))[:h, :w]
    diff = g - B
    det = (diff > 22) & sea
    det = ndi.binary_closing(det)
    if d.get('open_px'):   # berths: cut thin bright lines (trestles, buoy hoses) so a moored hull is not one blob with the jetty/coast
        st = np.ones((2 * d['open_px'] + 1,) * 2, bool)
        det = ndi.binary_dilation(ndi.binary_opening(det, structure=st), structure=st) & det
    if S.get('static') is not None: det &= ~S['static']          # fixed bright structures (pier heads, platforms), after the cut
    if S.get('static') is not None and 'static_near' not in S: S['static_near'] = ndi.binary_dilation(S['static'], iterations=2)
    lab, n = ndi.label(det); out = []
    anyreg = np.zeros((h, w), bool)
    for m in S['regs'].values(): anyreg |= m
    bright = []                                                            # every bright speck, for the cloud-field test
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        ys, xs = np.nonzero(lab[sl] == i)
        if len(ys) < 4 or len(ys) > 1500: continue
        ys = ys + sl[0].start; xs = xs + sl[1].start
        cy, cx = int(ys.mean()), int(xs.mean())
        dv = diff[ys, xs]; pk = float(np.percentile(dv, 90))
        if pk < d['contrast_min']: continue                                # faint: slick edges, glint, haze
        bright.append((cx * mx, cy * my))
        if len(ys) < 8 or not anyreg[cy, cx]: continue
        core = dv > max(22.0, d['core_frac'] * pk)                          # shed the glint halo around bright hulls
        if core.sum() >= 8:
            ys, xs = ys[core], xs[core]
        cv = np.cov(np.vstack([xs * mx, ys * my])); wv, _ = np.linalg.eigh(cv)
        Ln = 4 * math.sqrt(max(wv[1], 0)) + mx; Wd = 4 * math.sqrt(max(wv[0], 0)) + mx
        single = d['keep_len_min'] <= Ln <= d['len_max'] and Wd <= d['wid_max'] and Ln / Wd >= d['ratio_min']  # hulls are long and thin
        P_ = d['pair']   # two hulls side by side (STS) = one wide blob; flagged only: small cumulus puffs pass the same shape test
        pair = (not single) and P_['len'][0] <= Ln <= P_['len'][1] and P_['wid'][0] <= Wd <= P_['wid'][1] \
            and P_['ratio'][0] <= Ln / Wd <= P_['ratio'][1] and pk >= P_['contrast_min']
        if os.environ.get('S2DEBUG') and anyreg[int(ys.mean()), int(xs.mean())]:
            print('blob', len(ys), 'L', round(Ln), 'W', round(Wd), 'ratio', round(Ln / Wd, 2), 'pk', round(pk), 'fillw', round(len(ys) * mx * my / Ln, 1), 'single', single, 'pair', pair)
        if not (single or pair): continue
        if len(ys) * mx * my / Ln < d.get('fill_wid_min', 0): continue   # mean width = area / length: a hose or wake streak is a thin line
        near = float(S['static_near'][ys, xs].mean()) if S.get('static_near') is not None else 0.0
        if near > d.get('static_near_max', 1.0): continue          # the blob lies on the jetty line itself (a pier, not a hull alongside)
        cy, cx = int(ys.mean()), int(xs.mean())
        lat, lon = px2ll(L, cx, cy)
        red = float((img[ys, xs, 0].astype(int) - img[ys, xs, 2].astype(int)).mean())
        out.append(dict(lat=round(lat, 5), lon=round(lon, 5), len=round(Ln), wid=round(Wd), px=len(ys), contrast=round(pk),
                        red=round(red), near_static=round(near, 2), cx=cx, cy=cy, regions=[k for k, m in S['regs'].items() if m[cy, cx]],
                        counted=bool(d['len_min'] <= Ln) and not pair, cls='STS-пара?' if pair else cls(L, Ln), pair=bool(pair)))
    # small cumulus fields: SCL often calls them water; many bright specks within 1 km = cloud field, not an anchorage
    field = np.zeros((h // 10 + 1, w // 10 + 1), bool)                    # 100 m grid
    if bright:
        from scipy.spatial import cKDTree
        P = np.array(bright); T = cKDTree(P)
        nbp = T.query_ball_point(P, d['field_radius_m'], return_length=True) - 1
        for (x, y) in P[nbp >= d['field_max']]: field[int(y / my / 10), int(x / mx / 10)] = True
        field = ndi.binary_dilation(field, structure=np.ones((3, 3), bool), iterations=int(d['field_radius_m'] / 100))
        if out:
            nb = T.query_ball_point(np.array([(s['cx'] * mx, s['cy'] * my) for s in out]), d['field_radius_m'], return_length=True)
            for s, k in zip(out, nb): s['neighbours'] = int(k) - 1
            out = [s for s in out if s['neighbours'] < d['field_max']]
    # share of each region's open water hidden by such cloud fields (SCL misses them): lowers 'clear'
    fz = np.kron(field, np.ones((10, 10), bool))[:h, :w]
    S['field_frac'] = {k: round(float(fz[m & sea].mean()), 3) if (m & sea).any() else 0.0 for k, m in S['regs'].items()}
    # one hull split in two (deck + bow, or ship + its shadow side): keep the bigger blob within dedupe_m
    out.sort(key=lambda s: -s['px']); keep = []
    for s in out:
        if all(dist_m(s, k) > d['dedupe_m'] for k in keep): keep.append(s)
    return sorted(keep, key=lambda s: -s['lat'])


def dist_m(a, b):
    C = math.cos(math.radians((a['lat'] + b['lat']) / 2))
    return math.hypot((a['lat'] - b['lat']) * 111320, (a['lon'] - b['lon']) * 111320 * C)


def match(A, B, dmax=700):
    """Greedy nearest matching of two ship lists within dmax metres. Returns pairs [(i, j, d)], unmatched A idx, unmatched B idx."""
    cand = sorted((dist_m(a, b), i, j) for i, a in enumerate(A) for j, b in enumerate(B))
    ua, ub, pairs = set(range(len(A))), set(range(len(B))), []
    for dd, i, j in cand:
        if dd > dmax: break
        if i in ua and j in ub: pairs.append((i, j, dd)); ua.discard(i); ub.discard(j)
    return pairs, sorted(ua), sorted(ub)


def diff_map(L, S):
    """Brightness over the local water background (same as detect)."""
    img = S['img']; h, w = img.shape[:2]
    g = img.astype(np.float32).mean(2)
    has_e = ndi.binary_erosion(S['has'], iterations=30)
    sea = has_e & ~S['excl'] & ~ndi.binary_dilation(S['cloud'], iterations=10)
    small = g[::4, ::4]; sm = sea[::4, ::4]
    fill = np.where(sm, small, np.median(small[sm]) if sm.any() else 0)
    B = np.kron(ndi.median_filter(fill, size=15), np.ones((4, 4), np.float32))[:h, :w]
    return g - B, sea


def build_static_px(L, cache, frac=None, min_n=20):
    """S2 pixels bright over water on >= frac (detector.static_px_frac) of the clear cached dates = fixed structures; a busy berth's ships stay below it. Saved as config/<loc>_s2_static_px.png."""
    frac = frac or L['det'].get('static_px_frac', 0.85)
    d0 = os.path.join(cache, L['key']); acc = n = None
    for x in sorted(os.listdir(d0)) if os.path.isdir(d0) else []:
        if not x.endswith('.jpg'): continue
        meta, S = load_scene(L, x[:10], cache)
        if S is None or meta['regions'].get('count', {}).get('status') != 'ok': continue
        df, sea = diff_map(L, S)
        if acc is None: acc = np.zeros(df.shape, np.uint16); n = np.zeros(df.shape, np.uint16)
        if df.shape != acc.shape: continue
        acc += (df > 22) & sea; n += sea
    if acc is None or n.max() < min_n: return None
    sp = (acc >= frac * np.maximum(n, 1)) & (n >= min_n)
    Image.fromarray((sp * 255).astype(np.uint8)).save(os.path.join(SKILL, 'config', f"{L['key']}_s2_static_px.png"))
    return int(sp.sum())
