"""Claude side of the anchorage review: build the ONE review page on the analyst's Mac, send the decision lines to GitHub.

  review.py                 build ~/OilRadar/anchorage/review/index.html from what waits for review in Supabase
  review.py --apply LINES   send OK/FIX lines to GitHub (workflow anchorage_review.yml writes Supabase with the service key)
  review.py --apply -       lines from stdin

How the page is built: the observations waiting for review (status 'auto', last 14 days) are read from Supabase with the
public read-only key. The same scenes are counted here with the same code (scripts/anchorage/count.py, Planetary Computer,
deterministic), so the page shows exactly the numbered tankers that GitHub wrote; any mismatch with Supabase is reported.
Nothing here writes to Supabase and the page is never stored in the repo."""
import os, sys, re, json, argparse, subprocess, datetime as dt, urllib.request, urllib.parse
HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, os.path.join(REPO, 'scripts', 'anchorage')); sys.path.insert(0, HERE)
import common as C
import count, book

DATA = os.path.expanduser(os.environ.get('OILRADAR_HOME', '~/OilRadar')) + '/anchorage'
OBS, CACHE, OUT = f'{DATA}/obs', f'{DATA}/cache', f'{DATA}/review/index.html'
GH_REPO = 'bachevskyvlad/kharg-dashboard'


def public_key():
    """SUPABASE_URL + publishable (read-only) key, as the site itself uses them (site/assets/js/anchorage_source.js)."""
    js = open(os.path.join(REPO, 'site', 'assets', 'js', 'anchorage_source.js')).read()
    return re.search(r"SB_URL = '([^']+)'", js).group(1), re.search(r"SB_KEY = '([^']+)'", js).group(1)


def sb(path):
    url, key = public_key()
    r = urllib.request.Request(f'{url}/rest/v1/{path}', headers={'apikey': key, 'Authorization': f'Bearer {key}'})
    return json.loads(urllib.request.urlopen(r, timeout=60).read())


def build():
    d0 = (dt.date.today() - dt.timedelta(days=C.REVIEW_DAYS)).isoformat()
    pend = sb(f'rv_anchorage_obs?status=eq.auto&date=gte.{d0}&select=obs_id,port,date,time_utc,sensor,n_total&order=date,time_utc')
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    if not pend:
        open(OUT, 'w').write('<!DOCTYPE html><meta charset="utf-8"><body style="background:#111;color:#eee;font:20px -apple-system,sans-serif;padding:40px">'
                             'Всё проверено, новых снимков нет.</body>')
        return OUT, [], []
    ids = {r['obs_id'] for r in pend}; notes = []
    for p in C.PORTS:
        mine = [r for r in pend if r['port'] == p]
        if not mine: continue
        start = (dt.date.fromisoformat(mine[0]['date']) - dt.timedelta(days=20)).isoformat()
        have = sorted(f[:10] for f in os.listdir(os.path.join(OBS, p))) if os.path.isdir(os.path.join(OBS, p)) else []
        first = sb(f'rv_anchorage_obs?port=eq.{p}&select=date&order=date.asc&limit=1')[0]['date']
        cmd = [sys.executable, os.path.join(REPO, 'scripts', 'anchorage', 'count.py'), '--location', p, '--sensor', 'both',
               '--from', start, '--to', mine[-1]['date'], '--out', OBS, '--cache', CACHE, '--workers', '4', '--no-overview',
               '--states-from', start, '--first', first]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode: notes.append(f'{C.PORT_RU[p]}: счёт не удался ({(r.stderr.strip().splitlines() or ["?"])[-1][:160]})')
    # the page must show what GitHub wrote: compare numbered tankers with Supabase
    for oid in sorted(ids):
        p, date, sensor, hhmm = re.match(r'^(.*)_(\d{4}-\d{2}-\d{2})_(s[12])_(\d{4})$', oid).groups()
        f = os.path.join(OBS, p, f'{date}_{sensor}.json') if sensor == 's2' else next(
            (os.path.join(OBS, p, x) for x in os.listdir(os.path.join(OBS, p)) if x.startswith(date) and x.endswith('_s1.json')
             and C.obs_id(json.load(open(os.path.join(OBS, p, x)))) == oid), None)
        if not f or not os.path.exists(f): notes.append(f'{oid}: снимок не найден здесь, в файле его нет'); continue
        o = json.load(open(f)); num = {s['n']: s for s in o['ships'] if s.get('n')}
        rows = sb(f'rv_anchorage_ships?obs_id=eq.{urllib.parse.quote(oid)}&select=n,length_m,state,since,dwell_days,since_first&order=n')
        if [(n, s['len_r']) for n, s in sorted(num.items())] != [(r['n'], r['length_m']) for r in rows]:
            notes.append(f'{oid}: здесь {len(num)} танкеров, в Supabase {len(rows)} — номера могут не совпасть, строку FIX проверьте'); continue
        for r in rows:                     # "стоит / новый" and "since" exactly as GitHub stored them (its chain has the full window)
            num[r['n']].update(state=r['state'], since=r['since'], dwell_days=r['dwell_days'], since_first=r['since_first'])
        json.dump(o, open(f, 'w'), ensure_ascii=False)
    ent = book.latest_entries(OBS, C.PORTS, ids)
    older = sorted(ids - {C.obs_id(r) for _, r, _ in ent})
    book.build(ent, CACHE, OUT, older)
    return OUT, ent, notes


def apply(lines):
    lines = [l for l in lines if re.match(r'\s*(OK|FIX)\s', l)]
    if not lines: return 'строк OK/FIX нет'
    r = subprocess.run(['gh', 'workflow', 'run', 'anchorage_review.yml', '-R', GH_REPO, '-f', 'lines=' + '\n'.join(lines)],
                       capture_output=True, text=True)
    return (f'отправлено в GitHub: {len(lines)} строк (workflow anchorage_review.yml, примерно 1 минута)' if r.returncode == 0
            else f'не отправлено: {r.stderr.strip()[:300]}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--apply', nargs='*')
    a = ap.parse_args()
    if a.apply is not None:
        print(apply([l for x in a.apply for l in (sys.stdin.read() if x == '-' else x).splitlines()]))
    else:
        out, ent, notes = build()
        print(f'файл проверки: {out} | снимков в файле: {len(ent)}')
        for n in notes: print(n)
