"""
fetch_gas_storage.py
────────────────────
Тянет данные уровня ПХГ Европы с GIE AGSI+
и сохраняет в site/data/gas_storage.json

History goes back to HISTORY_START (2011) so the page can build a 5-year norm.
The backfill runs once per series; a series is marked "history_from" only after
its backfill succeeded, so a failed run is retried next time and leaves no gap.
"""

import json
import os
import sys
import time
import requests
from datetime import datetime, timedelta
from pathlib import Path

API_KEY  = os.environ.get("GIE_KEY", "")
if not API_KEY:
    sys.exit("FATAL: GIE_KEY secret is not set")
BASE_URL = "https://agsi.gie.eu/api"
HEADERS  = {"x-key": API_KEY}

HISTORY_START = "2011-01-01"

COUNTRIES = {
    "DE": "Germany",
    "IT": "Italy",
    "FR": "France",
    "NL": "Netherlands",
    "AT": "Austria",
    "PL": "Poland",
    "HU": "Hungary",
    "ES": "Spain",
    "UA": "Ukraine",
}

OUTPUT_PATH = Path(__file__).parent.parent / "site" / "data" / "gas_storage.json"


def fetch_range(code: str, date_from: str, date_to: str):
    """All rows for one series between two dates, or None if any page failed."""
    rows, page = [], 1
    while True:
        params = {
            # "EU" is GIE's own total for all EU storage (type=eu), not a country
            **({"type": "eu"} if code == "EU" else {"country": code}),
            "from": date_from,
            "to":   date_to,
            "size": 300,
            "page": page,
        }
        data = None
        for attempt in range(3):
            try:
                r = requests.get(BASE_URL, headers=HEADERS, params=params, timeout=60)
                r.raise_for_status()
                data = r.json()
                break
            except (requests.exceptions.RequestException, ValueError) as e:
                print(f"  ⚠️  {code} page {page} attempt {attempt + 1}: {e}")
                time.sleep(5 * (attempt + 1))
        if data is None:
            return None

        items = data.get("data", [])
        for item in items:
            rows.append({
                "date":         item.get("gasDayStart", ""),
                "full":         _num(item.get("full")),
                "gasInStorage": _num(item.get("gasInStorage")),
                "injection":    _num(item.get("injection")),
                "withdrawal":   _num(item.get("withdrawal")),
                "trend":        item.get("trend", ""),
            })
        if not items or page >= int(data.get("last_page", 1) or 1):
            break
        page += 1
        time.sleep(0.3)
    return rows


def _num(val):
    try:
        return round(float(val), 4) if val not in (None, "", "n/a", "-") else None
    except (ValueError, TypeError):
        return None


def update_series(code: str, old: dict, today: str) -> dict:
    rows = {r["date"]: r for r in old.get("data", []) if r.get("date")}
    history_from = old.get("history_from")

    # 1) one-time backfill back to HISTORY_START
    if history_from != HISTORY_START:
        end = min(rows) if rows else today
        print(f"     backfill {HISTORY_START} → {end}")
        back = fetch_range(code, HISTORY_START, end)
        if back is None:
            print("     backfill failed, will retry next run")
        else:
            for r in back:
                rows.setdefault(r["date"], r)
            history_from = HISTORY_START
            print(f"     backfill +{len(back)} rows")

    # 2) latest days (re-read the last 3 in case GIE revised them)
    start = (datetime.strptime(max(rows), "%Y-%m-%d") - timedelta(days=3)).strftime("%Y-%m-%d") if rows else HISTORY_START
    new = fetch_range(code, start, today) or []
    for r in new:
        rows[r["date"]] = r

    out = {"data": sorted(rows.values(), key=lambda x: x["date"])}
    if history_from:
        out["history_from"] = history_from
    print(f"     {len(out['data'])} records, {out['data'][0]['date'] if out['data'] else '-'} → "
          f"{out['data'][-1]['date'] if out['data'] else '-'} (+{len(new)} recent)")
    return out


def main():
    today = datetime.today().strftime("%Y-%m-%d")
    print(f"🔄  Loading GIE AGSI+  ({today})")

    existing = {}
    if OUTPUT_PATH.exists():
        with open(OUTPUT_PATH, encoding="utf-8") as f:
            existing = json.load(f).get("countries", {})
        print(f"  Loaded existing data ({OUTPUT_PATH.name})")

    result = {
        "updated_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source":     "GIE AGSI+  https://agsi.gie.eu",
        "countries":  {},
    }

    for code, name in COUNTRIES.items():
        print(f"  → {name} ({code})")
        result["countries"][code] = {"name": name, **update_series(code, existing.get(code, {}), today)}

    # EU total: GIE's official figure for all EU storage sites.
    # (An old self-computed aggregate, without "source", is dropped and refetched.)
    print("  → EU total (GIE)")
    old_eu = existing.get("EU", {})
    eu = update_series("EU", old_eu if old_eu.get("source") == "gie_eu" else {}, today)
    if not eu["data"]:
        sys.exit("FATAL: GIE returned no EU total")
    result["countries"]["EU"] = {"name": "Europe (aggregate)", "source": "gie_eu", **eu}

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))

    size_kb = OUTPUT_PATH.stat().st_size / 1024
    eu_last = eu["data"][-1]
    print(f"\n✅  Saved: {OUTPUT_PATH}  ({size_kb:.1f} KB)")
    print(f"   EU latest: {eu_last.get('date')} — {eu_last.get('full')}% full")


if __name__ == "__main__":
    main()
