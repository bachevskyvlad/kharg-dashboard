# berth_occupancy — dry run (v5 → Supabase)

Live table: 728 rows. v5 would write: 386 rows (berth status OK only; one row per date, orbit, berth).

| year | live now | of which orbit 35 | of which other orbit | v5 rows | same key (overwritten) | det changes | new keys | live rows v5 does not produce |
|---|---|---|---|---|---|---|---|---|
| 2024 | 164 | 81 | 83 | 87 | 81 | 10 | 6 | 83 |
| 2025 | 246 | 121 | 125 | 129 | 121 | 17 | 8 | 125 |
| 2026 | 318 | 163 | 155 | 170 | 159 | 21 | 11 | 159 |
| **total** | 728 | 365 | 363 | 386 | 361 | 48 | 25 | 367 |

Rows after `write` (upsert only): 753  (= live + new keys).
Rows after `write --purge-legacy`: 386  (= exactly the v5 rows).
