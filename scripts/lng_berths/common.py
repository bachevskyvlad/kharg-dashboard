"""Shared helpers of the LNG berth updater: paths, Planetary Computer STAC search, server-side crops, signed COG reads,
per-terminal rolling stores. Planetary Computer only (never CDSE). PC_SDK_SUBSCRIPTION_KEY is used when set (env only,
never printed); anonymous access works without it."""
import os, json, time, io, gzip, urllib.request, urllib.parse, urllib.error
import numpy as np

os.environ.setdefault('GDAL_HTTP_MAX_RETRY', '5'); os.environ.setdefault('GDAL_HTTP_RETRY_DELAY', '3')
os.environ.setdefault('GDAL_HTTP_TIMEOUT', '60'); os.environ.setdefault('GDAL_DISABLE_READDIR_ON_OPEN', 'EMPTY_DIR')
os.environ.setdefault('CPL_VSIL_CURL_ALLOWED_EXTENSIONS', '.tif,.TIF,.tiff')

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CONFIG = os.path.join(HERE, 'config')
REFS = os.path.join(HERE, 'refs')
STATE = os.path.join(HERE, 'state')
ROLLING = os.path.join(STATE, 'rolling')
PC_STAC = 'https://planetarycomputer.microsoft.com/api/stac/v1'
PC_DATA = 'https://planetarycomputer.microsoft.com/api/data/v1'


def _headers(extra=None):
    h = {'User-Agent': 'oilradar-lng-berths/1.0'}
    k = os.environ.get('PC_SDK_SUBSCRIPTION_KEY')
    if k:
        h['Ocp-Apim-Subscription-Key'] = k
    if extra:
        h.update(extra)
    return h


def http(url, body=None, tries=6, timeout=120, ok_codes_raise=(400, 404, 422)):
    """GET (body None) or POST JSON with retries and exponential back-off. Returns bytes."""
    data = json.dumps(body).encode() if body is not None else None
    hd = _headers({'Content-Type': 'application/json'} if body is not None else None)
    last = None
    for t in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hd), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in ok_codes_raise and t >= 1:
                raise
        except Exception as e:  # network, timeout
            last = e
        time.sleep(min(60, 3 * 2 ** t))
    raise last


def stac_search(collection, lon, lat, start, end, query=None, limit=500, extra=None):
    """All PC STAC items of `collection` over a point between two dates (inclusive, UTC), as raw feature dicts."""
    body = {'collections': [collection], 'intersects': {'type': 'Point', 'coordinates': [float(lon), float(lat)]},
            'datetime': f'{start}T00:00:00Z/{end}T23:59:59Z', 'limit': limit}
    if query:
        body['query'] = query
    if extra:
        body.update(extra)
    url, out = PC_STAC + '/search', []
    while True:
        r = json.loads(http(url, body))
        out += r.get('features', [])
        nx = [l for l in r.get('links', []) if l.get('rel') == 'next']
        if not nx or not r.get('features'):
            break
        if nx[0].get('method', 'GET') == 'POST' or 'body' in nx[0]:
            url, body = nx[0]['href'], nx[0].get('body', body)
        else:
            url, body = nx[0]['href'], None
            while url:
                r = json.loads(http(url)); out += r.get('features', [])
                n2 = [l for l in r.get('links', []) if l.get('rel') == 'next']
                url = n2[0]['href'] if n2 and r.get('features') else None
            break
    return out


def crop_url(collection, item_id, bbox, epsg, w, h, fmt='tif', **params):
    """URL of the PC data API /item/crop endpoint. bbox = (minx, miny, maxx, maxy) in `epsg`. Extra query params are passed
    through (assets may be a list; expression, rescale, resampling, asset_bidx, return_mask, nodata ...)."""
    q = dict(collection=collection, item=item_id, coord_crs=f'epsg:{epsg}', dst_crs=f'epsg:{epsg}')
    q.update({k: v for k, v in params.items() if v is not None})
    b = ','.join(str(x) for x in bbox)
    return f'{PC_DATA}/item/crop/{b}/{w}x{h}.{fmt}?' + urllib.parse.urlencode(q, doseq=True)


def crop_bytes(*a, timeout=120, tries=6, **k):
    return http(crop_url(*a, **k), timeout=timeout, tries=tries)


def read_tif(b):
    import rasterio
    with rasterio.open(io.BytesIO(b)) as D:
        return D.read().astype(np.float32)


def read_png(b):
    from PIL import Image
    return np.array(Image.open(io.BytesIO(b)))


def sign(href):
    """Signed URL of a PC asset (SAS token; the planetary_computer package uses PC_SDK_SUBSCRIPTION_KEY when set)."""
    import planetary_computer as pc
    return pc.sign(href)


def load_config(name):
    with open(os.path.join(CONFIG, name if name.endswith('.json') else name + '.json')) as f:
        return json.load(f)


def load_ref(stream, tid):
    f = os.path.join(REFS, stream, f'{tid}.npz')
    if not os.path.exists(f):
        return {}
    z = np.load(f, allow_pickle=False)
    return {k: z[k] for k in z.files}


def load_store(stream, tid):
    """Per-terminal rolling history of a detector (dict of numpy arrays); {} when none."""
    f = os.path.join(ROLLING, stream, f'{tid}.npz')
    if not os.path.exists(f):
        return {}
    z = np.load(f, allow_pickle=False)
    return {k: z[k] for k in z.files}


def save_store(stream, tid, store):
    d = os.path.join(ROLLING, stream); os.makedirs(d, exist_ok=True)
    f = os.path.join(d, f'{tid}.npz'); tmp = f + '.tmp.npz'
    np.savez_compressed(tmp, **store); os.replace(tmp, f)


def week_fri(ts):
    """W-FRI label (Saturday..Friday UTC week, labelled by its Friday) of a pandas Series of timestamps -> 'YYYY-MM-DD'."""
    import pandas as pd
    t = pd.to_datetime(ts, utc=True).dt.tz_convert(None).dt.normalize()
    return (t + pd.to_timedelta((4 - t.dt.weekday) % 7, unit='D')).dt.strftime('%Y-%m-%d')
