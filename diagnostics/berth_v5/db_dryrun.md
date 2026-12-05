# berth_occupancy — dry run (v5 → Supabase)

Live table: 386 rows. v5 would write: 386 rows (berth status OK only; one row per date, orbit, berth).

| year | live now | of which orbit 35 | of which other orbit | v5 rows | same key (overwritten) | det changes | new keys | live rows v5 does not produce |
|---|---|---|---|---|---|---|---|---|
| 2024 | 87 | 87 | 0 | 87 | 87 | 0 | 0 | 0 |
| 2025 | 129 | 129 | 0 | 129 | 129 | 0 | 0 | 0 |
| 2026 | 170 | 170 | 0 | 170 | 170 | 0 | 0 | 0 |
| **total** | 386 | 386 | 0 | 386 | 386 | 0 | 0 | 0 |

Rows after `write` (upsert only): 386  (= live + new keys).
Rows after `write --purge-legacy`: 386  (= exactly the v5 rows).
