# Evidence from the running lakehouse

Made by `scripts/evidence.py` on 31 December 2026.

## 1. Iceberg skips the months a query doesn't need

`ga.sessions` is partitioned by month: `1000: date_month: month(5)`. Files that a scan plans to read:

| Filter | Files | Months | Size |
| --- | --- | --- | --- |
| all days | 9 | 4 | 71.1 MB |
| date = 2016-12-01 | 1 | 1 | 1.0 MB |

DuckDB's own query plan for the same day:

```text
Filters:
date='2016-12-01'::DATE
Total Files Read: 1
```

## 2. Time travel in Iceberg (bronze)

138 snapshots are kept. `SELECT count(*) FROM bronze.ga.sessions AT (VERSION => ...)`:

| Snapshot | Written (UTC) | Visits | Days |
| --- | --- | --- | --- |
| 7896405867725834324 | 2026-12-22 09:00 | 4,435 | 1 |
| 2976334756590278533 | 2026-12-28 09:59 | 194,460 | 62 |
| 8818797520200069418 | 2026-12-31 05:10 | 319,982 | 120 |

## 3. Time travel and a schema change in DuckLake (gold)

On 30 December, the table got the columns channel, device and place. Old versions still have the old columns:

| Version | Written (UTC) | Rows | Product revenue | Columns | Has channel_key |
| --- | --- | --- | --- | --- | --- |
| 19 | 2026-12-28 09:43 | 801 | $25,133.79 | 7 | no |
| 57 | 2026-12-29 05:55 | 27,614 | $523,242.47 | 7 | no |
| 76 | 2026-12-30 03:55 | 84,231 | $523,242.47 | 10 | yes |
| 93 | 2026-12-31 03:53 | 84,231 | $523,242.47 | 10 | yes |

