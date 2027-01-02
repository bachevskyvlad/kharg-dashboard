#!/usr/bin/env python3
"""
NOT RUN, NOT PUBLISHED since 2 Jan 2027. A walk-forward audit found this storage -> TTF/JKM outlook does not beat
simple baselines (always up, momentum, seasonal) reliably: no edge in 2023-26, TTF result depends on roll handling.
Kept only to re-test it; do not put it back on a page without a new audit.

TTF and JKM outlook for the next 1-3 months from EU gas storage vs its 5-year norm.

Research basis: research/lng_price/REPORT.md (rounds 3-6). Of ~520 pre-registered price hypotheses, the one that held
up is: EU storage below its 5-year norm -> TTF and JKM higher over the next 1-3 months (out-of-sample 2021-2026: direction
right about 65% of the time; the right sign in most calendar years). This script recomputes everything from scratch on
every run, so the numbers on the page are always the current backtest, not a constant.

Feature: EU fill (%) minus the mean fill on the same date over the previous 5 years (at least 3 of them, nearest day within
3 days) -- the same rule the gas-storage page uses for "vs 5-year norm". GIE publishes gas day d at about 18:00 CET on d+1,
after the TTF close, so a reading is used from the close two business days after its gas day.
Prices: Yahoo continuous front months TTF=F (EUR/MWh) and JKM=F (USD/MMBtu), daily closes. Returns on contract-roll days
(last trading day and the two days after it) are set to zero, so the jump between two contracts is not counted as a move.
Outputs, per market and horizon (21, 42, 63 trading days = about 1, 2, 3 months):
  - similar past cases: days whose storage gap was within 5 pp of today's; share that ended higher, median change;
  - walk-forward check from 2021: the model refitted monthly on data before each date (embargo = horizon), share of
    days on which it called the direction right;
  - calendar years in which the relation had the expected sign.
Reads  site/data/gas_storage.json
Writes site/data/gas_price_outlook.json (left untouched if prices cannot be fetched)
No keys needed.
"""
import json, datetime as dt, sys
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
GAS_F = ROOT / "site/data/gas_storage.json"
OUT_F = ROOT / "site/data/gas_price_outlook.json"
MARKETS = {"ttf": ("TTF=F", "EUR/MWh", "TTF"), "jkm": ("JKM=F", "USD/MMBtu", "JKM")}
HORIZONS = {21: "1 month", 42: "2 months", 63: "3 months"}
NEAR_PP = 5.0            # "similar cases": storage gap within this many pp of today's
OOS_FROM = "2021-01-01"  # walk-forward check starts here
BUCKETS = [-100, -15, -10, -5, 0, 5, 10, 100]


# ------------------------------------------------------------------ storage gap vs the 5-year norm (page rule)
def storage_gap():
    eu = json.load(open(GAS_F))["countries"]["EU"]["data"]
    m = {r["date"]: r["full"] for r in eu if r.get("date") and r.get("full") is not None}
    D = dt.date.fromisoformat

    def near(s):
        d0 = D(s)
        for t in range(4):
            for sg in ([1] if t == 0 else [-1, 1]):
                k = (d0 + dt.timedelta(days=sg * t)).isoformat()
                if k in m:
                    return m[k]
        return None

    def years_ago(s, k):
        md = s[5:]
        if md == "02-29":
            md = "02-28"
        return f"{int(s[:4]) - k}-{md}"

    out = {}
    for s, full in m.items():
        v = [x for x in (near(years_ago(s, k)) for k in range(1, 6)) if x is not None]
        if len(v) >= 3:
            out[pd.Timestamp(s)] = full - sum(v) / len(v)
    return pd.Series(out).sort_index(), max(m)


# ------------------------------------------------------------------ prices with roll days removed
def roll_days(idx, asset):
    days = set()
    for y in range(idx[0].year, idx[-1].year + 2):
        for mo in range(1, 13):
            first = pd.Timestamp(y, mo, 1)
            if asset == "ttf":                      # ICE TTF: expires 2 business days before the delivery month
                ltd = first - pd.offsets.BDay(2)
            else:                                   # JKM: 15th of the month before delivery, or the business day before
                ltd = pd.Timestamp(y, mo, 15)
                if ltd.weekday() >= 5:
                    ltd = ltd - pd.offsets.BDay(1)
            for k in range(3):
                days.add((ltd + pd.offsets.BDay(k)).normalize())
    return days


def prices(asset):
    import yfinance as yf
    t, _, _ = MARKETS[asset]
    h = yf.Ticker(t).history(period="max", auto_adjust=False)
    if h is None or h.empty or "Close" not in h:
        raise RuntimeError(f"no data for {t}")
    c = h["Close"].copy()
    c.index = pd.to_datetime(c.index).tz_localize(None).normalize()
    c = c[c > 0].groupby(level=0).last()
    r = np.log(c).diff()
    rd = roll_days(c.index, asset)
    r[r.index.isin(rd)] = 0.0
    return c, r.fillna(0.0)


# ------------------------------------------------------------------ the analysis
def analyse(asset, gap):
    close, r = prices(asset)
    idx = close.index
    g = gap.copy()
    g.index = g.index + pd.offsets.BDay(2)                     # usable at the close two business days later
    x = g.groupby(level=0).last().reindex(idx, method="ffill", limit=5)
    cum = r.cumsum()
    res = {"price": round(float(close.iloc[-1]), 2), "price_date": idx[-1].date().isoformat(), "horizons": {}}
    x_now = float(gap.iloc[-1])
    for h, label in HORIZONS.items():
        y = cum.shift(-h) - cum                                # forward h-day log return
        j = pd.concat([x.rename("x"), y.rename("y")], axis=1).dropna()
        # similar past cases
        sim = j[(j.x - x_now).abs() <= NEAR_PP]
        up = float((sim.y > 0).mean()) if len(sim) else None
        med = float(np.expm1(sim.y.median())) if len(sim) else None
        # walk-forward: slope fitted on data that ended h days before each monthly refit
        pred = pd.Series(np.nan, index=j.index)
        pos = np.where(j.index >= pd.Timestamp(OOS_FROM))[0]
        for s0 in range(pos[0], len(j), 21) if len(pos) else []:
            tr = j.iloc[: max(0, s0 - h)]
            if len(tr) < 250:
                continue
            b = np.polyfit(tr.x.values, tr.y.values, 1)[0]
            pred.iloc[s0:s0 + 21] = b * (j.x.values[s0:s0 + 21] - tr.x.mean())
        k = pd.concat([pred.rename("p"), j.y], axis=1).dropna()
        k = k[k.p != 0]
        hit = float((np.sign(k.p) == np.sign(k.y)).mean()) if len(k) else None
        # calendar years with the expected (negative) relation
        yr = j.groupby(j.index.year).apply(lambda q: q.x.corr(q.y, method="spearman") if len(q) > 60 else np.nan).dropna()
        # buckets for the chart
        bk = []
        for lo, hi in zip(BUCKETS[:-1], BUCKETS[1:]):
            q = j[(j.x >= lo) & (j.x < hi)]
            bk.append({"lo": lo, "hi": hi, "n_days": int(len(q)),
                       "median_pct": round(float(np.expm1(q.y.median())) * 100, 1) if len(q) >= 40 else None,
                       "up_share": round(float((q.y > 0).mean()), 3) if len(q) >= 40 else None})
        res["horizons"][str(h)] = {
            "label": label,
            "similar_n_days": int(len(sim)),
            "similar_n_years": int(sim.index.year.nunique()) if len(sim) else 0,
            "similar_years": sorted(int(v) for v in sim.index.year.unique()) if len(sim) else [],
            "similar_up_share": None if up is None else round(up, 3),
            "similar_median_pct": None if med is None else round(med * 100, 1),
            "walkforward_hit": None if hit is None else round(hit, 3),
            "walkforward_days": int(len(k)),
            "years_expected_sign": int((yr < 0).sum()),
            "years_total": int(len(yr)),
            "sample_from": j.index[0].date().isoformat(),
            "buckets": bk,
        }
    return res


def call(h):
    """Direction label from similar past cases: Up / Down / No clear signal."""
    u = h.get("similar_up_share")
    if u is None or h.get("similar_n_days", 0) < 60:
        return "No clear signal"
    return "Up" if u >= 0.6 else "Down" if u <= 0.4 else "No clear signal"


def main():
    gap, storage_date = storage_gap()
    out = {"updated": dt.date.today().isoformat(), "storage_date": storage_date,
           "gap_pp": round(float(gap.iloc[-1]), 1), "near_pp": NEAR_PP, "oos_from": OOS_FROM,
           "method": "EU storage vs 5-year norm -> TTF/JKM front-month change over 21/42/63 trading days; roll days removed",
           "markets": {}}
    for a, (_, unit, name) in MARKETS.items():
        try:
            res = analyse(a, gap)
        except Exception as e:                                  # leave the previous file in place
            print(f"[!] {name}: {e}; {OUT_F.name} not updated", file=sys.stderr)
            return 0
        for h in res["horizons"].values():
            h["call"] = call(h)
        out["markets"][a] = {"name": name, "unit": unit, **res}
    OUT_F.write_text(json.dumps(out, separators=(",", ":")))
    t = out["markets"]["ttf"]["horizons"]["63"]
    print(f"gap {out['gap_pp']} pp on {storage_date}; TTF 3m: {t['call']}, up {t['similar_up_share']}, "
          f"median {t['similar_median_pct']}%, walk-forward hit {t['walkforward_hit']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
