"""LNG export stops: for every LNG export terminal we watch, LNG carriers at its loading berths over the last 3 weeks against
its usual level, alerts for the analyst to check on the images, and the stops / restarts the analyst confirmed.

Reads  scripts/lng_berths/state/observations.csv.gz (every Sentinel-1/-2 pass over every export berth, pipeline step
       lng_berths), scripts/lng_berths/config/terminals.json, scripts/lng_exports/config.json and reviews.json.
Writes site/data/lng_exports.json. Nothing else. Qatar (Ras Laffan) is left out: it is the paid product.

The rule is frozen from research/lng_price/streams/r16_export_outages (validated on known events 2027-01-01):
  window = valid passes in (t-21d, t], base = valid passes in (t-180d, t-30d]; need >= 3 and >= 10.
  drop  : window mean < base - 2*SE and window mean <= 0.5 * base, SE = sqrt(B p (1-p) (1/n_w + 1/n_b)), p = base/B in [0.05, 0.95]
  empty : k empty passes in a row with q0**k < 0.01, q0 = share of empty passes in the base (capped 0.95)
  rise  : window mean > base + 2*SE and window mean >= 2 * base + 0.1 * B
  idle  : mean of the last 180 days < 0.25 * the terminal's best 365-day mean since 2019 (and that best >= 0.1 * B)
An alert is only a reason to look at the images. The site calls something a stop only when reviews.json says so.

  python scripts/lng_exports/status.py            # write site/data/lng_exports.json
  python scripts/lng_exports/status.py --dry-run  # print, write nothing
  python scripts/lng_exports/status.py --date 2022-06-30   # evaluate as of a past date (check against history)
"""
import os, sys, json, math, argparse, datetime as dt
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OBS = os.path.join(ROOT, 'scripts/lng_berths/state/observations.csv.gz')
REG = os.path.join(ROOT, 'scripts/lng_berths/config/terminals.json')
OUT = os.path.join(ROOT, 'site/data/lng_exports.json')
DAY = np.timedelta64(1, 'D')


def load_obs():
    o = pd.read_csv(OBS, usecols=['stream', 'terminal_id', 'sensor', 'datetime_utc', 'valid', 'berths_total', 'berths_occupied'])
    o = o[o.stream.str.startswith('exp') & (o.valid == 1)].dropna(subset=['berths_occupied', 'berths_total'])
    o['t'] = pd.to_datetime(o.datetime_utc, utc=True).dt.tz_convert(None)
    return o.sort_values('t')


def evaluate(t, y, B, at, R):
    """Alert state of one terminal at time `at` from its valid passes (t: datetime64 array, y: carriers per pass)."""
    w = (t > at - R['window_days'] * DAY) & (t <= at)
    b = (t > at - R['base_from_days'] * DAY) & (t <= at - R['base_to_days'] * DAY)
    nw, nb = int(w.sum()), int(b.sum())
    r = {'n_w': nw, 'n_b': nb, 'w': float(y[w].mean()) if nw else None, 'b': float(y[b].mean()) if nb else None}
    if nw < R['min_window_passes'] or nb < R['min_base_passes']:
        r['sig'] = None
        return r
    mw, mb = r['w'], r['b']
    p = min(max(mb / B, R['p_floor']), R['p_cap'])
    se = math.sqrt(B * p * (1 - p) * (1 / nw + 1 / nb))
    drop = mw < mb - R['z'] * se and mw <= R['drop_ratio'] * mb
    rise = mw > mb + R['z'] * se and mw >= R['rise_ratio'] * mb + R['rise_add_share'] * B
    # empty passes in a row up to `at`
    upto = y[t <= at]
    k = 0
    for v in upto[::-1]:
        if v > 0:
            break
        k += 1
    q0 = min(float((y[b] == 0).mean()), R['p_cap'])
    empty = k > 0 and q0 ** k < R['run_chance']
    r.update(se=se, drop=bool(drop), empty=bool(empty), rise=bool(rise), run=k, q0=q0,
             sig=-1 if (drop or empty) else (1 if rise else 0))
    return r


def alert_since(t, y, B, at, R):
    """First pass date of the alert episode that is running at `at` (an episode ends after two checks in a row without it)."""
    js = np.where((t > at - R['scan_days'] * DAY) & (t <= at))[0]
    sig = [(t[j], evaluate(t, y, B, t[j], R)['sig']) for j in js]
    cur, since, miss = None, None, 0
    for tj, s in sig:
        if cur is not None and s == cur:
            miss = 0
            continue
        if cur is not None:
            miss += 1
            if miss >= 2 or (s not in (0, None) and s != cur):
                cur, since, miss = None, None, 0
        if cur is None and s not in (0, None):
            cur, since, miss = s, tj, 0
    return (pd.Timestamp(since).strftime('%Y-%m-%d'), cur) if cur is not None else (None, None)


def idle_state(t, y, B, at, R):
    """Mean of the last 180 days against the terminal's best 365-day mean since 2019 (months with >= 2 passes)."""
    s = pd.Series(y, index=pd.DatetimeIndex(t))
    s = s[s.index <= at]
    last = s[s.index > at - R['idle_days'] * DAY]
    if len(last) < R['min_base_passes']:
        return None
    m = s.resample('MS').agg(['mean', 'size'])
    m = m[m['size'] >= 2]['mean']
    best = m.rolling(12, min_periods=9).mean().max()
    if not np.isfinite(best) or best < R['idle_min_share'] * B:
        return None
    return {'last': float(last.mean()), 'best': float(best), 'idle': bool(last.mean() < R['idle_ratio'] * best)}


def shortest_stop_weeks(t, y, at, R):
    """How long a full stop must last before the empty-pass rule can see it, from the usual share of empty passes
    and the number of passes a week over the last 180 days. None when the berth is usually empty."""
    last = (t > at - R['base_from_days'] * DAY) & (t <= at)
    b = (t > at - R['base_from_days'] * DAY) & (t <= at - R['base_to_days'] * DAY)
    if b.sum() < R['min_base_passes']:
        return None
    q0 = float((y[b] == 0).mean())
    if q0 >= R['p_cap']:
        return None
    k = 1 if q0 <= 0 else math.ceil(math.log(R['run_chance']) / math.log(q0))
    per_week = last.sum() / (R['base_from_days'] / 7)
    return round(max(k / per_week, R['window_days'] / 7 if q0 > 0 else 1.0), 1) if per_week > 0 else None


def review_state(tid, since, reviews, at):
    """Confirmed event that is current for this terminal, and whether the running alert was cleared by the analyst."""
    ev = [e for e in reviews.get('events', []) if e['terminal'] == tid and e['start'] <= at]
    cur = None
    for e in sorted(ev, key=lambda e: e['start']):
        if e['kind'] == 'stop' and (not e.get('end') or e['end'] > at):
            cur = e
        elif e['kind'] in ('restart', 'start') and (pd.Timestamp(at) - pd.Timestamp(e['start'])).days <= 90:
            cur = e
        elif e['kind'] == 'idle' and (not e.get('end') or e['end'] > at):
            cur = e
    cleared = bool(since) and any(c['terminal'] == tid and c['alert_since'] == since for c in reviews.get('cleared', []))
    return cur, cleared


def rnd(x, n=2):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--date', help='evaluate as of this date (YYYY-MM-DD); default today UTC')
    a = ap.parse_args()
    cfg = json.load(open(os.path.join(HERE, 'config.json')))
    reviews = json.load(open(os.path.join(HERE, 'reviews.json')))
    R = cfg['rule']
    reg = json.load(open(REG))['terminals']
    reg = {x['id']: x for x in (reg if isinstance(reg, list) else reg.values()) if x['role'] == 'export'}
    today = dt.datetime.now(dt.timezone.utc).date() if not a.date else dt.date.fromisoformat(a.date)
    at = np.datetime64(f'{today}T23:59:59')
    at_s = str(today)
    o = load_obs()
    o = o[o.t <= pd.Timestamp(at)]
    rows, monthly = [], {}
    for tid, g in o.groupby('terminal_id'):
        if tid in cfg['exclude'] or tid not in reg:
            continue
        t, y = g.t.values, g.berths_occupied.values.astype(float)
        B = float(reg[tid]['n_berths'])
        e = evaluate(t, y, B, at, R)
        since, sign = alert_since(t, y, B, at, R)
        idle = idle_state(t, y, B, at, R)
        ev, cleared = review_state(tid, since, reviews, at_s)
        alert = None
        if since and sign > 0:
            # more carriers than usual is news only after a stop or at a new or idle terminal (restart, start-up)
            low_base = e['b'] is not None and (e['b'] < R['idle_min_share'] * B or (idle and e['b'] < R['idle_ratio'] * idle['best']))
            if not (low_base or (ev and ev['kind'] in ('stop', 'idle'))):
                since = None
        if since and not cleared:
            alert = {'since': since, 'kind': 'fewer' if sign < 0 else 'more'}
        elif idle and idle['idle'] and not ev:
            alert = {'since': None, 'kind': 'idle'}
        back = bool(alert) and alert['kind'] == 'more' and ev and ev['kind'] in ('stop', 'idle')  # carriers back at a stopped plant
        if ev and not back:
            status = ev['kind'] if ev['kind'] != 'stop' else 'stopped'
        elif alert:
            status = 'checking'
        elif e['sig'] is None:
            status = 'few_passes'
        else:
            status = 'usual'
        last = g.t.iloc[-1]
        name, country = cfg['names'].get(tid, [reg[tid]['name'], reg[tid]['country']])
        rows.append({
            'id': tid, 'name': name, 'country': country, 'region': reg[tid]['region'], 'berths': int(B),
            'status': status, 'alert': alert,
            'event': {k: ev.get(k) for k in ('kind', 'start', 'end', 'note') if ev.get(k) is not None} if ev else None,
            'last_pass': last.strftime('%Y-%m-%d'), 'last_carriers': int(g.berths_occupied.iloc[-1]),
            'passes_21d': e['n_w'], 'carriers_21d': rnd(e['w']), 'usual': rnd(e['b']),
            'empty_run': e.get('run'), 'shortest_stop_weeks': shortest_stop_weeks(t, y, at, R),
            'idle': {k: rnd(v) if k != 'idle' else v for k, v in idle.items()} if idle else None,
        })
        m = pd.Series(y, index=pd.DatetimeIndex(t)).resample('MS').agg(['mean', 'size'])
        m = m[m.index >= pd.Timestamp(today) - pd.DateOffset(months=24)]
        monthly[tid] = [[i.strftime('%Y-%m'), rnd(r['mean']) if r['size'] >= 2 else None, int(r['size'])] for i, r in m.iterrows()]
    order = {'stopped': 0, 'checking': 1, 'restart': 2, 'start': 2, 'idle': 3, 'usual': 4, 'few_passes': 5}
    rows.sort(key=lambda r: (order.get(r['status'], 9), r['country'], r['name']))
    n = {s: sum(r['status'] == s for r in rows) for s in order}
    out = {
        'updated': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), 'as_of': at_s,
        'window_days': R['window_days'], 'usual_days': [R['base_from_days'], R['base_to_days']],
        'counts': {k: v for k, v in n.items() if v}, 'terminals': rows, 'monthly': monthly,
        'events': [e for e in sorted(reviews.get('events', []), key=lambda e: e['start'], reverse=True)
                   if e['terminal'] not in cfg['exclude']],
        'method': ('LNG carriers moored at the loading berths of each export terminal on every Sentinel-1 radar and Sentinel-2 '
                   'optical pass (Copernicus, via Microsoft Planetary Computer). Last 3 weeks against the same terminal over the '
                   '6 months before the last month. A drop larger than chance for that number of passes, or a run of empty passes, '
                   'raises an alert; an analyst then looks at the images. A terminal is called stopped only after that check. '
                   'Stops shorter than the shortest_stop_weeks of a terminal are not visible.'),
        'validation': ('On 2019-2026 history the alert caught the Freeport explosion (June 2022) in 14 days and the Freeport, '
                       'Hammerfest, Calcasieu Pass and Plaquemines restarts and start-ups in 12-41 days. It missed hurricane '
                       'outages of 1-3 weeks and raised about one false alarm per terminal per year.'),
    }
    for r in rows:
        if r['status'] != 'usual':
            print(f"{r['status']:10s} {r['name']:22s} {r['country']:14s} last3w {r['carriers_21d']} usual {r['usual']} "
                  f"n={r['passes_21d']} run={r['empty_run']} alert={r['alert']} idle={r['idle']}")
    print('counts', out['counts'])
    if a.dry_run:
        return
    with open(OUT, 'w') as f:
        json.dump(out, f, separators=(',', ':'))
    print('wrote', os.path.relpath(OUT, ROOT), os.path.getsize(OUT), 'bytes')


if __name__ == '__main__':
    sys.exit(main())
