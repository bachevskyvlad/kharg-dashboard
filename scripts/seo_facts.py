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
    """Satellite and GIE ALSI facts for the "What satellites see today" block of /lng. Each block is skipped when its file is missing."""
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



def lng_facts():
    """Facts for /lng (LNG Monitor), block by block: EU storage against its norm, unloading, queue, Europe vs Asia, plants,
    export berths by supplier, official balance, Japan utility stocks, prices. No price forecast (it failed the backtest audit).
    Each block is skipped when its data is missing; fails only when none is there."""
    lines, days = [], []
    c = load("lng_calc.json") or {}
    s = c.get("storage") or {}
    if s.get("full") is not None and s.get("norm") is not None:
        g, gl = s["full"] - s["norm"], s.get("gap_last_year")
        ly = f"; a year earlier {abs(gl):.1f} points {'below' if gl < 0 else 'above'}" if gl is not None else ""
        lines.append(f"EU gas storage on {dlab(s['date'])}: {s['full']:.1f}% full, {abs(g):.1f} points {'below' if g < 0 else 'above'} "
                     f"its 5-year norm of {s['norm']:.1f}%{ly} (GIE AGSI+).")
        days.append(s["date"])
    f = load("gas_forecast.json") or {}
    T, p60 = (f.get("model") or {}).get("test") or {}, ((f.get("eu") or {}).get("points") or {}).get("60")
    if f.get("active") and p60 and str(T.get("method", "")).startswith("walk-forward"):   # only the tested forecast is stated
        n = (T.get("inside") or {}).get("60")
        lines.append(f"Weather-driven forecast of EU gas storage for {dlab(p60['date'])}: about {p60['median']:.0f}% (range {p60['lo']:.0f}–{p60['hi']:.0f}%). "
                     f"In a walk-forward test on past winters the 60-day outcome fell in the range {n[0]} of {n[1]} times, average miss "
                     f"{T['mae_pp']['60']} points (5-year average path: {T['norm5_mae_pp']['60']}).")
    for fn, keep in ((lng_flows_facts, None), (lng_balance_facts, 2)):
        try:
            ls, d = fn()
            lines += ls[:keep] if keep else ls
            days.append(d)
        except Exception as e:  # one missing source must not hide the others
            print(f"  lng: {fn.__name__} skipped ({e.__class__.__name__}: {e})")
    a = load("lng_allocation.json") or {}
    X = a.get("exports") or {}
    occ, names = X.get("occupancy") or {}, X.get("suppliers") or {}
    def yoy(k):
        v = [x for x in occ.get(k) or []]
        return None if len(v) < 53 or v[-1] is None or not v[-53] else (v[-1] / v[-53] - 1) * 100
    ys = [(names.get(k, k), yoy(k)) for k in ("us", "australia", "russia") if yoy(k) is not None]  # Qatar is a paid series
    if ys:
        lines.append(f"LNG carriers at export berths, 13 weeks to {dlab(X['weeks'][-1])}, against a year earlier: "
                     + ", ".join(f"{n} {'+' if p >= 0 else MINUS}{abs(p):.0f}%" for n, p in ys) + " (Copernicus Sentinel-1 and -2 berth counts).")
        days.append(X["weeks"][-1])
    w = load("lng_world.json")
    wk = ((w or {}).get("stocks") or {}).get("weekly") or []
    if wk:
        d, x = wk[-1]
        s = f"LNG stocks of Japan's power utilities on {dlab(d)}: {x / 100:.2f} million tonnes"
        ref = (w["stocks"].get("month_end") or {}).get(d[:7]) or {}
        if ref.get("avg5"):
            s += f"; 5-year average for the end of the month {ref['avg5'] / 100:.2f}"
        lines.append(s + " (METI).")
        days.append(d)
    P = c.get("prices") or {}
    v = lambda k: (P.get(k) or {}).get("v")
    if v("ttf") is not None and v("jkm") is not None:
        hh = f", Henry Hub ${v('hh'):.2f}" if v("hh") is not None else ""
        lines.append(f"Front-month futures, {dlab(P['ttf']['date'])}: TTF ${v('ttf'):.2f} per MMBtu, JKM ${v('jkm'):.2f}{hh}; "
                     f"JKM minus TTF {'+' if v('jkm') >= v('ttf') else MINUS}${abs(v('jkm') - v('ttf')):.2f} (Yahoo Finance).")
        days.append(P["ttf"]["date"])
    if not lines:
        raise ValueError("no LNG data")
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
    ("https://oilradar.io/lng", "marketing/lng.html", "LNG Monitor", lng_facts),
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
