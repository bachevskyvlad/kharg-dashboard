#!/usr/bin/env python3
"""
Link preview images (og:image) for the gas and LNG pages, 2400 x 1260 PNG.

Each card: OILRADAR, the page title, one small chart drawn from site/data with its period and
source written under it. Rendered with headless Google Chrome, so it runs on a desktop, not in
the pipeline. Re-run when a card's chart looks old:

    python3 scripts/og_cards.py ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]

Writes site/assets/images/og/<page>.png.
"""
import datetime as dt, json, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "site/data"
OUT = ROOT / "site/assets/images/og"
CHROME = sys.argv[1] if len(sys.argv) > 1 else "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
VIOLET, BLACK, GREY = "#7a2ff2", "#000000", "#a6a6a6"


def load(n):
    return json.load(open(DATA / n))


def mlab(m):
    return f"{MON[int(m[5:7]) - 1]} {m[:4]}"


def madd(m, n):
    k = int(m[:4]) * 12 + int(m[5:7]) - 1 + n
    return f"{k // 12}-{k % 12 + 1:02d}"


def mrange(a, b):
    out = []
    while a <= b:
        out.append(a); a = madd(a, 1)
    return out


def zipm(ms, vs):
    return {m: v for m, v in zip(ms, vs) if v is not None}


def last(v):
    return max(k for k, x in v.items() if x is not None)


# ----------------------------------------------------------------- charts from data
def monthly(series, n=24):
    """Line chart of monthly series [(name, colour, {month: v})] over the last n months."""
    end = max(last(v) for _, _, v in series)
    ms = mrange(madd(end, -(n - 1)), end)
    return {"kind": "line", "ymin": 0, "labels": [m[5:] == "01" and m[:4] or "" for m in ms],
            "sets": [{"n": n_, "c": c, "d": [v.get(m) for m in ms]} for n_, c, v in series]}, ms


def gas():
    C = load("gas_storage.json")["countries"]["EU"]["data"]
    rows = {d["date"]: d["full"] for d in C if d.get("full") is not None}
    L = dt.date.fromisoformat(max(rows))
    s0 = dt.date(L.year if L.month >= 4 else L.year - 1, 4, 1)
    days = [s0 + dt.timedelta(days=i) for i in range(365)]
    def season(k):
        return [rows.get((d.replace(year=d.year - k) if not (d.month == 2 and d.day == 29) else d).isoformat()) for d in days]
    now, prev = season(0), season(1)
    avg = []
    for i, d in enumerate(days):
        v = [rows.get(d.replace(year=d.year - k).isoformat()) for k in range(1, 6)]
        v = [x for x in v if x is not None]
        avg.append(round(sum(v) / len(v), 2) if len(v) >= 3 else None)
    now = [x if days[i] <= L else None for i, x in enumerate(now)]
    lab = [MON[d.month - 1] if d.day == 1 else "" for d in days]
    y0 = s0.year
    return dict(
        key="gas-storage", eyebrow="Europe Gas Storage Monitor", url="oilradar.io/gas-storage",
        title="Europe’s gas storage, country by country",
        foot=[("Daily", " GIE AGSI+ data"), ("8 countries", " and the EU"), ("vs", " the 5-year norm")],
        chart={"kind": "line", "labels": lab, "ymin": 0, "ymax": 100, "suffix": "%",
               "sets": [{"n": "5-year average", "c": GREY, "d": avg, "dash": True},
                        {"n": f"{y0 - 1}/{str(y0)[2:]}", "c": BLACK, "d": prev},
                        {"n": f"{y0}/{str(y0 + 1)[2:]}", "c": VIOLET, "d": now, "w": 4}]},
        cap=f"EU gas storage, % full, season from 1 April. To {L.day} {MON[L.month - 1]} {L.year}. Source: GIE AGSI+")


def overview():
    w, L = load("lng_world.json"), load("lng.json")
    es = L["eurostat"]
    ch, ms = monthly([("US exports", BLACK, w["eia"]["total"]), ("EU imports", VIOLET, zipm(es["months"], es["series"]["TOTAL"])),
                      ("Japan imports", GREY, w["japan"]["total"])])
    ch["suffix"] = ""
    return dict(key="lng", eyebrow="LNG Monitor", url="oilradar.io/lng", title="LNG imports, exports and prices, by month",
                foot=[("EU, Japan, India", " imports"), ("US", " exports"), ("Gas prices", " in 3 markets")],
                chart=ch, cap=f"LNG, bcm per month, {mlab(ms[0])} – {mlab(ms[-1])}. Sources: EIA, Eurostat, Japan customs")


def europe():
    e = load("lng.json")["entsog"]
    st, end = dt.date.fromisoformat(e["start"]), dt.date.fromisoformat(e["complete_through"])
    def avg7(d):
        i = (d - st).days
        xs = [x for x in e["eu"][max(0, i - 6):i + 1] if x is not None]
        return round(sum(xs) / len(xs)) if i >= 6 and len(xs) == 7 else None
    y = end.year
    days = [dt.date(y, 1, 1) + dt.timedelta(days=i) for i in range(365)]
    now = [avg7(d) if d <= end else None for d in days]
    prev = [avg7(d.replace(year=y - 1)) for d in days]
    lab = [MON[d.month - 1] if d.day == 1 else "" for d in days]
    return dict(key="lng-europe", eyebrow="LNG Monitor", url="oilradar.io/lng/europe", title="LNG into Europe, every day",
                foot=[("32", " EU terminals"), ("Imports", " by supplier"), ("Outages", " and utilisation")],
                chart={"kind": "line", "labels": lab, "ymin": 0, "sets": [{"n": str(y - 1), "c": GREY, "d": prev}, {"n": str(y), "c": VIOLET, "d": now, "w": 4}]},
                cap=f"LNG send-out of EU terminals into the grid, GWh a day, 7-day average, to {end.day} {MON[end.month - 1]} {y}. Source: ENTSOG")


def asia():
    w = load("lng_world.json")
    ch, ms = monthly([("Japan", VIOLET, w["japan"]["total"]), ("India", BLACK, w["india"]["v"])], 36)
    return dict(key="lng-asia", eyebrow="LNG Monitor", url="oilradar.io/lng/asia", title="LNG imports of Japan and India",
                foot=[("By", " country of origin"), ("Weekly", " stocks in Japan"), ("Prices", " in $/MMBtu")],
                chart=ch, cap=f"LNG imports, bcm per month, {mlab(ms[0])} – {mlab(ms[-1])}. Sources: Japan customs, PPAC")


def suppliers():
    w = load("lng_world.json")
    R = {"Europe": {}, "Asia": {}}
    for c in w["eia"]["dest"].values():
        if c["region"] in R:
            for m, v in c["v"].items():
                R[c["region"]][m] = R[c["region"]].get(m, 0) + v
    for r in R.values():
        for m in w["eia"]["total"]:
            r.setdefault(m, 0)
    ch, ms = monthly([("To Europe", VIOLET, R["Europe"]), ("To Asia", BLACK, R["Asia"])])
    return dict(key="lng-suppliers", eyebrow="LNG Monitor", url="oilradar.io/lng/suppliers", title="US LNG exports by country, and Qatar",
                foot=[("Every", " destination"), ("EIA", " forecast"), ("Qatar", " to the EU and Japan")],
                chart=ch, cap=f"US LNG exports, bcm per month, {mlab(ms[0])} – {mlab(ms[-1])}. Source: EIA")


def balance():
    b = load("lng_balance.json")
    W = b["common"]
    ms = mrange(W[:4] + "-01", W)
    rows = []
    for x in b["exp"].values():
        a = [x["v"].get(m) for m in ms]; p = [x["v"].get(madd(m, -12)) for m in ms]
        if None not in a and None not in p:
            rows.append((round(sum(a) - sum(p), 1), x["name"].replace("Trinidad and Tobago", "Trinidad")))
    rows.sort(reverse=True)
    return dict(key="lng-balance", eyebrow="LNG Monitor", url="oilradar.io/lng/balance", title="World LNG balance, country by country",
                foot=[("10", " exporters"), ("12", " importers"), ("Monthly,", " vs a year earlier")],
                chart={"kind": "bar", "labels": [n for _, n in rows], "d": [v for v, _ in rows]},
                cap=f"Change in LNG exports, {MON[0]}–{mlab(W)} against a year earlier, bcm. Sources: EIA, JODI\u2011Gas")


def flows():
    a = load("lng_allocation.json")
    w, v = a["weekly"]["weeks"][-156:], a["weekly"]["europe_vs_asia"][-156:]
    lab = [x[:4] if i and x[:4] != w[i - 1][:4] else "" for i, x in enumerate(w)]
    q = load("lng_queue.json")["latest"]
    return dict(key="lng-flows", eyebrow="LNG Monitor", url="oilradar.io/lng/flows", title="Where LNG goes, seen from space",
                foot=[("122", " LNG terminals"), ("Europe", " vs Asia"), (f"{q['eu']:.0f}", " big ships waiting off EU terminals")],
                chart={"kind": "line", "labels": lab, "sets": [{"n": "Europe vs Asia", "c": VIOLET, "d": [None if x is None else round(x * 100, 1) for x in v], "w": 4}]},
                cap=f"Europe's share of LNG arrivals at terminals in Europe and Asia, %, 13 weeks to {int(w[-1][8:])} {MON[int(w[-1][5:7]) - 1]} {w[-1][:4]}. "
                    "Source: Copernicus Sentinel-1 and -2, OilRadar berth counts")


def calculator():
    c = load("lng_calc.json")
    S = c["spread"]
    d, v = S["dates"][-260:], S["jkm_ttf"][-260:]
    lab = [MON[int(x[5:7]) - 1] if i and x[5:7] != d[i - 1][5:7] and int(x[5:7]) % 3 == 1 else "" for i, x in enumerate(d)]
    return dict(key="lng-calculator", eyebrow="LNG Monitor", url="oilradar.io/lng/calculator", title="Where does the next LNG cargo go?",
                foot=[("Netback", " Europe vs Asia"), ("Coal", " switching levels"), ("EU", " storage refill")],
                chart={"kind": "line", "labels": lab, "suffix": "", "sets": [{"n": "JKM minus TTF, $/MMBtu", "c": VIOLET, "d": v, "w": 3}]},
                cap=f"JKM minus TTF, front-month futures, USD per MMBtu, daily to {int(d[-1][8:])} {MON[int(d[-1][5:7]) - 1]} {d[-1][:4]}. "
                    "Source: Yahoo Finance")


# ----------------------------------------------------------------- render
HTML = """<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,400..900&display=swap" rel="stylesheet">
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1200px;height:630px;background:#fff;overflow:hidden;font-family:Archivo,'PingFang SC',sans-serif;color:#000}
.top{position:absolute;left:72px;right:72px;top:52px;display:flex;justify-content:space-between;align-items:flex-end;padding-bottom:22px;border-bottom:3px solid #000}
.logo{font-weight:900;font-stretch:112%;font-size:38px;line-height:1;letter-spacing:-.01em}
.url{font-size:19px;font-weight:600;color:#3a3a3a}
.eye{position:absolute;left:72px;top:156px;font-size:18px;font-weight:600;color:#7a2ff2}
h1{position:absolute;left:72px;top:190px;width:500px;font-weight:800;font-stretch:88%;font-size:62px;line-height:1.02;letter-spacing:-.02em}
.leg{position:absolute;left:620px;top:152px;display:flex;gap:22px;font-size:15px;font-weight:600;color:#000}
.leg i{display:inline-block;width:22px;height:0;border-top:4px solid;vertical-align:middle;margin-right:8px}
.leg i.d{border-top-style:dashed;border-top-width:3px}
.chart{position:absolute;left:620px;top:182px;width:508px;height:272px}
.cap{position:absolute;left:620px;top:462px;width:508px;font-size:13px;line-height:1.35;color:#767676}
.bot{position:absolute;left:72px;right:72px;top:528px;border-top:1.5px solid #000;padding-top:20px;display:flex;gap:44px;font-size:24px;color:#3a3a3a}
.bot b{color:#7a2ff2;font-weight:800}
</style></head><body>
<div class="top"><div class="logo">OILRADAR</div><div class="url">__URL__</div></div>
<div class="eye">__EYE__</div><h1>__TITLE__</h1>
<div class="leg">__LEG__</div><div class="chart"><canvas id="c"></canvas></div><div class="cap">__CAP__</div>
<div class="bot">__FOOT__</div>
<script>
const K=__CHART__;
Promise.all(["400 13px Archivo","700 13px Archivo","600 14px Archivo"].map(f=>document.fonts.load(f))).then(()=>document.fonts.ready).then(()=>{
Chart.defaults.font.family="Archivo, sans-serif";Chart.defaults.font.size=13;Chart.defaults.color="#3a3a3a";
const grid={color:"#ececec",drawTicks:false},opt={responsive:true,maintainAspectRatio:false,animation:false,plugins:{legend:{display:false},tooltip:{enabled:false}}};
if(K.kind==="bar"){
  const lab={id:"v",afterDatasetsDraw(ch){const x=ch.ctx,z=ch.scales.x.getPixelForValue(0);x.save();x.fillStyle="#000";x.fillRect(z-.75,ch.chartArea.top,1.5,ch.chartArea.height);
    x.font="700 13px Archivo";x.textBaseline="middle";ch.getDatasetMeta(0).data.forEach((b,i)=>{const v=K.d[i];x.textAlign=v>=0?"left":"right";
    x.fillText((v>0?"+":v<0?"−":"")+Math.abs(v).toFixed(1),v>=0?b.x+6:b.x-6,b.y);});x.restore();}};
  const lo=Math.min(0,...K.d),hi=Math.max(0,...K.d),r=hi-lo;
  new Chart(c,{type:"bar",plugins:[lab],data:{labels:K.labels,datasets:[{data:K.d,backgroundColor:K.d.map(v=>v>=0?"#7a2ff2":"#000"),barThickness:17}]},
    options:{...opt,indexAxis:"y",scales:{x:{min:Math.floor(lo-r*.2),max:Math.ceil(hi+r*.2),grid,border:{display:false},ticks:{display:false}},
      y:{grid:{display:false},border:{display:false},ticks:{color:"#000",autoSkip:false,font:{size:14}}}}}});
}else{
  new Chart(c,{type:"line",data:{labels:K.labels,datasets:K.sets.map(s=>({label:s.n,data:s.d,borderColor:s.c,borderWidth:s.w||2.5,borderDash:s.dash?[6,5]:[],pointRadius:0,spanGaps:false,tension:.25}))},
    options:{...opt,layout:{padding:{top:6,right:4}},scales:{x:{grid:{display:false},border:{color:"#000"},ticks:{autoSkip:false,maxRotation:0,callback:(v,i)=>K.labels[i]}},
      y:{min:K.ymin,max:K.ymax,grid,border:{display:false},ticks:{maxTicksLimit:5,padding:8,callback:v=>v.toLocaleString("en-GB")+(K.suffix||"")}}}}});
}
});
</script></body></html>"""


def render(card, tmp):
    foot = "".join(f"<div><b>{a}</b>{b}</div>" for a, b in card["foot"])
    ch = card["chart"]
    leg = "" if ch["kind"] == "bar" else "".join(
        f'<span><i class="{"d" if x.get("dash") else ""}" style="border-color:{x["c"]}"></i>{x["n"]}</span>' for x in reversed(ch["sets"]))
    h = (HTML.replace("__URL__", card["url"]).replace("__EYE__", card["eyebrow"]).replace("__TITLE__", card["title"])
         .replace("__CAP__", card["cap"]).replace("__FOOT__", foot).replace("__LEG__", leg).replace("__CHART__", json.dumps(card["chart"])))
    if card.get("lang"):
        h = h.replace("<html>", f'<html lang="{card["lang"]}">')
    src = Path(tmp) / f"{card['key']}.html"
    src.write_text(h)
    out = OUT / f"{card['key']}.png"
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/prof",
                    "--window-size=1200,630", "--force-device-scale-factor=2", "--virtual-time-budget=10000",
                    f"--screenshot={out}", src.as_uri()], check=True, capture_output=True)
    print(f"{out.relative_to(ROOT)}  {out.stat().st_size / 1e3:.0f} kB")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cards = [gas(), overview(), flows(), europe(), asia(), suppliers(), balance(), calculator()]
    zh = dict(gas(), key="zh-gas-storage", lang="zh-CN", eyebrow="欧洲天然气储量监控", url="oilradar.io/zh/gas-storage",
              title="欧洲天然气储量，逐国每日更新", foot=[("每日", " GIE AGSI+ 数据"), ("8国", "及欧盟"), ("对比", "五年均值")])
    zh["chart"] = dict(zh["chart"], sets=[dict(x, n="五年均值") if x.get("dash") else x for x in zh["chart"]["sets"]])
    L = max(d["date"] for d in load("gas_storage.json")["countries"]["EU"]["data"] if d.get("full") is not None)
    zh["cap"] = f"欧盟天然气储量（%），储气季自4月1日起，截至{int(L[:4])}年{int(L[5:7])}月{int(L[8:])}日。来源：GIE AGSI+"
    with tempfile.TemporaryDirectory() as tmp:
        for c in cards + [zh]:
            render(c, tmp)


if __name__ == "__main__":
    main()
