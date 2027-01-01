"""Review page for LNG export-stop alerts: images of the loading berths for every terminal the status step flags, so an
analyst can say by eye whether the plant stopped. Run by Claude on the Mac (not in the pipeline); the page is published
as a private artifact and the verdicts go into scripts/lng_exports/reviews.json.

For each terminal: the latest Sentinel-1 radar (RTC, VV) and Sentinel-2 optical images of the last 4 weeks, and two
images from before the last month on which the detector saw a carrier, to show what a loaded berth looks like. Under each image: what the detector counted on that pass, when it is the same pass. Planetary Computer only.

  python scripts/lng_exports/review.py --out DIR                    # all terminals with status "checking" in lng_exports.json
  python scripts/lng_exports/review.py --out DIR --add freeport:2022-06-30 --add idku   # also these (terminal[:date])
"""
import os, sys, io, json, math, argparse, datetime as dt, html
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'scripts/lng_berths'))
import common as C  # noqa: E402

HALF_M = 1500
PX = 420


def bbox(lat, lon, half=HALF_M):
    dlat = half / 111320
    dlon = half / (111320 * math.cos(math.radians(lat)))
    return (lon - dlon, lat - dlat, lon + dlon, lat + dlat)


def utm(lat, lon):
    return (32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1


def berth_points(tid, stream, reg):
    """(lat, lon) of each loading berth from the detector configs (grid pixel -> UTM -> degrees), else the registry point."""
    from pyproj import Transformer
    c = C.load_config(stream)['terminals'].get(tid, {})
    pts = []
    try:
        if stream == 'exp_us':
            g = c['grid']
            back = Transformer.from_crs(g['epsg'], 4326, always_xy=True)
            for b in c['berths']:
                cx, cy = b['s2'][:2]
                lo, la = back.transform(g['x0'] + (cx + 0.5) * g['res'], g['y0'] - (cy + 0.5) * g['res'])
                pts.append((la, lo))
        elif stream == 'exp_afam':
            pts = [(b['lat'], b['lon']) for b in c['berths']]
        elif stream == 'exp_runo':
            lat, lon, half, res = c['lat'], c['lon'], c['half_m'], c['res_m']
            e = utm(lat, lon)
            x, y = Transformer.from_crs(4326, e, always_xy=True).transform(lon, lat)
            x0, y0 = round((x - half) / res) * res, round((y + half) / res) * res
            back = Transformer.from_crs(e, 4326, always_xy=True)
            for r_, c_ in c['berth_centres_rc']:
                lo, la = back.transform(x0 + (c_ + 0.5) * res, y0 - (r_ + 0.5) * res)
                pts.append((la, lo))
    except Exception as ex:
        print('  berth points failed', tid, ex)
    if not pts:
        pts = [(reg[tid]['lat'], reg[tid]['lon'])]
    return pts


def centre(pts):
    return float(np.mean([p[0] for p in pts])), float(np.mean([p[1] for p in pts]))


def chip(kind, item_id, lat, lon, pts=()):
    """JPEG bytes of a crop of one scene around the terminal with rings on the berths, or None."""
    from PIL import Image, ImageDraw
    if kind == 's2':
        p = dict(assets='visual')
        coll = 'sentinel-2-l2a'
    else:
        p = dict(assets='vv', rescale='0,0.3')
        coll = 'sentinel-1-rtc'
    try:
        b = C.crop_bytes(coll, item_id, bbox(lat, lon), 4326, PX, PX, fmt='png', tries=3, **p)
    except Exception as e:
        print('  crop failed', item_id, str(e)[:120])
        return None
    im = Image.open(io.BytesIO(b)).convert('RGB')
    a = np.asarray(im)
    if (a.max(axis=2) == 0).mean() > 0.5:  # mostly outside the scene
        return None
    # the crop endpoint takes the box in 4326 and returns it in 4326 (linear in degrees over 3 km)
    x0, y0, x1, y1 = bbox(lat, lon)
    dr = ImageDraw.Draw(im)
    rr = 260 / (2 * HALF_M) * PX
    for la, lo in pts:
        px, py = (lo - x0) / (x1 - x0) * PX, (y1 - la) / (y1 - y0) * PX
        dr.ellipse((px - rr, py - rr, px + rr, py + rr), outline=(255, 214, 0), width=2)
    out = io.BytesIO()
    im.save(out, 'JPEG', quality=82)
    return out.getvalue()


def scenes(lat, lon, start, end):
    s1 = C.stac_search('sentinel-1-rtc', lon, lat, start, end)
    s2 = C.stac_search('sentinel-2-l2a', lon, lat, start, end, query={'eo:cloud_cover': {'lte': 60}})
    s1 = sorted(s1, key=lambda i: i['properties']['datetime'], reverse=True)
    s1u, seen1 = [], set()
    for i in s1:  # one scene per pass (neighbouring frames of the same pass overlap the point)
        k = i['properties']['datetime'][:13]
        if k not in seen1:
            seen1.add(k); s1u.append(i)
    s1 = s1u
    s2 = sorted(s2, key=lambda i: (i['properties']['datetime'][:10], -i['properties'].get('eo:cloud_cover', 100)), reverse=True)
    seen, s2u = set(), []
    for i in s2:  # one tile per day
        d = i['properties']['datetime'][:10]
        if d not in seen:
            seen.add(d); s2u.append(i)
    return s1, s2u


def det_count(obs, when, sensor):
    """Carriers the detector counted on the same pass (same day, same sensor family), or None."""
    d = obs[(obs.t.dt.strftime('%Y-%m-%d') == when[:10]) & (obs.sensor.str[:2] == sensor)]
    if d.empty:
        return None
    return int(d.berths_occupied.iloc[0])


def build_item(tid, at, reg, obs, X, outdir):
    r = reg[tid]
    pts = berth_points(tid, r['stream'], reg)
    lat, lon = centre(pts)
    B = int(r['n_berths'])
    at_d = dt.date.fromisoformat(at)
    o = obs[obs.terminal_id == tid].sort_values('t')
    now_s1, now_s2 = scenes(lat, lon, str(at_d - dt.timedelta(days=28)), str(at_d))
    picks = [('s1', i) for i in now_s1[:5]] + [('s2', i) for i in now_s2[:3]]
    # what a loaded berth looks like: the two latest passes with a carrier before the last month, optical first
    base = o[(o.t <= pd.Timestamp(at_d) - pd.Timedelta(days=30)) & (o.berths_occupied > 0)].tail(60)
    usual = []
    for sen in ('s2', 's1'):
        for d in base[base.sensor.str[:2] == sen].t.dt.strftime('%Y-%m-%d').unique()[::-1]:
            if len(usual) >= 2:
                break
            a1, a2 = scenes(lat, lon, d, d)
            lst = a2 if sen == 's2' else a1
            if lst:
                usual.append((sen, lst[0]))
    rows = []

    def one(arg):
        grp, (sen, it) = arg
        jpg = chip(sen, it['id'], lat, lon, pts)
        if jpg is None:
            return None
        when = it['properties']['datetime']
        fn = f"img/{tid}_{at}_{sen}_{when[:19].replace(':', '')}.jpg"
        with open(os.path.join(outdir, fn), 'wb') as f:
            f.write(jpg)
        cc = it['properties'].get('eo:cloud_cover')
        return dict(group=grp, sensor=sen, when=when[:16].replace('T', ' '), src=fn, det=det_count(o, when, sen),
                    cloud=None if cc is None else round(cc))

    with ThreadPoolExecutor(6) as ex:
        for res in ex.map(one, [('now', p) for p in picks] + [('usual', p) for p in usual]):
            if res:
                rows.append(res)
    # monthly strip, 24 months to `at`
    m = o.set_index('t').berths_occupied.resample('MS').agg(['mean', 'size'])
    m = m[(m.index > pd.Timestamp(at_d) - pd.DateOffset(months=24)) & (m.index <= pd.Timestamp(at_d))]
    strip = [[i.strftime('%Y-%m'), None if s < 2 else round(float(v), 2), int(s)] for i, (v, s) in m.iterrows()]
    seq = o[o.t <= pd.Timestamp(at_d) + pd.Timedelta(hours=23, minutes=59)].tail(12)
    last12 = [[t.strftime('%Y-%m-%d'), s[:2], int(v)] for t, s, v in zip(seq.t, seq.sensor, seq.berths_occupied)]
    st = next((x for x in X['terminals'] if x['id'] == tid), None) if X else None
    return dict(id=tid, at=at, name=(st or {}).get('name', r['name']), country=(st or {}).get('country', r['country']), berths=B,
                status=st, images=rows, strip=strip, last12=last12)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--add', action='append', default=[], help='terminal[:YYYY-MM-DD]')
    ap.add_argument('--only-add', action='store_true')
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, 'img'), exist_ok=True)
    reg = json.load(open(os.path.join(ROOT, 'scripts/lng_berths/config/terminals.json')))['terminals']
    reg = {x['id']: x for x in (reg if isinstance(reg, list) else reg.values())}
    X = json.load(open(os.path.join(ROOT, 'site/data/lng_exports.json')))
    obs = pd.read_csv(os.path.join(ROOT, 'scripts/lng_berths/state/observations.csv.gz'),
                      usecols=['stream', 'terminal_id', 'sensor', 'datetime_utc', 'valid', 'berths_occupied'])
    obs = obs[obs.stream.str.startswith('exp') & (obs.valid == 1)].dropna(subset=['berths_occupied'])
    obs['t'] = pd.to_datetime(obs.datetime_utc, utc=True).dt.tz_convert(None)
    items = [] if a.only_add else [(x['id'], X['as_of']) for x in X['terminals'] if x['status'] == 'checking']
    for s in a.add:
        tid, _, d = s.partition(':')
        items.append((tid, d or X['as_of']))
    out = []
    for tid, at in items:
        print('review', tid, at)
        out.append(build_item(tid, at, reg, obs, X, a.out))
    with open(os.path.join(a.out, 'items.json'), 'w') as f:
        json.dump({'as_of': X['as_of'], 'items': out}, f, indent=1)
    print('wrote', len(out), 'items,', sum(len(i['images']) for i in out), 'images')


if __name__ == '__main__':
    main()
