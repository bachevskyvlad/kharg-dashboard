#!/usr/bin/env python3
"""
LNG suppliers and Asia data -> site/data/lng_world.json

  1. EIA: US LNG exports by country of destination. No key. Public domain.
  2. PPAC (India): monthly LNG imports. No key. Reproduction free of charge with the source named.
  3. Trade Statistics of Japan (e-Stat files): LNG imports by country of origin, HS 2711.11. No key. Commercial use allowed.
  4. METI (Japan): weekly LNG stocks of the large power utilities. No key. Public Data License 1.0.
  5. World Bank Pink Sheet: TTF, LNG Japan and Henry Hub monthly prices. CC BY 4.0.
  6. JODI-Gas World Database: LNG exports and imports of the other countries, for the balance page only.
     Free download, no key. The JODI terms reserve all rights; published by decision of the owner.

Everything is stored in bcm. Tonnes are converted at 1 Mt = 1.36 bcm.

Balance page (site/data/lng_balance.json): US from EIA, EU from Eurostat (site/data/lng.json), Japan from
e-Stat, India from PPAC, everyone else from JODI. Qatar: JODI's level is well above the GIIGNL annual
tonnage (142.5 bcm against 80.5 Mt, or 109.5 bcm, in 2025), so the monthly profile is kept and the level
is scaled to the GIIGNL total for 2025. The factor is computed on every run and stored in the JSON.

Each block is fetched on its own: if one source fails, its previous data is kept.
"""
import calendar, csv, datetime as dt, io, json, re, sys, time, zipfile
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site/data/lng_world.json"
BAL = ROOT / "site/data/lng_balance.json"
LNG = ROOT / "site/data/lng.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; lng-monitor/1.0)"}
TODAY = dt.date.today()
START = "2021-01"
BCM_PER_MT = 1.36
MMCF_PER_BCM = 35314.67

# GIIGNL Annual Report 2026, "LNG trade in 2025", Mt. Only a sanity check of the yearly totals, never published.
GIIGNL_YEAR = "2025"
GIIGNL = {"US exports": 109.1, "Japan imports": 65.9, "India imports": 25.3}
# Same report, by country, Mt. Scales Qatar on the balance page and states how much of world trade it covers. Update once a year.
TRADE = {"total": 427.9,
         "exp": {"US": 109.1, "QA": 80.5, "AU": 78.8, "MY": 27.3, "NG": 14.2, "DZ": 9.4, "TT": 6.7, "BN": 5.0, "NO": 3.2, "CA": 2.0},
         "imp": {"EU": 104.7, "TR": 12.0, "GB": 9.6, "CN": 67.0, "JP": 65.9, "KR": 48.7, "IN": 25.3, "TW": 23.5, "TH": 10.5,
                 "EG": 9.2, "KW": 6.8, "SG": 5.7}}
EXPORTERS = {"US": "United States", "QA": "Qatar", "AU": "Australia", "MY": "Malaysia", "NG": "Nigeria", "DZ": "Algeria",
             "TT": "Trinidad and Tobago", "BN": "Brunei", "NO": "Norway", "CA": "Canada"}
IMPORTERS = {"EU": "EU", "TR": "Türkiye", "GB": "United Kingdom", "CN": "China", "JP": "Japan", "KR": "South Korea",
             "IN": "India", "TW": "Taiwan", "TH": "Thailand", "SG": "Singapore", "EG": "Egypt", "KW": "Kuwait"}


def get(url, tries=4, timeout=120, **kw):
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=timeout, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            if i == tries - 1:
                raise
            print(f"  {url.split('/')[2]}: {e.__class__.__name__}, retry"); time.sleep(10 * (i + 1))


# ----------------------------------------------------------------- 1. EIA
REGION = {"Europe": ["Belgium", "Croatia", "Finland", "France", "Germany", "Greece", "Italy", "Lithuania", "Malta", "Netherlands",
                     "Poland", "Portugal", "Spain", "United Kingdom", "Turkiye", "Turkey"],
          "Asia": ["Bangladesh", "China", "India", "Indonesia", "Japan", "Malaysia", "Pakistan", "Philippines", "Singapore",
                   "South Korea", "Korea, South", "Taiwan", "Thailand", "Vietnam"],
          "Middle East and Africa": ["Bahrain", "Egypt", "Israel", "Jordan", "Kuwait", "Mauritania", "Oman", "Qatar", "Senegal",
                                     "South Africa", "United Arab Emirates"]}


def fetch_eia():
    import xlrd
    book = xlrd.open_workbook(file_contents=get("https://www.eia.gov/dnav/ng/xls/NG_MOVE_EXPC_S1_M.xls").content)
    sh = book.sheet_by_name("Data 1")
    keys, names = sh.row_values(1), sh.row_values(2)
    tot_c = keys.index("N9133US2")
    rx = re.compile(r"(?:by Vessels?|by Truck|Re-Exports)\s+(?:to|from)\s+(.+?)\s*\((?:MMcf|Million Cubic Feet)\)", re.I)
    cols = {}
    for c, nm in enumerate(names):
        m = rx.search(nm or "")
        if m and "Liquefied" in nm:
            cols.setdefault(m.group(1).strip(), []).append(c)
    total, dest = {}, {}
    for r in range(3, sh.nrows):
        v = sh.row_values(r)
        if not isinstance(v[0], float) or v[tot_c] in ("", None):
            continue
        mth = xlrd.xldate_as_datetime(v[0], book.datemode).strftime("%Y-%m")
        if mth < START:
            continue
        total[mth] = round(v[tot_c] / MMCF_PER_BCM, 3)
        for c, cs in cols.items():
            x = sum(v[i] for i in cs if isinstance(v[i], float)) / MMCF_PER_BCM
            if x:
                dest.setdefault(c, {})[mth] = round(x, 3)
    reg = {c: g for g, L in REGION.items() for c in L}
    return {"source": "EIA, U.S. LNG exports by country", "unit": "bcm", "total": total,
            "dest": {c: {"region": reg.get(c, "Americas"), "v": s} for c, s in dest.items()}}


# ----------------------------------------------------------------- 2. India
def fetch_india():
    import openpyxl, xlrd
    html = get("https://ppac.gov.in/natural-gas/import").text
    links = re.findall(r'https://ppac\.gov\.in/uploads/page-images/[^"\'\s]+', html)
    hist = next(u for u in links if re.search(r"NG-H.*import.*\.xlsx?$", u, re.I))
    cur = next(u for u in links if re.search(r"NG-C.*import.*\.xlsx?$", u, re.I))

    def sheets(url):
        b = get(url).content
        if b[:2] == b"PK":
            wb = openpyxl.load_workbook(io.BytesIO(b), data_only=True)
            return [list(s.iter_rows(values_only=True)) for s in wb]
        bk = xlrd.open_workbook(file_contents=b)
        return [[s.row_values(i) for i in range(s.nrows)] for s in bk.sheets()]
    MON = {m: i for i, m in enumerate(calendar.month_name) if m}
    out, prov = {}, None
    for url in (hist, cur):
        for rows in sheets(url):
            text = " ".join(str(c) for r in rows for c in r if c not in (None, ""))
            fy = re.search(r"Financial Year\s+(20\d\d)\s*-\s*(?:20)?\d\d\s*\(", text)
            hdr = next((r for r in rows if any(str(c).strip() == "Month" for c in r if c)), None)
            mmt = next((r for r in rows if any(re.search(r"Total LNG Imports.*in MMT", str(c)) for c in r if c)), None)
            if not (fy and hdr and mmt):
                continue
            y0 = int(fy.group(1))
            for c, h in enumerate(hdr):
                k = MON.get(str(h or "").strip())
                if k and isinstance(mmt[c], (int, float)) and mmt[c] > 0:
                    m = f"{y0 if k >= 4 else y0 + 1}-{k:02d}"
                    if m >= START:
                        out[m] = round(mmt[c] * BCM_PER_MT, 3)
            if url == cur and "prorated" in text.lower():
                prov = max(out)
    if not out:
        raise RuntimeError("PPAC: no monthly table found")
    return {"source": "PPAC, India", "unit": "bcm", "v": dict(sorted(out.items())), "provisional": prov}


# ----------------------------------------------------------------- 3. Japan by origin
JP_C = {601: "Australia", 113: "Malaysia", 224: "Russia", 304: "United States", 602: "Papua New Guinea", 118: "Indonesia",
        116: "Brunei", 141: "Oman", 140: "Qatar", 147: "UAE", 302: "Canada"}
MKEY = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def japan_file(year, month):
    """e-Stat listing -> the CSV with HS chapters 25-27, January to the given month."""
    q = (month + 2) // 3
    code = f"{1 if month < 7 else 2}{q}{3*q-2:02d}{3*q:02d}{month:02d}"  # e-Stat month code: half, quarter, its months, month
    html = get("https://www.e-stat.go.jp/stat-search/files", params={
        "page": 1, "layout": "datalist", "toukei": "00350300", "tstat": "000001013141", "cycle": 1, "year": f"{year}0",
        "month": code, "tclass1": "000001013180", "tclass2": "000001013182"}).text
    for b in re.split(r"(?=stat-dataset_list-item)", html)[1:]:
        if "25-27" in b and f"{year}年{month}月" in b:
            i = re.search(r"statInfId=(\d+)&(?:amp;)?fileKind=1", b)
            if i:
                return get("https://www.e-stat.go.jp/stat-search/file-download", params={"statInfId": i.group(1), "fileKind": 1}).text
    return None


def fetch_japan(old):
    prev = (old or {}).get("japan") or {}
    total, org = dict(prev.get("total") or {}), {k: dict(v) for k, v in (prev.get("origin") or {}).items()}
    for y in range(int(START[:4]), TODAY.year + 1):
        # final figures for a year come out the next November; closed years are fetched once
        if y < TODAY.year - 1 and f"{y}-12" in total:
            continue
        txt = None
        for m in ([12] if y < TODAY.year else range(TODAY.month, 0, -1)):
            txt = japan_file(y, m); time.sleep(2)
            if txt:
                break
        if not txt:
            print(f"  Japan {y}: no file"); continue
        for s in [total, *org.values()]:  # this year is rebuilt from the file
            for k in [k for k in s if k.startswith(str(y))]:
                del s[k]
        for x in csv.DictReader(io.StringIO(txt)):
            if x["HS"].strip("'") != "271111000":
                continue
            name = JP_C.get(int(x["Country"]), "Other")
            for i, k in enumerate(MKEY[:m]):
                mt = float(x[f"Quantity2-{k}"]) / 1e6  # tonnes -> Mt
                key = f"{y}-{i+1:02d}"
                o = org.setdefault(name, {})
                o[key] = o.get(key, 0.0) + mt * BCM_PER_MT; total[key] = total.get(key, 0.0) + mt * BCM_PER_MT
        print(f"  Japan {y}: to month {m}")
    r3 = lambda s: {k: round(v, 3) for k, v in sorted(s.items())}
    return {"source": "Trade Statistics of Japan, Ministry of Finance (e-Stat), HS 2711.11", "unit": "bcm",
            "total": r3(total), "origin": {k: r3(v) for k, v in org.items()}}


# ----------------------------------------------------------------- 4. Japan stocks
def fetch_stocks(old):
    import pypdf
    raw = get("https://www.enecho.meti.go.jp/category/electricity_and_gas/electricity_measures/pdf/denryoku_LNG_stock.pdf").content
    t = re.sub(r"[ \t　]+", " ", pypdf.PdfReader(io.BytesIO(raw)).pages[0].extract_text())
    t = t.translate(str.maketrans("０１２３４５６７８９／", "0123456789/"))
    pub = re.search(r"令和\s*(\d+)\s*年\s*(\d+)\s*月\s*(\d+)\s*日", t)
    pub = dt.date(2018 + int(pub.group(1)), int(pub.group(2)), int(pub.group(3)))
    wk = dict(((old or {}).get("stocks") or {}).get("weekly") or [])
    n = 0
    for mo, da, v in re.findall(r"(\d{1,2})/(\d{1,2}) ?時点 ?(\d{2,3})(?!\d|/)", t):
        d = dt.date(pub.year, int(mo), int(da))
        if d > pub:
            d = d.replace(year=pub.year - 1)
        if 50 <= int(v) <= 500:
            wk[d.isoformat()] = int(v); n += 1
    if not n:
        raise RuntimeError("METI: no weekly values parsed")
    ref = {}
    for mo, a, b in re.findall(r"(\d{1,2}) ?月末 (\d{2,3}) (\d{2,3})(?!\d|/)", t):
        y = pub.year if int(mo) <= pub.month + 1 else pub.year - 1
        ref[f"{y}-{int(mo):02d}"] = {"last_year": int(a), "avg5": int(b)}
    return {"source": "METI, Agency for Natural Resources and Energy", "unit": "10,000 t", "published": pub.isoformat(),
            "weekly": sorted(wk.items()), "month_end": ref}


# ----------------------------------------------------------------- 5. Prices
def fetch_prices():
    import openpyxl
    page = get("https://www.worldbank.org/en/research/commodity-markets").text
    url = re.search(r'https://thedocs\.worldbank\.org/[^"]*CMO-Historical-Data-Monthly\.xlsx', page).group(0)
    wb = openpyxl.load_workbook(io.BytesIO(get(url, timeout=180).content), read_only=True, data_only=True)
    rows = list(wb["Monthly Prices"].iter_rows(values_only=True))
    h = next(i for i, r in enumerate(rows) if any("Natural gas, Europe" in str(c) for c in r))
    col = {"ttf": next(c for c, v in enumerate(rows[h]) if "Natural gas, Europe" in str(v)),
           "japan": next(c for c, v in enumerate(rows[h]) if "Liquefied natural gas, Japan" in str(v)),
           "hh": next(c for c, v in enumerate(rows[h]) if "Natural gas, US" in str(v))}
    out = {k: {} for k in col}
    for r in rows[h + 1:]:
        m = re.match(r"(\d{4})M(\d\d)$", str(r[0] or ""))
        if not m or f"{m.group(1)}-{m.group(2)}" < START:
            continue
        for k, c in col.items():
            if isinstance(r[c], (int, float)):
                out[k][f"{m.group(1)}-{m.group(2)}"] = round(r[c], 2)
    # thermal coal, USD per tonne (page /lng/calculator: gas-vs-coal switching level for South Asia)
    ccol = {"sa": next((c for c, v in enumerate(rows[h]) if "Coal, South Afr" in str(v)), None),
            "au": next((c for c, v in enumerate(rows[h]) if "Coal, Austral" in str(v)), None)}
    coal = {k: {} for k, c in ccol.items() if c is not None}
    for r in rows[h + 1:]:
        m = re.match(r"(\d{4})M(\d\d)$", str(r[0] or ""))
        if not m or f"{m.group(1)}-{m.group(2)}" < START:
            continue
        for k in coal:
            v = r[ccol[k]]
            if isinstance(v, (int, float)):
                coal[k][f"{m.group(1)}-{m.group(2)}"] = round(v, 2)
    res = {"source": "World Bank Commodity Price Data (Pink Sheet), CC BY 4.0", "unit": "USD/MMBtu", **out}
    if coal:
        res["coal"] = {"unit": "USD/t", **coal}
    return res


# ----------------------------------------------------------------- 6. JODI-Gas (balance page)
def fetch_jodi():
    meta = get("https://api.publisher.jodidata.org/web/files/gas").json()
    fn = next(f["filename"] for f in meta["files"] if f["format"] == "CSV")
    r = get(f"https://www.jodidata.org/jodi-publisher/gas/{int(meta['publicationId'])}/{fn}", timeout=300)
    z = zipfile.ZipFile(io.BytesIO(r.content))
    rows = csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8-sig"))
    raw = {}
    for x in rows:
        if x["FLOW_BREAKDOWN"] not in ("EXPLNG", "IMPLNG") or x["TIME_PERIOD"] < START:
            continue
        try:
            v = float(x["OBS_VALUE"])
        except ValueError:
            continue
        raw.setdefault((x["FLOW_BREAKDOWN"], x["REF_AREA"]), {}).setdefault(x["UNIT_MEASURE"], {})[x["TIME_PERIOD"]] = v

    def series(flow, cc):
        u = raw.get((flow, cc), {})
        # Countries that report tonnes: tonnes are the original figure, JODI fills m3 with 0 or a factor
        if any(u.get("KTONS", {}).values()):
            return {m: round(v / 1000 * BCM_PER_MT, 3) for m, v in u["KTONS"].items()}
        return {m: round(v / 1000, 3) for m, v in u.get("M3", {}).items()}

    def trim(s):  # a trailing zero in a large flow is a missing report, not a zero
        for m in sorted(s, reverse=True):
            if s[m] > 0:
                break
            del s[m]
        return s
    exp = {c: trim(series("EXPLNG", c)) for c in EXPORTERS if c != "US"}
    imp = {c: trim(series("IMPLNG", c)) for c in IMPORTERS if c != "EU"}
    qa = exp["QA"]
    months = [f"{GIIGNL_YEAR}-{i:02d}" for i in range(1, 13)]
    if not all(m in qa for m in months):
        raise RuntimeError("JODI: Qatar year for scaling is incomplete")
    factor = TRADE["exp"]["QA"] * BCM_PER_MT / sum(qa[m] for m in months)
    exp["QA"] = {m: round(v * factor, 3) for m, v in qa.items()}
    return {"source": "JODI-Gas World Database", "published": r.headers.get("Last-Modified"), "unit": "bcm",
            "exp": exp, "imp": imp, "qatar_factor": round(factor, 4)}


# ----------------------------------------------------------------- balance page
def assemble(o, J):
    """One table of monthly bcm per country, with the source and last month of each."""
    jp, ind = o.get("japan"), o.get("india")
    es = json.load(open(LNG)).get("eurostat") if LNG.exists() else None
    exp = {"US": {"name": EXPORTERS["US"], "src": "EIA", "v": o["eia"]["total"]},
           **{c: {"name": n, "src": "JODI", "v": J["exp"].get(c, {})} for c, n in EXPORTERS.items() if c != "US"}}
    exp["QA"]["src"] = "JODI, scaled to GIIGNL"
    imp = {c: {"name": n, "src": "JODI", "v": dict(J["imp"].get(c, {}))} for c, n in IMPORTERS.items()}
    if es:
        imp["EU"].update(src="Eurostat", v={m: v for m, v in zip(es["months"], es["series"]["TOTAL"]) if v is not None})
    if jp and jp["total"]:
        imp["JP"].update(src="Japan customs", v=jp["total"])
    if ind:
        imp["IN"].update(src="PPAC", v={**{m: v for m, v in imp["IN"]["v"].items() if m not in ind["v"]}, **ind["v"]},
                         provisional=ind.get("provisional"))
    for g in (exp, imp):
        for x in g.values():
            x["v"] = dict(sorted((m, v) for m, v in x["v"].items() if m >= START))
            x["last"] = max(x["v"]) if x["v"] else None
    # last month the large traders all have: the balance is compared up to here
    core = [exp[c] for c in ("US", "QA", "AU")] + [imp[c] for c in ("EU", "CN", "JP", "KR", "IN")]
    return {"unit": "bcm", "bcm_per_mt": BCM_PER_MT, "jodi": J, "qatar_factor": J["qatar_factor"],
            "exp": exp, "imp": imp, "common": min(x["last"] for x in core),
            "coverage": {"year": GIIGNL_YEAR, "source": "GIIGNL Annual Report 2026",
                         "exp": round(sum(TRADE["exp"][c] for c in exp) / TRADE["total"], 3),
                         "imp": round(sum(TRADE["imp"][c] for c in imp) / TRADE["total"], 3)}}


def balance(o):
    old = json.load(open(BAL)) if BAL.exists() else {}
    try:
        J = fetch_jodi(); print("jodi: ok")
    except Exception as e:
        J = old.get("jodi")
        print(f"jodi: FAILED ({e.__class__.__name__}: {str(e)[:200]}), {'keeping previous data' if J else 'no previous data'}")
        if not J:
            return
    b = json.loads(json.dumps(assemble(o, J)))
    for side in ("exp", "imp"):
        for c, x in b[side].items():
            ms = [m for m in x["v"] if m.startswith(GIIGNL_YEAR)]
            if len(ms) < 12:
                print(f"CHECK {side} {c}: {len(ms)} months in {GIIGNL_YEAR}"); continue
            mt = sum(x["v"][m] for m in ms) / BCM_PER_MT; ref = TRADE[side][c]
            print(f"CHECK {side} {c}: {mt:.1f} Mt vs GIIGNL {ref} ({mt/ref-1:+.0%}), last {x['last']}{'  <-- look' if abs(mt/ref-1) > .10 else ''}")
    if {k: v for k, v in old.items() if k != "updated"} == b:
        print("balance: nothing new"); return
    b = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), **b}
    json.dump(b, open(BAL, "w"), ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {BAL.relative_to(ROOT)} ({BAL.stat().st_size/1e3:.0f} kB), common month {b['common']}, "
          f"coverage exp {b['coverage']['exp']:.0%}, imp {b['coverage']['imp']:.0%}")


# ----------------------------------------------------------------- write
def main():
    old = json.load(open(OUT)) if OUT.exists() else {}
    out = {"unit": "bcm", "bcm_per_mt": BCM_PER_MT}
    failed = []
    for name, fn in (("eia", fetch_eia), ("india", fetch_india), ("japan", lambda: fetch_japan(old)),
                     ("stocks", lambda: fetch_stocks(old)), ("prices", fetch_prices)):
        t0 = time.time()
        try:
            out[name] = fn(); print(f"{name}: ok, {time.time()-t0:.0f}s")
        except Exception as e:
            failed.append(name)
            print(f"{name}: FAILED ({e.__class__.__name__}: {str(e)[:200]}), keeping previous data")
            if name in old:
                out[name] = old[name]
    missing = [n for n in ("eia", "india", "japan", "prices") if n not in out]
    if missing:
        sys.exit(f"{', '.join(missing)} missing and no previous data, not writing lng_world.json")
    out = json.loads(json.dumps(out))
    if {k: v for k, v in old.items() if k != "updated"} == out:
        print("nothing new"); checks(out); return balance(out)
    out = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), **out}
    json.dump(out, open(OUT, "w"), ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size/1e3:.0f} kB){', failed: ' + ', '.join(failed) if failed else ''}")
    checks(out)
    balance(out)


def checks(o):
    """Yearly totals against GIIGNL: a gap above 10% means a source changed its units or meaning."""
    for name, v in (("US exports", o["eia"]["total"]), ("Japan imports", o["japan"]["total"]), ("India imports", o["india"]["v"])):
        ms = [m for m in v if m.startswith(GIIGNL_YEAR)]
        if len(ms) < 12:
            print(f"CHECK {name}: {len(ms)} months in {GIIGNL_YEAR}"); continue
        mt = sum(v[m] for m in ms) / BCM_PER_MT; ref = GIIGNL[name]
        print(f"CHECK {name}: {mt:.1f} Mt vs GIIGNL {ref} ({mt/ref-1:+.0%}), last {max(v)}{'  <-- look' if abs(mt/ref-1) > .10 else ''}")


if __name__ == "__main__":
    main()
