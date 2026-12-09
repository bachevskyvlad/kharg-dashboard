"""Iranian coastal strip: sea within R km of Iranian land (islands included) and nearer to Iran than to any other country.
Raster at 200 m in an equal-area projection, then polygonised, cut into tiles of 0.5 deg -> locations for count.py."""
import json, numpy as np, shapely
from shapely.geometry import shape, mapping, box
from shapely.ops import transform, unary_union
import pyproj
from scipy import ndimage as ndi
R_KM, RES = 22, 200
G = json.load(open('ne/adm0.geojson'))
want = ['Iran', 'Iraq', 'Kuwait', 'Saudi Arabia', 'Bahrain', 'Qatar', 'United Arab Emirates', 'Oman', 'Pakistan', 'Afghanistan', 'Turkmenistan', 'Turkey', 'Armenia', 'Azerbaijan']
geo = {f['properties']['ADMIN']: shape(f['geometry']) for f in G['features'] if f['properties']['ADMIN'] in want}
print(sorted(geo))
P = pyproj.Transformer.from_crs(4326, '+proj=laea +lat_0=27 +lon_0=55 +datum=WGS84', always_xy=True)
Pi = pyproj.Transformer.from_crs('+proj=laea +lat_0=27 +lon_0=55 +datum=WGS84', 4326, always_xy=True)
AOI = box(47.8, 23.8, 62.0, 30.8)
pg = {k: transform(P.transform, v.intersection(box(42, 18, 68, 36))) for k, v in geo.items()}
x0, y0, x1, y1 = transform(P.transform, AOI).bounds
W, H = int((x1 - x0) / RES), int((y1 - y0) / RES)
from rasterio import features
from rasterio.transform import from_origin
tr = from_origin(x0, y1, RES, RES)
iran = features.rasterize([pg['Iran']], (H, W), transform=tr).astype(bool)
other = features.rasterize([v for k, v in pg.items() if k != 'Iran'], (H, W), transform=tr).astype(bool)
di = ndi.distance_transform_edt(~iran) * RES; do = ndi.distance_transform_edt(~other) * RES
# sea = water connected to the open Gulf (inland lakes and marshes such as Hamun and Hoor al-Azim are dropped)
water = (~iran) & (~other); lab, n = ndi.label(water)
cx, cy = P.transform(52.0, 27.0); sea = lab == lab[int((y1 - cy) / RES), int((cx - x0) / RES)]
m = sea & (di <= R_KM * 1000) & (di <= do); keep = m
print('cells', m.sum(), 'kept', keep.sum(), 'area km2', keep.sum() * RES * RES / 1e6)
polys = [shape(g) for g, v in features.shapes(keep.astype('uint8'), mask=keep, transform=tr) if v == 1]
strip = unary_union(polys).simplify(150).intersection(transform(P.transform, box(47.9, 24.0, 61.9, 30.75)))
s4326 = transform(Pi.transform, strip)
json.dump(mapping(s4326), open('strip.geojson', 'w'))
# tiles
tiles = []
for lo in np.arange(48.0, 62.0, 0.5):
    for la in np.arange(24.0, 30.5, 0.5):
        b = box(lo, la, lo + 0.5, la + 0.5); g = s4326.intersection(b)
        if g.is_empty or transform(P.transform, g).area < 20e6: continue
        tiles.append(dict(id=f'coast_{lo:.1f}_{la:.1f}'.replace('.', ''), bbox=[round(v, 4) for v in g.bounds], area_km2=round(transform(P.transform, g).area / 1e6), geom=mapping(g)))
json.dump(tiles, open('tiles.json', 'w'))
print('tiles', len(tiles), 'total area', sum(t['area_km2'] for t in tiles))
