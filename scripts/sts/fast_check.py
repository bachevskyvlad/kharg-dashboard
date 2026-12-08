"""Checks that fastops gives bit-identical results to the slow originals (synthetic + any cached images).
Usage: python fast_check.py [cache_dir ...]"""
import sys, os, glob, time, numpy as np
from scipy import ndimage as ndi
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fastops

def eq(a, b, name):
    a, b = np.asarray(a), np.asarray(b)
    ok = a.shape == b.shape and a.dtype == b.dtype and np.array_equal(a, b)
    if not ok: print('MISMATCH', name, a.shape, b.shape, a.dtype, b.dtype); sys.exit(1)

rng = np.random.default_rng(7); t_slow = t_fast = 0
print('numba', fastops.HAVE_NUMBA)
for t in range(6):                                    # median: S2-like (thirds), S1-like (dB levels), with flat fill areas
    a = (rng.integers(0, 766, (300 + 97 * t, 400 + 53 * t)) / 3).astype(np.float32)
    a[: 40 * t] = np.float32(101.5)
    b = (rng.integers(1, 256, a.shape) / np.float32(4) - 30).astype(np.float32)
    for x in (a, b):
        s = time.time(); r0 = ndi.median_filter(x, size=15); t_slow += time.time() - s
        s = time.time(); r1 = fastops.median15(x); t_fast += time.time() - s
        eq(r0, r1, f'median {t}')
print('median ok', round(t_slow, 1), 's ->', round(t_fast, 1), 's')
for t in range(20):                                   # percentile on uint8 bands
    rgb = rng.integers(0, 256, (3, 200 + t, 300), dtype=np.uint8)
    if t % 3 == 0: rgb[:, :100] = 0
    has = rng.random(rgb.shape[1:]) > (0.05 * t)
    eq(np.percentile(rgb.astype(np.float32)[:, has], [1, 99.9]), fastops.percentile_u8(rgb, has, [1, 99.9]), f'pct {t}')
print('percentile ok')
files = [f for c in sys.argv[1:] for f in glob.glob(os.path.join(c, '*', '*.scl.png'))][:12]
jpgs = [f for c in sys.argv[1:] for f in glob.glob(os.path.join(c, '*', '*.jpg'))][:6]
for f in files:
    try: scl = np.array(Image.open(f))
    except OSError: continue          # pruned by a running history job
    eq(np.isin(scl, [3, 8, 9, 10]), fastops.inset(scl, [3, 8, 9, 10]), 'isin ' + f)
    land = ndi.binary_closing(np.isin(scl, [2, 4, 5, 7]), iterations=2); lab, n = ndi.label(land)
    if n: eq(np.isin(lab, 1 + np.nonzero(ndi.sum(land, lab, range(1, n + 1)) >= 5000)[0]), fastops.keep_big(land, lab, n, 5000), 'keep ' + f)
    c = np.isin(scl, [3, 8, 9, 10]); lab, n = ndi.label(c)
    if n: eq(np.isin(lab, 1 + np.nonzero(ndi.sum(c, lab, range(1, n + 1)) >= 40)[0]), fastops.keep_big(c, lab, n, 40), 'keepc ' + f)
print('masks ok on', len(files), 'cached SCL')
import s2lib
for f in jpgs:                                       # stretch on real image data (cached JPEG used as the raw bands)
    try: rgb = np.array(Image.open(f).convert("RGB")).transpose(2, 0, 1).copy(); has = rgb.sum(0) > 3
    except OSError: continue
    x = rgb.astype(np.float32); lo, hi = np.percentile(x[:, has], [1, 99.9])
    ref = (np.clip((x - lo) / (hi - lo + 1e-6), 0, 1) ** 0.75 * 255).astype(np.uint8).transpose(1, 2, 0)
    new, (lo2, hi2) = s2lib.stretch(rgb, has)
    eq(ref, new, 'stretch ' + f); assert (float(lo), float(hi)) == (lo2, hi2)
    g = rgb.transpose(1, 2, 0).astype(np.float32).mean(2)[::4, ::4]
    eq(ndi.median_filter(g, size=15), fastops.median15(g), 'median real ' + f)
print('stretch + median ok on', len(jpgs), 'real images')
print('ALL IDENTICAL')
