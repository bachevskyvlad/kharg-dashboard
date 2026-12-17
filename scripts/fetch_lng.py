#!/usr/bin/env python3
"""
Europe LNG Monitor data -> site/data/lng.json

  1. ENTSOG Transparency Platform: daily LNG send-out (Physical Flow, entry) and
     technical capacity for every EU LNG terminal. Public, no key. From 2021.
  2. Eurostat nrg_ti_gasm: EU27 monthly LNG imports (G3200) by supplier. No key.
  3. EIA: US LNG exports by destination (dnav xls) and STEO table 5a forecast
     (LNG gross exports) to end-2027. Plain downloads, no key or registration.
  4. GIE ALSI unavailability: planned and unplanned terminal outages. No key.
  5. GIE ALSI LNG inventory and send-out (EU): only if secrets.GIE_KEY is
     accepted by ALSI. The key is read from the environment and never printed.

Each block is fetched on its own: if one source fails, its previous data in
lng.json is kept and the run goes on.
"""
import calendar, datetime as dt, io, json, os, re, sys, time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site/data/lng.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; lng-monitor/1.0)"}
TODAY = dt.date.today()
YDAY = TODAY - dt.timedelta(days=1)
S = lambda d: d.isoformat()
D = dt.date.fromisoformat

# ----------------------------------------------------------------- 1. ENTSOG
ENTSOG = "https://transparency.entsog.eu/api/v1/operationalData"
E_START = dt.date(2021, 1, 1)  # the API serves a rolling ~5 years only
# key: (name, country, terminal operator, [(TSO operatorKey, pointKey), ...])
# Only the TSO "entry" side is used (the terminal-side exit row mirrors it).
# Left out on purpose: Spain's virtual tank TVB (VTP-00043, equals the sum of the
# 7 Spanish terminals), the second reporter of Adriatic LNG (ITG, flagged double
# reporting), Fluxys Deutschland at Mukran (same flow as GASCADE, used only to
# fill a missing day), UK points, and the Dunkerque -> Belgium pipeline point.
TERMINALS = {
    "BE_ZEEBRUGGE": ("Zeebrugge", "BE", "Fluxys LNG", [("BE-TSO-0001", "LNG-00017")]),
    "DE_WILHELMSHAVEN": ("Wilhelmshaven", "DE", "Deutsche Energy Terminal",
                         [("DE-TSO-0009", "LNG-00066"), ("DE-TSO-0009", "LNG-00080"), ("DE-TSO-0009", "LNG-00083")]),
    "DE_BRUNSBUETTEL": ("Brunsbüttel", "DE", "Deutsche Energy Terminal", [("DE-TSO-0005", "LNG-00060")]),
    "DE_STADE": ("Stade", "DE", "Deutsche Energy Terminal", [("DE-TSO-0005", "LNG-00078")]),
    "DE_LUBMIN": ("Lubmin", "DE", "Deutsche ReGas", [("DE-TSO-0017", "LNG-00075")]),
    "DE_MUKRAN": ("Mukran (Baltic Energy Gate)", "DE", "Deutsche ReGas", [("DE-TSO-0001", "LNG-00079")]),
    "ES_BARCELONA": ("Barcelona", "ES", "Enagás", [("ES-TSO-0006", "LNG-00012")]),
    "ES_BILBAO": ("Bilbao", "ES", "BBG", [("ES-TSO-0006", "LNG-00013")]),
    "ES_MUSEL": ("El Musel", "ES", "Enagás", [("ES-TSO-0006", "LNG-00016")]),
    "ES_HUELVA": ("Huelva", "ES", "Enagás", [("ES-TSO-0006", "LNG-00018")]),
    "ES_MUGARDOS": ("Mugardos", "ES", "Reganosa", [("ES-TSO-0006", "LNG-00021")]),
    "ES_CARTAGENA": ("Cartagena", "ES", "Enagás", [("ES-TSO-0006", "LNG-00022")]),
    "ES_SAGUNTO": ("Sagunto", "ES", "Saggas", [("ES-TSO-0006", "LNG-00023")]),
    "FI_HAMINA": ("Hamina", "FI", "Hamina LNG", [("FI-TSO-0003", "LNG-00011")]),
    "FI_INKOO": ("Inkoo", "FI", "Gasgrid Finland", [("FI-TSO-0003", "LNG-00072")]),
    "FR_DUNKERQUE": ("Dunkerque", "FR", "Dunkerque LNG", [("FR-TSO-0003", "LNG-00003")]),
    "FR_MONTOIR": ("Montoir-de-Bretagne", "FR", "Elengy", [("FR-TSO-0003", "LNG-00024")]),
    "FR_FOS": ("Fos (Tonkin + Cavaou)", "FR", "Elengy, Fosmax LNG", [("FR-TSO-0003", "LNG-00029")]),
    "FR_LE_HAVRE": ("Le Havre", "FR", "TotalEnergies", [("FR-TSO-0003", "LNG-00071")]),
    "GR_REVITHOUSSA": ("Revithoussa", "GR", "DESFA", [("GR-TSO-0001", "LNG-00014")]),
    "GR_ALEXANDROUPOLIS": ("Alexandroupolis", "GR", "Gastrade", [("GR-TSO-0001", "LNG-00042")]),
    "HR_KRK": ("Krk", "HR", "LNG Hrvatska", [("HR-TSO-0001", "LNG-00032")]),
    "IT_LIVORNO": ("Livorno (OLT)", "IT", "OLT Offshore LNG Toscana", [("IT-TSO-0001", "LNG-00004")]),
    "IT_ADRIATIC": ("Adriatic LNG", "IT", "Adriatic LNG", [("IT-TSO-0001", "LNG-00015")]),
    "IT_PANIGAGLIA": ("Panigaglia", "IT", "GNL Italia", [("IT-TSO-0001", "LNG-00019")]),
    "IT_PIOMBINO": ("Piombino", "IT", "Snam FSRU Italia", [("IT-TSO-0001", "LNG-00069")]),
    "IT_RAVENNA": ("Ravenna", "IT", "Snam FSRU Italia", [("IT-TSO-0001", "LNG-00082")]),
    "LT_KLAIPEDA": ("Klaipėda", "LT", "KN Energies", [("LT-TSO-0001", "LNG-00030")]),
    "NL_GATE": ("Gate (Rotterdam)", "NL", "Gate terminal", [("NL-TSO-0001", "LNG-00027")]),
    "NL_EEMSHAVEN": ("Eemshaven", "NL", "EemsEnergyTerminal", [("NL-TSO-0001", "LNG-00068")]),
    "PL_SWINOUJSCIE": ("Świnoujście", "PL", "Polskie LNG", [("PL-TSO-0002", "LNG-00006")]),
    "PT_SINES": ("Sines", "PT", "REN Atlântico", [("PT-TSO-0001", "LNG-00026")]),
}
FALLBACK = {("DE-TSO-0018", "LNG-00079"): ("DE-TSO-0001", "LNG-00079")}  # Mukran, 2nd reporter
# ENTSOG publishes no technical capacity for these: GIE LNG Database (Aug 2026), hourly max x 24 x 11.5 kWh/m3
CAP_FALLBACK = {"FI_INKOO": 140.0}
# Grid operators keep publishing the two-FSRU capacity for Mukran (360 GWh/d, 720 in winter 2025/26), but only
# one FSRU has been in place since 11 Feb 2025. GIE ALSI notice of Deutsche ReGas, 30 Dec 2025 ("One of the FSRU
# available"): 205.3 GWh/d unavailable, 206.4 GWh/d available. Remove when the second FSRU arrives.
CAP_OVERRIDE = {"DE_MUKRAN": ("2025-02-11", 206.4)}


def override_caps(key, periods):
    """Replace the published capacity from the given day on."""
    if key not in CAP_OVERRIDE:
        return periods
    day, cap = CAP_OVERRIDE[key]
    return [[a, min(b, day), v] for a, b, v in periods if a < day] + [[day, "2100-01-01", cap]]


def entsog_get(params, tries=10):
    for i in range(tries):
        try:
            r = requests.get(ENTSOG, params=params, headers=UA, timeout=300)
            if r.status_code == 404:  # ENTSOG answers 404 when nothing matches
                return []
            if r.status_code in (429, 503):
                wait = int(r.headers.get("Retry-After") or 60)
                print(f"  ENTSOG {r.status_code}, waiting {wait}s"); time.sleep(wait); continue
            r.raise_for_status()
            return r.json().get("operationalData", [])
        except requests.RequestException as e:
            print(f"  ENTSOG {e.__class__.__name__}, retry"); time.sleep(20)
    raise RuntimeError("ENTSOG: giving up")


def entsog_range(indicator, a, b):
    pd = ",".join([f"{op}{pk}entry" for *_, s in TERMINALS.values() for op, pk in s] +
                  [f"{op}{pk}entry" for op, pk in FALLBACK])
    rows = []
    for y in range(a.year, b.year + 1):
        x, z = max(a, dt.date(y, 1, 1)), min(b, dt.date(y, 12, 31))
        t0 = time.time(); time.sleep(2)
        got = entsog_get({"indicator": indicator, "periodType": "day", "pointDirection": pd,
                          "from": S(x), "to": S(z), "timezone": "CET", "limit": -1})
        print(f"  {indicator} {y}: {len(got)} rows, {time.time()-t0:.0f}s")
        rows += got
    return rows


def fetch_entsog(old):
    """Daily send-out per terminal since 2021. Re-downloads this year (and last year
    until March, while operators still revise) and keeps the rest from lng.json."""
    refetch = dt.date(TODAY.year - (1 if TODAY.month < 3 else 0), 1, 1)
    prev = (old or {}).get("entsog")
    if not prev or D(prev["start"]) != E_START:
        refetch = E_START
    flows = entsog_range("Physical Flow", refetch, YDAY)
    caps = entsog_range("Firm Technical", dt.date(TODAY.year - 1, 1, 1), TODAY)

    series = {(op, pk): k for k, (*_, s) in TERMINALS.items() for op, pk in s}
    have = {(r["operatorKey"], r["pointKey"], r["periodFrom"][:10]) for r in flows if r.get("value") not in (None, "")}
    per = {k: {} for k in TERMINALS}
    for r in flows:
        fb = FALLBACK.get((r["operatorKey"], r["pointKey"]))
        if fb and r.get("value") not in (None, "") and fb + (r["periodFrom"][:10],) not in have:
            r = dict(r, operatorKey=fb[0], pointKey=fb[1])
        k = series.get((r["operatorKey"], r["pointKey"]))
        if k is None or r.get("value") in (None, ""):
            continue
        d = r["periodFrom"][:10]  # gas day (06:00 CET start)
        if d > S(YDAY):
            continue  # the running gas day is partial
        per[k][d] = per[k].get(d, 0.0) + r["value"] / 1e6  # kWh/d -> GWh/d

    n = (YDAY - E_START).days + 1
    idx = lambda d: (D(d) - E_START).days
    terms = {}
    for k, (name, cc, op, s) in TERMINALS.items():
        arr = [None] * n
        if prev and k in prev["terminals"] and refetch > E_START:  # keep older years
            for i, v in enumerate(prev["terminals"][k]["flow"][: idx(S(refetch))]):
                arr[i] = v
        for d, v in per[k].items():
            if E_START <= D(d) <= YDAY:
                arr[idx(d)] = round(v, 2)
        # capacity periods (last two years) and the value covering yesterday
        cp = {}
        for r in caps:
            if series.get((r["operatorKey"], r["pointKey"])) == k and r.get("value") not in (None, ""):
                key = (r["periodFrom"][:10], r["periodTo"][:10])
                cp[key] = cp.get(key, 0.0) + r["value"] / 1e6
        periods = override_caps(k, sorted([a, b, round(v, 1)] for (a, b), v in cp.items()))
        cur = sum(v for a, b, v in periods if a <= S(YDAY) < b) if periods else None
        if not cur and k in CAP_FALLBACK:
            cur = CAP_FALLBACK[k]
        if not any(v is not None for v in arr):
            continue
        terms[k] = {"name": name, "country": cc, "operator": op, "cap": round(cur, 1) if cur else None,
                    "cap_periods": periods, "flow": arr}

    # EU total: sum of terminals; gaps up to 7 days inside a terminal series are bridged
    # linearly for the total only, and stop at the last day every active terminal reported.
    eu = [0.0] * n
    est = set()
    for t in terms.values():
        f = t["flow"]
        known = [i for i, v in enumerate(f) if v is not None]
        for i in known:
            eu[i] += f[i]
        for a, b in zip(known, known[1:]):
            if 1 < b - a <= 8:
                for j in range(a + 1, b):
                    eu[j] += f[a] + (f[b] - f[a]) * (j - a) / (b - a); est.add(j)
    active = [t for t in terms.values() if any(v is not None for v in t["flow"][-14:])]
    complete = min(max(i for i, v in enumerate(t["flow"]) if v is not None) for t in active)
    out = {"source": "ENTSOG Transparency Platform, Physical Flow at LNG entry points, gas day (CET)",
           "unit": "GWh/d", "start": S(E_START), "last_day": S(YDAY),
           "complete_through": S(E_START + dt.timedelta(complete)),
           "terminals": terms, "eu": [round(v, 1) for v in eu[: complete + 1]],
           "eu_estimated": sorted(S(E_START + dt.timedelta(j)) for j in est if j <= complete)}
    return out


# ----------------------------------------------------------------- 2. Eurostat
def fetch_eurostat():
    P = ["US", "RU", "QA", "DZ", "NG", "NO", "TOTAL"]
    q = [("format", "JSON"), ("lang", "EN"), ("siec", "G3200"), ("unit", "MIO_M3"),
         ("sinceTimePeriod", "2021-01"), ("geo", "EU27_2020")] + [("partner", p) for p in P]
    r = requests.get("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nrg_ti_gasm",
                     params=q, headers=UA, timeout=120)
    r.raise_for_status()
    d = r.json()
    ids, size = d["id"], d["size"]
    cats = {k: sorted(d["dimension"][k]["category"]["index"], key=d["dimension"][k]["category"]["index"].get) for k in ids}
    strides = [1] * len(ids)
    for i in range(len(ids) - 2, -1, -1):
        strides[i] = strides[i + 1] * size[i + 1]
    pi, ti = ids.index("partner"), ids.index("time")
    val = lambda p, t: d.get("value", {}).get(str(cats["partner"].index(p) * strides[pi] + cats["time"].index(t) * strides[ti]))
    months = [t for t in cats["time"] if val("TOTAL", t) is not None]  # drop months the EU total isn't out for
    ser = {p: [round(val(p, t) / 1000, 3) if val(p, t) is not None else None for t in months] for p in P}
    split = [any(ser[p][i] is not None for p in P[:-1]) for i in range(len(months))]
    # months where Eurostat publishes the EU total but no split by supplier (e.g. 2024-03)
    ser["OTHER"] = [round(tot - sum((ser[p][i] or 0) for p in P[:-1]), 3) if split[i] else None for i, tot in enumerate(ser["TOTAL"])]
    ser["NOSPLIT"] = [None if split[i] else tot for i, tot in enumerate(ser["TOTAL"])]
    return {"source": "Eurostat nrg_ti_gasm, LNG (G3200), EU27 imports by partner", "unit": "bcm",
            "dataset_updated": d.get("updated"), "months": months, "series": ser}


# ----------------------------------------------------------------- 3. EIA
MMCF_PER_BCM = 35314.67
EU_C = ["Belgium", "Croatia", "Finland", "France", "Germany", "Greece", "Italy", "Lithuania", "Malta",
        "Netherlands", "Poland", "Portugal", "Spain"]
EUROPE_C = EU_C + ["United Kingdom", "Turkiye", "Turkey"]
ASIA_C = ["Bangladesh", "China", "India", "Indonesia", "Japan", "Malaysia", "Pakistan", "Philippines",
          "Singapore", "South Korea", "Korea, South", "Taiwan", "Thailand", "Vietnam"]


def fetch_eia():
    import xlrd
    raw = requests.get("https://www.eia.gov/dnav/ng/xls/NG_MOVE_EXPC_S1_M.xls", headers=UA, timeout=120).content
    book = xlrd.open_workbook(file_contents=raw)
    sh = book.sheet_by_name("Data 1")
    keys, names = sh.row_values(1), sh.row_values(2)
    tot_c = keys.index("N9133US2")
    rx = re.compile(r"(?:by Vessels?|by Truck|Re-Exports)\s+(?:to|from)\s+(.+?)\s*\((?:MMcf|Million Cubic Feet)\)", re.I)
    cols = {}
    for c, nm in enumerate(names):
        m = rx.search(nm or "")
        if m and "Liquefied" in nm:
            cols.setdefault(m.group(1).strip(), []).append(c)
    out = {"months": [], "total": [], "europe": [], "eu": [], "asia": [], "other": []}
    for r in range(3, sh.nrows):
        v = sh.row_values(r)
        if not isinstance(v[0], float) or v[tot_c] in ("", None):
            continue
        mth = xlrd.xldate_as_datetime(v[0], book.datemode).strftime("%Y-%m")
        if mth < "2019-01":
            continue
        by = {c: sum(v[i] for i in cs if isinstance(v[i], float)) for c, cs in cols.items()}
        tot = v[tot_c]
        g = lambda L: sum(by.get(c, 0) for c in L)
        b = lambda x: round(x / MMCF_PER_BCM, 3)
        out["months"].append(mth); out["total"].append(b(tot)); out["europe"].append(b(g(EUROPE_C)))
        out["eu"].append(b(g(EU_C))); out["asia"].append(b(g(ASIA_C))); out["other"].append(b(tot - g(EUROPE_C) - g(ASIA_C)))
    out["source"] = "EIA, U.S. Liquefied Natural Gas Exports by Country (monthly)"
    out["unit"] = "bcm"
    # STEO table 5a
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(requests.get("https://www.eia.gov/outlooks/steo/xls/STEO_m.xlsx",
                                                        headers=UA, timeout=180).content), read_only=True, data_only=True)
    meta = {str(r[0]).strip(" -"): r[3] for r in wb["Dates"].iter_rows(values_only=True) if r and r[0]}
    last_hist = int(meta["Last Historical Month"])
    rows = list(wb["5atab"].iter_rows(values_only=True))
    MON = {m: i for i, m in enumerate(calendar.month_abbr) if m}
    cm, year = {}, None
    for c, (y, m) in enumerate(zip(rows[2], rows[3])):
        if isinstance(y, (int, float)):
            year = int(y)
        if year and isinstance(m, str) and m in MON:
            cm[c] = (year, MON[m])
    sr = next(r for r in rows if r and r[0] == "NGEXPUS_LNG")
    st = {"months": [], "bcfd": [], "bcm": [], "forecast": [], "edition": str(rows[1][1]).strip(),
          "last_historical": f"{last_hist // 100}-{last_hist % 100:02d}"}
    for c, (y, m) in sorted(cm.items()):
        if sr[c] is None:
            continue
        st["months"].append(f"{y}-{m:02d}"); st["bcfd"].append(round(sr[c], 3))
        st["bcm"].append(round(sr[c] * calendar.monthrange(y, m)[1] / 35.31467, 3))
        st["forecast"].append(y * 100 + m > last_hist)
    out["steo"] = st
    return out


# ----------------------------------------------------------------- 4. ALSI outages (no key)
def fetch_outages():
    rows, page = [], 1
    while True:
        r = requests.get("https://alsi.gie.eu/api/unavailability", params={"size": 300, "page": page}, headers=UA, timeout=60)
        r.raise_for_status()
        d = r.json()
        rows += d.get("data") or []
        if page >= int(d.get("last_page") or 0):
            break
        page += 1
    lo, hi = TODAY - dt.timedelta(days=30), TODAY + dt.timedelta(days=90)
    ev = []
    for x in rows:
        try:
            cap = float(x.get("capacity") or 0)
            a, b = D(x["start"][:10]), D((x.get("end") or x["start"])[:10])
        except (ValueError, TypeError):
            continue
        if cap <= 0 or b < lo or a > hi:
            continue
        ev.append({"facility": x["facility"]["name"], "country": x["country"]["code"], "start": x["start"][:16],
                   "end": (x.get("end") or "")[:16], "lost": round(cap, 1), "type": x.get("type"),
                   "end_flag": x.get("end_flag"), "published": x.get("published"),
                   "note": re.sub(r"\s+", " ", (x.get("description") or "")).strip()[:240]})
    # one notice is often republished: keep the latest version of each facility + start
    best = {}
    for e in sorted(ev, key=lambda e: e["published"] or ""):
        best[(e["facility"], e["start"][:10], e["type"])] = e
    ev = sorted(best.values(), key=lambda e: e["start"])
    days = [TODAY + dt.timedelta(i) for i in range(-30, 91)]  # last 30 days and next 90
    lost = {"dates": [S(d) for d in days], "today": S(TODAY), "planned": [], "unplanned": []}
    for d in days:
        for t in ("Planned", "Unplanned"):
            lost[t.lower()].append(round(sum(e["lost"] for e in ev if e["type"] == t and e["start"][:10] <= S(d) <= (e["end"][:10] or S(d))), 1))
    return {"source": "GIE ALSI unavailability (REMIT notices of LNG terminals)", "unit": "GWh/d of send-out capacity",
            "events": ev, "lost": lost}


# ----------------------------------------------------------------- 5. ALSI inventory (key)
def fetch_alsi_inventory():
    key = os.environ.get("GIE_KEY")
    if not key:
        return {"available": False, "reason": "no GIE_KEY in this run"}
    rows, page = [], 1
    while True:
        r = requests.get("https://alsi.gie.eu/api", params={"type": "eu", "from": "2021-01-01", "to": S(TODAY), "size": 300, "page": page},
                         headers={**UA, "x-key": key}, timeout=60)
        d = r.json()
        if d.get("error") or r.status_code != 200:
            return {"available": False, "reason": f"ALSI refused the key: HTTP {r.status_code}, {d.get('message') or d.get('error')}"}
        rows += d.get("data") or []
        if page >= int(d.get("last_page") or 0):
            break
        page += 1
    num = lambda v: float(v) if v not in (None, "", "-") else None
    rows = sorted((x for x in rows if x.get("gasDayStart")), key=lambda x: x["gasDayStart"])
    out = {"available": True, "source": "GIE ALSI, EU aggregate", "dates": [], "inventory_gwh": [], "sendout": [], "dtmi_gwh": [], "dtrs": []}
    for x in rows:
        inv = x.get("inventory") or {}
        dtmi = x.get("dtmi") or {}
        out["dates"].append(x["gasDayStart"]); out["inventory_gwh"].append(num(inv.get("gwh")))
        out["sendout"].append(num(x.get("sendOut"))); out["dtmi_gwh"].append(num(dtmi.get("gwh"))); out["dtrs"].append(num(x.get("dtrs")))
    return out


# ----------------------------------------------------------------- main
def main():
    old = json.load(open(OUT)) if OUT.exists() else {}
    out = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")}
    for name, fn in (("entsog", lambda: fetch_entsog(old)), ("eurostat", fetch_eurostat), ("eia", fetch_eia),
                     ("outages", fetch_outages), ("alsi", fetch_alsi_inventory)):
        t0 = time.time()
        try:
            out[name] = fn()
            print(f"{name}: ok, {time.time()-t0:.0f}s")
        except Exception as e:
            print(f"{name}: FAILED ({e.__class__.__name__}: {str(e)[:200]}), keeping previous data")
            if name in old:
                out[name] = old[name]
    if "entsog" not in out:
        sys.exit("ENTSOG data missing, not writing lng.json")
    json.dump(out, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size/1e6:.2f} MB)")
    checks(out)


def checks(out):
    """Print the spec's check numbers."""
    e = out["entsog"]; st = D(e["start"])
    def tsum(keys, a, b):
        return sum(v for k in keys for i, v in enumerate(e["terminals"][k]["flow"]) if v is not None and a <= st + dt.timedelta(i) <= b) / 1000
    de = [k for k, t in e["terminals"].items() if t["country"] == "DE"]
    a, b = tsum(de, dt.date(2026, 6, 1), dt.date(2026, 11, 30)), tsum(de, dt.date(2025, 6, 1), dt.date(2025, 11, 30))
    print(f"CHECK Germany Jun-Nov 2026 {a:.1f} TWh vs 2025 {b:.1f} TWh: {100*(a/b-1):+.1f}%")
    eu = {S(st + dt.timedelta(i)): v for i, v in enumerate(e["eu"])}
    x = sum(eu.get(S(dt.date(2026, 12, d)), 0) for d in range(1, 12)); y = sum(eu.get(S(dt.date(2025, 12, d)), 0) for d in range(1, 12))
    print(f"CHECK EU 1-11 Dec 2026 {x/1000:.1f} TWh vs 2025 {y/1000:.1f} TWh: {100*(x/y-1):+.1f}%")
    if "eurostat" in out:
        es = out["eurostat"]
        if "2026-09" in es["months"]:
            i = es["months"].index("2026-09")
            print(f"CHECK Eurostat Sep 2026: US {es['series']['US'][i]} of {es['series']['TOTAL'][i]} bcm")
    al = out.get("alsi") or {}
    print("ALSI inventory:", "available" if al.get("available") else al.get("reason"))
    if al.get("available"):
        so = dict(zip(al["dates"], al["sendout"]))
        x = sum(so.get(S(dt.date(2026, 12, d))) or 0 for d in range(1, 12)); y = sum(so.get(S(dt.date(2025, 12, d))) or 0 for d in range(1, 12))
        if y:
            print(f"CHECK ALSI EU send-out 1-11 Dec 2026 vs 2025: {100*(x/y-1):+.1f}%")


if __name__ == "__main__":
    main()
