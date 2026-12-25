# lng_berths: where LNG goes, from carriers at the world's LNG berths

A daily job. It counts LNG carriers moored at the berths of 82 import and 40 export terminals on every Sentinel-1 radar
and Sentinel-2 optical pass. It turns these counts into:

- each import basin's share of world import-berth occupancy;
- the ratio Europe / (Europe + Asia);
- export-berth occupancy by supplier.

Output: `site/data/lng_allocation.json`. The page reads this file.

## Run

```
python scripts/lng_berths/run.py              # daily: new passes, merge, rebuild the JSON
python scripts/lng_berths/run.py --rebuild    # no search: rebuild the JSON from the state
python scripts/lng_berths/run.py --dry-run    # search, fetch and detect, write nothing
```

Options: `--to YYYY-MM-DD`, `--recheck-days 20`, `--workers 8`, `--budget-min 17`, `--only stream[:terminal],...`.

- **Data source.** Planetary Computer only: `sentinel-1-rtc`, `sentinel-2-l2a`, and `sentinel-1-grd` EW for Yamal (the research stream used it there). CDSE is never used.
- **Subscription key.** `PC_SDK_SUBSCRIPTION_KEY` is read from the environment and used when set. It is never printed. Anonymous access also works.
- **Packages.** numpy, pandas, scipy, rasterio, pyproj, shapely, Pillow, planetary-computer. All are installed by `pipeline.yml`. There is no disk cache and no work dir.
- **Order of steps.** Ras Laffan rows come from `site/data/lng_qatar.json`, so run this step after the `qatar` step.
- **Nothing new.** If there is no new pass, no file is touched.
- **Time budget.**
  - Terminals are processed stalest first: oldest newest-pass first, then by stream and id.
  - When `--budget-min` is used up, the remaining terminals wait for the next run. Each run therefore takes the ones not reached last time, a deterministic rotation.
  - A terminal that is already running stops at the budget plus 2 min. Its remaining passes are newer than what it stored, so the next run picks them up.

## Run time (measured on this Mac, anonymous Planetary Computer access, 8 workers)

- **A day with nothing new:** 122 terminals searched in 16 s.
- **A normal day:** each new pass costs 1–3 s to fetch and detect, and there are about 50–80 a day, so expect 1–2 min.
- **First run (catch-up):** 377 new passes in 314 s. This included 59 Moheshkhali S1 passes since 2025-01 and S1 passes the research had sampled out at 5 imp_eus sites.
- **Budget:** `--budget-min 17` leaves room inside a 20-minute step timeout.

## What a run does

1. **Search.** For each live terminal and sensor, search Planetary Computer from the last stored pass minus 20 days. The 20-day re-check catches passes published late. A pass counts as already stored if the same terminal and sensor has a row within 30 min. Passes with no usable data are remembered in `state/nodata.json` for about 35 days.
2. **Fetch and detect.**
   - Fetch one small window per pass on the terminal's fixed grid. The resampling and quantisation are the research stream's.
   - Detect occupied berths with that stream's detector, `detectors/<stream>.py`.
   - Berth footprints and thresholds are frozen in `config/<stream>.json`. Masks derived from history (static masks, transient-frequency maps, per-orbit percentiles, rings) are frozen in `refs/<stream>/<id>.npz`.
   - Rolling backgrounds are kept in `state/rolling/<stream>/<id>.npz`. Only footprint and reference pixels of the recent window are stored.
3. **Merge.** New rows are merged into `state/observations.csv.gz` (one row per terminal × pass). History is never dropped.
4. **Rebuild** `lng_allocation.json` from the whole state:
   - per terminal and W-FRI week, the stream's research weekly rule (`weekly()` in each detector);
   - then the research basin estimator (`index.py`) over a 13-week trailing window.

## Method (the research estimator, `research/lng_price/streams/r8_allocation`, reused line for line)

- **Terminal and week.** Mean occupied berths over the valid passes of the week, with the number of valid passes. Each stream's own rule applies; for example, Russia keeps a per-week cap of passes.
- **Window.** All valid passes of the trailing 13 weeks give the terminal's mean occupancy.
- **Region.** The region total is Σ occupancy of observed terminals ÷ berths of observed terminals × berths of all terminals in service.
- **Basin.** The sum of its regions. It is empty when a region with berths in service had no valid pass in the window.
- **Basins on the page.**

  | page basin | research regions |
  |---|---|
  | Europe | EU_NW, NORDIC_BALTIC, UK, FRANCE_S, IBERIA, ITALY, SE_EUROPE, TURKEY |
  | Japan, Korea, Taiwan | JAPAN, KOREA, TAIWAN |
  | China | CHINA_N, CHINA_E, CHINA_S |
  | South & South-east Asia | INDIA, PAKISTAN, BANGLADESH (research South Asia) + SE_ASIA |
  | Middle East & North Africa | MIDEAST_IMP |
  | Latin America | LATAM |

- **Share.** A basin's share is its occupancy over the sum of all seven research basins. It is empty when any basin is empty.
- **Europe vs Asia.** Europe / (Europe + Japan/Korea/Taiwan + China + South Asia + South-east Asia).
- **Exports.** The same estimator over export regions:

  | supplier | research regions |
  |---|---|
  | United States | US_GULF, US_EAST |
  | Qatar | QATAR |
  | Australia | AUSTRALIA |
  | Russia | RUSSIA_ARCTIC, RUSSIA_PACIFIC, RUSSIA_BALTIC |
  | Others | Canada, Malaysia, UAE, Oman, Brunei, Indonesia, PNG, Norway, Nigeria, Algeria, Trinidad, Egypt, Angola, Equatorial Guinea, Peru, Senegal/Mauritania |

  Unit: occupied berths, i.e. the average number of carriers alongside.
- **Weeks in the output.**
  - The first week is 2019-03-29, the first full 13-week window.
  - The last week is the last Friday before the run date. Passes of the running week wait for its Friday.
- **No gap filling.** Gaps are never filled and nothing is interpolated. A week with too few passes is empty under the region rule above.
- **Official overlay** (`official`):
  - Europe / (Europe + Asia) of monthly LNG imports, as a ratio of 3-month sums, to match the 13-week window.
  - Source is `site/data/lng_balance.json`, read only, with no new data source. Europe = EU (Eurostat) + UK + Türkiye (JODI-Gas). Asia = Japan (Trade Statistics of Japan) + Korea, Taiwan, China, Thailand, Singapore (JODI-Gas) + India (PPAC).
  - The JODI terms reserve all rights. JODI data are republished by decision of the owner, as on the balance page.

Three changes to the research estimator. Each one only affects weeks where the research rule broke down:

1. **Live edge.**
   - The research ended a terminal's service at its last valid week. At the live edge, that drops every terminal not yet seen in the newest week from that week's berths in service. The live value was biased low: Japan fell from 1.45 to 0.62 occupied berths in the research's last week.
   - Production keeps a terminal in service for 12 more weeks, i.e. while it still has a valid pass in the window (`grace_weeks = 12`). History between a terminal's first and last valid week is unchanged.
2. **Regions not yet in service.** A region with no berth in service yet adds 0 instead of emptying its group. This follows the research's own comment ("NaN if a region with berths in service is unobserved"). It only matters on the export side, before LNG Canada (2025) and Gimi (2024). Without it, "Others" would be empty for 328 of 405 weeks.
3. **Validation reproduces exactly.** On the research weekly data with `grace_weeks = 0`, `index.py` reproduces `r8_allocation/data/sat_basin_rolling_weekly.csv` (k = 13) to 1e-14. The only exception is 2 cells at the research's last week, which is change 2.

## Validation (recomputed on every rebuild; numbers as of the first production run)

| check | r |
|---|---|
| Europe/Asia, 13 weeks at month end vs official 3-month ratio (site data, 2021-03 → 2026-09, 67 months) | **0.84** (0.85 on the research observations alone) |
| same, change on a year earlier / over 3 months | 0.89 / 0.72 |
| research: same on JODI-Gas alone, 2019-01 → 2026-10, log ratio (93 months) | 0.85 |
| Europe/Asia vs EIA Europe share of US LNG exports (3 months) | 0.74 |
| US export berths vs EIA US LNG exports (3-month mean) | 0.80 |
| Qatar export berths vs JODI Qatar exports (3-month mean) | 0.95 |
| Australia export berths vs JODI Australia exports (3-month mean) | 0.37 (flat exports; berths show outages) |
| research, basins alone, monthly 3-month mean vs JODI: Europe / NE Asia / China / South Asia | 0.88 / 0.58 / 0.37 / 0.27 |

- Single weeks are noise: 1-week changes give r ≈ 0.06.
- The satellite series runs about 3 months ahead of the official publication.
- The research found the index a nowcast, not a price signal.

## Terminals

**Live:** 82 import and 40 export terminals, the full measured set of the research dataset minus its exclusion list.

| stream | live | sensors | reproduction on the research chips (valid / occupied) |
|---|---|---|---|
| exp_us | 10: US Gulf, US East, LNG Canada | S1 + S2 | 100 % / 100 % (5,444 passes) |
| exp_meap | 17: Qatar, Australia, Malaysia, UAE, Oman, Brunei, Indonesia, PNG | S1 (+ S2 at 14) | S1 100 % / 100 % (4,025 passes). Ras Laffan 100 %. S2 97–100 % / 95–100 %, weekly r ≥ 0.994 |
| exp_runo | 5: Yamal, Sakhalin-2, Hammerfest, Vysotsk, Portovaya | S1 GRD EW HV (Yamal), S1 RTC VH | 100 % / 100 % (3,397 passes) |
| exp_afam | 8: Nigeria, Algeria, Trinidad, Egypt, Angola, Eq. Guinea, Peru, Gimi | S1 VV 20 m | one-sided production mode: 98.3 % / 98.7 %; research ±183 d mode 100 % |
| imp_eunw | 12: NW Europe, UK, Baltic | S1 (+ S2 at 5) | S1 100 % / 99.7 %, S2 100 % / 99.9 % (one-sided). Centred mode 100 % |
| imp_eus | 20: Iberia, south France, Italy, Greece, Croatia, Türkiye | S2 (+ S1 at 5) | 100 % / 100 % (7,079 passes) |
| imp_jkt | 20: Japan 12, Korea 6, Taiwan 2 | S1 VH | 100 % / 100 % (3,452 passes) |
| imp_cn | 11: China | S1 VV | one-sided 100 % / 99.75 %; centred 100 % |
| imp_sam | 9: India, Pakistan, Bangladesh, Kuwait, Egypt | S1 + S2 | frozen refs 100 % (Dahej S1 valid 97.7 %); area terminals 100 % after `revise()` |
| imp_seal | 10: Thailand, Singapore, Indonesia, Brazil, Argentina, Chile, Colombia, Dominican Rep. | S1 + S2 | 100 % except Singapore S1 97.8 % / 97.0 % (2022–23 episode) and Quintero S2 98.7 % |

Per terminal and sensor, see `build/validation_<stream>.csv`.

- **Live chips.** Re-fetched chips are pixel-identical to the research cache on every stream checked.
- **Weekly reproduction.** `weekly()` on the seeded observations reproduces `dataset/lng_berth_weekly.csv` exactly for all 10 streams: 43,199 terminal-weeks, 0 mismatches.
- **The index itself** reproduces the research basin index exactly; see the method section.

**Left out of the live index.** History is recomputed from the same terminal set, so history and live values match.

- **Dataset exclusion list** (unreliable or duplicate):
  - imp_eunw: brunsbuettel, mukran, lubmin
  - exp_meap: prelude, donggi
  - imp_sam: port_qasim_pgpc
  - imp_cn: zhoushan, zhuhai
- **FSUs in exp_runo.** saam_fsu and koryak_fsu are trans-shipment storage units. The research counted carriers alongside them, which re-counts Yamal cargoes. They were never in the weekly berth series.
- **Never measured in the research:** registered but not measured. The reasons are listed in `config/<stream>.json` → `left_out`.

**Deviations from the research detectors:**

- **Frozen masks.**
  - Masks that the research recomputed over the whole history on each run are frozen from the research history. A relative orbit that never appeared uses the research fallback: the all-orbit mask, or "not readable".
  - For exp_meap S2, the masks were rebuilt from Planetary Computer stacks. The research's Earth Search stacks are gone, and Planetary Computer pixels equal Earth Search pixels once the baseline-04.00 offset is removed.
- **Rolling backgrounds use only the past.** At run time only passes up to the current one exist:
  - imp_eunw: same-orbit p20 over ±180 d
  - imp_cn: p20 over ±182 d
  - exp_afam: p10 over ±183 d
  - imp_seal: 60-day static mask
  - imp_sam area mode: 120-day reference

  Agreement in this one-sided mode is in the table above. For Moheshkhali and Ain Sokhna, `imp_sam.revise()` re-scores the last 125 days once later passes exist. A pass older than 120 days then gets exactly the research call.
- **co_spec S2** runs without the 60-day static mask. The research rows were scored before that mask was added; with the mask they agree 93.9 %, without it 100 %.
- **Every available pass is read.** The research sampled some sites to save bandwidth: imp_eus about 1 S1 pass in 8 and every second S2 date at small sites; imp_jkt and some imp_cn sites every second pass; exp_afam thinned to 11 days (kept); Yamal 742 of about 1,500. A mean over more passes estimates the same thing with less noise. The Russian per-week cap is kept, so those terminals report a week once it is complete (Friday + 3 days).

## Files

| path | what |
|---|---|
| `run.py` | the daily step |
| `index.py` | the basin estimator (r8 `build_physical.satellite` + `build_rolling.rolling`) |
| `common.py` | Planetary Computer STAC search, crops, signing, stores |
| `detectors/<stream>.py` | per-stream search / fetch / detect / weekly |
| `config/terminals.json` | registry: region, role, berths, in-service date (from `dataset/lng_terminals.csv`) |
| `config/<stream>.json` | grids, berth footprints, thresholds, left-out terminals |
| `refs/<stream>/*.npz` | frozen history-derived masks |
| `state/observations.csv.gz` | every pass × terminal since 2019 (seeded from `dataset/lng_berth_observations.csv`) |
| `state/rolling/` | rolling backgrounds (exp_afam, imp_eunw, imp_cn, imp_sam, imp_seal) |
| `state/nodata.json` | recent passes without usable data (not re-read) |
| `build/` | one-off scripts that made refs, rolling seeds, state and registry from the research cache, plus the validation tables |

## Backfill and rebuild

- **Reach back further.** `run.py --recheck-days N --only stream:terminal --budget-min 120` reaches further back. Only passes not yet stored are read.
  - Detectors with a rolling store take passes in time order and use only stored passes up to each pass's own time.
  - For a clean backfill of a rolling detector, reseed its store first with `build/build_<stream>.py`.
- **Rebuild refs or the state from scratch.** This needs the research cache (`research/lng_price` and the chip cache the build scripts name), which is not committed.
  - `build/build_<stream>.py` makes `refs/` and the rolling seeds.
  - `build/seed_state.py` makes `state/observations.csv.gz` and `config/terminals.json` from the research dataset.
- **Add a terminal.** Measure it in a research stream first: footprints checked by eye, validation against official data. Then add it to that stream's config and refs and rerun `build/seed_state.py`.
