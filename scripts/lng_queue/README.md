# lng_queue — LNG-carrier-size ships waiting off EU LNG import terminals (Sentinel-1)

Daily production updater for the series built and validated in research stream `r8_queues` (2026-12-26).
Output: `site/data/lng_queue.json`. State: `state/obs.csv.gz` (one row per pass × site).

## What it counts
On every Sentinel-1 pass, the number of ships 250–370 m long (apparent length on the radar image) inside 21 waiting areas
(anchorages) off 17 EU/UK LNG import terminals. Sentinel-1 cannot tell an LNG carrier from a bulker, VLCC or container ship of
the same size: the series counts **LNG-carrier-size ships**. In general anchorages (Westhinder, Jade, Fos, Barcelona) LNG
carriers are a minority; the clean signal is where the area is LNG-dedicated or the queue is big (offshore Cádiz, Sagunto,
Milford, Revithoussa).

## Method (identical to the research; frozen in `config.json` + `static_masks.npz`)
1. **Passes.** Planetary Computer STAC, collection `sentinel-1-rtc` only (never CDSE), items intersecting each site's box
   (polygon + 200 m). Items grouped into one pass by 10-minute bucket and relative orbit; up to 4 slices mosaicked, stop when
   99.5 % of the polygon has data.
2. **Pixels.** Server-side crop of VV on a fixed 10 m UTM grid per site (PC data API `/item/crop`, nearest resampling),
   dB floored at −8 dB, stored as u8 = dB·4 + 140. Grids are frozen in `config.json` (`grid`), polygons in `polygons`.
3. **Ships.** Static mask (pixels bright on > 20 % of passes at −3 dB or > 50 % at −8 dB, dilated 3 px; built once in the
   research from 2019–2026 passes, frozen). Pixels above −8 dB inside the polygon and off the mask, 3×3 closing, 8-connected
   components; a ship = peak ≥ 0 dB and ≥ 6 px; length from second moments after a 3×3 opening:
   L = 10·√(12·λ₁) + 10 m. `n_lng` = 250 ≤ L ≤ 370 m. (Rough-sea passes: as in the research, only pixels above the lowest of
   −8/−3/0/+5 dB that leaves ≤ 40,000 px in the polygon + 5 px are used.)
4. **Valid pass.** ≥ 95 % of the polygon has data and clutter (share of non-ship bright pixels) < site median + 0.004
   (median frozen per site, `clutter_median`).
5. **Weekly** (`weekly`): per site the mean `n_lng` over its valid passes in the week (Saturday–Friday, labelled by the Friday);
   a region = sum over its sites, **only in weeks where every site of the region has a valid pass** (research `n_lng_full`),
   otherwise null. No gap filling, no interpolation. Weeks from 2019-01-04.
6. **Norm** (`norm`): for each ISO week number of the Friday (1–53), mean / min / max of the weekly EU total over the ISO years
   2019 … last full year (`norm_years`; the last full year = year of the newest pass − 1, until a pass on 31 Dec). Weeks where
   the EU total is null are left out; week 53 exists only in 2020.
7. **Latest** (`latest`): the research daily as-of value. Newest day D (≤ newest pass) such that every site has a valid pass in
   D−13 … D; per site the mean of its daily means over those 14 days; EU = sum. The research stamps the same value D+2
   (Planetary Computer publishes RTC ~1–2 days after the pass); the JSON shows D. `eu_norm` = the weekly norm mean averaged
   over the 14 days of the window. `by_site[].pass_utc` = the newest valid pass of the site inside the window.

Regions: `iberia` (cadiz_off, cadiz, huelva, cartagena, sagunto, bilbao, mugardos, barcelona, sines), `nwe` (westhinder,
oostdyck, gate, dunkerque, montoir, jade_outer), `uk` (grain, milford), `med` (fos, revithoussa), `baltic` (swinoujscie,
klaipeda), `eu` = all 21. In 2022–2024 (Sentinel-1B lost, 5–12-day revisit) many weeks miss a site, so the EU total is null in
63–75 % of those weeks (Iberia 54–62 %); 2019–21 and 2026 are ~90 % complete.

**Rolling** (`rolling`, `rolling_norm`; added for the page because the weekly EU total misses most of 2021-07 … 2022-10):
for each Friday of `weekly.weeks`, per site the mean `n_lng` over its valid passes in the 28 days ending that Friday
(`rolling_days` in config); region = sum, only when every site of the region has ≥ 1 valid pass in the window, else null; windows
starting before 2019-01-01 are null. No interpolation, no carry-forward. 413 of 417 weeks are non-null for every region (the
4 nulls are Jan 2019). `rolling_norm.eu_mean` = mean of the rolling EU total by ISO week of the Friday over the same years as
`norm`. Rolling EU on 2022-10-21: 33.0 ships.

## Port check
Production code vs research rows, same passes, fresh downloads: 323 of 323 site-passes identical in every column
(2026-12-05…25, 2022-10-18…24 incl. the tiled offshore-Cádiz grid, 2020-02-08…12 rough sea). Weekly region series equal the
research `r8q.n_lng_full.*` (279 EU weeks, max difference 0.005 = rounding); the latest value equals the research daily
`r8q.n_lng.EU_ALL` (checked on 8 dates).

## Validation (research, before any price was used)
- Autumn 2022 (15 Sep–25 Nov), mean LNG-size ships per pass: EU total 32.0 vs 19.2–22.3 in 2019–21 and 2023–26 (z 9.8);
  Iberia 12.5 vs 6.0–7.8 (z 8.4); offshore Cádiz 6.6 vs 0.6–1.8 (z 10.5); Milford z 5.1, Revithoussa z 7.8.
- Offshore Cádiz: 9 LNG-size targets on 2022-10-21/22 vs 7–9 LNG carriers reported at anchor off Cádiz (Reuters, Kpler,
  17–26 Oct 2022); 2 on 26–27 Nov after Enagás ended its exceptional situation (25 Nov); 0–1 in late Dec 2022.
- Misses: Apr 2020 (3 floating off Spain reported) → 0.5; Sep 2023 (6 off southern Spain) → 2–3. Only the 2022 queue is
  large enough to stand out of the background of non-LNG ships.
- Monthly EU total vs EU LNG-tank fill (GIE ALSI) r 0.57, vs EU send-out/capacity 0.37 (2021–26).
- Prices: none of the 23 pre-registered queue ↔ price tests (TTF, JKM, JKM−TTF, MIBGAS−TTF) passed; the queue is a symptom of
  terminal saturation that prices and EU storage already carry. Show it as a physical indicator, not a price signal.

## Running
```
python scripts/lng_queue/run.py                 # daily: passes since the last stored pass − 20 days
python scripts/lng_queue/run.py --dry-run       # count and print, write nothing
python scripts/lng_queue/run.py --from 2025-01-01 --to 2025-12-31   # backfill / re-check a period
```
- Env: `PC_SDK_SUBSCRIPTION_KEY` — required inside GitHub Actions (FATAL when empty there), sent only as a request header;
  locally optional (Planetary Computer works anonymously). `LNG_QUEUE_WORK` — crop cache (default: system temp/lng_queue).
- Daily run: ~230 site-passes, ~2 min cold (under 1 min with a warm cache). Packages: numpy, scipy, pandas, Pillow, matplotlib,
  rasterio (all in the pipeline install step).
- Writes nothing when no pass is new or changed and the JSON would be the same. A re-checked pass replaces its old row
  (a slice published later can complete a pass); rows are never dropped. One unreadable pass never stops the run; it is
  retried on the next runs while it is inside the 20-day window.
- Backfill: same command with `--from/--to`; ≈ 3,300 site-passes per year, roughly 20–25 min per year with 6 workers
  (more with `--workers`). The state already holds 2019-01-01 … 2026-12-25 from the research, so a backfill is only needed after
  an outage longer than 20 days.
- **State must be committed** with the data (`scripts/lng_queue/state/`), otherwise every run re-checks from the seeded date.

## Files
- `config.json` — sites (id, name, region, country, centre, source, source_url, polygons, search box, grid, polygon pixel count
  as a geometry check, frozen clutter median), thresholds, region names, validation lines for the JSON.
- `static_masks.npz` — frozen static mask per site (flat pixel indices on the site grid).
- `state/obs.csv.gz` — `site, time (UTC, 10-min bucket), orbit, platform, covp, clutter, valid, n_tg, n100, n200, n250, n_lng,
  item`; seeded from `research/lng_price/streams/r8_queues/data/obs.csv` (research-only columns `region`, `n_dwell` dropped).
  Plain `obs.csv` would be > 3 MB, so it is gzipped.

Sources with no public URL found (`source_url` null): Bay of Cádiz (APBC), Klaipėda and Revithoussa (non-official points;
polygons drawn where ships wait on the locate maps).
