"""Build site/data/berths.json (Berths tab on the dashboard) from the Supabase view rv_berth_daily. The file only mirrors the DB.

{
 "updated": "...Z", "method": "...", "first_date": "2017-...",
 "classes": {...},
 "berths": [{"key": "kharg_sea_island", "name": "Kharg Sea Island", "site": "kharg"}, ...],
 "series": {"kharg_sea_island": [{"date", "sensor", "total", "vlcc", "suezmax", "aframax", "panamax", "small", "new", "gone", "reviewed"}, ...], ...},
 "cargo_mb": {"VLCC": 2.0, ...},
 "loadings": [["2026-11-26", "2026-12-01", "lavan", "PMAX", 3], ...]   # one row per loading: first and last image day, site, class, images
}
A loading = the same tanker at one berth on consecutive images (common.visits): seen on several images, it counts once."""
import os, sys, json, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

OUT = os.path.join(C.REPO, 'site', 'data', 'berths.json')
COLS = 'berth,date,time_utc,sensor,n_total,n_vlcc,n_suez,n_afra,n_pmax,n_small,n_sts_pairs,n_new,n_gone,status'


CARGO_MB = dict(VLCC=2.0, SUEZ=1.0, AFRA=0.7, PMAX=0.5, SMALL=0.3, UNK=0.7)   # typical cargo by class, million barrels


def build(rows, loads=()):
    series = {p: [] for p in C.PORTS}
    for r in sorted(rows, key=lambda r: (r['berth'], r['date'])):
        if r['berth'] not in series: continue
        series[r['berth']].append(dict(date=r['date'], sensor=r['sensor'], total=r['n_total'] or 0, vlcc=r['n_vlcc'] or 0,
                                       suezmax=r['n_suez'] or 0, aframax=r['n_afra'] or 0, panamax=r['n_pmax'] or 0, small=r['n_small'] or 0,
                                       new=r['n_new'] or 0, gone=r['n_gone'] or 0, reviewed=r['status'] != 'auto'))
    first = min((s[0]['date'] for s in series.values() if s), default=None)
    return dict(updated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                method='Sentinel-1 radar + Sentinel-2 optics (Copernicus); tankers from 150 m at the berth or buoy, length rounded up to 10 m; '
                       'one value per berth and day, analyst-checked values win over automatic ones',
                first_date=first,
                classes=dict(vlcc='VLCC ≥300 m', suezmax='Suezmax 260–290 m', aframax='Aframax 240–250 m', panamax='Panamax 220–230 m',
                             small='150–210 m'),
                berths=[dict(key=p, name=C.PORT_EN[p], site=C.SITE[p]) for p in C.PORTS], series=series, cargo_mb=CARGO_MB,
                loadings=[[v['start'], v['last'], v['site'], v['cls'], v['n_obs']] for v in loads])


def main():
    rows = C.DB().get_all(f'rv_berth_daily?select={COLS}&order=berth,date')
    if not rows: C.fatal('rv_berth_daily is empty — nothing to export')
    obs = C.DB().get_all('rv_berth_obs?select=obs_id,berth,date,time_utc&order=obs_id')
    ships = C.DB().get_all('rv_berth_ships?select=obs_id,n,lat,lon,length_m,cls,counted,source,decision&order=obs_id,n')
    out = build(rows, C.visits(obs, ships))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, 'w'), separators=(',', ':'), ensure_ascii=False)
    return f'export_site: {len(rows)} rows ({", ".join(f"{p} {len(v)}" for p, v in out["series"].items())}) , {len(out["loadings"])} loadings → site/data/berths.json'


if __name__ == '__main__':
    print(main())
