#!/usr/bin/env python3
"""
EU gas storage winter forecast, weather-driven.

For each storage country (DE IT FR NL AT PL HU ES, plus "rest of EU" = EU total
minus those eight) a daily regression of net withdrawal (GWh/d) on heating
degree days, weekend, Christmas week and storage fill, fitted on winters
(1 Nov – 31 Mar) since 2022/23. The current pace (last 7 days' residual, which
carries LNG inflows, prices, behaviour) is added and fades out over ~45 days.

Weather: observed to yesterday, Open-Meteo forecast for 16 days, then each of the
15 past winters 2010/11–2024/25 as a scenario. Range = scenario 10–90% widened by
the model's own error (0.11 pp per day of horizon). Horizon is 60 days (or to 31 March if sooner).

Test (audit of 2 Jan 2027, walk-forward): starts on the 1st and 15th of Nov–Feb, Dec 2023 – Nov 2026; at each start
the model is fitted only on data before it, scenarios are only earlier winters, and no weather forecast is used
(the real forecast has 16 days of it, so it should do a little better). Average miss 2.4 pp at 30 days (24 starts,
21 inside the range) and 3.8 pp at 60 days (16 starts, 16 inside). The 5-year average path for the same days missed
by 2.5 and 5.0 pp: at 30 days the model is about as good as the norm, at 60 days better. Caveats: three winters,
overlapping starts, and the design was chosen on these winters. The earlier figures (37 of 39, 2.4/4.4 pp) left out
only the test winter, so later winters were in the fit; they are replaced.

Reads  site/data/gas_storage.json, data/gas_weather.json
Writes site/data/gas_forecast.json, data/gas_weather.json (weather appended)
No keys needed.
"""
import json, math, datetime as dt, sys
from pathlib import Path
import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[1]
GAS_F = ROOT / "site/data/gas_storage.json"
WX_F = ROOT / "data/gas_weather.json"
OUT_F = ROOT / "site/data/gas_forecast.json"

C8 = ["DE", "IT", "FR", "NL", "AT", "PL", "HU", "ES"]
ALL = C8 + ["REST"]
FIT_FROM = 2022            # first winter (Nov) in the fit
SCEN_YEARS = range(2010, 2025)  # weather scenarios: winters 2010/11 .. 2024/25
BIAS_DAYS, BIAS_TAU, SIGMA_PER_DAY = 7, 45.0, 0.11
HDD_BASE = 16.0

S = lambda d: d.isoformat()
D = dt.date.fromisoformat


def doy(d):  # month*31+day, capped; same key as the seed file
    return min(d.month * 31 + d.day, 12 * 31 + 30)


# ---------------------------------------------------------------- weather
def load_weather():
    wx = json.load(open(WX_F))
    start = D(wx["start"])
    T = {c: {S(start + dt.timedelta(i)): v for i, v in enumerate(wx["T"][c]) if v is not None} for c in ALL}
    return wx, T


def station_blend(wx, per_station):
    """per_station: {name: {date: temp}} -> {country: {date: temp}} via anomalies vs station climate."""
    out = {c: {} for c in ALL}
    st = wx["stations"]
    dates = sorted({d for v in per_station.values() for d in v})
    for c in ALL:
        names = [n for n in st if st[n]["c"] == c]
        W = sum(st[n]["w"] for n in names)
        for d in dates:
            k = doy(D(d)) - 32
            have = [(per_station[n][d] - st[n]["off"] - st[n]["clim"][k], st[n]["w"])
                    for n in names if n in per_station and per_station[n].get(d) is not None and st[n]["clim"][k] is not None]
            if not have or sum(w for _, w in have) < 0.25 * W:
                continue
            anom = sum(a * w for a, w in have) / sum(w for _, w in have)
            clim = sum(st[n]["clim"][k] * st[n]["w"] for n in names if st[n]["clim"][k] is not None) / W
            out[c][d] = clim + anom
    return out


def fetch_open_meteo(wx, today):
    st = wx["stations"]
    names = list(st)
    params = {
        "latitude": ",".join(str(st[n]["lat"]) for n in names),
        "longitude": ",".join(str(st[n]["lon"]) for n in names),
        "daily": "temperature_2m_mean", "past_days": 31, "forecast_days": 16, "timezone": "GMT",
    }
    for attempt in range(3):
        try:
            r = requests.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=90,
                             headers={"User-Agent": "gas-storage-forecast"})
            r.raise_for_status()
            js = r.json()
            js = js if isinstance(js, list) else [js]
            return {n: dict(zip(x["daily"]["time"], x["daily"]["temperature_2m_mean"])) for n, x in zip(names, js)}
        except Exception as e:  # keep going on climate only
            print(f"  open-meteo attempt {attempt+1}: {e}")
    return None


def climate(wx):
    st = wx["stations"]
    out = {}
    for c in ALL:
        names = [n for n in st if st[n]["c"] == c]
        W = sum(st[n]["w"] for n in names)
        out[c] = [sum(st[n]["clim"][k] * st[n]["w"] for n in names if st[n]["clim"][k] is not None) / W
                  for k in range(len(st[names[0]]["clim"]))]
    return out


# ---------------------------------------------------------------- model
def main():
    today = dt.date.today()
    yday = today - dt.timedelta(1)
    wx, T = load_weather()
    CLIM = climate(wx)
    FC = {c: {} for c in ALL}
    om = fetch_open_meteo(wx, today)
    if om:
        blended = station_blend(wx, om)
        for c in ALL:
            for d, v in blended[c].items():
                (T if d <= S(yday) else FC)[c][d] = v
        # persist observed weather
        start = D(wx["start"])
        n = (yday - start).days + 1
        wx["T"] = {c: [round(T[c][S(start + dt.timedelta(i))], 2) if S(start + dt.timedelta(i)) in T[c] else None
                       for i in range(n)] for c in ALL}
        wx["end"] = S(yday)
        json.dump(wx, open(WX_F, "w"), separators=(",", ":"))
    obs_through = max(T["DE"])
    fc_through = max(FC["DE"]) if FC["DE"] else None

    def temp(c, d):
        s = S(d)
        if s in T[c]:
            return T[c][s]
        if s in FC[c]:
            return FC[c][s]
        return CLIM[c][doy(d) - 32]

    def hdd(c, d):
        v = [temp(c, d - dt.timedelta(k)) for k in range(3)]
        return max(0.0, HDD_BASE - (0.5 * v[0] + 0.3 * v[1] + 0.2 * v[2]))

    gas = json.load(open(GAS_F))["countries"]
    SR = {c: {r["date"]: r for r in gas[c]["data"]} for c in C8 + ["EU"]}
    last = max(SR["EU"])
    as_of = D(last)

    def net(r):
        if r is None or r.get("withdrawal") is None or r.get("injection") is None:
            return None
        return r["withdrawal"] - r["injection"]

    NET = {c: {d: net(r) for d, r in SR[c].items()} for c in C8 + ["EU"]}
    GV = {c: {d: r["gasInStorage"] for d, r in SR[c].items() if r.get("gasInStorage") is not None} for c in C8 + ["EU"]}
    NET["REST"] = {d: NET["EU"][d] - sum(NET[c][d] for c in C8) for d in NET["EU"]
                   if NET["EU"][d] is not None and all(NET[c].get(d) is not None for c in C8)}
    GV["REST"] = {d: GV["EU"][d] - sum(GV[c][d] for c in C8) for d in GV["EU"] if all(d in GV[c] for c in C8)}
    CAP = {}
    for c in C8 + ["EU"]:
        r = SR[c][last]
        CAP[c] = r["gasInStorage"] / (r["full"] / 100)
    CAP["REST"] = CAP["EU"] - sum(CAP[c] for c in C8)
    FILL = {c: {d: GV[c][d] / CAP[c] for d in GV[c]} for c in ALL}
    WMAX = {c: float(np.percentile([v for d, v in NET[c].items() if v is not None and d >= "2021-01-01"], 99.5)) for c in ALL}

    def feats(c, d, fill, h=None):
        h = hdd(c, d) if h is None else h
        hol = 1.0 if (d.month == 12 and d.day >= 24) or (d.month == 1 and d.day <= 1) else 0.0
        return [1.0, h, 1.0 if d.weekday() >= 5 else 0.0, hol, fill, h * fill]

    def fit(c):
        X, Y = [], []
        for y0 in range(FIT_FROM, as_of.year + 1):
            d = dt.date(y0, 11, 1)
            while d <= dt.date(y0 + 1, 3, 31) and d <= as_of:
                n = NET[c].get(S(d))
                f0 = FILL[c].get(S(d - dt.timedelta(1)))
                if n is not None and f0 is not None:
                    X.append(feats(c, d, f0)); Y.append(n)
                d += dt.timedelta(1)
        X, Y = np.array(X), np.array(Y)
        b = np.linalg.lstsq(X, Y, rcond=None)[0]
        return b, len(Y), float(np.sqrt(np.mean((Y - X @ b) ** 2)))

    in_season = as_of.month in (11, 12, 1, 2, 3)
    out = {"updated": S(today), "as_of": last, "active": in_season,
           "weather": {"observed_through": obs_through, "forecast_through": fc_through,
                       "scenarios": f"winters {SCEN_YEARS[0]}/{str(SCEN_YEARS[0]+1)[2:]}–{SCEN_YEARS[-1]}/{str(SCEN_YEARS[-1]+1)[2:]}",
                       "source": "Open-Meteo forecast; NOAA GHCN-Daily and Meteostat history"},
           "model": {"fit_winters_from": f"{FIT_FROM}/{str(FIT_FROM+1)[2:]}",
                     # walk-forward test, audit of 2 Jan 2027 (see the docstring)
                     "test": {"method": "walk-forward: fitted only on data before each start, earlier winters as weather, no weather forecast",
                              "starts": 24, "winters": "2023/24–2026/27", "mae_pp": {"30": 2.4, "60": 3.8},
                              "inside": {"30": [21, 24], "60": [16, 16]}, "norm5_mae_pp": {"30": 2.5, "60": 5.0},
                              "inside_range": "37 of 40"}}}
    if not in_season:
        json.dump(out, open(OUT_F, "w"), separators=(",", ":"))
        print("forecast: off season, nothing to project")
        return

    end = dt.date(as_of.year + (1 if as_of.month >= 11 else 0), 3, 31)
    H = min(60, (end - as_of).days)  # 30 and 60 days were tested; past 60 days the range gets too wide to use
    season_y0 = as_of.year if as_of.month >= 11 else as_of.year - 1
    dates = [as_of + dt.timedelta(i + 1) for i in range(H)]

    def scen_hdd(c, wy):
        p = []
        for d in dates:
            if S(d) in T[c] or S(d) in FC[c]:
                p.append(hdd(c, d)); continue
            dd = d.replace(year=d.year - season_y0 + wy, day=min(d.day, 28) if d.month == 2 else d.day)
            p.append(hdd(c, dd))
        return p

    ens = np.zeros((len(SCEN_YEARS), H))
    per_c = {}
    for c in ALL:
        b, n_fit, rmse = fit(c)
        res = []
        for k in range(BIAS_DAYS):
            d = as_of - dt.timedelta(k)
            nv, f0 = NET[c].get(S(d)), FILL[c].get(S(d - dt.timedelta(1)))
            if nv is not None and f0 is not None:
                res.append(nv - float(np.dot(b, feats(c, d, f0))))
        bias = float(np.mean(res)) if res else 0.0
        g0 = GV[c][last]
        paths = np.zeros((len(SCEN_YEARS), H))
        for j, wy in enumerate(SCEN_YEARS):
            hp = scen_hdd(c, wy)
            g = g0
            for i, d in enumerate(dates):
                n = float(np.dot(b, feats(c, d, g / CAP[c], hp[i]))) + bias * math.exp(-i / BIAS_TAU)
                n = min(n, WMAX[c] * min(1.0, (g / CAP[c] + 0.05) / 0.45))
                g = max(0.0, g - n / 1000.0)
                paths[j, i] = g
        ens += paths
        per_c[c] = {"paths": paths, "n_fit": n_fit, "rmse": rmse, "bias": bias, "per_hdd": float(b[1])}
        print(f"  {c:4s} fit n={n_fit} rmse={rmse:.0f} GWh/d  pace adj={bias:+.0f} GWh/d")

    def band(paths, cap, i):
        v = paths[:, i] / cap * 100
        med = float(np.median(v)); lo, hi = np.percentile(v, [10, 90])
        s = 1.28 * SIGMA_PER_DAY * (i + 1)
        return round(med, 2), round(med - math.hypot(med - lo, s), 2), round(min(100.0, med + math.hypot(hi - med, s)), 2)

    eu = {"dates": [S(d) for d in dates], "median": [], "lo": [], "hi": []}
    for i in range(H):
        m, lo, hi = band(ens, CAP["EU"], i)
        eu["median"].append(m); eu["lo"].append(max(0.0, lo)); eu["hi"].append(hi)
    pts = {}
    for lbl, h in (("30", 30), ("60", 60)):
        if h <= H:
            i = h - 1
            pts[lbl] = {"date": eu["dates"][i], "median": eu["median"][i], "lo": eu["lo"][i], "hi": eu["hi"][i]}
    endv = ens[:, -1] / CAP["EU"] * 100
    eu["points"] = pts
    eu["coldest"] = {"winter": f"{SCEN_YEARS[int(np.argmin(endv))]}/{str(SCEN_YEARS[int(np.argmin(endv))]+1)[2:]}", "end": round(float(endv.min()), 2)}
    eu["warmest"] = {"winter": f"{SCEN_YEARS[int(np.argmax(endv))]}/{str(SCEN_YEARS[int(np.argmax(endv))]+1)[2:]}", "end": round(float(endv.max()), 2)}
    eu["cap_twh"] = round(CAP["EU"], 1)
    out["eu"] = eu
    out["countries"] = {}
    for c in C8:
        m, lo, hi = band(per_c[c]["paths"], CAP[c], H - 1)
        out["countries"][c] = {"h": {"date": S(dates[-1]), "median": m, "lo": max(0.0, lo), "hi": hi},
                               "pace_adj_gwh_d": round(per_c[c]["bias"]), "per_hdd_gwh_d": round(per_c[c]["per_hdd"], 1)}
    json.dump(out, open(OUT_F, "w"), separators=(",", ":"))
    p = pts
    print(f"forecast from {last}: " + ", ".join(f"+{k}d {v['date']} {v['median']}% ({v['lo']}–{v['hi']})" for k, v in p.items()))


if __name__ == "__main__":
    main()
