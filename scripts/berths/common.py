"""Shared pieces of the berths pipeline (tankers at 6 Iranian loading points: Kharg Sea Island / T-head / SE pier, Lavan jetty,
Jask SPM, Assaluyeh SPM): secrets, paths, Supabase REST + Storage, Telegram, rows built from observation JSON.
Same design as the anchorage common.py; one 'port' of the anchorage code = one berth here.

Runs in GitHub Actions (pipeline.yml, step "berths"). Secrets come only from the environment (repo secrets):
  SUPABASE_URL, SUPABASE_SERVICE_KEY (writes), TG_BOT, TG_CHAT.  Empty -> FATAL (CLAUDE.md §C: no fallbacks).
Working files (scenes, observation JSON) live in $BERTHS_WORK (default /tmp/berths) and are thrown away after the run;
the last 40 days of observation JSON are kept in the private Storage bucket 'berths-obs' so the next run can continue the
dwell chain. Backups before any overwrite go to scripts/backups/berths/ and are committed by the pipeline's commit step."""
import os, sys, json, glob, csv, re, datetime as dt, urllib.request, urllib.parse, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
WORK = os.environ.get('BERTHS_WORK', '/tmp/berths')
OBS, CACHE = os.path.join(WORK, 'obs'), os.path.join(WORK, 'cache')
BACKUP = os.path.join(REPO, 'scripts', 'backups', 'berths')
BUCKET = 'berths-obs'
REVIEW_URL = 'https://claude.ai/artifact/4zrifieDjZ4qtmo2p4Dget'   # review page, republished by Claude on the Mac (same link)
REVIEW_DAYS = 14                     # only the last two weeks wait for review
KEEP_DAYS = 40                       # observation JSON kept in Storage (the dwell chain needs <= 12 days)
PORTS = ['kharg_sea_island', 'kharg_east_t_head', 'kharg_southeast_pier', 'lavan_jetty', 'jask_spm', 'assaluyeh_spm']   # berths
PORT_RU = {'kharg_sea_island': 'Харг, Sea Island', 'kharg_east_t_head': 'Харг, T-head', 'kharg_southeast_pier': 'Харг, юго-восточный пирс',
           'lavan_jetty': 'Лаван, причал', 'jask_spm': 'Джаск, буй', 'assaluyeh_spm': 'Асалуйе, буй'}
PORT_EN = {'kharg_sea_island': 'Kharg Sea Island', 'kharg_east_t_head': 'Kharg T-head', 'kharg_southeast_pier': 'Kharg SE pier',
           'lavan_jetty': 'Lavan jetty', 'jask_spm': 'Jask SPM', 'assaluyeh_spm': 'Assaluyeh SPM'}
SITE = {'kharg_sea_island': 'kharg', 'kharg_east_t_head': 'kharg', 'kharg_southeast_pier': 'kharg', 'lavan_jetty': 'lavan',
        'jask_spm': 'jask', 'assaluyeh_spm': 'assaluyeh'}
SENSOR_RU = {'s1': 'радар', 's2': 'оптика'}
CLS_RU = {'VLCC': 'VLCC', 'SUEZ': 'Suezmax', 'AFRA': 'Aframax', 'PMAX': 'Panamax', 'SMALL': 'малый 150–210 м', 'STS': 'STS-пара', 'UNK': 'класс не указан'}
CLASSES = ('VLCC', 'SUEZ', 'AFRA', 'PMAX', 'SMALL', 'STS', 'UNK')


def fatal(msg):
    print(f'FATAL: {msg}', flush=True); sys.exit(1)


def env(name):
    v = os.environ.get(name, '').strip()
    if not v: fatal(f'{name} is empty')
    return v


def dist_m(lat1, lon1, lat2, lon2):
    import math
    return math.hypot((lat1 - lat2) * 111320, (lon1 - lon2) * 111320 * math.cos(math.radians((lat1 + lat2) / 2)))


# ---------- observations ----------
def obs_id(o):
    return f"{o['location']}_{o['date']}_{o['sensor']}_{(o.get('time_utc') or '0000').replace(':', '')}"


def obs_files(port=None, root=None):
    root = root or OBS
    pats = [os.path.join(root, p, '20*_s[12].json') for p in ([port] if port else PORTS)]
    return sorted(f for p in pats for f in glob.glob(p))


def load_obs(f):
    o = json.load(open(f)); o['_file'] = f; return o


def usable(o):
    return o.get('regions', {}).get('count', {}).get('status') in ('ok', 'partial') and 'skip' not in o


def ship_rows(o):
    """Ships written to the DB: the numbered tankers (length rounded up to 10 m >= 150) at the berth, as count.states numbers them."""
    oid = obs_id(o); rows = []
    for s in sorted((s for s in o.get('ships', []) if s.get('n')), key=lambda s: s['n']):
        c = s.get('tcls') or 'UNK'
        rows.append(dict(obs_id=oid, n=s['n'], lat=round(s['lat'], 6), lon=round(s['lon'], 6), length_m=s.get('len_r'),
                         length_raw_m=int(round(s.get('len') or 0)), width_m=int(round(s.get('wid') or 0)), cls=c, auto_cls=c,
                         state=s.get('state'), counted=True, source='auto',
                         decision='auto', since=s.get('since'), dwell_days=s.get('dwell_days'), since_first=bool(s.get('since_first'))))
    return rows


def recount(ships):
    """Counts from ship rows (after the analyst's decisions). A confirmed STS pair counts as 2 tankers."""
    keep = [s for s in ships if s['decision'] != 'rejected']
    k = lambda c: sum(1 for s in keep if s['cls'] == c)
    sts = k('STS')
    dw = sorted(s['dwell_days'] for s in keep if s.get('dwell_days') is not None)
    return dict(n_total=len(keep) + sts, n_vlcc=k('VLCC'), n_suez=k('SUEZ'), n_afra=k('AFRA'), n_pmax=k('PMAX'), n_small=k('SMALL'), n_unknown=k('UNK'),
                n_sts_pairs=sts,
                n_new=sum(1 for s in keep if s.get('state') == 'новый'), n_stay=sum(1 for s in keep if s.get('state') == 'стоит'),
                n_long=sum(d >= 28 for d in dw), med_dwell_days=dw[len(dw) // 2] if dw else None)


def obs_row(o, ships, detector='oilradar-berths v1'):
    reg = o['regions']['count']; prev = o.get('prev') or {}
    row = dict(obs_id=obs_id(o), berth=o['location'], site=SITE[o['location']], date=o['date'], time_utc=o.get('time_utc'), sensor=o['sensor'],
               orbit=o.get('orbit'), platform=o.get('platform'), scenes=o.get('tiles') or [], coverage=reg.get('cov'), clear_frac=reg.get('clear'),
               n_gone=(o['gone'] if isinstance(o.get('gone'), int) else len(o.get('gone') or [])),
               prev_obs=(f"{o['location']}_{prev['date']}_{prev['sensor']}_{(prev.get('time_utc') or '0000').replace(':', '')}" if prev.get('date') else None),
               status='auto', detector=detector)
    row.update(recount(ships)); return row


# ---------- Supabase REST + Storage (service key) ----------
class DB:
    def __init__(self):
        self.base = env('SUPABASE_URL').rstrip('/'); self.key = env('SUPABASE_SERVICE_KEY')

    def _req(self, method, url, body=None, prefer=None, ctype='application/json', raw=False, timeout=120):
        h = {'apikey': self.key, 'Authorization': f'Bearer {self.key}'}
        if body is not None: h['Content-Type'] = ctype
        if prefer: h['Prefer'] = prefer
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        r = urllib.request.Request(url, method=method, headers=h, data=data)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                t = resp.read(); return t if raw else (json.loads(t) if t else None)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f'Supabase {method} {url.split("?")[0].replace(self.base, "")}: HTTP {e.code} {e.read().decode()[:300]}') from None

    def req(self, method, path, body=None, prefer=None):
        return self._req(method, f'{self.base}/rest/v1/{path}', body, prefer)

    def get_all(self, path, page=1000):
        out, off = [], 0
        while True:
            sep = '&' if '?' in path else '?'
            b = self.req('GET', f'{path}{sep}limit={page}&offset={off}')
            out += b
            if len(b) < page: return out
            off += page

    def get(self, oid):
        q = urllib.parse.quote(oid)
        r = self.req('GET', f'rv_berth_obs?obs_id=eq.{q}&select=*')
        return (r[0], self.req('GET', f'rv_berth_ships?obs_id=eq.{q}&select=*&order=n')) if r else (None, [])

    def write(self, row, ships):
        """Insert a new observation or replace an automatic one, with its ships. Never touches a reviewed row: the PATCH only
        matches status auto, the INSERT ignores an existing obs_id. Returns False if nothing was written."""
        q = urllib.parse.quote(row['obs_id'])
        if not self.req('PATCH', f'rv_berth_obs?obs_id=eq.{q}&status=eq.auto', row, 'return=representation'):
            if not self.req('POST', 'rv_berth_obs?on_conflict=obs_id', [row], 'resolution=ignore-duplicates,return=representation'):
                return False
        self.req('DELETE', f'rv_berth_ships?obs_id=eq.{q}', prefer='return=minimal')
        if ships: self.req('POST', 'rv_berth_ships', ships, 'return=minimal')
        return True

    def patch(self, oid, fields, ships=None):
        q = urllib.parse.quote(oid)
        self.req('PATCH', f'rv_berth_obs?obs_id=eq.{q}', fields, 'return=minimal')
        if ships is not None:
            self.req('DELETE', f'rv_berth_ships?obs_id=eq.{q}', prefer='return=minimal')
            if ships: self.req('POST', 'rv_berth_ships', ships, 'return=minimal')

    def pending(self, days=REVIEW_DAYS):
        """Observations waiting for the analyst: automatic rows of the last `days` days (the recounted history is not reviewed)."""
        d0 = (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=days)).isoformat()
        return self.get_all(f'rv_berth_obs?status=eq.auto&date=gte.{d0}&select=obs_id,berth,date,time_utc,sensor,n_total&order=date,time_utc')

    def first_date(self, port):
        r = self.req('GET', f'rv_berth_obs?berth=eq.{port}&select=date&order=date.asc&limit=1')
        return r[0]['date'] if r else None

    # Storage: private bucket with the recent observation JSON
    def ensure_bucket(self):
        try: self._req('GET', f'{self.base}/storage/v1/bucket/{BUCKET}')
        except RuntimeError:
            self._req('POST', f'{self.base}/storage/v1/bucket', {'id': BUCKET, 'name': BUCKET, 'public': False})

    def list_files(self, prefix):
        return self._req('POST', f'{self.base}/storage/v1/object/list/{BUCKET}',
                         {'prefix': prefix, 'limit': 1000, 'sortBy': {'column': 'name', 'order': 'asc'}}) or []

    def download(self, path):
        return self._req('GET', f'{self.base}/storage/v1/object/{BUCKET}/{path}', raw=True)

    def upload(self, path, data, ctype='application/json', bucket=BUCKET):
        self._req('POST', f'{self.base}/storage/v1/object/{bucket}/{path}', data, prefer=None, ctype=ctype)

    def upsert_file(self, path, data, ctype='application/json', bucket=BUCKET):
        h = {'apikey': self.key, 'Authorization': f'Bearer {self.key}', 'Content-Type': ctype, 'x-upsert': 'true'}
        r = urllib.request.Request(f'{self.base}/storage/v1/object/{bucket}/{path}', method='POST', headers=h, data=data)
        try: urllib.request.urlopen(r, timeout=120).read()
        except urllib.error.HTTPError as e: raise RuntimeError(f'Storage upload {bucket}/{path}: HTTP {e.code} {e.read().decode()[:200]}') from None

    def remove(self, paths):
        if paths: self._req('DELETE', f'{self.base}/storage/v1/object/{BUCKET}', {'prefixes': paths})


# ---------- backups (CSV, committed by the pipeline before the run ends; CLAUDE.md §C) ----------
def backup(rows_obs, rows_ships, why):
    os.makedirs(BACKUP, exist_ok=True)
    ts = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d_%H%M%S'); tag = re.sub(r'[^A-Za-z0-9_-]+', '_', why)[:60]
    for name, rows in (('obs', rows_obs), ('ships', rows_ships)):
        if not rows: continue
        keys = sorted({k for r in rows for k in r})
        with open(os.path.join(BACKUP, f'{ts}_{tag}_{name}.csv'), 'w', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=keys); w.writeheader(); [w.writerow(r) for r in rows]


# ---------- Telegram (TG_BOT / TG_CHAT; the token is never printed) ----------
def _tg(method, params=None, files=None):
    tok = env('TG_BOT'); url = f'https://api.telegram.org/bot{tok}/{method}'
    try:
        if files:
            import uuid
            bnd = uuid.uuid4().hex; body = b''
            for k, v in (params or {}).items():
                body += f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            for k, (name, data, ctype) in files.items():
                body += (f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"; filename="{name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                         + data + b'\r\n')
            body += f'--{bnd}--\r\n'.encode()
            r = urllib.request.Request(url, data=body, headers={'Content-Type': f'multipart/form-data; boundary={bnd}'})
        else:
            r = urllib.request.Request(url, data=urllib.parse.urlencode(params or {}).encode())
        return json.loads(urllib.request.urlopen(r, timeout=60).read())
    except Exception as e:
        return {'ok': False, 'error': type(e).__name__}


def tg_send(text, photo=None):
    if os.environ.get('TG_ALL') != '1': return 'telegram: выключено (TG_ALL)'   # only the Kharg tank reading is sent (scripts/tg_kharg.py)
    box = os.environ.get('TG_OUTBOX', '').strip()
    if box:   # pipeline.yml: anchorage, berths and STS messages are queued and go out together at the end (scripts/tg_outbox.py)
        import time, shutil
        os.makedirs(box, exist_ok=True); n = str(time.time_ns()); ph = None
        if photo and os.path.exists(photo): ph = n + '.jpg'; shutil.copy(photo, os.path.join(box, ph))
        json.dump({'text': text, 'photo': ph}, open(os.path.join(box, n + '.json'), 'w'), ensure_ascii=False)
        return 'telegram: в очереди, уйдёт вместе с рейдами, причалами и STS'
    chat = env('TG_CHAT')
    if photo and os.path.exists(photo):
        r = _tg('sendPhoto', {'chat_id': chat, 'caption': text[:1024]}, {'photo': ('overview.jpg', open(photo, 'rb').read(), 'image/jpeg')})
        if len(text) <= 1024: return 'telegram: отправлено' if r.get('ok') else f"telegram: ошибка {r.get('error') or r.get('description')}"
        text = text[1024:]
    r = _tg('sendMessage', {'chat_id': chat, 'text': text[:4000]})
    return 'telegram: отправлено' if r.get('ok') else f"telegram: ошибка {r.get('error') or r.get('description')}"


def tg_replies():
    """Unread text messages in TG_CHAT (others ignored) and a function that marks them read. Works when the bot can read the chat
    (private chat with the bot, or a group with privacy mode off). Lines can also come from the workflow input (Claude)."""
    chat = str(env('TG_CHAT'))
    r = _tg('getUpdates', {'timeout': 0, 'allowed_updates': '["message","channel_post"]'})
    if not r.get('ok'): return [], (lambda: None)
    out, last = [], None
    for u in r.get('result', []):
        last = u['update_id']; m = u.get('message') or u.get('channel_post') or {}
        if str((m.get('chat') or {}).get('id')) == chat and m.get('text'): out.append(m['text'])
    return out, (lambda: last is not None and _tg('getUpdates', {'offset': last + 1, 'timeout': 0}))


# ---------- review lines -> workflow berths_review.yml (backup is committed there before any write) ----------
def dispatch_review(lines):
    tok, repo = env('GITHUB_TOKEN'), env('GITHUB_REPOSITORY')
    body = json.dumps({'ref': 'main', 'inputs': {'lines': '\n'.join(lines)}}).encode()
    r = urllib.request.Request(f'https://api.github.com/repos/{repo}/actions/workflows/berths_review.yml/dispatches', data=body,
                               method='POST', headers={'Authorization': f'Bearer {tok}', 'Accept': 'application/vnd.github+json'})
    try:
        urllib.request.urlopen(r, timeout=60).read(); return True, f'строки аналитика ({len(lines)}) отправлены в berths_review.yml'
    except urllib.error.HTTPError as e:
        return False, f'строки аналитика не отправлены: HTTP {e.code} (останутся в Telegram до следующего запуска, но не дольше суток)'


# ---------- loadings (visits) for the site ----------
VISIT_GAP_DAYS = 4        # a tanker loads in 1-3 days: seen again within 4 days, same place (400 m) and length (+-40 m) = the same loading
TCLS_LEN = (('VLCC', 300), ('SUEZ', 260), ('AFRA', 240), ('PMAX', 220), ('SMALL', 150))


def visits(obs, ships, gap=VISIT_GAP_DAYS):
    """Loadings = visits: chains of the same tanker on consecutive observations of one berth. A berth image without the tanker,
    a gap over `gap` days, or another length ends the chain. Rejected ships (analyst) are dropped, added ones count.
    Returns [{site, berth, start, last, n_obs, length_m, cls}]."""
    import math
    by = {}
    for s in ships:
        if s.get('decision') != 'rejected' and s.get('counted', True) is not False: by.setdefault(s['obs_id'], []).append(s)
    D = lambda a, b: math.hypot((a['lat'] - b['lat']) * 111320, (a['lon'] - b['lon']) * 111320 * math.cos(math.radians(a['lat'])))
    out, ids = [], set()
    for berth in PORTS:
        O = sorted((o for o in obs if o['berth'] == berth), key=lambda o: (o['date'], o.get('time_utc') or ''))
        live = []                                   # [visit, last ship, last date]
        for o in O:
            d = dt.date.fromisoformat(o['date']); live = [x for x in live if (d - x[2]).days <= gap]; seen = []
            for s in by.get(o['obs_id'], []):
                m = next((x for x in live if x not in seen and D(s, x[1]) <= 400
                          and (s.get('length_m') is None or x[1].get('length_m') is None or abs(s['length_m'] - x[1]['length_m']) <= 40)), None)
                if m is None:
                    m = [dict(site=SITE[berth], berth=berth, start=o['date'], last=o['date'], n_obs=0, length_m=None, cls=None), s, d]; live.append(m)
                v = m[0]; v['last'] = o['date']; v['n_obs'] += 1; m[1] = s; m[2] = d
                if s.get('length_m') and (v['length_m'] or 0) < s['length_m']: v['length_m'] = s['length_m']
                if s.get('cls') in ('STS', 'UNK') or s.get('source') == 'added': v['cls'] = v['cls'] or s['cls']
                seen.append(m)
            live = seen                              # not on this image: that loading is over
            for x in seen:
                if id(x[0]) not in ids: ids.add(id(x[0])); out.append(x[0])
    for v in out:
        if v['length_m']: v['cls'] = next((c for c, lo in TCLS_LEN if v['length_m'] >= lo), v['cls'])
        v['cls'] = v['cls'] or 'UNK'
    return sorted(out, key=lambda v: (v['start'], v['berth']))
