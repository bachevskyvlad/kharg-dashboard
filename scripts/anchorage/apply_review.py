"""Apply the analyst's decision lines (from the review file) to the stored rows.
usage: apply_review.py 'OK kharg 2026-12-05 s1 0238' ['FIX ...' ...] | apply_review.py - (lines on stdin) | --approve-all | --dry-run
  OK  <port> <date> <s1|s2> <HHMM>     -> status 'approved', numbers unchanged
  FIX <port> <date> <s1|s2> <HHMM> | no:4,9 | cls:7=VLCC,12=SUEZ,3=PMAX,5=STS | add:29.10120,50.47210=AFRA;29.05,50.44
                                       -> rows rewritten, status 'corrected'
  classes: VLCC SUEZ AFRA PMAX STS (pair alongside = 2 tankers); add without '=CLASS' -> UNK
Before any change the current rows go to scripts/backups/anchorage/*.csv (committed by the pipeline).
In GitHub the lines come from the workflow input REVIEW_LINES (sent by Claude with `gh workflow run`) and from Telegram replies."""
import os, sys, re, json, argparse, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

LINE = re.compile(r'\s*(OK|FIX)\s+(\w+)\s+(\d{4}-\d{2}-\d{2})\s+(s[12])\s+(\d{3,4})\s*(.*)$', re.I)


def inpoly(lon, lat, P):
    c = False; j = len(P) - 1
    for i in range(len(P)):
        xi, yi = P[i]; xj, yj = P[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi: c = not c
        j = i
    return c


def relink(store, obs, ships, same_m=1000):
    """After a FIX the tankers are compared with the previous snapshot again: an added tanker, or one the count called new, that stood
    within 1 km on the previous snapshot is 'стоит' (since = as there), otherwise 'новый'. Returns how many tankers of the previous
    snapshot have left, None when there is no previous snapshot to compare with."""
    prev = store.get(obs['prev_obs'])[1] if obs.get('prev_obs') else None
    if not prev: return None
    prev = [p for p in prev if p['decision'] != 'rejected']; now = [s for s in ships if s['decision'] != 'rejected']
    near = lambda a, B: min(((C.dist_m(a['lat'], a['lon'], b['lat'], b['lon']), i) for i, b in enumerate(B)), default=(1e9, None))
    for s in now:
        if s.get('state') == 'стоит' and s['decision'] not in ('corrected', 'added'): continue
        m, i = near(s, prev)
        if m <= same_m:
            if not s.get('since') or (prev[i].get('since') or '9') < s['since']:
                s.update(since=prev[i].get('since'), since_first=bool(prev[i].get('since_first')))
            s['state'] = 'стоит'
        else: s.update(state='новый', since=obs['date'], since_first=False)
        s['dwell_days'] = (dt.date.fromisoformat(obs['date']) - dt.date.fromisoformat(s['since'])).days if s['since'] else None
    return sum(near(p, now)[0] > same_m for p in prev)


def decision_lines(text):
    """Every OK/FIX line in a block of text (a paste or a Telegram message)."""
    return [l.strip() for l in text.splitlines() if LINE.match(l.strip())]


def apply_lines(lines, store, dry=False):
    """Apply every line; a broken line is reported and skipped, never stops the others."""
    report = []
    for line in lines:
        try:
            report += _apply(line, store, dry)
        except Exception as e:
            report.append(f'не применено: {line.strip()[:60]}… — ошибка в строке ({type(e).__name__}: {str(e)[:80]})')
    return report


def _apply(line, store, dry):
    cfg = json.load(open(os.path.join(C.HERE, 'config', 'locations.json')))['locations']
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'); report = []
    for line in [line]:
        m = LINE.match(line.strip())
        if not m: report.append(f'не понял строку: {line!r}'); continue
        kind, port, date, sensor, hhmm, rest = m.groups(); kind, port, sensor = kind.upper(), port.lower(), sensor.lower(); oid = f'{port}_{date}_{sensor}_{hhmm.zfill(4)}'
        obs, ships = store.get(oid)
        if not obs: report.append(f'{oid}: такой записи нет'); continue
        if (obs.get('review_line') or '').strip() == line.strip():
            report.append(f'{oid}: эта строка уже применена, повтор пропущен'); continue
        bad = []
        if kind == 'FIX':                                  # validate everything before touching the rows
            by = {s['n']: dict(s) for s in ships}; changes = []
            for part in [p.strip() for p in rest.split('|') if p.strip()]:
                key, _, val = part.partition(':'); key = key.strip().lower()
                if key == 'no':
                    for n in [int(x) for x in val.split(',') if x.strip().isdigit()]:
                        if n in by: by[n]['decision'] = 'rejected'; changes.append(f'№{n} не танкер')
                        else: bad.append(f'нет №{n}')
                elif key == 'cls':
                    for kv in [x for x in val.split(',') if '=' in x]:
                        n, c = kv.split('='); n = int(n); c = c.strip().upper()
                        if c not in C.CLASSES: bad.append(f'класс {c}?')
                        elif n in by: by[n].update(cls=c, decision='corrected'); changes.append(f'№{n} → {C.CLS_RU[c]}')
                        else: bad.append(f'нет №{n}')
                elif key == 'add':
                    for pt in [x for x in val.split(';') if ',' in x]:
                        xy, _, c = pt.partition('='); c = (c.strip().upper() or 'UNK')
                        if c not in C.CLASSES: bad.append(f'класс {c}?'); continue
                        lat, lon = map(float, xy.split(','))
                        if any(C.dist_m(lat, lon, x['lat'], x['lon']) < 150 for x in by.values() if x['decision'] != 'rejected'):
                            changes.append(f'{lat:.4f}N {lon:.4f}E уже есть, не добавлен повторно'); continue
                        n = max(by or {0: 0}) + 1
                        dbr = C.DB_REGION.get(port); fr = cfg[port]['regions'].get(dbr) if dbr else None
                        by[n] = dict(obs_id=oid, n=n, lat=lat, lon=lon, length_m=None, length_raw_m=None, width_m=None, cls=c, auto_cls=None,
                                     state='добавлено', since=None, dwell_days=None, since_first=False,
                                     in_db_frame=bool(fr and inpoly(lon, lat, fr)), counted=True, source='added', decision='added')
                        changes.append(f'добавлен №{n} ({C.CLS_RU[c]}, {lat:.4f}N {lon:.4f}E)')
                else: bad.append(f'часть «{part}»?')
            if bad: report.append(f'{oid}: НЕ применено, ошибка в строке ({"; ".join(bad)})'); continue
        if not dry: C.backup([obs], ships, f'{kind} {oid}')
        if kind == 'OK':
            new = [{**s, 'decision': 'ok' if s['decision'] == 'auto' else s['decision']} for s in ships]
            store.patch(oid, {'status': 'approved', 'reviewed_at': now, 'review_line': line.strip(), 'updated_at': now}, new)
            report.append(f"{C.PORT_RU.get(port, port)} {date} {sensor}: проверено, без изменений ({obs['n_total']} танкеров)")
        else:
            new = [by[k] for k in sorted(by)]
            for s in new:
                if s['decision'] == 'auto': s['decision'] = 'ok'
            gone = relink(store, obs, new); c = C.recount(new)
            if gone is not None: c['n_gone'] = gone
            store.patch(oid, {**c, 'status': 'corrected', 'reviewed_at': now, 'review_line': line.strip(), 'updated_at': now}, new)
            report.append(f"{C.PORT_RU.get(port, port)} {date} {sensor}: исправлено ({'; '.join(changes) or 'без правок'}); "
                          f"было {obs['n_total']}, стало {c['n_total']}")
    return report


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('lines', nargs='*'); ap.add_argument('--approve-all', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--backup-only', action='store_true', help='only write the backup CSV of the rows these lines touch (commit it, then apply)')
    a = ap.parse_args()
    store = C.DB()
    lines = [l for x in a.lines for l in ((sys.stdin.read() if x == '-' else x).splitlines()) if l.strip()]
    if a.backup_only:
        for l in decision_lines('\n'.join(lines)):
            k, port, date, sensor, hhmm, _ = LINE.match(l).groups(); k, port, sensor = k.upper(), port.lower(), sensor.lower(); oid = f'{port}_{date}_{sensor}_{hhmm.zfill(4)}'
            obs, ships = store.get(oid)
            if obs: C.backup([obs], ships, f'{k} {oid}')
        print('бэкап записан'); sys.exit()
    if a.approve_all:
        lines += [f"OK {r['port']} {r['date']} {r['sensor']} {(r.get('time_utc') or '0000').replace(':', '')}" for r in store.pending()]
    print('\n'.join(apply_lines(lines, store, a.dry_run)) or 'нечего применять')
