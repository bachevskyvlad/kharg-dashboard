"""
berth_v5_db.py — sync of data/berth_occupancy.json (v5) into the Supabase table berth_occupancy.

Subcommands (CLAUDE.md §C: any DB write/delete/migration only after
 (1) backup CSV committed, (2) dry-run summary shown, (3) go from K):

  backup   read-only. Dump the whole live table to a CSV (commit it).
  dryrun   read-only. Compare the live table with the rows v5 would write; per-year summary.
  write    upserts v5 rows. Refuses to run without --go-from-K, a committed backup CSV and a
           committed dry-run summary. --purge-legacy additionally deletes live rows that v5
           does not produce (orbit 101, dates outside data_daily.json).

Row mapping (table columns: date, orbit, berth, det, length_m, aspect), one row per
(date, orbit, berth) for every berth with status OK: det = EMP | OCC; length_m / aspect of the
longest hull. NO_DATA / BAD_COREG / NO_BG berths are not written.

Env: SUPABASE_URL; reads use SUPABASE_KEY or SUPABASE_SERVICE_KEY; writes use SUPABASE_SERVICE_KEY.
"""

import os
import sys
import csv
import json
import argparse
import subprocess
import urllib.request
import urllib.error
from pathlib import Path
from collections import Counter, defaultdict

ROOT   = Path(__file__).parent.parent
TABLE  = "berth_occupancy"
BERTHS = ["sea_island", "east_t_head", "southeast_pier"]
DIR    = ROOT / "scripts" / "berth_v5_data"
COLS   = ["date", "orbit", "berth", "det", "length_m", "aspect"]


def _env():
    url = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
    if not url:
        sys.exit("FATAL: SUPABASE_URL not set")
    return url


def _req(method, path, key, body=None, extra=None):
    h = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    h.update(extra or {})
    req = urllib.request.Request(f"{_env()}/rest/v1/{path}", method=method, headers=h,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        sys.exit(f"FATAL: {method} {path[:80]} → HTTP {e.code}: {e.read().decode(errors='replace')[:500]}")


def read_table():
    key = os.environ.get("SUPABASE_SERVICE_KEY") or os.environ.get("SUPABASE_KEY") or ""
    if not key:
        sys.exit("FATAL: SUPABASE_KEY or SUPABASE_SERVICE_KEY not set")
    rows, off = [], 0
    while True:
        chunk = _req("GET", f"{TABLE}?select=*&order=date.asc,orbit.asc,berth.asc&limit=1000&offset={off}", key)
        rows += chunk
        if len(chunk) < 1000:
            return rows
        off += 1000


def v5_rows(passes, since=None):
    out = {}
    for p in passes:
        if since and p["date"] < since:
            continue
        for b in BERTHS:
            r = p[b]
            if r.get("status") != "OK":
                continue
            top = max(r["hulls"], key=lambda h: h["len_m"]) if r["hulls"] else None
            out[(p["date"], int(p["orbit"]), b)] = {
                "date": p["date"], "orbit": int(p["orbit"]), "berth": b,
                "det": "OCC" if r["hulls"] else "EMP",
                "length_m": top["len_m"] if top else None,
                "aspect": top["aspect"] if top else None}
    return out


def load_v5(path):
    d = json.loads(Path(path).read_text())
    if not str(d.get("version", "")).startswith("v5"):
        sys.exit(f"FATAL: {path} is not a v5 file (version={d.get('version')})")
    return d["passes"]


def _key(r):
    return (str(r["date"]), int(r["orbit"]), r["berth"])


def cmd_backup(a):
    rows = read_table()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = list(rows[0].keys()) if rows else COLS
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader(); w.writerows(rows)
    print(f"backup: {len(rows)} rows → {out}")


def cmd_dryrun(a):
    live = read_table()
    new = v5_rows(load_v5(a.json))
    live_by = {_key(r): r for r in live}
    yrs = sorted({k[0][:4] for k in list(live_by) + list(new)})
    L = defaultdict(Counter)
    for k, r in live_by.items():
        y = k[0][:4]
        L[y]["live"] += 1
        L[y][f"live_o{k[1]}"] += 1
        if k in new:
            L[y]["overlap"] += 1
            if (r.get("det") or "") != new[k]["det"]:
                L[y]["det_changes"] += 1
        else:
            L[y]["legacy_left"] += 1
    for k in new:
        L[k[0][:4]]["v5"] += 1
        if k not in live_by:
            L[k[0][:4]]["added"] += 1
    lines = ["# berth_occupancy — dry run (v5 → Supabase)", "",
             f"Live table: {len(live)} rows. v5 would write: {len(new)} rows "
             f"(berth status OK only; one row per date, orbit, berth).", "",
             "| year | live now | of which orbit 35 | of which other orbit | v5 rows | same key (overwritten) | det changes | new keys | live rows v5 does not produce |",
             "|---|---|---|---|---|---|---|---|---|"]
    tot = Counter()
    for y in yrs:
        c = L[y]
        o35 = c["live_o35"]
        oth = c["live"] - o35
        lines.append(f"| {y} | {c['live']} | {o35} | {oth} | {c['v5']} | {c['overlap']} | "
                     f"{c['det_changes']} | {c['added']} | {c['legacy_left']} |")
        tot.update({"live": c["live"], "o35": o35, "oth": oth, "v5": c["v5"], "ov": c["overlap"],
                    "dc": c["det_changes"], "add": c["added"], "leg": c["legacy_left"]})
    lines.append(f"| **total** | {tot['live']} | {tot['o35']} | {tot['oth']} | {tot['v5']} | "
                 f"{tot['ov']} | {tot['dc']} | {tot['add']} | {tot['leg']} |")
    lines += ["", "Rows after `write` (upsert only): "
              f"{tot['live'] + tot['add']}  (= live + new keys).",
              f"Rows after `write --purge-legacy`: {tot['v5']}  (= exactly the v5 rows)."]
    text = "\n".join(lines) + "\n"
    print(text)
    Path(a.md).parent.mkdir(parents=True, exist_ok=True)
    Path(a.md).write_text(text)


def _committed(path):
    r = subprocess.run(["git", "ls-files", "--error-unmatch", str(path)], cwd=ROOT,
                       capture_output=True)
    return r.returncode == 0


def cmd_write(a):
    if not a.go_from_k:
        sys.exit("REFUSED: DB write needs --go-from-K (CLAUDE.md §C: backup CSV → dry-run → go from K)")
    for need in (a.backup_csv, a.dryrun_md):
        if not _committed(need):
            sys.exit(f"REFUSED: {need} is not committed — backup CSV and dry-run summary must be in git first")
    key = os.environ.get("SUPABASE_SERVICE_KEY") or ""
    if not key:
        sys.exit("FATAL: SUPABASE_SERVICE_KEY not set")
    rows = list(v5_rows(load_v5(a.json), a.since).values())
    if not rows:
        print("nothing to write"); return
    for i in range(0, len(rows), 500):
        _req("POST", f"{TABLE}?on_conflict=date,orbit,berth", key, rows[i:i + 500],
             {"Prefer": "resolution=merge-duplicates,return=minimal"})
    print(f"DB write OK: {len(rows)} rows upserted (since {a.since or 'beginning'})")
    if a.purge_legacy:
        keep = set(v5_rows(load_v5(a.json)))
        legacy = [r for r in read_table() if _key(r) not in keep]
        groups = defaultdict(list)
        for r in legacy:
            groups[(int(r["orbit"]), r["berth"])].append(str(r["date"]))
        for (orb, berth), ds in groups.items():
            for i in range(0, len(ds), 100):
                inlist = ",".join(ds[i:i + 100])
                _req("DELETE", f"{TABLE}?orbit=eq.{orb}&berth=eq.{berth}&date=in.({inlist})", key,
                     extra={"Prefer": "return=minimal"})
        print(f"purge-legacy: {len(legacy)} rows deleted")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup"); b.add_argument("--out", default=str(DIR / "backup" / "berth_occupancy_pre_v5.csv"))
    d = sub.add_parser("dryrun")
    d.add_argument("--json", default=str(ROOT / "site" / "data" / "berth_occupancy.json"))
    d.add_argument("--md", default=str(DIR / "db_dryrun.md"))
    w = sub.add_parser("write")
    w.add_argument("--json", default=str(ROOT / "site" / "data" / "berth_occupancy.json"))
    w.add_argument("--since", default=None)
    w.add_argument("--purge-legacy", action="store_true")
    w.add_argument("--go-from-K", dest="go_from_k", action="store_true")
    w.add_argument("--backup-csv", default=str(DIR / "backup" / "berth_occupancy_pre_v5.csv"))
    w.add_argument("--dryrun-md", default=str(DIR / "db_dryrun.md"))
    a = ap.parse_args()
    {"backup": cmd_backup, "dryrun": cmd_dryrun, "write": cmd_write}[a.cmd](a)


if __name__ == "__main__":
    main()
