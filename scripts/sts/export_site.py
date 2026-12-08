"""Build site/data/sts.json (STS tab on the dashboard) from Supabase rv_sts_daily and rv_sts_events. The file only mirrors the DB.

{
 "updated": "...Z", "method": "...", "first_date": "2017-...",
 "zones": [{"key": "kharg", "name": "Kharg"}, ...],
 "events": [["2026-11-13", "2026-11-18", "bandar_abbas", 3, 1], ...],   # one row per STS event: first and last image day, zone,
                                                                        # images, 1 = analyst confirmed / 0 = automatic candidate
 "looks": {"bandar_abbas": {"2026-11": 14, ...}, ...}                   # usable images per zone and month (how often we could see)
}
An event = the same pair spot (within 700 m) on consecutive images; only S2 optics starts one, S1 radar only extends it (count.states). Events the analyst rejected
on every image, and events seen only next to cumulus clouds, are left out."""
import os, sys, json, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

OUT = os.path.join(C.REPO, 'site', 'data', 'sts.json')


def build(daily, events):
    looks = {p: {} for p in C.PORTS}
    for r in daily:
        if r['zone'] in looks: m = r['date'][:7]; looks[r['zone']][m] = looks[r['zone']].get(m, 0) + 1
    ev = sorted([[e['first_seen'], e['last_seen'], e['zone'], e['n_scenes'], 1 if e['confirmed'] else 0]
                 for e in events if e['zone'] in looks and not e['rejected'] and not e['cloud_only']])
    first = min((r['date'] for r in daily), default=None)
    return dict(updated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                method='Sentinel-1 radar + Sentinel-2 optics (Copernicus); two hulls alongside seen as one wide target; '
                       'the same spot on consecutive images = one event; automatic candidates unless marked confirmed',
                first_date=first, zones=[dict(key=p, name=C.PORT_EN[p]) for p in C.PORTS], events=ev, looks=looks)


def main():
    db = C.DB()
    daily = db.get_all('rv_sts_daily?select=zone,date&order=zone,date')
    if not daily: C.fatal('rv_sts_daily is empty — nothing to export')
    events = db.get_all('rv_sts_events?select=event_id,zone,first_seen,last_seen,n_scenes,confirmed,rejected,cloud_only&order=first_seen')
    out = build(daily, events)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, 'w'), separators=(',', ':'), ensure_ascii=False)
    return f'export_site: {len(daily)} zone-days, {len(out["events"])} STS events → site/data/sts.json'


if __name__ == '__main__':
    print(main())
