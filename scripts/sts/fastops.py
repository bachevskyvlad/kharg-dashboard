"""Faster drop-in versions of the heavy array steps in s2lib/s1lib. Every function returns exactly what the slow
original returns (bit for bit); fast_check.py tests that. Without numba the median falls back to scipy.

median15(a)        = ndi.median_filter(a, size=15)                    (mode 'reflect')
inset(a, vals)     = np.isin(a, vals)                                 (uint8 via a lookup table)
keep_big(lab, n, k)= np.isin(lab, 1 + np.nonzero(ndi.sum(m, lab, range(1, n + 1)) >= k)[0])
percentile_u8(x, has, qs) = np.percentile(x.astype(float32)[:, has], qs)  (from a histogram, no float copy)
"""
import numpy as np
from numpy.lib import _function_base_impl as _fb
from scipy import ndimage as ndi

try:
    import numba

    @numba.njit(cache=True)
    def _median_ranks(r, k, nb):
        # Huang sliding-histogram median on integer ranks; r is the input padded by k//2 (symmetric)
        H, W = r.shape; h, w = H - k + 1, W - k + 1; out = np.empty((h, w), np.int32); need = (k * k) // 2 + 1
        hist = np.zeros(nb, np.int32)
        for y in range(h):
            hist[:] = 0
            for yy in range(y, y + k):
                for xx in range(k):
                    hist[r[yy, xx]] += 1
            m = 0; c = hist[0]
            while c < need:
                m += 1; c += hist[m]
            out[y, 0] = m
            for x in range(1, w):
                for yy in range(y, y + k):
                    vo = r[yy, x - 1]; hist[vo] -= 1
                    if vo <= m: c -= 1
                    vi = r[yy, x + k - 1]; hist[vi] += 1
                    if vi <= m: c += 1
                while c < need:
                    m += 1; c += hist[m]
                while c - hist[m] >= need:
                    c -= hist[m]; m -= 1
                out[y, x] = m
        return out
    HAVE_NUMBA = True
except Exception:                                    # GitHub runner without numba: same result, slower
    HAVE_NUMBA = False


def median15(a, k=15):
    if not HAVE_NUMBA or a.ndim != 2 or min(a.shape) <= k or np.isnan(a).any():
        return ndi.median_filter(a, size=k)
    u, inv = np.unique(a, return_inverse=True)       # the median depends only on order: work on ranks, map back
    if len(u) > 4096:
        return ndi.median_filter(a, size=k)
    r = np.pad(inv.reshape(a.shape).astype(np.int32), k // 2, mode='symmetric')   # scipy 'reflect' == numpy 'symmetric'
    return u[_median_ranks(r, k, len(u))].astype(a.dtype)


def inset(a, vals):
    if a.dtype != np.uint8: return np.isin(a, vals)
    lut = np.zeros(256, bool); lut[np.asarray(vals, dtype=np.int64)] = True
    return lut[a]


def keep_big(m, lab, n, min_px):
    """Components of lab (1..n, from ndi.label(m)) with at least min_px pixels of m."""
    sz = np.bincount(lab.ravel(), minlength=n + 1)   # label k covers only m pixels, so its count == ndi.sum(m, lab, k)
    keep = sz >= min_px; keep[0] = False
    return keep[lab]


def percentile_u8(rgb, has, qs):
    """np.percentile(rgb.astype(np.float32)[:, has], qs) for a uint8 (bands, h, w) array, without the float copy."""
    hist = np.zeros(256, np.int64)
    for b in range(rgb.shape[0]):
        hist += np.bincount(rgb[b][has], minlength=256)
    n = int(hist.sum()); cum = np.cumsum(hist)
    q = np.true_divide(qs, np.float32(100))                        # as np.percentile does for float32 data
    vi = np.asanyarray(_fb._QuantileMethods['linear']['get_virtual_index'](n, q))
    prev, nxt = _fb._get_indexes(np.empty(0, np.float32), vi, n)
    at = lambda i: np.searchsorted(cum, np.where(i < 0, n + i, i), side='right').astype(np.float32)   # sorted[i]
    gamma = _fb._get_gamma(vi, prev, _fb._QuantileMethods['linear'])
    return _fb._lerp(at(prev), at(nxt), gamma)
