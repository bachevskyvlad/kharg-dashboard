"""Qatar step of pipeline.yml: ships at the six LNG berths of Ras Laffan port, counted on Sentinel-2 (optics) and Sentinel-1 (radar).

  1. search Planetary Computer for the passes of the period (no key needed; PC_SDK_SUBSCRIPTION_KEY is used by the package when set);
  2. read one small window per scene from the COGs (cached in QATAR_WORK);
  3. per berth: 1 ship / 0 empty / null not readable. Footprints and thresholds are frozen in config.json (made by calibrate.py),
     nothing is derived from the scenes of the run;
  4. merge into site/data/lng_qatar.json by scene time (history is never dropped), recompute weekly and monthly averages;
  5. site/data/lng_qatar_latest.jpg: true-colour crop of the newest pass with all berths readable on optics.
A count is "a ship at an LNG berth": the type of ship is not visible at 10 m. No tonnes, no exports here.
Nothing is written when nothing changed, so the pipeline does not commit and deploy for nothing.
usage: python scripts/qatar/run.py [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--dry-run] [--workers N]"""
import os, sys, json, time, argparse, tempfile, collections, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import numpy as np

os.environ.update(GDAL_HTTP_MAX_RETRY='5', GDAL_HTTP_RETRY_DELAY='2', GDAL_HTTP_TIMEOUT='60', GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR')
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(ROOT, 'site', 'data', 'lng_qatar.json'); JPG = os.path.join(ROOT, 'site', 'data', 'lng_qatar_latest.jpg')
WORK = os.environ.get('QATAR_WORK') or os.path.join(tempfile.gettempdir(), 'qatar')
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
S2, S1 = 'sentinel-2-l2a', 'sentinel-1-rtc'
CFG = json.load(open(os.path.join(HERE, 'config.json')))
W = CFG['window']; BERTHS = CFG['berths']


# ── catalogue and pixels ──────────────────────────────────────────────────────
def search(col, start, end):
    """STAC items over the port, one request per calendar year (long backfills), with retries."""
    import pystac_client
    out, a, b = [], dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    while a <= b:
        e = min(b, dt.date(a.year, 12, 31))
        for k in range(4):
            try:
                cat = pystac_client.Client.open(STAC)
                got = list(cat.search(collections=[col], intersects={'type': 'Point', 'coordinates': CFG['point']}, datetime=f'{a}/{e}', limit=200).items())
                break
            except Exception:
                if k == 3: raise
                time.sleep(5 * (k + 1))
        out += got; a = e + dt.timedelta(days=1)
    return out


def read(item, asset):
    """The config window of one asset as a 2-D array (0 = no data), or None when it cannot be read. Cached by item id."""
    import rasterio, planetary_computer as pc
    from rasterio.windows import Window
    f = os.path.join(WORK, f"{item.id}_{asset}.npy")
    if os.path.exists(f): return np.load(f)
    for k in range(4):
        try:
            with rasterio.open(pc.sign(item.assets[asset].href)) as D:          # signed at read time: tokens expire within the hour
                T = D.transform; c, r = (W['x0'] - T.c) / W['res'], (T.f - W['y0']) / W['res']
                if D.crs.to_string() != W['crs'] or abs(T.a - W['res']) > 1e-6 or abs(c - round(c)) + abs(r - round(r)) > 1e-3:
                    print(f'{item.id}: other grid ({D.crs}, {T.a} m), skipped'); return None
                a = D.read(1, window=Window(round(c), round(r), W['w'], W['h']), boundless=True, fill_value=0)
            a = np.where(np.isfinite(a) & (a > 0), a, 0)
            os.makedirs(WORK, exist_ok=True); tmp = f'{f}.{os.getpid()}.tmp.npy'; np.save(tmp, a); os.replace(tmp, f)
            return a
        except Exception as e:
            err = e; time.sleep(2 * k + 1)
    print(f'{item.id} {asset}: not read ({str(err)[:120]})'); return None


def baseline(item):
    """Processing baseline of an S2 item; without it the offset is unknown and the item must not be used."""
    return float(item.properties['s2:processing_baseline'])


def s2_offset(item):
    """Baseline 04.00 (Jan 2022) added 1000 DN to every L2A band; Planetary Computer serves the raw values."""
    return 1000 if baseline(item) >= 4 else 0


def s2_band(items, asset):
    """One date: newest processing first, gaps filled from the other items. Reflectance * 10000; 0 = no data or black water."""
    acc = None
    for it in sorted(items, key=lambda i: (baseline(i), i.id), reverse=True):
        a = read(it, asset)
        if a is None: continue
        a = np.where(a > 1, np.maximum(a.astype(np.int32) - s2_offset(it), 1), 0)
        acc = a if acc is None else np.where(acc == 0, a, acc)
        if (acc > 0).all(): break
    return acc


def s1_band(items, asset):
    """One pass (consecutive slices merged) in dB, NaN = no data."""
    acc = None
    for it in items:
        a = read(it, asset)
        if a is None: continue
        acc = a if acc is None else np.where(acc == 0, a, acc)
        if (acc > 0).all(): break
    return None if acc is None else np.where(acc > 0, 10 * np.log10(np.maximum(acc, 1e-4)), np.nan)


# ── the rule ──────────────────────────────────────────────────────────────────
def raster(poly):
    """Polygon in metres of the window CRS -> mask of the pixels whose centre is inside."""
    import warnings
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    warnings.filterwarnings('ignore', message='Dataset has no geotransform')          # rasterio warns although the transform is given
    return rasterize([({'type': 'Polygon', 'coordinates': [poly + [poly[0]]]}, 1)], out_shape=(W['h'], W['w']),
                     transform=from_origin(W['x0'], W['y0'], W['res'], W['res'])).astype(bool)


def berth_px(b):
    return (b['xy'][0] - W['x0']) / W['res'] - .5, (W['y0'] - b['xy'][1]) / W['res'] - .5


_M = {}
def masks():
    """Footprints and, for optics, the open water and the pier around each berth (static mask: 255 water, 128 pier; inside ring_m)."""
    if not _M:
        from PIL import Image
        from scipy import ndimage as ndi
        O = CFG['optics']; static = np.array(Image.open(os.path.join(HERE, O['static_mask'])))
        yy, xx = np.mgrid[:W['h'], :W['w']]; _M['s2'] = [raster(b['optics']) for b in BERTHS]
        away = ~ndi.binary_dilation(np.logical_or.reduce(_M['s2']), iterations=O['ring_gap_px'])
        near = [np.hypot(xx - berth_px(b)[0], yy - berth_px(b)[1]) <= O['ring_m'] / W['res'] for b in BERTHS]
        _M['ring'] = [(static == 255) & away & n for n in near]; _M['pier'] = [(static == 128) & n for n in near]
        _M['s1'] = [{(o, p): (raster(v['poly']), v['db']) for o, e in b.get('radar', {}).items() for p, v in e.items()} for b in BERTHS]
    return _M


def optics(nir):
    """B08: share of the berth footprint brighter than the water around it. Not readable: cloud or glint over the water, haze that hides
    the pier itself, a share too close to one half."""
    O = CFG['optics']; m = masks(); out = []
    for M, R, P in zip(m['s2'], m['ring'], m['pier']):
        if (nir[P] == 0).mean() > .05: out.append(None); continue      # swath edge; judged on the pier, because clear water can be 0 too
        w = nir[R]
        lo, base, hi = np.percentile(w, [10, 50, 90]); s = float((nir[M] > base + max(O['min_dn'], hi - lo)).mean())
        clear = base < O['max_water_dn'] and hi - lo < O['max_water_spread_dn'] and np.median(nir[P]) - base > O['min_pier_dn'] and not O['unsure'][0] < s < O['unsure'][1]
        out.append(int(s > .5) if clear else None)
    return out


def radar(vv, vh, orbit):
    """Mean backscatter of the footprint against the frozen threshold of this orbit; VV and VH must agree. When the open water around the
    berth is itself as bright as the threshold (radio interference, common on orbit 137 in 2019-2022) the berth is not readable."""
    out = []; m = masks()
    for e, R in zip(m['s1'], m['ring']):
        v = []
        for p, a in (('vv', vv), ('vh', vh)):
            if (str(orbit), p) not in e: break
            M, db = e[(str(orbit), p)]; x = a[M]
            if np.isnan(x).any() or np.median(a[R]) > db - CFG['radar_water_margin_db']: break
            v.append(int(x.mean() > db))
        out.append(v[0] if len(v) == 2 and v[0] == v[1] else None)
    return out


def total(date, occ):
    """Ships at the berths in service on that date; None when one of them was not readable."""
    v = [o for o, b in zip(occ, BERTHS) if b['from'] is None or date >= b['from']]
    return sum(v) if v and None not in v else None


# ── passes ────────────────────────────────────────────────────────────────────
def group(items, src):
    g = collections.defaultdict(list)
    for i in items:
        if src == 's1' and str(i.properties.get('sat:relative_orbit')) not in CFG['radar_orbits']: continue
        g[(i.datetime.strftime('%Y-%m-%d'), i.properties.get('sat:relative_orbit'))].append(i)
    return sorted(g.items(), key=lambda e: e[0][0])


def score(e):
    """(pass row, items) or None when the scene could not be read: one bad scene never stops the step."""
    try: return _score(e)
    except Exception as x: print(f'{e[0]}: skipped ({x!r:.200})'); return None


def _score(e):
    (date, orbit), items = e; s2 = items[0].collection_id == S2
    t = min(i.datetime for i in items).strftime('%H:%M')
    if s2:
        a = s2_band(items, 'B08')
        if a is None: return None
        occ = optics(a)
    else:
        a, b = s1_band(items, 'vv'), s1_band(items, 'vh')
        if a is None or b is None: return None
        occ = radar(a, b, orbit)
    occ = [o if b['from'] is None or date >= b['from'] else None for o, b in zip(occ, BERTHS)]
    return [date, t, 's2' if s2 else 's1', total(date, occ), occ], items


def minutes(p):
    return dt.datetime.fromisoformat(f'{p[0]}T{p[1]}').timestamp() / 60


def merge(old, new):
    """New rows replace rows of the same sensor within 10 min (a slice that arrives later can shift the pass time a little).
    Rows written before a berth was added to config.json get null for it."""
    by = collections.defaultdict(list)
    for p in old: by[(p[0], p[2])].append(p[:4] + [p[4] + [None] * (len(BERTHS) - len(p[4]))])
    for p in new:
        k = (p[0], p[2]); by[k] = [q for q in by[k] if abs(minutes(q) - minutes(p)) > 10] + [p]
    return sorted((p for v in by.values() for p in v), key=lambda p: (p[0], p[1], p[2]))


def averages(passes, key, after, min_n):
    """[period, average ships at berth, passes]: sum over berths of the mean occupancy; a pass counts when any berth was readable."""
    g = collections.defaultdict(list)
    for p in passes:
        if any(o is not None for o in p[4]): g[key(p[0])].append(p)
    out, k, last = [], key(passes[0][0]), key(passes[-1][0])
    while k <= last:
        v = g.get(k, []); end = (dt.date.fromisoformat(after(k) if len(after(k)) == 10 else after(k) + '-01') - dt.timedelta(days=1)).isoformat(); m = []
        for i, b in enumerate(BERTHS):
            if b['from'] is not None and end < b['from']: continue
            o = [p[4][i] for p in v if p[4][i] is not None]; m.append(np.mean(o) if o else None)
        out.append([k, round(float(sum(m)), 1) if len(v) >= min_n and None not in m else None, len(v)]); k = after(k)
    return out


def monday(d):
    d = dt.date.fromisoformat(d); return (d - dt.timedelta(days=d.weekday())).isoformat()


def next_week(d):
    return (dt.date.fromisoformat(d) + dt.timedelta(days=7)).isoformat()


def next_month(m):
    y, k = map(int, m.split('-')); return f'{y + k // 12}-{k % 12 + 1:02d}'


# ── picture ───────────────────────────────────────────────────────────────────
def picture(items, date):
    """True colour from B04/B03/B02, thin outline and number on each berth."""
    from PIL import Image, ImageDraw, ImageFont
    P = CFG['picture']; c0, r0, c1, r1 = P['crop_px']; z = P['width'] / (c1 - c0); rgb = [s2_band(items, b) for b in ('B04', 'B03', 'B02')]
    if any(x is None for x in rgb): return None
    x = np.clip(np.stack(rgb, -1)[r0:r1, c0:c1] / P['white_dn'], 0, 1) ** P['gamma']
    im = Image.fromarray((x * 255).astype(np.uint8)).resize((P['width'], round((r1 - r0) * z)), Image.LANCZOS); d = ImageDraw.Draw(im)
    for b in BERTHS:
        if b['from'] is not None and date < b['from']: continue
        q = [(((X - W['x0']) / W['res'] - c0) * z, ((W['y0'] - Y) / W['res'] - r0) * z) for X, Y in b['outline']]
        d.line(q + [q[0]], fill=(255, 255, 255), width=1)
        lx, ly = ((b['label'][0] - W['x0']) / W['res'] - c0) * z, ((W['y0'] - b['label'][1]) / W['res'] - r0) * z
        d.text((lx, ly), str(b['n']), fill=(255, 255, 255), font=ImageFont.load_default(20), anchor='mm', stroke_width=2, stroke_fill=(0, 0, 0))
    return im


def main():
    ap = argparse.ArgumentParser(); today = dt.datetime.now(dt.timezone.utc).date()
    ap.add_argument('--from', dest='start', default=(today - dt.timedelta(days=20)).isoformat()); ap.add_argument('--to', default=today.isoformat())
    ap.add_argument('--dry-run', action='store_true', help='count and print, write nothing'); ap.add_argument('--workers', type=int, default=16)
    a = ap.parse_args()
    old = json.load(open(OUT)) if os.path.exists(OUT) else {}
    new, failed, clear = [], [], None
    for src, col in (('s2', S2), ('s1', S1)):
        try: g = group(search(col, a.start, a.to), src)
        except Exception as e: failed.append(src); print(f'{src}: search failed ({str(e)[:200]})'); continue
        with ThreadPoolExecutor(a.workers) as ex: res = list(ex.map(score, g))
        ok = [r for r in res if r]; new += [r[0] for r in ok]
        print(f'{src}: {len(g)} passes {a.start}..{a.to}, read {len(ok)}')
        if g and not ok: failed.append(src)
        if src == 's2': clear = next((r for r in reversed(ok) if r[0][3] is not None), None)
    for p in sorted(new, key=lambda p: p[:3])[-25:]: print(' ', p[0], p[1], p[2], 'ships', p[3], p[4])
    if len(failed) == 2: sys.exit('FATAL: both sources failed, nothing written')
    passes = merge(old.get('passes', []), new)
    if not passes: sys.exit('FATAL: no passes')
    out = dict(first_date=passes[0][0], berths=len(BERTHS), passes=passes, weekly=averages(passes, monday, next_week, 2),
               monthly=averages(passes, lambda d: d[:7], next_month, 3), image=old.get('image'))
    im = None
    if clear and (not out['image'] or not os.path.exists(JPG) or [clear[0][0], clear[0][1]] > [out['image']['date'], out['image']['time']]):
        im = picture(clear[1], clear[0][0])
        if im: out['image'] = dict(file='/data/' + os.path.basename(JPG), date=clear[0][0], time=clear[0][1], ships=clear[0][3])
    print('last weeks', out['weekly'][-4:], '\nlast months', out['monthly'][-4:], '\nimage', out['image'], '(new)' if im else '')
    if {k: v for k, v in old.items() if k != 'updated'} == json.loads(json.dumps(out)): print('nothing new, files not touched'); return
    if a.dry_run: print('dry run: nothing written'); return
    out = dict(updated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), **out)
    if im: im.save(JPG, quality=CFG['picture']['quality'], optimize=True)
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as f: json.dump(out, f, separators=(',', ':'))
    os.replace(tmp, OUT); print(f'{OUT}: {len(passes)} passes')


if __name__ == '__main__':
    main()
