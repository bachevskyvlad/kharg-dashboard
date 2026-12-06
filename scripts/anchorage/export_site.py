"""Build site/data/anchorage.json (Tanker Queue on the dashboard) from the Supabase view rv_anchorage_daily.
The file only mirrors the DB; nothing is computed here except the per-port series layout and the Kharg block kept in the old
shape for older pages and the API.

{
 "updated": "...Z", "method": "...", "first_date": "2017-...",
 "classes": {"vlcc": "VLCC ≥300 m", "suezmax": "Suezmax 260–290 m", "aframax": "Aframax 240–250 m", "panamax": "Panamax 220–230 m"},
 "ports": [{"key": "kharg", "name": "Kharg"}, ...],
 "series": {"kharg": [{"date", "sensor", "total", "vlcc", "suezmax", "aframax", "panamax", "new", "gone", "long", "reviewed"}, ...], ...},
 "records": [Kharg only, old fields: date total vlcc suezaframax small arrived departed (+ suezmax aframax panamax mr)]
}
In "records" the old 'small' and 'mr' fields carry Panamax (220–230 m): the new count has no ships under 220 m."""
import os, sys, json, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

OUT = os.path.join(C.REPO, 'site', 'data', 'anchorage.json')
COLS = 'port,date,time_utc,sensor,n_total,n_vlcc,n_suez,n_afra,n_pmax,n_sts_pairs,n_new,n_gone,n_long,status'


def build(rows):
    series = {p: [] for p in C.PORTS}
    for r in sorted(rows, key=lambda r: (r['port'], r['date'])):
        if r['port'] not in series: continue
        series[r['port']].append(dict(date=r['date'], sensor=r['sensor'], total=r['n_total'] or 0, vlcc=r['n_vlcc'] or 0,
                                      suezmax=r['n_suez'] or 0, aframax=r['n_afra'] or 0, panamax=r['n_pmax'] or 0,
                                      new=r['n_new'] or 0, gone=r['n_gone'] or 0, long=r['n_long'] or 0, reviewed=r['status'] != 'auto'))
    records = [dict(date=x['date'], total=x['total'], vlcc=x['vlcc'], suezaframax=x['suezmax'] + x['aframax'], small=x['panamax'],
                    arrived=x['new'], departed=x['gone'], suezmax=x['suezmax'], aframax=x['aframax'], panamax=x['panamax'], mr=x['panamax'])
               for x in series['kharg']]
    first = min((s[0]['date'] for s in series.values() if s), default=None)
    return dict(updated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                method='Sentinel-1 radar + Sentinel-2 optics (Copernicus); tankers from 220 m, length rounded up to 10 m; '
                       'one value per port and day, analyst-checked values win over automatic ones',
                first_date=first,
                classes=dict(vlcc='VLCC ≥300 m', suezmax='Suezmax 260–290 m', aframax='Aframax 240–250 m', panamax='Panamax 220–230 m'),
                ports=[dict(key=p, name=C.PORT_EN[p]) for p in C.PORTS], series=series, records=records)


def main():
    rows = C.DB().get_all(f'rv_anchorage_daily?select={COLS}&order=port,date')
    if not rows: C.fatal('rv_anchorage_daily is empty — nothing to export')
    out = build(rows)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, 'w'), separators=(',', ':'), ensure_ascii=False)
    return f'export_site: {len(rows)} rows ({", ".join(f"{p} {len(v)}" for p, v in out["series"].items())}) → site/data/anchorage.json'


if __name__ == '__main__':
    print(main())
