#!/usr/bin/env python3
"""
Latest gas and LNG figures as plain text, for search engines and AI assistants.

The gas and LNG pages draw their numbers with JavaScript, which most AI crawlers do not run.
This script writes the latest figures as static HTML into each page, between <!--facts--> and
<!--/facts-->, sets dateModified in the page's Dataset markup and <lastmod> in sitemap.xml, and
rewrites the "Latest gas and LNG figures" section of llms.txt.

Every number comes from site/data. Nothing is written when the data has not changed.
Runs in update_gas_storage.yml after the data collectors.
"""
import datetime as dt, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
DATA = SITE / "data"
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MINUS = "−"


def load(name):
    p = DATA / name
    return json.load(open(p)) if p.exists() else None


def mlab(m):
    return f"{MON[int(m[5:7]) - 1]} {m[:4]}"


def dlab(d):
    return f"{int(d[8:10])} {MON[int(d[5:7]) - 1]} {d[:4]}"


def madd(m, n):
    k = int(m[:4]) * 12 + int(m[5:7]) - 1 + n
    return f"{k // 12}-{k % 12 + 1:02d}"


def mrange(a, b):
    out = []
    while a <= b:
        out.append(a); a = madd(a, 1)
    return out


def span(ms):
    return mlab(ms[0]) if len(ms) == 1 else f"{MON[int(ms[0][5:7]) - 1]}–{mlab(ms[-1])}"


def sign(v, d=1):
    s = f"{abs(v):,.{d}f}"
    return ("+" if round(v, d) > 0 else MINUS if round(v, d) < 0 else "") + s


def num(v, d=1):
    return (MINUS if round(v, d) < 0 else "") + f"{abs(v):,.{d}f}"


def pct(a, b):
    if not b:
        return None
    if a / b >= 4:
        return f"×{a / b:.1f}"
    return sign((a / b - 1) * 100, 0) + "%"


def yoy(a, b, d=1):
    if b and round(a, d) == 0:
        return f", against {num(b, d)} bcm a year earlier"
    p = pct(a, b)
    return f", {p} from a year earlier" if p else ""


def sum_m(v, ms):
    if any(v.get(m) is None for m in ms):
        return None
    return sum(v[m] for m in ms)


def last(v):
    return max(k for k, x in v.items() if x is not None)


def zipm(months, vals):
    return {m: x for m, x in zip(months, vals) if x is not None}


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ----------------------------------------------------------------- facts per page
def gas_facts():
    g = load("gas_storage.json")
    C = g["countries"]

    def metrics(code):
        rows = {d["date"]: d for d in C[code]["data"] if d.get("date") and d.get("full") is not None}
        L = max(rows)
        md = "02-28" if L[5:] == "02-29" else L[5:]
        past = [rows[f"{int(L[:4]) - k}-{md}"]["full"] for k in range(1, 6) if f"{int(L[:4]) - k}-{md}" in rows]
        wk = (dt.date.fromisoformat(L) - dt.timedelta(days=7)).isoformat()
        return {"L": L, "full": rows[L]["full"], "twh": rows[L].get("gasInStorage"),
                "norm": sum(past) / len(past) if len(past) >= 3 else None,
                "wk": rows[L]["full"] - rows[wk]["full"] if wk in rows else None}
    E = metrics("EU")
    s = f"EU gas storage on {dlab(E['L'])}: {E['full']:.1f}% full"
    if E["twh"]:
        s += f", {E['twh']:,.0f} TWh"
    if E["norm"] is not None:
        d = E["full"] - E["norm"]
        s += f". 5-year norm for the date: {E['norm']:.1f}%, so {abs(d):.1f} points {'above' if d >= 0 else 'below'} it"
    if E["wk"] is not None:
        s += f". Change over 7 days: {sign(E['wk'])} points"
    lines = [s + "."]
    rows = []
    for code in ("DE", "IT", "FR", "NL", "AT", "PL", "HU", "ES"):
        if code in C:
            x = metrics(code)
            rows.append(f"{C[code]['name']} {x['full']:.1f}%" + (f" (norm {x['norm']:.1f}%)" if x["norm"] is not None else ""))
    lines.append(f"By country, % full on {dlab(E['L'])}: " + "; ".join(rows) + ".")
    lines.append("Source: GIE AGSI+. Norm: average fill on the same date over the previous five years.")
    return lines, g["updated_at"][:10]


def lng_overview_facts():
    w, L = load("lng_world.json"), load("lng.json")
    es = L["eurostat"]
    EU = zipm(es["months"], es["series"]["TOTAL"])
    V = [("EU LNG imports", EU, "Eurostat"), ("Japan LNG imports", w["japan"]["total"], "Trade Statistics of Japan"),
         ("India LNG imports", w["india"]["v"], "PPAC"), ("US LNG exports", w["eia"]["total"], "EIA")]
    lines = []
    for n, v, src in V:
        m = last(v)
        prov = " (provisional)" if n.startswith("India") and w["india"].get("provisional") == m else ""
        lines.append(f"{n}, {mlab(m)}{prov}: {num(v[m])} bcm{yoy(v[m], v.get(madd(m, -12)))} ({src}).")
    lines.append(price_line(w))
    return lines, max(w["updated"][:10], L["updated"][:10])


def price_line(w):
    P = w["prices"]
    m = min(last(P["ttf"]), last(P["japan"]))
    s = f"Gas prices, {mlab(m)}: TTF ${P['ttf'][m]:.2f} per MMBtu, LNG import price in Japan ${P['japan'][m]:.2f}"
    if P["hh"].get(m) is not None:
        s += f", Henry Hub ${P['hh'][m]:.2f}"
    return s + " (World Bank Pink Sheet, monthly averages)."


def lng_europe_facts():
    L = load("lng.json")
    e, es, ei = L["entsog"], L["eurostat"], L["eia"]
    start = dt.date.fromisoformat(e["start"])
    end = dt.date.fromisoformat(e["complete_through"])

    def total(d0, d1):  # TWh, as the page's tiles: missing days count as zero
        i, j = (d0 - start).days, (d1 - start).days
        return sum(x or 0 for x in e["eu"][max(0, i):j + 1]) / 1000
    ya = lambda d: d.replace(year=d.year - 1, day=28) if (d.month, d.day) == (2, 29) else d.replace(year=d.year - 1)
    f30, y0 = end - dt.timedelta(days=29), dt.date(end.year, 1, 1)
    n30, p30 = total(f30, end), total(ya(f30), ya(end))
    ny, py = total(y0, end), total(ya(y0), ya(end))
    lines = [f"LNG send-out from EU terminals into the gas grid, 30 days to {dlab(end.isoformat())}: {n30:,.0f} TWh, {pct(n30, p30)} "
             f"from the same days a year earlier. Since 1 January: {ny:,.0f} TWh, {pct(ny, py)} (ENTSOG)."]
    T = zipm(es["months"], es["series"]["TOTAL"])
    m = last(T)
    sh = []
    # no Russia: several member states (France among them) report Russian cargoes as "not specified", so Eurostat undercounts it
    for k, n in (("US", "United States"), ("QA", "Qatar"), ("DZ", "Algeria"), ("NG", "Nigeria"), ("NO", "Norway")):
        v = zipm(es["months"], es["series"][k]).get(m)
        if v is not None:
            sh.append((v, f"{n} {v / T[m] * 100:.0f}%"))
    lines.append(f"EU LNG imports, {mlab(m)}: {num(T[m])} bcm{yoy(T[m], T.get(madd(m, -12)))}. By supplier: "
                 + ", ".join(s for _, s in sorted(sh, reverse=True))
                 + " (Eurostat). Russia is left out: several member states report Russian cargoes as not specified.")
    tot, eur = zipm(ei["months"], ei["total"]), zipm(ei["months"], ei["europe"])
    m = last(tot)
    m0 = madd(m, -12)
    s = f"Share of US LNG exports going to Europe (EU, UK and Türkiye), {mlab(m)}: {eur[m] / tot[m] * 100:.0f}%"
    if tot.get(m0) and eur.get(m0) is not None:
        s += f", against {eur[m0] / tot[m0] * 100:.0f}% a year earlier"
    lines.append(s + " (EIA).")
    return lines, L["updated"][:10]


def lng_asia_facts():
    w = load("lng_world.json")
    J, I = w["japan"], w["india"]
    lines = []
    m = last(J["total"])
    v = J["total"][m]
    org = sorted(((s.get(m, 0), n) for n, s in J["origin"].items() if n != "Other"), reverse=True)[:3]
    lines.append(f"Japan LNG imports, {mlab(m)}: {num(v)} bcm ({v / w['bcm_per_mt']:.2f} million tonnes)"
                 f"{yoy(v, J['total'].get(madd(m, -12)))}. Largest suppliers that month: "
                 + ", ".join(f"{n} {x / v * 100:.0f}%" for x, n in org) + " (Trade Statistics of Japan).")
    m = last(I["v"])
    lines.append(f"India LNG imports, {mlab(m)}{' (provisional)' if I.get('provisional') == m else ''}: "
                 f"{num(I['v'][m])} bcm{yoy(I['v'][m], I['v'].get(madd(m, -12)))} (PPAC).")
    wk = w["stocks"]["weekly"]
    d, x = wk[-1]
    s = f"LNG stocks of Japan's power utilities on {dlab(d)}: {x / 100:.2f} million tonnes"
    if len(wk) >= 5:
        s += f", {sign((x - wk[-5][1]) / 100, 2)} million tonnes over four weeks"
    lines.append(s + " (METI).")
    A = {}
    for c in w["eia"]["dest"].values():
        if c["region"] == "Asia":
            for k, y in c["v"].items():
                A[k] = A.get(k, 0) + y
    m = last(w["eia"]["total"])
    lines.append(f"US LNG exports to Asia, {mlab(m)}: {num(A.get(m, 0))} bcm{yoy(A.get(m, 0), A.get(madd(m, -12)))} (EIA).")
    lines.append(price_line(w))
    return lines, w["updated"][:10]


def lng_suppliers_facts():
    w, L = load("lng_world.json"), load("lng.json")
    T, dest = w["eia"]["total"], w["eia"]["dest"]
    m = last(T)
    ytd = mrange(m[:4] + "-01", m)
    a, b = sum_m(T, ytd), sum_m(T, [madd(x, -12) for x in ytd])
    lines = [f"US LNG exports, {mlab(m)}: {num(T[m])} bcm{yoy(T[m], T.get(madd(m, -12)))}. {span(ytd)}: {num(a)} bcm"
             + (f", {pct(a, b)} from a year earlier" if b else "") + " (EIA)."]
    top = sorted(((c["v"].get(m, 0), n) for n, c in dest.items()), reverse=True)[:5]
    lines.append(f"Largest destinations of US LNG, {mlab(m)}: " + ", ".join(f"{n} {num(x)} bcm" for x, n in top) + ".")
    reg = {}
    for c in dest.values():
        reg[c["region"]] = reg.get(c["region"], 0) + c["v"].get(m, 0)
    lines.append(f"Where US LNG went, {mlab(m)}: Europe {reg.get('Europe', 0) / T[m] * 100:.0f}%, Asia {reg.get('Asia', 0) / T[m] * 100:.0f}%, "
                 f"Middle East and Africa {reg.get('Middle East and Africa', 0) / T[m] * 100:.0f}%, Americas {reg.get('Americas', 0) / T[m] * 100:.0f}%.")
    st = L["eia"].get("steo") or {}
    if st.get("months") and st.get("bcm"):
        S = zipm(st["months"], st["bcm"])
        y = str(int(st.get("last_historical", m)[:4]) + 1)
        ys = [f"{y}-{i:02d}" for i in range(1, 13)]
        ed = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December) \d{4}", st.get("edition", ""))
        if all(k in S for k in ys):
            lines.append(f"EIA forecast of US LNG exports for {y}: {num(sum(S[k] for k in ys), 0)} bcm "
                         f"(Short-Term Energy Outlook, {ed.group(0) if ed else 'latest'} edition).")
    es = L["eurostat"]
    qe = zipm(es["months"], es["series"]["QA"])
    qj = w["japan"]["origin"].get("Qatar", {})
    both = sorted(set(qe) & set(qj))
    if both:
        ms = [k for k in both if k[:4] == both[-1][:4]]
        x = sum(qe[k] + qj[k] for k in ms)
        y0 = sum(qe.get(madd(k, -12), 0) + qj.get(madd(k, -12), 0) for k in ms)
        lines.append(f"LNG from Qatar arriving in the EU and Japan, {span(ms)}: {num(x)} bcm{yoy(x, y0)}; "
                     f"{mlab(both[-1])} alone: {num(qe[both[-1]] + qj[both[-1]], 2)} bcm (Eurostat, Trade Statistics of Japan).")
    return lines, max(w["updated"][:10], L["updated"][:10])


def lng_balance_facts():
    b = load("lng_balance.json")
    W = b["common"]
    ms = mrange(W[:4] + "-01", W)
    pm = [madd(x, -12) for x in ms]

    def rows(g):
        out = []
        for x in g.values():
            a, c = sum_m(x["v"], ms), sum_m(x["v"], pm)
            if a is not None and c is not None:
                out.append((a - c, f"{x['name']} {sign(a - c)} bcm" + (f" ({pct(a, c)})" if pct(a, c) else "")))
        return [s for _, s in sorted(out, reverse=True)], sum(d for d, _ in out)
    e, te = rows(b["exp"])
    i, ti = rows(b["imp"])
    return [f"Change in LNG exports, {span(ms)} against a year earlier: " + ", ".join(e) + f". Total of these exporters: {sign(te)} bcm.",
            f"Change in LNG imports, {span(ms)} against a year earlier: " + ", ".join(i) + f". Total of these importers: {sign(ti)} bcm.",
            f"Sources: EIA (United States), Eurostat (EU), Trade Statistics of Japan, PPAC (India), JODI-Gas (other countries). "
            f"Qatar is scaled to the GIIGNL total for {b['coverage']['year']}. These exporters shipped {b['coverage']['exp'] * 100:.0f}% "
            f"of world LNG in {b['coverage']['year']} and these importers received {b['coverage']['imp'] * 100:.0f}%."], b["updated"][:10]


def lng_flows_facts():
    """Facts for /lng/flows. Each block is skipped when its file is missing; fails only when none is there."""
    lines, days = [], []
    al = (load("lng.json") or {}).get("alsi") or {}
    if al.get("available") and al.get("dates"):
        ds, inv, so = al["dates"], al["inventory_gwh"], al["sendout"]
        u = {ds[i]: inv[i] - inv[i - 1] + so[i] for i in range(1, len(ds))
             if None not in (inv[i], inv[i - 1], so[i])}
        end = dt.date.fromisoformat(ds[-1])
        ya = lambda d: d.replace(year=d.year - 1, day=28) if (d.month, d.day) == (2, 29) else d.replace(year=d.year - 1)
        tot = lambda a, b: sum(u.get((a + dt.timedelta(days=k)).isoformat(), 0) for k in range((b - a).days + 1)) / 1000
        f30 = end - dt.timedelta(days=29)
        n30, p30 = tot(f30, end), tot(ya(f30), ya(end))
        lines.append(f"LNG unloaded from ships in the EU, 30 days to {dlab(ds[-1])}: {n30:,.0f} TWh, {pct(n30, p30)} from the same days "
                     f"a year earlier (change in terminal tank stocks plus send-out, GIE ALSI).")
        days.append(ds[-1])
    q = load("lng_queue.json")
    if q and q.get("latest") and q["latest"].get("eu") is not None:
        lt = q["latest"]
        norm = f", against {lt['eu_norm']:.0f} usual for the season ({q.get('norm_years', 'past years')} average)" if lt.get("eu_norm") is not None else ""
        lines.append(f"Ships of LNG-carrier size at anchor off {len(q.get('sites', []))} EU LNG anchorages, 14 days to {dlab(lt['date'])}: "
                     f"{lt['eu']:.0f} per satellite pass{norm} (Copernicus Sentinel-1).")
        days.append(lt["date"])
    a = load("lng_allocation.json")
    if a and a.get("latest") and a["latest"].get("europe_vs_asia") is not None:
        lt = a["latest"]
        ch = f", {lt['change_13w'] * 100:+.0f} pp in 13 weeks" if lt.get("change_13w") is not None else ""
        off = " Counted by berth time, not volume."
        lines.append(f"Europe's share of LNG arrivals at terminals in Europe and Asia, 13 weeks to {dlab(lt['week'])}: "
                     f"{lt['europe_vs_asia'] * 100:.0f}%{ch} (Copernicus Sentinel-1 berth counts).{off}")
        days.append(lt["week"])
    x = load("lng_exports.json")
    if x and x.get("terminals"):
        n = x.get("counts", {})
        stop = n.get("stopped", 0) + n.get("idle", 0)
        lines.append(f"LNG export plants watched by satellite, 3 weeks to {dlab(x['as_of'])}: {n.get('usual', 0)} of {len(x['terminals'])} "
                     f"show no sign of a stop, {stop} stopped or idle (checked on the images), {n.get('checking', 0)} being checked "
                     f"(Copernicus Sentinel-1 and -2; Qatar not included).")
        days.append(x["as_of"])
    if not lines:
        raise ValueError("no LNG flows data")
    return lines, max(days)


def lng_calc_facts():
    """Facts for /lng/calculator, from site/data/lng_calc.json (scripts/lng_calc.py). Each block is skipped when missing."""
    c = load("lng_calc.json")
    if not c:
        raise ValueError("no lng_calc.json")
    lines, days = [], []
    P = c.get("prices") or {}
    v = lambda k: (P.get(k) or {}).get("v")
    if v("ttf") is not None and v("jkm") is not None:
        d = P["ttf"]["date"]
        hh = f", Henry Hub ${v('hh'):.2f}" if v("hh") is not None else ""
        lines.append(f"Front-month futures, {dlab(d)}: TTF ${v('ttf'):.2f} per MMBtu (EUR {v('ttf_eur_mwh'):.2f} per MWh), "
                     f"JKM ${v('jkm'):.2f}{hh}; JKM minus TTF {'+' if v('jkm') >= v('ttf') else '−'}${abs(v('jkm') - v('ttf')):.2f} (Yahoo Finance).")
        days.append(d)
    co = c.get("coal") or {}
    if co.get("sa_usd_t"):
        lo, hi = co["sa_usd_t"] / 23.81 * 1.375, co["sa_usd_t"] / 23.81 * 1.657
        lines.append(f"Thermal coal, Richards Bay, {mlab(co['sa_month'])}: ${co['sa_usd_t']:.0f} per tonne. LNG is cheaper than imported "
                     f"coal for Indian power below about ${lo:.1f}–{hi:.1f} per MMBtu (World Bank Pink Sheet).")
    jp = c.get("japan_lng") or {}
    if jp.get("v"):
        lines.append(f"Average LNG import price in Japan, mostly oil-linked contracts, {mlab(jp['month'])}: ${jp['v']:.2f} per MMBtu (World Bank Pink Sheet).")
    st = c.get("storage") or {}
    if st.get("full") is not None and st.get("norm") is not None:
        lines.append(f"EU gas storage, {dlab(st['date'])}: {st['full']:.1f}% full against a 5-year norm of {st['norm']:.1f}% (GIE AGSI+).")
        days.append(st["date"])
    if not lines:
        raise ValueError("no calculator data")
    return lines, max(days) if days else c["updated"][:10]


PAGES = [  # url, html file, title in llms.txt, facts
    ("https://oilradar.io/gas-storage", "marketing/gas-storage.html", "Europe gas storage", gas_facts),
    ("https://oilradar.io/lng", "marketing/lng.html", "LNG overview", lng_overview_facts),
    ("https://oilradar.io/lng/flows", "marketing/lng-flows.html", "Where LNG goes", lng_flows_facts),
    ("https://oilradar.io/lng/europe", "marketing/lng-europe.html", "LNG in Europe", lng_europe_facts),
    ("https://oilradar.io/lng/asia", "marketing/lng-asia.html", "LNG in Asia", lng_asia_facts),
    ("https://oilradar.io/lng/suppliers", "marketing/lng-suppliers.html", "LNG suppliers", lng_suppliers_facts),
    ("https://oilradar.io/lng/balance", "marketing/lng-balance.html", "World LNG balance", lng_balance_facts),
    ("https://oilradar.io/lng/calculator", "marketing/lng-calculator.html", "LNG cargo calculator", lng_calc_facts),
]


# ----------------------------------------------------------------- write
def put(text, a, b, new, what):
    i, j = text.find(a), text.find(b)
    if i < 0 or j < i:
        raise ValueError(f"{what}: markers {a} {b} not found")
    return text[:i + len(a)] + new + text[j:]


def set_dataset_date(html, day):
    def fix(m):
        d = json.loads(m.group(2))
        if d.get("@type") != "Dataset":
            return m.group(0)
        d["dateModified"] = day
        return m.group(1) + json.dumps(d, ensure_ascii=False) + m.group(3)
    return re.sub(r'(<script type="application/ld\+json">)(.*?)(</script>)', fix, html, flags=re.S)


def main():
    changed, llms, lastmod = [], [], {}
    for url, f, name, fn in PAGES:
        p = SITE / f
        try:
            lines, day = fn()
        except Exception as e:  # one broken source must not block the other pages
            print(f"{f}: FAILED ({e.__class__.__name__}: {e}), page left as it is"); continue
        html = old = p.read_text()
        ul = "<ul>" + "".join(f"<li>{esc(s)}</li>" for s in lines) + "</ul>"
        html = put(html, "<!--facts-->", "<!--/facts-->", ul, f)
        html = set_dataset_date(html, day)
        if html != old:
            p.write_text(html); changed.append(f)
        lastmod[url] = day
        llms.append(f"### {name} ({url})\n\n" + "\n".join(f"- {s}" for s in lines))
        print(f"{f}: {len(lines)} lines, data {day}")
    sm = SITE / "sitemap.xml"
    t = old = sm.read_text()
    for url, day in lastmod.items():
        t = re.sub(rf"(<loc>{re.escape(url)}</loc>\s*<lastmod>)[^<]*(</lastmod>)", rf"\g<1>{day}\g<2>", t)
    if t != old:
        sm.write_text(t); changed.append("sitemap.xml")
    lt = SITE / "llms.txt"
    t = old = lt.read_text()
    t = put(t, "<!-- facts:start -->", "<!-- facts:end -->", "\n" + "\n\n".join(llms) + "\n", "llms.txt")
    if t != old:
        lt.write_text(t); changed.append("llms.txt")
    print("changed: " + (", ".join(changed) if changed else "nothing"))
    if len(lastmod) < len(PAGES):
        sys.exit(1)


if __name__ == "__main__":
    main()
