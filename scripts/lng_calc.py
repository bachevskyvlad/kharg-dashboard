#!/usr/bin/env python3
"""
Data for the LNG cargo calculator page (/lng/calculator): one small JSON with today's inputs.

The page itself does the arithmetic in the browser (netbacks Europe vs Asia for a US Gulf cargo, switching levels,
how many LNG cargoes Europe needs to refill storage), so a visitor can change the freight rate and the other
assumptions. This script only collects the measured inputs; it invents nothing:

  prices   Yahoo Finance daily closes of front-month futures: TTF=F (EUR/MWh), JKM=F, NG=F (Henry Hub), BZ=F (Brent),
           and EURUSD=X to put TTF in USD/MMBtu (1 MWh = 3.41214 MMBtu). A ticker that cannot be fetched keeps its
           previous value and date from the last file; with no previous value it is null and the page shows a dash.
  spread   JKM minus TTF in USD/MMBtu, daily, last 400 days (dates where both closed).
  history  daily closes of TTF (in USD/MMBtu), JKM and Henry Hub for the last 2 years, for the price chart on /lng;
           a day a market did not close is null. Kept from the last file when a ticker cannot be fetched.
  coal     World Bank Pink Sheet monthly thermal coal, South Africa (Richards Bay) and Australia (Newcastle), USD/t,
           from site/data/lng_world.json (written by scripts/fetch_lng_world.py).
  japan    World Bank monthly LNG import price in Japan (mostly oil-linked contracts), same file.
  storage  EU aggregate from site/data/gas_storage.json (GIE AGSI+): fill, TWh, the 5-year norm for the same day
           (the gas-storage page rule), the gap a year earlier, the daily series of this gas year from 1 April, with its
           norm and last year also 60 days ahead (chart on /lng), the 7-day net withdrawal, and from the last five seasons the average fall from
           today's date to 1 April and the average injection from 1 April (or today, in summer) to 1 November.
  flows    satellite Europe-vs-Asia share of LNG arrivals (site/data/lng_allocation.json) and LNG-carrier-size ships
           waiting off EU terminals (site/data/lng_queue.json), both by OilRadar.
  signal   the tested storage -> TTF relation from site/data/gas_price_outlook.json (scripts/gas_price_outlook.py).

Writes site/data/lng_calc.json. No keys needed.
"""
import json, math, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "site/data"
OUT = D / "lng_calc.json"
MMBTU_PER_MWH = 3.41214
TICKERS = {"ttf_eur_mwh": "TTF=F", "jkm": "JKM=F", "hh": "NG=F", "brent": "BZ=F", "eurusd": "EURUSD=X"}
SPREAD_DAYS = 400
HISTORY_DAYS = 730


def load(name):
    p = D / name
    return json.load(open(p)) if p.exists() else None


def r2(x, n=2):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), n)


# ------------------------------------------------------------------ prices
def closes(ticker):
    import yfinance as yf
    import pandas as pd
    h = yf.Ticker(ticker).history(period="2y", auto_adjust=False)
    if h is None or h.empty or "Close" not in h:
        raise RuntimeError(f"no data for {ticker}")
    c = h["Close"].copy()
    c.index = pd.to_datetime(c.index).tz_localize(None).normalize()
    return c[c > 0].groupby(level=0).last()


def prices(prev):
    import pandas as pd
    pp = (prev or {}).get("prices", {})
    out, series = {}, {}
    history = (prev or {}).get("history")
    for k, t in TICKERS.items():
        try:
            c = closes(t)
            series[k] = c
            out[k] = {"v": r2(c.iloc[-1], 4 if k == "eurusd" else 2), "date": c.index[-1].date().isoformat(), "ticker": t}
        except Exception as e:  # keep yesterday's value with its own date; the page shows the date
            print(f"  {t}: {e}")
            out[k] = pp.get(k) or {"v": None, "date": None, "ticker": t}
    ttf = out["ttf_eur_mwh"]["v"]
    fx = out["eurusd"]["v"]
    out["ttf"] = {"v": r2(ttf * fx / MMBTU_PER_MWH) if ttf and fx else None,
                  "date": out["ttf_eur_mwh"]["date"], "ticker": "TTF=F x EURUSD=X"}
    spread = (prev or {}).get("spread")
    if all(k in series for k in ("ttf_eur_mwh", "jkm", "eurusd")):
        fxs = series["eurusd"].reindex(series["ttf_eur_mwh"].index, method="ffill")
        ttf_usd = series["ttf_eur_mwh"] * fxs / MMBTU_PER_MWH
        j = pd.concat([series["jkm"].rename("jkm"), ttf_usd.rename("ttf")], axis=1, join="inner").dropna()
        j = j[j.index >= j.index[-1] - pd.Timedelta(days=SPREAD_DAYS)]
        spread = {"dates": [d.date().isoformat() for d in j.index], "jkm_ttf": [r2(v) for v in (j.jkm - j.ttf)]}
        if "hh" in series:
            h = pd.concat([ttf_usd.rename("ttf"), series["jkm"].rename("jkm"), series["hh"].rename("hh")], axis=1, join="outer")
            h = h[h.index >= h.index[-1] - pd.Timedelta(days=HISTORY_DAYS)].dropna(how="all")
            history = {"dates": [d.date().isoformat() for d in h.index],
                       **{k: [r2(v) for v in h[k]] for k in ("ttf", "jkm", "hh")},
                       "unit": "USD/MMBtu", "source": "Yahoo Finance front-month futures: TTF=F x EURUSD=X, JKM=F, NG=F"}
    return out, spread, history


# ------------------------------------------------------------------ World Bank coal and Japan LNG
def world_bank():
    w = load("lng_world.json") or {}
    P = w.get("prices", {})
    last = lambda s: (max(s), s[max(s)]) if s else (None, None)
    coal = P.get("coal", {})
    m_sa, sa = last(coal.get("sa", {}))
    m_au, au = last(coal.get("au", {}))
    m_jp, jp = last(P.get("japan", {}))
    return ({"sa_usd_t": sa, "sa_month": m_sa, "au_usd_t": au, "au_month": m_au,
             "source": "World Bank Pink Sheet, monthly average"},
            {"v": jp, "month": m_jp, "source": "World Bank Pink Sheet, LNG import price in Japan, monthly average"})


# ------------------------------------------------------------------ EU storage
def storage():
    g = load("gas_storage.json")
    rows = [r for r in g["countries"]["EU"]["data"] if r.get("date") and r.get("full") is not None]
    m = {r["date"]: r for r in rows}
    last = max(m)
    today = dt.date.fromisoformat(last)
    cur = m[last]

    def near(d, key):
        for t in range(4):
            for sg in ([1] if t == 0 else [-1, 1]):
                k = (d + dt.timedelta(days=sg * t)).isoformat()
                if k in m and m[k].get(key) is not None:
                    return m[k][key]
        return None

    def back(d, k):
        return d.replace(year=d.year - k, day=28) if (d.month, d.day) == (2, 29) else d.replace(year=d.year - k)

    norm = [x for x in (near(back(today, k), "full") for k in range(1, 6)) if x is not None]
    cap = cur["gasInStorage"] / cur["full"] * 100
    nov1 = dt.date(today.year, 11, 1)
    if today > nov1:
        nov1 = dt.date(today.year + 1, 11, 1)
    apr1 = dt.date(nov1.year, 4, 1)
    start = max(today, apr1)                       # injection is counted from 1 April, or from today in summer
    hist = []
    for k in range(1, 6):
        a, b, c = near(back(today, k), "gasInStorage"), near(back(start, k), "gasInStorage"), near(back(nov1, k), "gasInStorage")
        if None in (a, b, c):
            continue
        hist.append({"year": back(nov1, k).year, "fall_twh": r2(a - b, 1), "injection_twh": r2(c - b, 1)})
    last7 = sorted(m)[-7:]
    netw = sum((m[d].get("withdrawal") or 0) - (m[d].get("injection") or 0) for d in last7) / len(last7)  # GWh/d
    # this gas year from 1 April, day by day, with the 5-year norm and last year (for the storage chart on /lng)
    def norm_at(d):
        xs = [x for x in (near(back(d, k), "full") for k in range(1, 6)) if x is not None]
        return r2(sum(xs) / len(xs)) if len(xs) >= 3 else None
    s0 = dt.date(today.year if today.month >= 4 else today.year - 1, 4, 1)
    days = [s0 + dt.timedelta(days=i) for i in range((today - s0).days + 61)]   # 60 days past today: the norm ahead, under the storage forecast
    ly = back(today, 1)
    ly_full, ly_norm = near(ly, "full"), norm_at(ly)
    series = {"dates": [d.isoformat() for d in days],
              "full": [r2(m[d.isoformat()]["full"]) if d.isoformat() in m and d <= today else None for d in days],
              "norm": [norm_at(d) for d in days],
              "last_year": [r2(near(back(d, 1), "full")) for d in days]}
    return {
        "date": last, "full": r2(cur["full"]), "twh": r2(cur["gasInStorage"], 1), "cap_twh": r2(cap, 0),
        "gap_last_year": r2(ly_full - ly_norm) if ly_full is not None and ly_norm is not None else None,
        "series": series,
        "norm": r2(sum(norm) / len(norm)) if len(norm) >= 3 else None, "norm_years": len(norm),
        "net_withdrawal_gwh_d": r2(netw, 0),
        # each past season: fall from today's date to `start`, then injection from `start` to 1 November
        "season": {"start": start.isoformat(), "end": nov1.isoformat(), "days_to_start": (start - today).days, "years": hist},
        "source": "GIE AGSI+, EU aggregate",
    }


# ------------------------------------------------------------------ satellites and the tested signal
def flows():
    a = (load("lng_allocation.json") or {})
    q = (load("lng_queue.json") or {})
    w = a.get("weekly", {})
    la, lq = a.get("latest", {}), q.get("latest", {})
    return {"alloc_week": la.get("week"), "europe_vs_asia": la.get("europe_vs_asia"), "change_13w": la.get("change_13w"),
            "alloc_weeks": (w.get("weeks") or [])[-26:], "alloc_series": (w.get("europe_vs_asia") or [])[-26:],
            "queue_date": lq.get("date"), "queue_eu": lq.get("eu"), "queue_norm": lq.get("eu_norm")}


def signal():
    o = load("gas_price_outlook.json") or {}
    h = (((o.get("markets") or {}).get("ttf") or {}).get("horizons") or {}).get("21") or {}
    if not h:
        return None
    return {"storage_date": o.get("storage_date"), "gap_pp": o.get("gap_pp"), "near_pp": o.get("near_pp"),
            "up_share": h.get("similar_up_share"), "median_pct": h.get("similar_median_pct"),
            "years": h.get("similar_years"), "n_days": h.get("similar_n_days"),
            "walkforward_hit": h.get("walkforward_hit"), "oos_from": o.get("oos_from")}


def main():
    prev = load("lng_calc.json")
    p, spread, history = prices(prev)
    coal, japan = world_bank()
    out = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
           "prices": p, "spread": spread, "history": history, "coal": coal, "japan_lng": japan,
           "storage": storage(), "flows": flows(), "signal": signal(),
           "sources": "Yahoo Finance front-month futures (TTF=F, JKM=F, NG=F, BZ=F, EURUSD=X); World Bank Pink Sheet; "
                      "GIE AGSI+; OilRadar satellite counts (Copernicus Sentinel-1 via Microsoft Planetary Computer)"}
    OUT.write_text(json.dumps(out, separators=(",", ":")))
    s = out["storage"]
    print(f"lng_calc: TTF ${p['ttf']['v']} JKM ${p['jkm']['v']} HH ${p['hh']['v']} Brent ${p['brent']['v']} | "
          f"coal SA ${coal['sa_usd_t']}/t {coal['sa_month']} | storage {s['full']}% vs norm {s['norm']}% | "
          f"spread days {len((spread or {}).get('dates', []))} | history days {len((history or {}).get('dates', []))}")


if __name__ == "__main__":
    main()
