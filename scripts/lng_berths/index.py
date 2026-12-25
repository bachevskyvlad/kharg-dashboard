"""Basin index from per-pass observations: the research estimator of research/lng_price/streams/r8_allocation (build_physical.py
satellite() + build_rolling.py rolling()), reused line for line, for the import basins and, with the same estimator, for the
export suppliers.

  1. per terminal and W-FRI week: mean occupied berths over the week's valid passes and the number of valid passes
     (each stream's own research rule: detectors.<stream>.weekly);
  2. in-service window of a terminal: from in_service_from (a bare year = 1 January; missing = first valid week) to its last
     valid week (research) plus `grace_weeks`. Production passes k-1: a terminal stays in service while it has a valid pass in
     the trailing window. With the research end (grace 0) every terminal not yet seen in the newest week drops out of the
     newest week's berths in service, which biases the live value low; history between first and last valid week is unchanged;
  3. trailing window of k weeks: all valid passes of the window -> terminal mean occupancy; per region
     est = sum(occupancy of observed terminals) / berths of observed terminals x berths of all terminals in service;
  4. basin (or supplier) = sum of its regions; empty when a region with berths in service has no valid pass in the window
     (a region with no berth in service yet adds 0, e.g. Canada before LNG Canada, as the research comment states).
No gap is filled and nothing is interpolated."""
import numpy as np
import pandas as pd

# research r8 BASIN map (import regions) and the export suppliers of the page
IMPORT_BASIN = {
    'EU_NW': 'EUROPE', 'NORDIC_BALTIC': 'EUROPE', 'UK': 'EUROPE', 'FRANCE_S': 'EUROPE', 'IBERIA': 'EUROPE',
    'ITALY': 'EUROPE', 'SE_EUROPE': 'EUROPE', 'TURKEY': 'EUROPE',
    'JAPAN': 'NE_ASIA', 'KOREA': 'NE_ASIA', 'TAIWAN': 'NE_ASIA',
    'CHINA_N': 'CHINA', 'CHINA_E': 'CHINA', 'CHINA_S': 'CHINA',
    'INDIA': 'SOUTH_ASIA', 'PAKISTAN': 'SOUTH_ASIA', 'BANGLADESH': 'SOUTH_ASIA',
    'SE_ASIA': 'SE_ASIA', 'LATAM': 'LATAM', 'MIDEAST_IMP': 'MENA'}
EXPORT_SUPPLIER = {
    'US_GULF': 'us', 'US_EAST': 'us', 'QATAR': 'qatar', 'AUSTRALIA': 'australia',
    'RUSSIA_ARCTIC': 'russia', 'RUSSIA_PACIFIC': 'russia', 'RUSSIA_BALTIC': 'russia',
    'CANADA': 'other', 'MALAYSIA': 'other', 'UAE': 'other', 'OMAN': 'other', 'BRUNEI': 'other', 'INDONESIA': 'other',
    'PNG': 'other', 'NORWAY': 'other', 'NIGERIA': 'other', 'ALGERIA': 'other', 'TRINIDAD': 'other', 'EGYPT': 'other',
    'ANGOLA': 'other', 'EQ_GUINEA': 'other', 'PERU': 'other', 'SENEGAL_MAURITANIA': 'other'}
FIRST_WEEK = '2019-01-04'


def terminal_week(W, reg, role, groups, grace_weeks=0):
    """research build_physical.satellite(): terminal x week panel inside each terminal's in-service window.
    W: weekly rows [week, terminal_id, berths_occupied_mean, valid_passes]; reg: registry DataFrame (id, role, region,
    n_berths, in_service_from)."""
    t = reg[(reg.role == role) & reg.region.isin(groups) & reg.n_berths.notna()].set_index('id')
    w = W[W.terminal_id.isin(t.index)].copy()
    w['week'] = pd.to_datetime(w.week)
    w['region'] = w.terminal_id.map(t.region)
    nb = t.n_berths.astype(float)
    w['n_berths'] = w.terminal_id.map(nb)
    v = w[w.valid_passes > 0]
    first = v.groupby('terminal_id').week.min(); last = v.groupby('terminal_id').week.max()
    isf = pd.to_datetime(t.in_service_from.astype(str).str.replace(r'^(\d{4})$', r'\1-01-01', regex=True), errors='coerce')
    start = isf.reindex(first.index).fillna(first)
    weeks = pd.date_range(FIRST_WEEK, w.week.max(), freq='W-FRI')
    rows = []
    for tid in first.index:
        ins = (weeks >= start[tid] - pd.Timedelta(days=6)) & (weeks <= last[tid] + pd.Timedelta(weeks=grace_weeks))
        rows.append(pd.DataFrame({'week': weeks[ins], 'terminal_id': tid}))
    S = pd.concat(rows)
    S = S.merge(w[['week', 'terminal_id', 'berths_occupied_mean', 'valid_passes']], on=['week', 'terminal_id'], how='left')
    S['region'] = S.terminal_id.map(t.region)
    S['n_berths'] = S.terminal_id.map(nb)
    S['valid_passes'] = S.valid_passes.fillna(0)
    S['obs'] = S.valid_passes > 0
    S['occ_x_pass'] = S.berths_occupied_mean.fillna(0) * S.valid_passes
    return S


def rolling(S, k, groups):
    """research build_rolling.rolling(k): trailing k-week window, per-region ratio estimator, group = sum of regions."""
    P = S.pivot_table(index='week', columns='terminal_id', values='occ_x_pass', aggfunc='sum')
    N = S.pivot_table(index='week', columns='terminal_id', values='valid_passes', aggfunc='sum')
    INS = S.assign(one=1).pivot_table(index='week', columns='terminal_id', values='one', aggfunc='sum').notna()
    weeks = pd.date_range(P.index.min(), P.index.max(), freq='W-FRI')
    P = P.reindex(weeks).fillna(0); N = N.reindex(weeks).fillna(0)
    INS = INS.reindex(weeks).fillna(False).infer_objects(copy=False).astype(bool)
    Pk = P.rolling(k, min_periods=1).sum(); Nk = N.rolling(k, min_periods=1).sum()
    occ = (Pk / Nk).where(Nk > 0)
    meta = S.groupby('terminal_id').agg(region=('region', 'first'), b=('n_berths', 'first'))
    out = []
    for reg_, tids in meta.groupby('region').groups.items():
        tids = list(tids)
        b = meta.loc[tids, 'b']
        ins = INS[tids]
        obs = occ[tids].notna() & ins
        occ_sum = occ[tids].where(obs).sum(axis=1)
        b_obs = (obs * b.values).sum(axis=1)
        b_ins = (ins * b.values).sum(axis=1)
        est = (occ_sum / b_obs * b_ins).where(b_obs > 0)
        est[b_ins == 0] = 0.0          # no berth in service yet: the region adds nothing (research rule: only regions with
                                       # berths in service must be observed); never happens on the import side after 2019-01
        out.append(pd.DataFrame({'week': weeks, 'region': reg_, 'est': est.values, 'berths_obs': b_obs.values,
                                 'berths_ins': b_ins.values, 'passes': (Nk[tids] * ins).sum(axis=1).values}))
    R = pd.concat(out)
    R['group'] = R.region.map(groups)
    B = R.groupby(['week', 'group']).agg(est=('est', lambda s: s.sum() if s.notna().all() else np.nan),
                                         berths_obs=('berths_obs', 'sum'), berths_ins=('berths_ins', 'sum'),
                                         passes=('passes', 'sum')).reset_index()
    B['cover'] = B.berths_obs / B.berths_ins
    B['k'] = k
    return R, B
