"""Apply the analyst's STS decision lines (from the review page) to the stored rows.
usage: apply_review.py 'STS OK bandar_abbas 2026-11-28 s2 0703' ['STS FIX ...' ...] | apply_review.py - (stdin) | --approve-all | --dry-run
  STS OK  <zone> <date> <s1|s2> <HHMM>      -> status 'approved': every automatic pair stays as found (decision 'sts' is NOT set;
                                               'approved' only says the analyst saw the image and changed nothing)
  STS FIX <zone> <date> <s1|s2> <HHMM> | sts:1,2 | no:3 | unsure:4 | add:26.95,56.47;26.90,56.45
                                            -> pairs rewritten, status 'corrected'
     sts = confirmed STS (two ships alongside), no = not STS (one ship, cloud, structure), unsure = can't tell,
     add = a pair the detector missed (lat,lon; several separated by ';')
The 'STS' prefix keeps these lines apart from the anchorage / berths OK/FIX lines (zone keys kharg, jask ... exist there too).
Before any change the current rows go to scripts/backups/sts/*.csv (committed by the workflow before the write)."""
import os, sys, re, argparse, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

LINE = re.compile(r'\s*STS\s+(OK|FIX)\s+(\w+)\s+(\d{4}-\d{2}-\d{2})\s+(s[12])\s+(\d{3,4})\s*(.*)$', re.I)
KEYS = {'sts': 'sts', 'no': 'not_sts', 'unsure': 'unsure'}
RU = {'sts': 'STS', 'not_sts': 'не STS', 'unsure': 'не видно'}


def decision_lines(text):
    return [l.strip() for l in text.splitlines() if LINE.match(l.strip())]


def oid_of(m):
    k, zone, date, sensor, hhmm, rest = m.groups()
    return k.upper(), zone.lower(), date, sensor.lower(), f'{zone.lower()}_{date}_{sensor.lower()}_{hhmm.zfill(4)}', rest


def apply_lines(lines, store, dry=False):
    report = []
    for line in lines:
        try: report += _apply(line, store, dry)
        except Exception as e: report.append(f'не применено: {line.strip()[:60]}… — ошибка в строке ({type(e).__name__}: {str(e)[:80]})')
    return report


def _apply(line, store, dry):
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    m = LINE.match(line.strip())
    if not m: return [f'не понял строку: {line!r}']
    kind, zone, date, sensor, oid, rest = oid_of(m)
    obs, pairs = store.get(oid)
    if not obs: return [f'{oid}: такой записи нет']
    if (obs.get('review_line') or '').strip() == line.strip(): return [f'{oid}: эта строка уже применена, повтор пропущен']
    by = {p['n']: dict(p) for p in pairs}; changes, bad = [], []
    if kind == 'FIX':
        for part in [p.strip() for p in rest.split('|') if p.strip()]:
            key, _, val = part.partition(':'); key = key.strip().lower()
            if key in KEYS:
                for n in [int(x) for x in val.split(',') if x.strip().isdigit()]:
                    if n in by: by[n]['decision'] = KEYS[key]; changes.append(f'№{n} {RU[KEYS[key]]}')
                    else: bad.append(f'нет №{n}')
            elif key == 'add':
                for pt in [x for x in val.split(';') if ',' in x]:
                    lat, lon = map(float, pt.split(','))
                    if any(C.dist_m(lat, lon, x['lat'], x['lon']) < 300 for x in by.values() if x['decision'] != 'not_sts'):
                        changes.append(f'{lat:.4f}N {lon:.4f}E уже есть'); continue
                    n = max(by or {0: 0}) + 1
                    by[n] = dict(obs_id=oid, n=n, lat=lat, lon=lon, length_m=None, width_m=None, cloud_near=False, event_id=f'{zone}-{date}-added-{n}',
                                 state='добавлено', since=date, source='added', decision='added')
                    changes.append(f'добавлена пара №{n} ({lat:.4f}N {lon:.4f}E)')
            else: bad.append(f'часть «{part}»?')
        if bad: return [f'{oid}: НЕ применено, ошибка в строке ({"; ".join(bad)})']
    if not dry: C.backup([obs], pairs, f'{kind} {oid}')
    if kind == 'OK':
        if not dry: store.patch(oid, {'status': 'approved', 'reviewed_at': now, 'review_line': line.strip(), 'updated_at': now})
        return [f"{C.PORT_RU.get(zone, zone)} {date} {sensor}: проверено, без изменений (пар {obs['n_pairs']})"]
    new = [by[k] for k in sorted(by)]; c = C.recount(new)
    if not dry: store.patch(oid, {**c, 'status': 'corrected', 'reviewed_at': now, 'review_line': line.strip(), 'updated_at': now}, new)
    return [f"{C.PORT_RU.get(zone, zone)} {date} {sensor}: исправлено ({'; '.join(changes) or 'без правок'}); "
            f"пар было {obs['n_pairs']}, стало {c['n_pairs']}"]


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('lines', nargs='*'); ap.add_argument('--approve-all', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--backup-only', action='store_true', help='only write the backup CSV of the rows these lines touch (commit it, then apply)')
    a = ap.parse_args()
    store = C.DB()
    lines = [l for x in a.lines for l in ((sys.stdin.read() if x == '-' else x).splitlines()) if l.strip()]
    if a.backup_only:
        for l in decision_lines('\n'.join(lines)):
            k, zone, date, sensor, oid, _ = oid_of(LINE.match(l)); obs, pairs = store.get(oid)
            if obs: C.backup([obs], pairs, f'{k} {oid}')
        print('бэкап записан'); sys.exit()
    if a.approve_all:
        lines += [f"STS OK {r['zone']} {r['date']} {r['sensor']} {(r.get('time_utc') or '0000').replace(':', '')}" for r in store.pending()]
    print('\n'.join(apply_lines(lines, store, a.dry_run)) or 'нечего применять')
