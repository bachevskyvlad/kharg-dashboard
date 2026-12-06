"""
berth_v5.py — Kharg berth occupancy detector v5 (production).

Sentinel-1 IW VV (CDSE Sentinel Hub, gamma0-terrain, orthorectified, COPERNICUS_30) cropped
onto a 10 m UTM-39N grid per berth, coregistered to a per-berth reference, residual against a
rolling P20 background of the last 30 passes, per-side residual profile along the berth line.
Dates are exactly data/data_daily.json (orbit 35, same passes as tank and anchorage data).

Crop cache: every (date, berth) crop is downloaded from Sentinel Hub once and kept in Supabase
Storage (bucket berth_v5_cache, one crops/{date}.npz per date). Only new dates hit the API.

Modes
  --full         whole history: output from --from, background cache from --cache-from
  --incremental  extend the existing --out file with new dates (and recent NO_DATA retries)
  --selfcheck    prove incremental == full on the same dates (writes only to --out dir)

This script never writes to any database table. DB sync lives in berth_v5_db.py.

Env: CLIENT_ID, CLIENT_SECRET (CDSE; only needed when a date is not cached yet),
     SUPABASE_URL, SUPABASE_SERVICE_KEY (crop storage; local-only cache if absent).
"""

import os
import sys
import csv
import json
import time
import argparse
from pathlib import Path
from datetime import datetime, timedelta
from collections import deque, Counter

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from berth_detect_core import (  # noqa: E402
    BERTH_COORDS, RESOLUTION, V5_THR_DB, v5_grid, coreg, detect_ships,
    v5_class, v5_point_lonlat,
)

ROOT       = Path(__file__).parent.parent
BERTHS     = list(BERTH_COORDS)
ORBITS     = [35]
BUCKET     = "berth_v5_cache"

REF_N       = 15      # first N cached crops → reference image (median)
BG_N        = 30      # background: last N coregistered passes before the date
BG_MIN      = 10      # fewer prior passes than this → status NO_BG
MAX_NAN     = 0.10    # crop with more nodata than this → NO_DATA (partial footprint)
MATCH_M     = 150.0   # same-side hull centre closer than this = same ship
LOAD_MIN_M  = 200.0   # hulls shorter than this are written but never loadings
RETRY_DAYS  = 14      # recent dates without a scene are not cached and are retried

NOTE = ("Sentinel-1 IW VV, orbit 35, same pass as tank and anchorage data. 10 m UTM-39N crops, "
        "coregistered, rolling P20 background. Vessel class by hull length "
        "(>=300 m VLCC, 200-300 m SuezAframax).")


# ── Sentinel Hub ──────────────────────────────────────────────────────────────

def _sh_config():
    from sentinelhub import SHConfig
    cfg = SHConfig()
    cfg.sh_client_id     = os.environ.get("CLIENT_ID") or ""
    cfg.sh_client_secret = os.environ.get("CLIENT_SECRET") or ""
    cfg.sh_token_url = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    cfg.sh_base_url  = "https://sh.dataspace.copernicus.eu"
    if not cfg.sh_client_id or not cfg.sh_client_secret:
        sys.exit("FATAL: CLIENT_ID and CLIENT_SECRET must be set to fetch uncached dates")
    return cfg


def fetch_crop(date_str, grid, cfg, retries=3):
    """VV gamma0-terrain linear power on the berth UTM grid → dB (NaN = nodata)."""
    from sentinelhub import (SentinelHubRequest, DataCollection, MimeType, MosaickingOrder,
                             BBox, CRS)
    from sar_evalscript import SAR_EVALSCRIPT, linear_to_db
    col = DataCollection.SENTINEL1_IW.define_from(
        "s1iw_cdse_berth_v5", service_url="https://sh.dataspace.copernicus.eu")
    x0, y0, x1, y1 = grid["bbox"]
    bbox = BBox(bbox=[x0, y0, x1, y1], crs=CRS.UTM_39N)
    last_exc = None
    for attempt in range(retries):
        try:
            req = SentinelHubRequest(
                evalscript=SAR_EVALSCRIPT,
                input_data=[SentinelHubRequest.input_data(
                    data_collection=col,
                    time_interval=(f"{date_str}T00:00:00Z", f"{date_str}T23:59:59Z"),
                    mosaicking_order=MosaickingOrder.MOST_RECENT,
                    other_args={
                        "processing": {"orthorectify": True,
                                       "backCoeff": "GAMMA0_TERRAIN",
                                       "demInstance": "COPERNICUS_30"},
                        "dataFilter": {"orbitDirection": "DESCENDING"},
                    },
                )],
                responses=[SentinelHubRequest.output_response("default", MimeType.TIFF)],
                bbox=bbox, resolution=(RESOLUTION, RESOLUTION), config=cfg,
            )
            data = req.get_data()
            if not data:
                return None
            lin = np.asarray(data[0]).squeeze().astype(np.float32)
            if lin.shape != (grid["h"], grid["w"]):
                raise RuntimeError(f"unexpected tile shape {lin.shape}, "
                                   f"expected {(grid['h'], grid['w'])}")
            return linear_to_db(lin)
        except Exception as exc:
            last_exc = exc
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Sentinel Hub request failed for {date_str}: {last_exc}")


# ── Crop store: local dir + Supabase Storage ─────────────────────────────────

class CropStore:
    """crops/{date}.npz in a private Supabase Storage bucket, mirrored in a local dir."""

    def __init__(self, local_dir, url="", key=""):
        self.local = Path(local_dir)
        self.local.mkdir(parents=True, exist_ok=True)
        self.url = url.rstrip("/")
        self.key = key
        self.remote_dates = None
        if self.remote:
            self._ensure_bucket()

    @property
    def remote(self):
        return bool(self.url and self.key)

    def _h(self, extra=None):
        h = {"apikey": self.key, "Authorization": f"Bearer {self.key}"}
        h.update(extra or {})
        return h

    def _ensure_bucket(self):
        import requests
        r = requests.post(f"{self.url}/storage/v1/bucket", headers=self._h(),
                          json={"id": BUCKET, "name": BUCKET, "public": False}, timeout=30)
        if r.status_code not in (200, 201) and "already exists" not in r.text.lower() \
                and "duplicate" not in r.text.lower() and r.status_code != 409:
            raise RuntimeError(f"bucket create failed: HTTP {r.status_code} {r.text[:200]}")

    def list_remote(self):
        if self.remote_dates is not None:
            return self.remote_dates
        import requests
        found, offset = set(), 0
        while True:
            r = requests.post(f"{self.url}/storage/v1/object/list/{BUCKET}", headers=self._h(),
                              json={"prefix": "crops", "limit": 1000, "offset": offset,
                                    "sortBy": {"column": "name", "order": "asc"}}, timeout=60)
            r.raise_for_status()
            rows = r.json()
            found |= {x["name"][:-4] for x in rows if x["name"].endswith(".npz")}
            if len(rows) < 1000:
                break
            offset += 1000
        self.remote_dates = found
        return found

    @staticmethod
    def _decode(raw):
        import io
        z = np.load(io.BytesIO(raw))
        return {k: z[k] for k in z.files if k != "_ok"}

    def get(self, date):
        """{berth: array} for a stored date (missing berth = no data); None if never stored."""
        p = self.local / f"{date}.npz"
        if p.exists():
            return self._decode(p.read_bytes())
        legacy = self._legacy(date)
        if legacy is not None:
            return legacy
        if self.remote and date in self.list_remote():
            import requests
            r = requests.get(f"{self.url}/storage/v1/object/{BUCKET}/crops/{date}.npz",
                             headers=self._h(), timeout=60)
            r.raise_for_status()
            p.write_bytes(r.content)
            return self._decode(r.content)
        return None

    def _legacy(self, date):
        """Per-berth .npy/.nodata files from the v5 test runs (Actions cache)."""
        out, seen = {}, 0
        for b in BERTHS:
            npy, nod = self.local / f"{date}_{b}.npy", self.local / f"{date}_{b}.nodata"
            if npy.exists():
                out[b] = np.load(npy); seen += 1
            elif nod.exists():
                seen += 1
        return out if seen == len(BERTHS) else None

    def put(self, date, arrays):
        import io
        buf = io.BytesIO()
        np.savez_compressed(buf, _ok=np.zeros(1, np.int8), **arrays)   # empty npz is unreadable
        raw = buf.getvalue()
        (self.local / f"{date}.npz").write_bytes(raw)
        if self.remote and date not in self.list_remote():
            import requests
            r = requests.post(f"{self.url}/storage/v1/object/{BUCKET}/crops/{date}.npz",
                              headers=self._h({"Content-Type": "application/octet-stream",
                                               "x-upsert": "true"}), data=raw, timeout=120)
            r.raise_for_status()
            self.list_remote().add(date)


class Loader:
    """Per-date crops for all berths; store → Sentinel Hub (only if not stored)."""

    def __init__(self, store, grids, today):
        self.store, self.grids, self.today = store, grids, today
        self.memo, self.cfg, self.fetched = {}, None, 0

    def get(self, date):
        if date in self.memo:
            return self.memo[date]
        stored = self.store.get(date)
        if stored is not None:
            res = {b: stored.get(b) for b in BERTHS}
            if self.store.remote and date not in self.store.list_remote():
                self.store.put(date, {b: a for b, a in res.items() if a is not None})
        else:
            if self.cfg is None:
                self.cfg = _sh_config()
            res = {}
            for b in BERTHS:
                db = fetch_crop(date, self.grids[b], self.cfg)
                if db is None or np.isnan(db).mean() > MAX_NAN:
                    res[b] = None
                else:
                    res[b] = np.where(np.isnan(db), np.nanmedian(db), db).astype(np.float32)
            self.fetched += 1
            recent = (datetime.strptime(self.today, "%Y-%m-%d") -
                      datetime.strptime(date, "%Y-%m-%d")).days < RETRY_DAYS
            if not (recent and any(a is None for a in res.values())):
                self.store.put(date, {b: a for b, a in res.items() if a is not None})
        self.memo[date] = res
        return res

    def crop(self, berth):
        return lambda d: self.get(d)[berth]


# ── Detection over a date sequence ───────────────────────────────────────────

def build_ref(get_crop, all_dates):
    arrs = []
    for d in all_dates:
        c = get_crop(d)
        if c is not None:
            arrs.append(c)
        if len(arrs) == REF_N:
            break
    if not arrs:
        return None
    return np.median(np.stack(arrs), axis=0)


def fresh_state():
    return {"hist": deque(maxlen=BG_N), "prev": [], "seq": 0}


def _visit_seq(berth, passes):
    pre, mx = berth[:2], 0
    for p in passes:
        b = p.get(berth, {})
        for h in list(b.get("hulls", [])) + list(b.get("departed", [])):
            vid = h.get("visit_id") or ""
            if vid.startswith(pre) and vid[2:].isdigit():
                mx = max(mx, int(vid[2:]))
    return mx


def rebuild_state(berth, get_crop, all_dates, d0, ref, base_passes):
    """State a sequential run would have just before d0, from cached crops + earlier passes."""
    got = []
    for d in reversed([x for x in all_dates if x < d0]):
        c = get_crop(d)
        if c is None:
            continue
        al, _ = coreg(c, ref)
        if al is None:
            continue
        got.append(al)
        if len(got) == BG_N:
            break
    prev = []
    for p in reversed(base_passes):
        b = p.get(berth, {})
        if b.get("status") == "OK":
            prev = [h for h in b["hulls"] if h["len_m"] >= LOAD_MIN_M]
            break
    return {"hist": deque(reversed(got), maxlen=BG_N), "prev": prev,
            "seq": _visit_seq(berth, base_passes)}


def process_dates(berth, grid, dates, get_crop, ref, state):
    hist, prev, seq = state["hist"], state["prev"], state["seq"]
    recs = {}
    for d in dates:
        rec = dict(status="OK", shift_px=None, shift_yx=None, hulls=[], departed=[])
        recs[d] = rec
        crop = get_crop(d)
        if crop is None:
            rec["status"] = "NO_DATA"
            continue
        al, sh = coreg(crop, ref)
        rec["shift_px"] = round(float(np.hypot(*sh)), 2)
        rec["shift_yx"] = [round(float(sh[0]), 2), round(float(sh[1]), 2)]
        if al is None:
            rec["status"] = "BAD_COREG"
            continue
        if len(hist) < BG_MIN:
            rec["status"] = "NO_BG"
            hist.append(al)
            continue
        bg = np.percentile(np.stack(hist), 20, axis=0)
        ships, resid, profs = detect_ships(al, bg, grid["along"], grid["dist"], grid["side"], grid["L"])
        hist.append(al)
        rec["profiles"] = profs
        hulls = []
        for sp in ships:
            m = ((grid["side"] == sp["side"]) & (grid["dist"] >= 15) & (grid["dist"] <= 115) &
                 (grid["along"] >= sp["start_m"]) & (grid["along"] < sp["end_m"]) &
                 (resid > V5_THR_DB))
            dd = grid["dist"][m] if m.any() else np.array([65.0])
            perp = float(np.median(dd))
            width = float(max(dd.max() - dd.min(), 10.0))
            pos = (sp["start_m"] + sp["end_m"]) / 2
            lon, lat = v5_point_lonlat(grid, pos, sp["side"], perp)
            hulls.append(dict(
                side=sp["side"], perp_m=round(perp, 1), pos_m=round(pos, 1),
                lon=round(lon, 6), lat=round(lat, 6), len_m=float(sp["len_m"]),
                width_m=round(width, 1), aspect=round(sp["len_m"] / width, 2),
                **{"class": v5_class(sp["len_m"])},
                new_load=False, arrived=False, visit_id="",
                start_m=sp["start_m"], end_m=sp["end_m"], max_resid_db=sp["max_resid_db"]))
        used = set()
        for h in hulls:
            if h["len_m"] < LOAD_MIN_M:
                continue        # <200 m spots take no part in matching
            best, bd = None, MATCH_M
            for j, q in enumerate(prev):
                if q["side"] == h["side"] and j not in used and abs(q["pos_m"] - h["pos_m"]) < bd:
                    best, bd = j, abs(q["pos_m"] - h["pos_m"])
            if best is not None:
                used.add(best)
                h["visit_id"] = prev[best]["visit_id"]
            else:
                h["arrived"] = True
                h["new_load"] = True
                seq += 1
                h["visit_id"] = f"{berth[:2]}{seq:04d}"
        rec["hulls"] = hulls
        rec["departed"] = [dict(side=q["side"], pos_m=q["pos_m"], len_m=q["len_m"],
                                **{"class": q["class"]}, visit_id=q["visit_id"])
                           for j, q in enumerate(prev) if j not in used]
        prev = [h for h in hulls if h["len_m"] >= LOAD_MIN_M]
    state["prev"], state["seq"] = prev, seq
    return recs


def make_pass(date, per_berth):
    pe = {"date": date, "orbit": ORBITS[0]}
    sts = {per_berth[b]["status"] for b in BERTHS}
    pe["status"] = sts.pop() if len(sts) == 1 else "MIXED"
    pe["shift_px"] = max([per_berth[b]["shift_px"] or 0.0 for b in BERTHS])
    for b in BERTHS:
        r = per_berth[b]
        pe[b] = {"det": ("OCC" if r["hulls"] else "EMP") if r["status"] == "OK" else r["status"],
                 "status": r["status"], "shift_px": r["shift_px"], "shift_yx": r["shift_yx"],
                 "hulls": r["hulls"], "departed": r["departed"]}
    return pe


# ── Everything below the passes array is derived from it ─────────────────────

def assemble(passes, today, params):
    loadings, hull_log = [], []
    for p in passes:
        for b in BERTHS:
            for h in p[b]["hulls"]:
                hull_log.append((p["date"], b, h))
                if h["new_load"]:
                    loadings.append(dict(
                        date=p["date"], orbit=p["orbit"], berth=b, side=h["side"],
                        pos_m=h["pos_m"], lon=h["lon"], lat=h["lat"], len_m=h["len_m"],
                        **{"class": h["class"]}, visit_id=h["visit_id"],
                        start_m=h["start_m"], end_m=h["end_m"], max_resid_db=h["max_resid_db"]))
    visits = {}
    for d, b, h in hull_log:
        if not h["visit_id"]:
            continue
        v = visits.setdefault(h["visit_id"], dict(
            visit_id=h["visit_id"], berth=b, side=h["side"], first_date=d, last_date=d,
            n_passes=0, max_len_m=0.0))
        v["last_date"] = d
        v["n_passes"] += 1
        v["max_len_m"] = max(v["max_len_m"], h["len_m"])
    for v in visits.values():
        v["class"] = "VLCC" if v["max_len_m"] >= 300 else "SuezAframax"
    visits = sorted(visits.values(), key=lambda v: v["first_date"])

    t = datetime.strptime(today, "%Y-%m-%d")
    cut = (t - timedelta(days=28)).strftime("%Y-%m-%d")
    l4 = [l for l in loadings if l["date"] >= cut]
    last = loadings[-1] if loadings else None
    avg = {}
    for b in BERTHS:
        dur = [(datetime.strptime(v["last_date"], "%Y-%m-%d") -
                datetime.strptime(v["first_date"], "%Y-%m-%d")).days
               for v in visits if v["berth"] == b and v["first_date"] >= "2025-01-01"]
        avg[b] = round(sum(dur) / len(dur), 1) if dur else None
    metrics = {
        "loadings_4w": {"total": len(l4),
                        "VLCC": sum(l["class"] == "VLCC" for l in l4),
                        "SuezAframax": sum(l["class"] == "SuezAframax" for l in l4)},
        "last_ship": ({k: last[k] for k in ("date", "berth", "class", "len_m")} if last else None),
        "days_since_loading": ((t - datetime.strptime(last["date"], "%Y-%m-%d")).days if last else None),
        "avg_visit_days_2025": avg,
    }
    return {"generated": today, "version": "v5.0", "note": NOTE, "berths": BERTHS,
            "passes": passes, "loadings": loadings, "visits": visits, "metrics": metrics,
            "params": params}


def params_dict(a):
    return dict(thr_db=V5_THR_DB, min_len_m=120, load_min_len_m=LOAD_MIN_M, match_m=MATCH_M,
                ref_n=REF_N, bg_n=BG_N, bg_min=BG_MIN, max_nan=MAX_NAN, split_m=450,
                orbits=ORBITS, date_from=a.date_from, cache_from=a.cache_from)


def write_aux(passes, csv_path, prof_path, prof_src):
    if csv_path:
        rows = []
        for p in passes:
            for b in BERTHS:
                r = p[b]
                for s in (1, -1):
                    ss = sorted([h for h in r["hulls"] if h["side"] == s], key=lambda h: -h["len_m"])
                    top = ss[0] if ss else None
                    rows.append(dict(
                        date=p["date"], berth=b, side=s, status=r["status"], shift_px=r["shift_px"],
                        n_ships=len(ss) if r["status"] == "OK" else "",
                        len_m=top["len_m"] if top else "", start_m=top["start_m"] if top else "",
                        end_m=top["end_m"] if top else "", max_resid_db=top["max_resid_db"] if top else ""))
        Path(csv_path).parent.mkdir(parents=True, exist_ok=True)
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["date", "berth", "side", "status", "shift_px", "n_ships",
                                              "len_m", "start_m", "end_m", "max_resid_db"])
            w.writeheader(); w.writerows(rows)
    if prof_path:
        arrs = {}
        keep = {p["date"] for p in passes}
        for b in BERTHS:
            for d, rec in prof_src[b].items():
                if d in keep:
                    for sd, (prof, bins) in rec.get("profiles", {}).items():
                        k = f"{d}__{b}__{sd:+d}"
                        arrs[k + "__prof"] = prof.astype(np.float32)
                        arrs[k + "__bins"] = bins.astype(np.float32)
        Path(prof_path).parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(prof_path, **arrs)


# ── Runs ─────────────────────────────────────────────────────────────────────

def _dates(a, today):
    all_dates = json.loads(Path(a.dates_file).read_text())["dates"]
    hi = min(today, a.until) if a.until else today
    return sorted({d for d in all_dates if a.cache_from <= d <= hi})


def _make_loader(a, grids, today):
    store = CropStore(a.cache_dir, os.environ.get("SUPABASE_URL") or "",
                      os.environ.get("SUPABASE_SERVICE_KEY") or "")
    if not store.remote:
        print("  [warn] SUPABASE_URL/SUPABASE_SERVICE_KEY not set — crop cache is local only")
    return Loader(store, grids, today)


def run_full(a, today):
    dates = _dates(a, today)
    grids = {b: v5_grid(b) for b in BERTHS}
    ld = _make_loader(a, grids, today)
    print(f"v5 full: {len(dates)} dates {dates[0]} → {dates[-1]} "
          f"(output from {a.date_from}, background from {a.cache_from})")
    res = {}
    for b in BERTHS:
        gc = ld.crop(b)
        ref = build_ref(gc, dates)
        res[b] = process_dates(b, grids[b], dates, gc, ref, fresh_state())
    out_dates = [d for d in dates if d >= a.date_from]
    passes = [make_pass(d, {b: res[b][d] for b in BERTHS}) for d in out_dates]
    print(f"  fetched from Sentinel Hub: {ld.fetched} date(s); rest from store/cache")
    return assemble(passes, today, params_dict(a)), res


def run_incremental(a, today):
    out = Path(a.out)
    if not out.exists():
        sys.exit(f"FATAL: {out} not found — run --full first")
    base = json.loads(out.read_text())
    if base.get("version", "").split("-")[0] != "v5.0":
        sys.exit(f"FATAL: {out} is not a v5 file (version={base.get('version')}) — run --full first")
    dates = _dates(a, today)
    bp = base["passes"]
    last = max(p["date"] for p in bp)
    cutoff = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=RETRY_DAYS)).strftime("%Y-%m-%d")
    new = [d for d in dates if d > last]
    retry = [p["date"] for p in bp if p["date"] >= cutoff and any(p[b]["status"] == "NO_DATA" for b in BERTHS)]
    todo = sorted(set(new) | set(retry))
    if not todo:
        print(f"v5 incremental: nothing new (last pass {last}, data_daily up to {dates[-1]})")
        return None, None
    d0 = todo[0]
    grids = {b: v5_grid(b) for b in BERTHS}
    ld = _make_loader(a, grids, today)
    keep = [p for p in bp if p["date"] < d0]
    run_dates = [d for d in dates if d >= d0]
    print(f"v5 incremental: reprocessing {len(run_dates)} date(s) from {d0} (new {len(new)}, retry {len(retry)})")
    res = {}
    for b in BERTHS:
        gc = ld.crop(b)
        ref = build_ref(gc, dates)
        state = rebuild_state(b, gc, dates, d0, ref, keep)
        res[b] = process_dates(b, grids[b], run_dates, gc, ref, state)
    passes = keep + [make_pass(d, {b: res[b][d] for b in BERTHS}) for d in run_dates if d >= a.date_from]
    print(f"  fetched from Sentinel Hub: {ld.fetched} date(s); rest from store/cache")
    return assemble(passes, today, params_dict(a)), res


def _strip(obj):
    o = dict(obj)
    o.pop("generated", None)
    return json.dumps(o, sort_keys=True)


def selfcheck(a, today):
    """full(until=X) + incremental to today  ==  full to today (bit for bit, minus 'generated')."""
    dates = _dates(a, today)
    out_dates = [d for d in dates if d >= a.date_from]
    if len(out_dates) < 12:
        sys.exit("selfcheck needs >= 12 output dates")
    until = out_dates[-8]
    tmp = Path(a.out)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    a.until = until
    part, _ = run_full(a, today)
    tmp.write_text(json.dumps(part, separators=(",", ":")))
    a.until = None
    inc, _ = run_incremental(a, today)
    full, _ = run_full(a, today)
    ok = inc is not None and _strip(inc) == _strip(full)
    print(f"SELFCHECK incremental(until {until} → {dates[-1]}) == full: {'PASS' if ok else 'FAIL'}")
    if not ok:
        for i, (x, y) in enumerate(zip(inc["passes"], full["passes"])):
            if json.dumps(x, sort_keys=True) != json.dumps(y, sort_keys=True):
                print(f"  first differing pass: {x['date']} (index {i})")
                break
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--full", action="store_true")
    g.add_argument("--incremental", action="store_true")
    g.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "site" / "data" / "berth_occupancy.json"))
    ap.add_argument("--from", dest="date_from", default="2024-01-01")
    ap.add_argument("--cache-from", default="2023-07-01")
    ap.add_argument("--until", default=None)
    ap.add_argument("--dates-file", default=str(ROOT / "site" / "data" / "data_daily.json"))
    ap.add_argument("--cache-dir", default=str(ROOT / "scripts" / "berth_v5_data" / "cache"))
    ap.add_argument("--csv", default=None)
    ap.add_argument("--profiles", default=None)
    a = ap.parse_args()
    today = datetime.utcnow().strftime("%Y-%m-%d")

    if a.selfcheck:
        selfcheck(a, today)
        return
    obj, res = run_full(a, today) if a.full else run_incremental(a, today)
    if obj is None:
        return
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(obj, separators=(",", ":")))
    write_aux(obj["passes"], a.csv, a.profiles, res)
    c = Counter(p[b]["status"] for p in obj["passes"] for b in BERTHS)
    print(f"Saved {out} ({len(obj['passes'])} passes, {len(obj['loadings'])} loadings, "
          f"{len(obj['visits'])} visits; last pass {obj['passes'][-1]['date']}); statuses {dict(c)}")


if __name__ == "__main__":
    main()
