"""Tanker passes through the Hormuz and Jask gates on Sentinel-2 (rv_fleet_passes rows), the 6-month study's rules made automatic.
  python3 gate_passes.py OUT_DIR [OUT_DIR ...] scripts/fleet/passes/gates_s2.json
OUT_DIR = output of the oilradar-exits-gate count.py (zones hormuz, irlane, corridor, jaskgate); its s2lib is imported from
$EXITS_GATE_SCRIPTS (default ~/.claude/skills/oilradar-exits-gate/scripts). The JSON goes into rv_fleet_passes via
`fleet.py --passes` (fleet_backfill.yml). Checked against the June-November 2026 manual review: all 31 confirmed passes found,
6 more (no wake on a closer look) -> 37.
A pass = a ship with a wake (moving), heading out of or into the Gulf, hull >= 215 m (class from the hull length rounded up to
10 m), not seen at the same spot (<= 300 m) on 2 or more other scenes of the zone within 12 days (that is a ship at anchor), one per
1.5 km per date across the overlapping gate boxes."""
import os, sys, json, math, collections, datetime as dt
sys.path.insert(0, os.environ.get('EXITS_GATE_SCRIPTS', os.path.expanduser('~/.claude/skills/oilradar-exits-gate/scripts')))
import s2lib
GATES = ['hormuz', 'irlane', 'corridor', 'jaskgate']
HULL_MIN, SPOT_M, SPOT_DAYS, DUP_KM = 215, 300, 12, 1.5


def cls(L):
    L = math.ceil(L / 10) * 10
    return 'VLCC' if L >= 300 else 'SUEZ' if L >= 260 else 'AFRA' if L >= 240 else 'PMAX'


def side(z, lat):
    if z == 'irlane': return 'iran'
    if z == 'hormuz': return 'iran' if lat >= 26.65 else 'lane'
    if z == 'corridor': return 'lane' if lat < 26.35 else 'open'
    return 'coast' if lat >= 25.2 else 'open'


def km(a, b):
    return math.hypot((a['lat'] - b['lat']) * 111.0, (a['lon'] - b['lon']) * 111.0 * math.cos(math.radians(26)))


def main(outs, dst):
    cfg = s2lib.load_cfg(); rows = []
    for out in outs:
      for z in GATES:
          scenes = [s2lib.add_wake2(sc, out, cfg) if sc.get('status') in ('ok', 'partial') else sc for sc in s2lib.load_scenes(z, out)]
          scenes = [sc for sc in scenes if sc.get('status') in ('ok', 'partial')]
          fx = [(a, b) for a, b, _ in s2lib.fixed_spots(z, out, cfg, scenes)]
          seen = {sc['date']: [dict(lat=c['lat'], lon=c['lon']) for c in sc.get('cands') or [] if c.get('len', 0) >= 150] for sc in scenes}
          for sc in scenes:
              d0 = dt.date.fromisoformat(sc['date'])
              near = {d: L for d, L in seen.items() if d != sc['date'] and abs((dt.date.fromisoformat(d) - d0).days) <= SPOT_DAYS}
              for s in s2lib.ships_of(sc, cfg, fx):
                  hl = s.get('hull_len') or s['len']
                  if s['motion'] != 'moving' or s['dir'] not in ('out', 'in') or hl < HULL_MIN: continue
                  if sum(1 for L in near.values() if any(km(s, p) * 1000 <= SPOT_M for p in L)) >= 2: continue   # at anchor
                  t = (sc.get('time') or '0000').replace(':', '')[:4]
                  rows.append(dict(pass_id=f"{z}_{sc['date']}_{t}_{s['lat']:.4f}_{s['lon']:.4f}", gate='jask' if z == 'jaskgate' else 'hormuz',
                                   side=side(z, s['lat']), date=sc['date'], time_utc=sc.get('time'), direction=s['dir'],
                                   lat=round(s['lat'], 5), lon=round(s['lon'], 5), length_m=int(round(hl)), cls=cls(hl),
                                   heading=s['heading'], deck=None, zone=z))
    rows.sort(key=lambda r: (r['date'], -r['length_m'])); keep = []   # also drops the same scene read from two OUT_DIRs
    for r in rows:
        if any(k['date'] == r['date'] and km(k, r) < DUP_KM for k in keep): continue
        keep.append(r)
    for r in keep: r.pop('zone')
    json.dump(keep, open(dst, 'w'), indent=0)
    c = collections.Counter((r['date'][:7], r['gate'], r['direction']) for r in keep)
    print(len(rows), 'raw', len(keep), 'passes'); print(sorted(c.items())[-12:])


if __name__ == '__main__':
    main(sys.argv[1:-1], sys.argv[-1])
