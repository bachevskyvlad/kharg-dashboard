"""Claude side of the STS review (9 Iranian zones): build the ONE review page on the analyst's Mac, send the decision lines to GitHub.

  review.py                          build ~/OilRadar/sts/review/index.html from what waits for review in Supabase: ONE CARD PER EVENT
                                     (events.py), plus one JPEG per event in ~/OilRadar/sts/review/chips/ for Claude's look
  review.py --screen FILE            the same page again (no recount) with Claude's verdicts: FILE = {"<event_id>": {"keep": false,
                                     "why": "облако"}, ...}; rejected events go last, pre-marked «не STS», one click undoes
  review.py --local DIR --from D --to D   build it from local count.py output (before the history is in Supabase)
  review.py --apply LINES            send 'STS OK/FIX' lines to GitHub (workflow sts_review.yml writes Supabase with the service key)
  review.py --apply -                lines from stdin

The images waiting for review (status 'auto', last 14 days) are read from Supabase with the public read-only key; the same scenes
are counted here with the same code (scripts/sts/count.py, deterministic), so the page shows the numbered pairs GitHub wrote; any
mismatch is reported. Nothing here writes to Supabase and the page is never stored in the repo."""
import os, sys, re, json, argparse, subprocess, datetime as dt, urllib.request, urllib.parse
HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, os.path.join(REPO, 'scripts', 'sts')); sys.path.insert(0, HERE)
import common as C
import book, events

DATA = os.path.expanduser(os.environ.get('OILRADAR_HOME', '~/OilRadar')) + '/sts'
OBS, CACHE, OUT = f'{DATA}/obs', f'{DATA}/cache', f'{DATA}/review/index.html'
CHIPS = f'{DATA}/review/chips'
GH_REPO = 'bachevskyvlad/kharg-dashboard'


def public_key():
    js = open(os.path.join(REPO, 'site', 'assets', 'js', 'anchorage_source.js')).read()
    return re.search(r"SB_URL = '([^']+)'", js).group(1), re.search(r"SB_KEY = '([^']+)'", js).group(1)


def sb(path):
    url, key = public_key()
    r = urllib.request.Request(f'{url}/rest/v1/{path}', headers={'apikey': key, 'Authorization': f'Bearer {key}'})
    return json.loads(urllib.request.urlopen(r, timeout=60).read())


def build(screen=None, recount=True):
    d0 = (dt.date.today() - dt.timedelta(days=C.REVIEW_DAYS)).isoformat()
    pend = sb(f'rv_sts_obs?status=eq.auto&date=gte.{d0}&select=obs_id,zone,date,time_utc,sensor,n_pairs,n_pairs_cloud&order=date,time_utc')
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    if not pend:
        open(OUT, 'w').write('<!DOCTYPE html><meta charset="utf-8"><body style="background:#111;color:#eee;font:20px -apple-system,sans-serif;padding:40px">'
                             'Всё проверено, новых снимков нет.</body>')
        return OUT, [], []
    ids = {r['obs_id'] for r in pend}; notes = []; bad = set()   # bad: pairs here != Supabase, never closed with STS OK
    for p in (C.PORTS if recount else []):
        mine = [r for r in pend if r['zone'] == p]
        if not mine: continue
        start = (dt.date.fromisoformat(mine[0]['date']) - dt.timedelta(days=20)).isoformat()
        cmd = [sys.executable, os.path.join(REPO, 'scripts', 'sts', 'count.py'), '--location', p, '--sensor', 'both',
               '--from', start, '--to', mine[-1]['date'], '--out', OBS, '--cache', CACHE, '--workers', '3', '--no-overview', '--states-from', start]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode: notes.append(f'{C.PORT_RU[p]}: счёт не удался ({(r.stderr.strip().splitlines() or ["?"])[-1][:160]})')
    for p in C.PORTS:                      # the page must show what GitHub wrote: compare numbered pairs with Supabase
        for f in C.obs_files(p, OBS):
            o = json.load(open(f)); oid = C.obs_id(o)
            if oid not in ids: continue
            num = {s['n']: s for s in o['ships'] if s.get('n')}
            rows = sb(f'rv_sts_pairs?obs_id=eq.{urllib.parse.quote(oid)}&select=n,event_id,state,since&order=n')
            if sorted(num) != [r['n'] for r in rows]:
                notes.append(f'{oid}: здесь {len(num)} пар, в Supabase {len(rows)} — номера могут не совпасть, строку FIX проверьте')
                bad.add(oid); continue
            for r in rows: num[r['n']].update(event_id=r['event_id'], state=r['state'], since=r['since'])
            json.dump(o, open(f, 'w'), ensure_ascii=False)
    found = {}
    for p in C.PORTS:
        for f in C.obs_files(p, OBS):
            o = json.load(open(f))
            if C.obs_id(o) in ids: found[C.obs_id(o)] = events.head(o)
    notes += [f'{m}: снимок не найден здесь, в файле его нет' for m in sorted(ids - set(found))]
    ev = [e for e in events.collect(OBS, ids=ids - bad, radar=True)]
    touched = {C.obs_id(r) for _, _, v in ev for r, _ in v}
    rest = [h for oid, h in found.items() if oid not in touched and oid not in bad]
    events.fetch_missing(ev, CACHE)
    events.chips(ev, CACHE, CHIPS)
    d1 = max(r['date'] for r in pend)
    events.build(ev, CACHE, OUT, 'с ' + book.fd(d0) + ' по ' + book.fd(d1) + ' ' + d1[:4], screen, daily=True, rest=rest)
    return OUT, ev, notes


def apply(lines):
    lines = [l for l in lines if re.match(r'\s*STS\s+(OK|FIX)\s', l, re.I)]
    if not lines: return 'строк STS OK/FIX нет'
    r = subprocess.run(['gh', 'workflow', 'run', 'sts_review.yml', '-R', GH_REPO, '-f', 'lines=' + '\n'.join(lines)], capture_output=True, text=True)
    return (f'отправлено в GitHub: {len(lines)} строк (workflow sts_review.yml, примерно 1 минута)' if r.returncode == 0
            else f'не отправлено: {r.stderr.strip()[:300]}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--apply', nargs='*')
    ap.add_argument('--screen'); ap.add_argument('--local'); ap.add_argument('--cache'); ap.add_argument('--from', dest='frm'); ap.add_argument('--to'); ap.add_argument('--out', default=OUT)
    a = ap.parse_args()
    if a.apply is not None:
        print(apply([l for x in a.apply for l in (sys.stdin.read() if x == '-' else x).splitlines()]))
    elif a.local:
        ent, zero = book.entries_for(a.local, None, a.frm, a.to)
        print('файл проверки:', book.build(ent, zero, a.cache or os.path.join(a.local, 'cache'), a.out), '| снимков с кандидатами:', len(ent), '| без:', len(zero))
    else:
        out, ev, notes = build(json.load(open(a.screen)) if a.screen else None, recount=not a.screen)
        print(f'файл проверки: {out} | событий: {len(ev)} | картинки для просмотра: {CHIPS}')
        for n in notes: print(n)
