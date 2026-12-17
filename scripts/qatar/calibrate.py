"""Makes the frozen numbers of config.json (footprints, radar thresholds, static mask of water and pier) from the whole archive. Run by hand only, never in
the pipeline: after it, config.json does not depend on the scenes of a run.
  optics: pixels that are sometimes a ship and sometimes water near the berth centre give the position and
          axis of a moored ship -> rectangle 240 x 40 m inside the hull (pier, dolphins and loading arms stay outside);
  radar:  per orbit and polarisation, the ~200 pixels with the largest change between empty and occupied -> polygon; threshold = Otsu.
To add a berth: put {"n": 7, "xy": [x, y] (EPSG:32639, centre of a ship at the berth), "label": [x, y], "from": "YYYY-MM-DD" = first day
in service} into config.json "berths" (widen "window" if needed, the cache must then be emptied) and run
  python scripts/qatar/calibrate.py --berths 7     # a berth needs some months of ships; without --berths all are recalibrated
then repeat the backfill (run.py --from <that day>). Before "from" the berth is null and does not enter totals or averages."""
import os, re, json, argparse, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from scipy import ndimage as ndi
from PIL import Image
from rasterio.warp import transform
import run as Q

ap = argparse.ArgumentParser(); ap.add_argument('--from', dest='start', default='2018-01-01'); ap.add_argument('--to', default=dt.date.today().isoformat())
ap.add_argument('--berths', help='numbers to calibrate, default all (also rebuilds the static mask)'); ap.add_argument('--workers', type=int, default=24)
a = ap.parse_args(); C, W = Q.CFG, Q.W; todo = [b for b in Q.BERTHS if not a.berths or str(b['n']) in a.berths.split(',')]
yy, xx = np.mgrid[:W['h'], :W['w']]


def poly(mask):
    """Convex polygon (metres, window CRS) around the pixels of a mask."""
    from shapely.geometry import MultiPoint
    r, c = np.nonzero(mask); pts = [(x + i, y + j) for x, y in zip(c, r) for i in (0, 1) for j in (0, 1)]
    return [[float(W['x0'] + x * W['res']), float(W['y0'] - y * W['res'])] for x, y in list(MultiPoint(pts).convex_hull.exterior.coords)[:-1]]


def hull(mask, length, width):
    """Rectangle (metres, window CRS) at the centre and along the long axis of a mask."""
    r, c = np.nonzero(mask); P = np.vstack([W['x0'] + (c + .5) * W['res'], W['y0'] - (r + .5) * W['res']]); m = P.mean(1)
    v = np.linalg.eigh(np.cov(P))[1]; u, t = v[:, 1] * length / 2, v[:, 0] * width / 2
    return [[round(float(x), 1) for x in p] for p in (m + u + t, m + u - t, m - u - t, m - u + t)]


def blob(m, cx, cy):
    """The connected piece of a mask at the berth centre, else the largest one."""
    lab, n = ndi.label(m)
    if not n: raise SystemExit(f'no footprint near {cx:.0f},{cy:.0f}')
    i = lab[int(cy) - 3:int(cy) + 4, int(cx) - 3:int(cx) + 4]; i = i[i > 0]
    return lab == (np.bincount(i).argmax() if i.size else 1 + np.argmax(ndi.sum(m, lab, range(1, n + 1))))


def stack(src, col, fn):
    g = Q.group(Q.search(col, a.start, a.to), src)
    with ThreadPoolExecutor(a.workers) as ex: r = list(ex.map(fn, g))
    k = [i for i, x in enumerate(r) if x is not None and np.isfinite(x).all()]
    return [g[i][0] for i in k], np.stack([r[i] for i in k]).astype(np.float32)


# optics
key, A = stack('s2', Q.S2, lambda e: Q.s2_band(e[1], 'B08'))
dark = np.percentile(A, 30, axis=0); water = ndi.binary_erosion(dark < max(240, np.percentile(dark, 5) + 120), iterations=2)
w = A[:, water]; lo, base, hi = np.percentile(w, [20, 50, 80], axis=1); ok = (base < 500) & (hi - lo < 240)
G = A[ok] - base[ok][:, None, None] > C['optics']['min_dn']; f = G.mean(0); print('optics', len(A), 'scenes, clear', int(ok.sum()))
if not a.berths: Image.fromarray(np.where(water & (f < .02), 255, np.where(f > .9, 128, 0)).astype(np.uint8)).save(os.path.join(Q.HERE, C['optics']['static_mask']), optimize=True)
for b in todo:
    cx, cy = Q.berth_px(b); near = np.hypot(xx - cx, yy - cy) <= 19; top = np.percentile(f[near & (f < .85)], 97)
    m = blob(near & (f > max(.02, .45 * top)) & (f < .9), cx, cy); s = G[:, Q.raster(hull(m, 240, 40))].mean(1)     # first guess: changing pixels
    m = blob((np.hypot(xx - cx, yy - cy) <= 25) & (G[s > .6].mean(0) - G[s < .4].mean(0) > .5), cx, cy)                    # then ship minus empty
    b['optics'] = hull(m, 240, 40); b['outline'] = hull(m, 340, 70); u = np.subtract(b['optics'][0], b['optics'][3])
    b['lon'], b['lat'] = [round(v[0], 5) for v in transform(W['crs'], 'EPSG:4326', *([float(x)] for x in np.mean(b['optics'], 0)))]
    print(b['n'], 'optics: ship px', int(m.sum()), 'axis %.0f deg, scenes with / without a ship' % (np.degrees(np.arctan2(u[1], u[0])) % 180), int((s > .6).sum()), int((s < .4).sum()))

# radar
from skimage.filters import threshold_otsu
key, A = stack('s1', Q.S1, lambda e: np.stack([Q.s1_band(e[1], 'vv'), Q.s1_band(e[1], 'vh')])); orb = np.array([str(o) for d, o in key])
sea = np.median(A[:, :, water], axis=2)
for b in todo:
    cx, cy = Q.berth_px(b); near = np.hypot(xx - cx, yy - cy) <= 20; b['radar'] = {}
    for o in C['radar_orbits']:
        q = orb == o; q &= (sea < np.median(sea[q], axis=0) + 5).all(1); V = A[q]; b['radar'][o] = {}         # without passes full of radio interference
        for i, p in enumerate(('vv', 'vh')):
            p15, p85 = np.percentile(V[:, i], [15, 85], axis=0); r = ndi.gaussian_filter(p85 - p15, 1); m = near & (r >= np.percentile(r[near], 82))
            lab, n = ndi.label(m); P = poly(lab == 1 + np.argmax(ndi.sum(m, lab, range(1, n + 1)))); v = V[:, i][:, Q.raster(P)].mean(1); th = float(threshold_otsu(v))
            u, d = v[v > th], v[v <= th]; b['radar'][o][p] = dict(poly=P, db=round(th, 2))
            print(b['n'], o, p, 'passes', len(v), 'px', int(Q.raster(P).sum()), 'threshold %.2f dB, separation %.1f sd, occupied %.2f' % (th, (u.mean() - d.mean()) / np.sqrt((u.var() + d.var()) / 2), (v > th).mean()))

txt = json.dumps(C, indent=1)
txt = re.sub(r'\[\s+(-?[\d.]+),\s+(-?[\d.]+)\s+\]', r'[\1, \2]', txt); txt = re.sub(r'\],\s+\[', '], [', txt)
open(os.path.join(Q.HERE, 'config.json'), 'w').write(txt + '\n')
