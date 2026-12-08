"""Tanker balance ON EVERY SNAPSHOT over the points OilRadar already watches (skill oilradar-exits): 4 roadsteads
(rv_anchorage_*) and 6 loading points (rv_berth_*). Tankers from 220 m only (VLCC, Suezmax, Aframax, Panamax; STS pair = 2).

No AIS. A tanker is a TRACK: the same spot (roadstead 1 km, berth 600 m) and a similar length (±70 m or ±30%) on consecutive
snapshots of one point (radar or optics). A track is still «на месте» when it is missed once (radar/optics flicker); it is
«ушёл» when the spot is empty on two snapshots in a row (departure date = middle of the gap after the last sighting).
A point without a snapshot for more than 8 days does not count misses (no data is not a departure).

Per snapshot of a point:  стоит (= стоял + пришли − ушли), пришли, ушли (confirmed now), не видно на этом снимке (one miss,
the next snapshot decides). «Мелькнул»: a tanker seen once and gone = passing by, listed apart.
Total over all points at each date = sum of every point's last snapshot, with that snapshot's date.
Where a departed tanker went cannot be told without AIS (tested: matching by class and dates across points is no better than
chance), so a departure is only «из Залива» (Kharg, Lavan, Assaluyeh, Bandar Abbas) or «за Ормузом» (Jask, Chabahar).

usage: python scripts/balance/balance.py [--from D] [--to D] [--json site/data/balance.json] [--telegram PREV.json]
Reads Supabase with SUPABASE_URL + SUPABASE_SERVICE_KEY (GitHub) or, if those are empty, the site's public read-only key."""
import os, re, sys, json, math, argparse, collections, datetime as dt, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))

POINTS = {   # key: (kind, column, name, inside the Gulf, link radius m)
    'kharg':                ('anchorage', 'port',  'Харг, рейд',               True,  1000),
    'kharg_sea_island':     ('berth',     'berth', 'Харг, Sea Island',         True,  600),
    'kharg_east_t_head':    ('berth',     'berth', 'Харг, T-head',             True,  600),
    'kharg_southeast_pier': ('berth',     'berth', 'Харг, юго-вост. пирс',     True,  600),
    'lavan_jetty':          ('berth',     'berth', 'Лаван, причал',            True,  600),
    'assaluyeh_spm':        ('berth',     'berth', 'Асалуйе, буй',             True,  600),
    'bandar_abbas':         ('anchorage', 'port',  'Бандар-Аббас, рейд',       True,  1000),
    'jask':                 ('anchorage', 'port',  'Джаск, рейд',              False, 1000),
    'jask_spm':             ('berth',     'berth', 'Джаск, буй',               False, 600),
    'chabahar':             ('anchorage', 'port',  'Чабахар, рейд',            False, 1000),
}
CLASSES = ['VLCC', 'SUEZ', 'AFRA', 'PMAX']
CLS_RU = {'VLCC': 'VLCC', 'SUEZ': 'Suezmax', 'AFRA': 'Aframax', 'PMAX': 'Panamax'}
SENSOR_RU = {'s1': 'радар', 's2': 'оптика'}
GAP_DAYS = 8
HISTORY_FROM = '2017-01-01'      # Supabase holds both skills from here; the chart of departures uses all of it
PORT = {'kharg': 'kharg', 'kharg_sea_island': 'kharg', 'kharg_east_t_head': 'kharg', 'kharg_southeast_pier': 'kharg',
        'lavan_jetty': 'lavan', 'assaluyeh_spm': 'assaluyeh', 'bandar_abbas': 'bandar_abbas', 'jask': 'jask', 'jask_spm': 'jask',
        'chabahar': 'chabahar'}
PAGE_URL = 'https://claude.ai/artifact/7oUj5GGPwy1qFsdByr5meb'   # balance page, republished by Claude on the Mac (same link)


def cls_of(L):
    return 'VLCC' if L >= 300 else 'SUEZ' if L >= 260 else 'AFRA' if L >= 240 else 'PMAX'


def dist_m(a, b):
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2)); y = math.radians(b[0] - a[0])
    return 6371000 * math.hypot(x, y)


def mid(a, b):
    a, b = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    return (a + (b - a) / 2).isoformat()


# ---------- Supabase (read only) ----------
def creds():
    url, key = os.environ.get('SUPABASE_URL', '').strip(), os.environ.get('SUPABASE_SERVICE_KEY', '').strip()
    if url and key: return url, key
    js = open(os.path.join(REPO, 'site', 'assets', 'js', 'anchorage_source.js')).read()
    return re.search(r"SB_URL = '([^']+)'", js).group(1), re.search(r"SB_KEY = '([^']+)'", js).group(1)


def sb(path):
    url, key = creds(); out, off = [], 0
    while True:
        r = urllib.request.Request(f'{url}/rest/v1/{path}', headers={'apikey': key, 'Authorization': f'Bearer {key}',
                                                                    'Range': f'{off}-{off + 999}'})
        page = json.loads(urllib.request.urlopen(r, timeout=120).read()); out += page
        if len(page) < 1000: return out
        off += 1000


def load(frm, to):
    """{point: [dict(date, time, sensor, obs_id, status, ships=[dict(lat, lon, L)])], oldest first}."""
    snaps = {}
    for pre, col in (('anchorage', 'port'), ('berth', 'berth')):
        obs = sb(f'rv_{pre}_obs?date=gte.{frm}&date=lte.{to}&select=obs_id,{col},date,time_utc,sensor,status&order=date,time_utc')
        ids = sorted(o['obs_id'] for o in obs); ships = collections.defaultdict(list)
        for k in range(0, len(ids), 25):
            for s in sb(f'rv_{pre}_ships?select=obs_id,n,lat,lon,length_m,cls,counted,decision&obs_id=in.({",".join(ids[k:k + 25])})&order=obs_id,n'):
                if not s.get('counted', True) or s.get('decision') == 'rejected': continue
                L = s.get('length_m') or 0
                if s.get('cls') == 'STS':                       # a pair alongside = 2 hulls
                    ships[s['obs_id']] += [dict(lat=s['lat'], lon=s['lon'], L=max(L / 2, 230))] * 2
                elif L >= 220:
                    ships[s['obs_id']].append(dict(lat=s['lat'], lon=s['lon'], L=L))
        for o in obs:
            if o[col] in POINTS:
                snaps.setdefault(o[col], []).append(dict(date=o['date'], time=o.get('time_utc') or '', sensor=o['sensor'],
                                                         obs_id=o['obs_id'], status=o['status'], ships=ships.get(o['obs_id'], [])))
    return snaps


# ---------- one point: tracks and one event per snapshot ----------
def point_events(point, sn):
    R = POINTS[point][4]; live, ev = [], []
    for i, S in enumerate(sn):
        gap = (dt.date.fromisoformat(S['date']) - dt.date.fromisoformat(sn[i - 1]['date'])).days if i else 0
        ships, used, gone = S['ships'], set(), []
        for t in sorted(live, key=lambda t: -len(t['seen'])):
            Lt = sorted(t['Ls'])[len(t['Ls']) // 2]; best = None
            for j, s in enumerate(ships):
                if j in used: continue
                d = dist_m((t['lat'], t['lon']), (s['lat'], s['lon']))
                if d <= R and abs(s['L'] - Lt) <= max(70, 0.3 * Lt) and (best is None or d < best[0]): best = (d, j)
            if best:
                s = ships[best[1]]; used.add(best[1]); t['seen'].append(S['date']); t['miss'] = 0
                t['lat'], t['lon'] = s['lat'], s['lon']; t['Ls'].append(s['L']); t['last_i'] = i
            elif gap <= GAP_DAYS:
                t['miss'] += 1
        for t in [t for t in live if t['miss'] >= 2]:
            live.remove(t); gone.append(t)
        new = []
        for j, s in enumerate(ships):
            if j in used: continue
            t = dict(lat=s['lat'], lon=s['lon'], Ls=[s['L']], seen=[S['date']], miss=0, last_i=i, first_i=i); live.append(t); new.append(t)
        cl = lambda t: cls_of(sorted(t['Ls'])[len(t['Ls']) // 2])
        dep = [dict(cls=cl(t), L=sorted(t['Ls'])[len(t['Ls']) // 2], since=t['seen'][0], last=t['seen'][-1],
                    date=mid(t['seen'][-1], sn[t['last_i'] + 1]['date']), once=len(t['seen']) == 1,
                    lat=round(t['lat'], 5), lon=round(t['lon'], 5)) for t in gone]
        ev.append(dict(point=point, date=S['date'], time=S['time'], sensor=S['sensor'], obs_id=S['obs_id'], status=S['status'],
                       seen=len(ships), first=(i == 0),
                       stock=dict(collections.Counter(cl(t) for t in live)),
                       arrived=[] if i == 0 else [dict(cls=cl(t), L=t['Ls'][0], lat=round(t['lat'], 5), lon=round(t['lon'], 5)) for t in new],
                       departed=dep, missing=sum(1 for t in live if t['miss'] == 1),
                       prev_date=sn[i - 1]['date'] if i else None, nodata=gap > GAP_DAYS))
    return ev


def departures(ev):
    """Every confirmed departure (not «мелькнул»), minus moves inside one port (berth <-> roadstead of Kharg or Jask: a tanker of
    similar length (±40 m) appears at the other point of the same port within 3 days)."""
    arr = collections.defaultdict(list)
    for e in ev:
        for a in e['arrived']: arr[PORT[e['point']]].append((e['date'], e['point'], a['L'], [False]))
    out = []
    for e in ev:
        for d in e['departed']:
            if d['once']: continue
            moved = False
            for (ad, ap, aL, used) in arr[PORT[e['point']]]:
                if used[0] or ap == e['point'] or abs(aL - d['L']) > 40: continue
                if 0 <= (dt.date.fromisoformat(ad) - dt.date.fromisoformat(d['last'])).days <= 3: used[0] = moved = True; break
            if not moved:
                out.append(dict(date=d['date'], point=e['point'], cls=d['cls'], gulf=POINTS[e['point']][3],
                                loaded=POINTS[e['point']][0] == 'berth'))
    return out


def series(deps, ev, key):
    """{period: {'gulf': {cls: n}, 'gulf_loaded': n, 'beyond': n, 'by_port': {port: n}, 'snaps': n}}"""
    s = collections.defaultdict(lambda: dict(gulf=collections.Counter(), gulf_loaded=0, beyond=0, by_port=collections.Counter(), snaps=0,
                                             pc=collections.defaultdict(collections.Counter)))
    for d in deps:
        x = s[key(d['date'])]
        if d['gulf']:
            x['gulf'][d['cls']] += 1; x['by_port'][PORT[d['point']]] += 1; x['gulf_loaded'] += d['loaded']
            x['pc'][PORT[d['point']]][d['cls']] += 1
        else: x['beyond'] += 1
    for e in ev: s[key(e['date'])]['snaps'] += 1
    return {k: dict(v, gulf=dict(v['gulf']), by_port=dict(v['by_port']), pc={p: dict(c) for p, c in v['pc'].items()}) for k, v in sorted(s.items())}


def run(frm, to):
    snaps = load(HISTORY_FROM, to)
    ev = [e for p, sn in snaps.items() for e in point_events(p, sn)]
    ev.sort(key=lambda e: (e['date'], e['time'], list(POINTS).index(e['point'])))
    last = {}                                   # running total over all points: each point's latest snapshot
    for e in ev:
        last[e['point']] = e
        e['total'] = {p: dict(n=sum(x['stock'].values()), date=x['date'], stock=x['stock']) for p, x in last.items()}
        e['total_n'] = {p: v['n'] for p, v in e['total'].items()}
    ev = [e for e in ev if not e['first']]
    deps = departures(ev)
    monday = lambda d: (dt.date.fromisoformat(d) - dt.timedelta(days=dt.date.fromisoformat(d).weekday())).isoformat()
    months, weeks = series(deps, ev, lambda d: d[:7]), series(deps, ev, monday)
    daily = {}                                  # total in the Gulf / beyond Hormuz per day (all points known)
    for e in ev:
        if len(e['total_n']) == len(POINTS):
            daily[e['date']] = [sum(n for p, n in e['total_n'].items() if POINTS[p][3]), sum(n for p, n in e['total_n'].items() if not POINTS[p][3])]
    keep = [e for e in ev if e['date'] >= frm]
    for e in keep[:-1]: del e['total']            # full per-point totals only on the latest event
    for e in keep: e.pop('total_n', None)
    return dict(points={p: dict(name=v[2], inside=v[3], kind=v[0], port=PORT[p]) for p, v in POINTS.items()}, classes=CLASSES,
                generated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC'), frm=frm, to=to, history_from=HISTORY_FROM,
                months=months, weeks=weeks, daily=daily, events=keep)


# ---------- text ----------
def cls_list(items):
    c = collections.Counter(x['cls'] for x in items)
    return ', '.join(f'{CLS_RU[k]} {c[k]}' for k in CLASSES if c[k])


def line(e):
    n = sum(e['stock'].values()); was = n - len(e['arrived']) + len(e['departed'])
    real = [d for d in e['departed'] if not d['once']]; once = [d for d in e['departed'] if d['once']]
    s = f"{POINTS[e['point']][2]}, {SENSOR_RU[e['sensor']]} {e['date'][8:]}.{e['date'][5:7]}: {n}"
    s += f" (было {was})" if was != n else ' (без изменений)'
    if e['arrived']: s += f"; пришли {len(e['arrived'])}: {cls_list(e['arrived'])}"
    if real: s += f"; ушли {len(real)}: {cls_list(real)}"
    if once: s += f"; мелькнули и ушли {len(once)}"
    if e['missing']: s += f"; не видно на снимке {e['missing']}"
    return s


def totals(e):
    t = e['total']; ins = sum(v['n'] for p, v in t.items() if POINTS[p][3]); out = sum(v['n'] for p, v in t.items() if not POINTS[p][3])
    c = collections.Counter()
    for v in t.values(): c.update(v['stock'])
    return ins + out, ins, out, c


def telegram_text(res, prev_ids):
    new = [e for e in res['events'] if e['obs_id'] not in prev_ids]
    if not new: return None
    tot, ins, out, c = totals(res['events'][-1])
    ch = [e for e in new if e['arrived'] or e['departed'] or e['missing']]
    same = sorted({POINTS[e['point']][2] for e in new if e not in ch})
    msg = ['OilRadar · баланс танкеров (от 220 м) · новые снимки'] + [line(e) for e in ch]
    if same: msg.append('Без изменений: ' + '; '.join(same))
    msg.append(f"Всего на 10 точках: {tot} — в Заливе {ins}, за Ормузом {out}. " + ', '.join(f'{CLS_RU[k]} {c[k]}' for k in CLASSES))
    msg.append(f'Страница баланса (обновится в ближайшие полчаса): {PAGE_URL}')
    return '\n'.join(msg)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='frm', default=(dt.date.today() - dt.timedelta(days=120)).isoformat())
    ap.add_argument('--to', default=dt.date.today().isoformat()); ap.add_argument('--json')
    ap.add_argument('--telegram', help='previous balance.json: send the snapshots that are new since it')
    a = ap.parse_args()
    prev_ids = None
    if a.telegram:
        prev_ids = {e['obs_id'] for e in json.load(open(a.telegram))['events']} if os.path.exists(a.telegram) else 'first'
    res = run(a.frm, a.to)
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        json.dump(res, open(a.json, 'w'), ensure_ascii=False, separators=(',', ':'))
    if prev_ids == 'first':
        print('баланс: первый запуск, сообщение не отправляется (нет прошлого файла для сравнения)')
    elif prev_ids is not None:
        txt = telegram_text(res, prev_ids)
        if txt is None: print('баланс: новых снимков нет')
        else:
            print(txt)
            sys.path.insert(0, os.path.join(REPO, 'scripts', 'sts')); import common as C
            print(C.tg_send(txt))
    else:
        for e in res['events'][-25:]: print(line(e))
        tot, ins, out, c = totals(res['events'][-1]); print(f'Всего {tot}: в Заливе {ins}, за Ормузом {out}', dict(c))
