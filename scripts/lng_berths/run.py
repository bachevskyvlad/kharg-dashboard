"""LNG berths step: where LNG goes, from LNG carriers at the world's import and export berths (Sentinel-1/-2, Planetary Computer).

  1. per live terminal and sensor: search Planetary Computer from the last stored pass minus a 20-day re-check window
     (passes published late are caught), keep only passes not stored yet (same terminal and sensor within 30 min);
  2. fetch one small window per pass and detect occupied berths with the research detector of the terminal's stream
     (detectors/<stream>.py; footprints, thresholds and history-derived masks frozen in config/ and refs/, rolling
     backgrounds in state/rolling/);
  3. merge into state/observations.csv.gz (history is never dropped);
  4. rebuild site/data/lng_allocation.json from the whole state: weekly occupancy per terminal (each stream's rule), the
     research ratio estimator over a 13-week trailing window (index.py), shares of world import-berth occupancy by basin,
     Europe / (Europe + Asia), export-berth occupancy by supplier, the official overlay and validation.
Nothing is written when there is no new pass. Planetary Computer only; PC_SDK_SUBSCRIPTION_KEY is used when set (env only).
Terminals are processed stalest first (oldest newest-pass first, then stream/id); when the time budget is used up the rest
waits for the next run, so a capped run rotates deterministically.
usage: python scripts/lng_berths/run.py [--to YYYY-MM-DD] [--recheck-days 20] [--workers 8] [--budget-min 17]
                                        [--only stream[:terminal],...] [--rebuild] [--dry-run]"""
import os, sys, json, time, argparse, hashlib, threading, warnings, datetime as dt
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
warnings.filterwarnings('ignore', category=FutureWarning)
warnings.filterwarnings('ignore', category=RuntimeWarning)
import numpy as np, pandas as pd  # noqa: E402
import common as C  # noqa: E402
import index as IX  # noqa: E402
from detectors import STREAMS, load  # noqa: E402

OUT = os.path.join(C.ROOT, 'site', 'data', 'lng_allocation.json')
BAL = os.path.join(C.ROOT, 'site', 'data', 'lng_balance.json')
WORLD = os.path.join(C.ROOT, 'site', 'data', 'lng_world.json')
OBS = os.path.join(C.STATE, 'observations.csv.gz')
NODATA = os.path.join(C.STATE, 'nodata.json')
COLS = ['stream', 'terminal_id', 'sensor', 'datetime_utc', 'orbit', 'valid', 'berths_total', 'berths_occupied', 'berth_detail',
        'anchorage_vessels', 'notes']
WINDOW = 13
DEDUPE_S = 30 * 60
ASIA = ['NE_ASIA', 'CHINA', 'SOUTH_ASIA', 'SE_ASIA']
BASINS = {'europe': 'Europe', 'ne_asia': 'Japan, Korea, Taiwan', 'china': 'China', 's_asia': 'South & South-east Asia',
          'mena': 'Middle East & North Africa', 'latam': 'Latin America'}
SUPPLIERS = {'us': 'United States', 'qatar': 'Qatar', 'australia': 'Australia', 'russia': 'Russia', 'other': 'Others'}
OFF_EUROPE = ['EU', 'GB', 'TR']
OFF_ASIA = ['JP', 'KR', 'TW', 'CN', 'IN', 'TH', 'SG']
_print = threading.Lock()


def log(*a):
    with _print:
        print(*a, flush=True)


def epoch(s):
    return dt.datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp()


# ── state ─────────────────────────────────────────────────────────────────────
def read_obs():
    O = pd.read_csv(OBS, dtype={'berth_detail': str, 'orbit': str, 'notes': str, 'sensor': str}, keep_default_na=False,
                    na_values={'berths_occupied': [''], 'berths_total': [''], 'anchorage_vessels': ['']})
    O['valid'] = O.valid.astype(int)
    return O[COLS]


def write_obs(O):
    O = O[COLS].sort_values(['stream', 'terminal_id', 'sensor', 'datetime_utc']).reset_index(drop=True)
    tmp = OBS + '.tmp'
    O.to_csv(tmp, index=False, compression={'method': 'gzip', 'compresslevel': 9, 'mtime': 0})
    os.replace(tmp, OBS)


def store_hash(st):
    h = hashlib.sha1()
    for k in sorted(st):
        a = np.ascontiguousarray(st[k]); h.update(k.encode()); h.update(str(a.dtype).encode()); h.update(str(a.shape).encode())
        h.update(a.tobytes())
    return h.hexdigest()


# ── one terminal ──────────────────────────────────────────────────────────────
def process(m, tid, have, start_default, until, recheck, nodata, deadline):
    """New passes of one terminal (all its sensors), in time order per sensor. Returns rows, revised rows, store, no-data keys."""
    st = C.load_store(m.STREAM, tid); h0 = store_hash(st)
    rows, nd, info, err = [], [], [], 0
    for sensor in m.sensors(tid):
        ts = np.sort(np.array(have.get(sensor, []), float))
        last = ts.max() if len(ts) else start_default.get(tid)
        start = (dt.datetime.fromtimestamp(last, dt.timezone.utc).date() - dt.timedelta(days=recheck)) if last else dt.date(2019, 1, 1)
        try:
            groups = m.search(tid, sensor, start.isoformat(), until)
        except Exception as e:
            log(f'  {m.STREAM}/{tid} {sensor}: search failed ({str(e)[:160]})'); err += 1; continue
        groups = sorted(groups, key=lambda g: g['datetime'])
        n_new = n_nd = 0
        for g in groups:
            if time.time() > deadline:
                info.append(f'{sensor}: stopped at the time budget'); break
            t = epoch(g['datetime'])
            if len(ts) and np.abs(ts - t).min() <= DEDUPE_S:
                continue
            key = f"{m.STREAM}|{tid}|{sensor}|{g['datetime']}"
            if key in nodata:
                continue
            try:
                chip = m.fetch(tid, sensor, g)
            except Exception as e:
                log(f'  {m.STREAM}/{tid} {sensor} {g["datetime"]}: fetch failed ({str(e)[:160]})'); err += 1; continue
            if chip is None:
                nd.append(key); n_nd += 1; continue
            t = epoch(g['datetime'])                       # a detector may refine the pass time while reading (imp_sam S2)
            if len(ts) and np.abs(ts - t).min() <= DEDUPE_S:
                continue
            try:
                r = m.detect(tid, sensor, chip, g, st)
            except Exception as e:
                log(f'  {m.STREAM}/{tid} {sensor} {g["datetime"]}: detect failed ({str(e)[:160]})'); err += 1; continue
            if r is None:                                   # no berth in service / readable on this sensor: research wrote no row
                nd.append(key); n_nd += 1; continue
            rows.append(dict(stream=m.STREAM, terminal_id=tid, sensor=sensor, datetime_utc=g['datetime'],
                             orbit='' if g.get('orbit') is None else str(g['orbit']), valid=int(bool(r['valid'])),
                             berths_total=r.get('berths_total'), berths_occupied=r.get('berths_occupied') if r['valid'] else None,
                             berth_detail=str(r.get('berth_detail', '')), anchorage_vessels=r.get('anchorage_vessels'),
                             notes=str(r.get('notes', '') or '')))
            ts = np.sort(np.append(ts, t)); n_new += 1
        info.append(f'{sensor} {len(groups)} found, {n_new} new' + (f', {n_nd} no data' if n_nd else ''))
    revised = []
    if rows and hasattr(m, 'revise'):
        revised = m.revise(tid, st) or []
    changed = store_hash(st) != h0
    return dict(rows=rows, revised=revised, store=st if changed else None, nodata=nd, info=info, err=err)


def update(a, O):
    """Search, fetch and detect the new passes of every live terminal. Returns (new rows, revisions, stores, no-data keys, stats)."""
    t0 = time.time(); deadline = t0 + a.budget_min * 60
    until = a.to
    nodata = set()
    if os.path.exists(NODATA):
        cut = (dt.date.fromisoformat(until) - dt.timedelta(days=a.recheck_days + 15)).isoformat()
        nodata = {k for k in json.load(open(NODATA)) if k.split('|')[3][:10] >= cut}
    only = {}
    for x in (a.only.split(',') if a.only else []):
        s, _, t = x.partition(':'); only.setdefault(s, set()).update([t] if t else [])
    jobs = []
    last_any = O.groupby(['stream', 'terminal_id']).datetime_utc.max()
    for s in STREAMS:
        if only and s not in only:
            continue
        m = load(s)
        for tid in m.terminals():
            if only.get(s) and tid not in only[s]:
                continue
            x = O[(O.stream == s) & (O.terminal_id == tid)]
            have = {k: [epoch(v) for v in g.datetime_utc] for k, g in x.groupby('sensor')}
            la = last_any.get((s, tid))
            jobs.append((la or '', s, tid, m, have, {tid: epoch(la) if la else None}))
    jobs.sort(key=lambda j: (j[0], j[1], j[2]))           # stalest terminal first: deterministic rotation under the budget
    res, skipped = {}, []

    def run(j):
        _, s, tid, m, have, sd = j
        if time.time() > deadline:
            skipped.append(f'{s}/{tid}'); return None
        t1 = time.time()
        r = process(m, tid, have, sd, until, a.recheck_days, nodata, deadline + 120)
        log(f'{s}/{tid}: ' + '; '.join(r['info']) + f'  ({time.time() - t1:.0f} s)')
        return r
    with ThreadPoolExecutor(a.workers) as ex:
        for j, r in zip(jobs, ex.map(run, jobs)):
            if r is not None:
                res[(j[1], j[2])] = r
    rows = [x for r in res.values() for x in r['rows']]
    revised = [(s, t, x) for (s, t), r in res.items() for x in r['revised']]
    stores = {(s, t): r['store'] for (s, t), r in res.items() if r['store'] is not None}
    nd = sorted(nodata | {k for r in res.values() for k in r['nodata']})
    err = sum(r['err'] for r in res.values())
    stats = dict(terminals=len(jobs), done=len(res), skipped=skipped, errors=err, seconds=round(time.time() - t0))
    return rows, revised, stores, nd, stats


def apply_revisions(O, revised):
    """Overwrite stored rows of the same terminal / sensor / pass time (within 60 s) with a detector's revised call."""
    n = 0
    if not revised:
        return O, 0
    O = O.copy(); tt = O.datetime_utc.map(epoch).values
    for s, tid, x in revised:
        q = np.nonzero(((O.stream == s) & (O.terminal_id == tid) & (O.sensor == x['sensor'])).values & (np.abs(tt - epoch(x['datetime'])) <= 60))[0]
        if len(q) != 1:
            continue
        i = O.index[q[0]]
        new = dict(valid=int(bool(x['valid'])), berths_total=x.get('berths_total'),
                   berths_occupied=x.get('berths_occupied') if x['valid'] else None, berth_detail=str(x.get('berth_detail', '')),
                   notes=str(x.get('notes', '') or ''))
        old = {k: O.at[i, k] for k in new}
        same = all((pd.isna(old[k]) and new[k] is None) or (not pd.isna(old[k]) and new[k] is not None and str(old[k]) == str(new[k]))
                   or (k in ('berths_total', 'berths_occupied') and not pd.isna(old[k]) and new[k] is not None and float(old[k]) == float(new[k]))
                   for k in new)
        if not same:
            for k, v in new.items():
                O.at[i, k] = np.nan if v is None else v
            n += 1
    return O, n


# ── outputs ───────────────────────────────────────────────────────────────────
def last_friday(today):
    d = dt.date.fromisoformat(today) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - 4) % 7)


def weekly_all(O):
    Ws = []
    for s in STREAMS:
        w = load(s).weekly(O[O.stream == s].copy())
        w = w[['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes']].copy()
        w['week'] = pd.to_datetime(w.week).dt.strftime('%Y-%m-%d'); w['stream'] = s
        Ws.append(w)
    return pd.concat(Ws, ignore_index=True)


def r_(a, b):
    j = pd.concat([a, b], axis=1).dropna()
    return (float(j.corr().iloc[0, 1]), len(j), str(j.index.min()), str(j.index.max())) if len(j) >= 12 else (np.nan, len(j), '', '')


def official():
    """Europe / (Europe + Asia) of LNG imports, ratio of 3-month sums, from the site's balance file (read only)."""
    b = json.load(open(BAL))['imp']
    S = pd.DataFrame({c: pd.Series(b[c]['v'], dtype=float) for c in OFF_EUROPE + OFF_ASIA})
    S.index = pd.PeriodIndex(S.index, freq='M'); S = S.sort_index()
    eu = S[OFF_EUROPE].sum(axis=1, min_count=len(OFF_EUROPE)); asia = S[OFF_ASIA].sum(axis=1, min_count=len(OFF_ASIA))
    e3, a3 = eu.rolling(3, min_periods=3).sum(), asia.rolling(3, min_periods=3).sum()
    ratio = (e3 / (e3 + a3)).dropna()
    srcs = {c: b[c]['src'] for c in OFF_EUROPE + OFF_ASIA}
    return ratio, srcs


def rnd(x, n):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def build(O, today):
    reg = pd.DataFrame(C.load_config('terminals')['terminals'])
    lf = last_friday(today)
    O = O[pd.to_datetime(C.week_fri(O.datetime_utc)) <= pd.Timestamp(lf)]           # complete W-FRI weeks only
    W = weekly_all(O)
    W = W[pd.to_datetime(W.week) <= pd.Timestamp(lf)]
    Si = IX.terminal_week(W, reg, 'import', IX.IMPORT_BASIN, WINDOW - 1); _, Bi = IX.rolling(Si, WINDOW, IX.IMPORT_BASIN)
    Se = IX.terminal_week(W, reg, 'export', IX.EXPORT_SUPPLIER, WINDOW - 1); _, Be = IX.rolling(Se, WINDOW, IX.EXPORT_SUPPLIER)
    I = Bi.pivot(index='week', columns='group', values='est')
    E = Be.pivot(index='week', columns='group', values='est')
    weeks = pd.date_range(pd.Timestamp(IX.FIRST_WEEK) + pd.Timedelta(weeks=WINDOW - 1), pd.Timestamp(lf), freq='W-FRI')
    I = I.reindex(weeks); E = E.reindex(weeks)
    world = I[['EUROPE', 'NE_ASIA', 'CHINA', 'SOUTH_ASIA', 'SE_ASIA', 'MENA', 'LATAM']].sum(axis=1, min_count=7)
    part = {'europe': I.EUROPE, 'ne_asia': I.NE_ASIA, 'china': I.CHINA, 's_asia': I[['SOUTH_ASIA', 'SE_ASIA']].sum(axis=1, min_count=2),
            'mena': I.MENA, 'latam': I.LATAM}
    share = {k: v / world for k, v in part.items()}
    eva = I.EUROPE / (I.EUROPE + I[ASIA].sum(axis=1, min_count=4))
    off, srcs = official()
    # validation, recomputed on every rebuild
    me = eva.groupby(eva.index.to_period('M')).last()
    v1 = r_(me, off); v2 = r_(me - me.shift(12), off - off.shift(12)); v3 = r_(me.diff(3), off.diff(3))
    val = []
    if np.isfinite(v1[0]):
        val.append(f'Europe/Asia, 13-week window at month end vs the official 3-month ratio: r {v1[0]:.2f} over {v1[1]} months ({v1[2]} to {v1[3]})')
    if np.isfinite(v2[0]):
        val.append(f'Same, change on a year earlier: r {v2[0]:.2f}; change over 3 months: r {v3[0]:.2f}')
    val.append('Research check on JODI-Gas alone, 2019-01 to 2026-10 (log ratio, 3-month mean): r 0.85 over 93 months')
    w_ = json.load(open(WORLD))['eia'] if os.path.exists(WORLD) else None
    us = E.us.groupby(E.index.to_period('M')).last()
    if w_:
        tot = pd.Series(w_['total'], dtype=float); tot.index = pd.PeriodIndex(tot.index, freq='M')
        ru = r_(us, tot.rolling(3, min_periods=3).mean())
        if np.isfinite(ru[0]):
            val.append(f'US export berths, 13 weeks, vs EIA US LNG exports (3-month mean): r {ru[0]:.2f} over {ru[1]} months')
        eu_c = [c for c, x in w_['dest'].items() if x.get('region') == 'Europe']
        if eu_c:
            de = pd.DataFrame({c: pd.Series(w_['dest'][c]['v'], dtype=float) for c in eu_c}).sum(axis=1, min_count=1)
            de.index = pd.PeriodIndex(de.index, freq='M'); de = de.reindex(tot.index).fillna(0).where(tot.notna())
            sh = de.rolling(3, min_periods=3).sum() / tot.rolling(3, min_periods=3).sum()
            rs = r_(me, sh)
            if np.isfinite(rs[0]):
                val.append(f'Europe/Asia vs the EIA Europe share of US LNG exports (3 months): r {rs[0]:.2f} over {rs[1]} months')
    bx = json.load(open(BAL))['exp']
    for k, c, nm in (('qatar', 'QA', 'Qatar'), ('australia', 'AU', 'Australia')):
        x = pd.Series(bx[c]['v'], dtype=float); x.index = pd.PeriodIndex(x.index, freq='M')
        rx = r_(E[k].groupby(E.index.to_period('M')).last(), x.rolling(3, min_periods=3).mean())
        if np.isfinite(rx[0]):
            val.append(f'{nm} export berths vs JODI {nm} LNG exports (3-month mean): r {rx[0]:.2f} over {rx[1]} months')
    val.append('Basins alone, research, monthly 3-month mean vs JODI: Europe r 0.88, Japan/Korea/Taiwan 0.58, China 0.37, '
               'South Asia 0.27. The Asian side is noisier.')
    val.append('Single weeks are noise (1-week changes r about 0.06); the index is usable from about 8 weeks of smoothing.')
    ok = eva.dropna()
    lw = ok.index.max()
    lag = (pd.Period(lw, 'M') - off.index.max()).n if len(off) else None
    if lag is not None:
        val.append(f'Satellite data run to {lw.date()}; official data are published to {off.index.max()}, about {lag} months behind.')
    prev = eva.get(lw - pd.Timedelta(weeks=WINDOW))
    lastw = pd.Timestamp(lf); in13 = (pd.to_datetime(C.week_fri(O.datetime_utc)) > lastw - pd.Timedelta(weeks=WINDOW)) & (O.valid == 1)
    tl = lambda s: [rnd(v, 4) for v in s.values]
    out = {
        'updated': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'),
        'source': ('Copernicus Sentinel-1 radar (sentinel-1-rtc; sentinel-1-grd EW for Yamal) and Sentinel-2 optics (sentinel-2-l2a), '
                   f'served by Microsoft Planetary Computer. OilRadar count of LNG carriers at the berths of {int((reg.role == "import").sum())} '
                   f'import and {int((reg.role == "export").sum())} export terminals, every pass since 2019.'),
        'method': ('On every satellite pass over an LNG terminal we check each berth for a moored ship: a bright object on the berth '
                   'that is not there on most other passes. For each terminal we average the occupied berths over all passes of the '
                   'last 13 weeks. A region\'s total is its occupied berths per observed berth times all its berths in service, '
                   'so a terminal not seen in the window counts at its region\'s rate. A basin is the sum of its regions, and its share is its occupied '
                   'import berths over the world total. Europe vs Asia is Europe over Europe plus Japan/Korea/Taiwan, China and South '
                   '& South-east Asia. Export occupancy is the same count at the loading berths of each supplier: the average number '
                   'of carriers alongside.'),
        'caveat': ('Counts ships at berths, not cargo volumes: at 10 m the ship type is not visible and a long stay counts more. '
                   'A week has 1-2 passes per terminal, so single weeks are noise; read the 13-week line. A week is empty when a '
                   'region with berths in service had no readable pass in its 13-week window (no gap is filled). Asian basins track '
                   'official data less closely than Europe. The official series ends 2-3 months before the satellite one.'),
        'basins': BASINS,
        'weekly': {'weeks': [d.strftime('%Y-%m-%d') for d in weeks], 'window_weeks': WINDOW,
                   'share': {k: tl(v) for k, v in share.items()}, 'europe_vs_asia': tl(eva)},
        'exports': {'weeks': [d.strftime('%Y-%m-%d') for d in weeks], 'window_weeks': WINDOW, 'suppliers': SUPPLIERS,
                    'occupancy': {k: [rnd(v, 3) for v in E[k].values] for k in SUPPLIERS}},
        # The official ratio is built partly from JODI-Gas (rights reserved; published only on /lng/balance), so only the
        # validation statistics leave this script, not the monthly values.
        'official': {'source': 'Eurostat, JODI-Gas, Japan customs and PPAC monthly LNG imports, ratio of 3-month sums; used for validation only',
                     'published_through': str(off.index.max()) if len(off) else None},
        'coverage': {'import_terminals': int((reg.role == 'import').sum()), 'export_terminals': int((reg.role == 'export').sum()),
                     'passes_last_13w': int(in13.sum())},
        'latest': {'week': lw.strftime('%Y-%m-%d'), 'europe_vs_asia': rnd(ok[lw], 4),
                   'change_13w': rnd(ok[lw] - prev, 4) if prev is not None and np.isfinite(prev) else None,
                   'official_last_month': str(off.index.max()) if len(off) else None},
        'validation': val,
    }
    return out


def write_json(out):
    old = json.load(open(OUT)) if os.path.exists(OUT) else {}
    if {k: v for k, v in old.items() if k != 'updated'} == json.loads(json.dumps({k: v for k, v in out.items() if k != 'updated'})):
        print('lng_allocation.json: nothing new, not touched'); return False
    tmp = OUT + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(out, f, separators=(',', ':'), ensure_ascii=False)
    os.replace(tmp, OUT); print(f'{OUT}: written ({os.path.getsize(OUT) // 1024} KB)')
    return True


def main():
    ap = argparse.ArgumentParser()
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    if os.environ.get('GITHUB_ACTIONS') == 'true' and not os.environ.get('PC_SDK_SUBSCRIPTION_KEY'):
        sys.exit('FATAL: PC_SDK_SUBSCRIPTION_KEY is empty (set secrets.PC_SDK_SUBSCRIPTION_KEY)')
    ap.add_argument('--to', default=today); ap.add_argument('--recheck-days', type=int, default=20)
    ap.add_argument('--workers', type=int, default=8); ap.add_argument('--budget-min', type=float, default=17)
    ap.add_argument('--only', default=''); ap.add_argument('--rebuild', action='store_true', help='no search: rebuild the JSON from the state')
    ap.add_argument('--dry-run', action='store_true', help='search, fetch and detect, write nothing')
    a = ap.parse_args()
    t0 = time.time()
    O = read_obs()
    print(f'state: {len(O):,} passes, {O.terminal_id.nunique()} terminals, last {O.datetime_utc.max()}')
    if a.rebuild:
        out = build(O, a.to); print(json.dumps(out['latest']), '\n' + '\n'.join(out['validation']))
        if not a.dry_run: write_json(out)
        return
    rows, revised, stores, nd, stats = update(a, O)
    print(f"searched {stats['done']}/{stats['terminals']} terminals in {stats['seconds']} s, {len(rows)} new passes, "
          f"{len(revised)} revisable rows, {stats['errors']} errors" + (f", not reached (budget): {len(stats['skipped'])}" if stats['skipped'] else ''))
    if stats['done'] and stats['errors'] > stats['done']:
        sys.exit('FATAL: most searches or reads failed, nothing written')
    N = pd.DataFrame(rows, columns=COLS)
    O2, n_rev = apply_revisions(pd.concat([O, N], ignore_index=True) if len(N) else O, revised)
    if n_rev:
        print(f'{n_rev} stored rows revised by a detector (imp_sam area terminals)')
    if not len(N) and not n_rev:
        print(f'no new pass: nothing written ({time.time() - t0:.0f} s)'); return
    for r in rows[-30:]:
        print(' ', r['stream'], r['terminal_id'], r['sensor'], r['datetime_utc'], 'valid' if r['valid'] else 'not readable',
              r['berths_occupied'], r['berth_detail'])
    out = build(O2, a.to)
    print(json.dumps(out['latest']), '\n' + '\n'.join(out['validation']))
    if a.dry_run:
        print('dry run: nothing written'); return
    write_obs(O2)
    for (s, t), st in stores.items():
        C.save_store(s, t, st)
    with open(NODATA, 'w') as f:
        json.dump(nd, f, indent=0)
    write_json(out)
    print(f'done in {time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
