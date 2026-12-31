# Evidence

Run on the real data on 31 December 2026, unless it says otherwise.

## 1. Gold equals BigQuery, for every day

`publish` compares all 120 days and stops if one is different. The last run, from `gold.ga.reconciliation`:

| Month | Days | Visits, BigQuery | Visits, gold | Orders, BigQuery | Orders, gold | Revenue, BigQuery | Revenue, gold | Days that differ |
|---|---|---|---|---|---|---|---|---|
| November 2016 | 30 | 113,972 | 113,972 | 955 | 955 | $132,890.93 | $132,890.93 | 0 |
| December 2016 | 31 | 79,124 | 79,124 | 1,450 | 1,450 | $167,324.05 | $167,324.05 | 0 |
| January 2017 | 31 | 64,694 | 64,694 | 713 | 713 | $106,248.15 | $106,248.15 | 0 |
| February 2017 | 28 | 62,192 | 62,192 | 733 | 733 | $116,111.60 | $116,111.60 | 0 |
| **Total** | **120** | **319,982** | **319,982** | **3,851** | **3,851** | **$522,574.73** | **$522,574.73** | **0** |

## 2. Loading a day again changes no number

We loaded 1 December 2016 again (`airflow tasks clear ingest_ga -s 2016-12-01 -e 2016-12-01`). Only the batch and the version changed:

| | Before | After |
|---|---|---|
| Gold version | 94 | 111 |
| Batch of 1 December | `4afef61553fc...` | `a557da57d062...` |
| `fct_sessions`: rows, orders, revenue, pageviews | 319,982 · 3,851 · $522,574.73 · 1,180,194 | the same |
| `fct_transactions`: rows, amount | 3,851 · $523,169.73 | the same |
| `fct_hits`: rows | 1,381,209 | the same |
| `fct_product_events`: rows, units, revenue, views | 5,009,728 · 72,434 · $523,242.47 · 108,242 | the same |

`tests/test_lake.py` checks the same for every row.

## 3. Pruning, time travel and a schema change

| | Shown |
|---|---|
| Pruning | One day reads 1 of 9 files |
| Time travel in Iceberg | Bronze had 4,435 visits in its first snapshot, now 319,982 |
| Time travel in DuckLake | Four versions of `agg_product_daily`, 801 to 84,231 rows |
| Schema change | 7 columns before 30 December, 10 after |
| Time travel in the agent | December's revenue was $10,861.28 on 28 December, now $167,324.05 |

Snapshot IDs and query plan: [evidence-lakehouse.md](evidence-lakehouse.md).

## 4. Merging small files

The first maintenance run (29 December) turned 120 files in bronze into 8. The rows stayed the same, so silver had nothing to do.

## 5. SQL, Power BI and the agent agree

| Question | SQL on `serving` | Power BI | Agent |
|---|---|---|---|
| Revenue, February 2017 | $116,111.60 | $116,111.60 | $116,111.60 |
| Visits, December 2016 | 79,124 | 79,124 | 79,124 |
| Conversion rate, December 2016 | 1.7631% | 1.7631% | 1.76% |
| Average order value, January 2017 | $149.02 | $149.02 | $149.02 |
| Change in revenue, January to February | $9,863.45 | $116,111.60 - $106,248.15 = $9,863.45 | $9,863.45 |
| Cart abandonment, December 2016 | 74.56% | 74.56% | 74.56% |

All 52 metrics, including month over month, were also compared per month and device in Power BI's own engine: 624 values, all equal
([evidence-powerbi.md](evidence-powerbi.md)).

## 6. A backup can be restored

`scripts/check_backup.sh` restores a backup into an empty database and reads everything:
```text
silver: 4 tables read completely
gold: 17 tables read completely
bronze: 9 files with 319,982 rows, all there
Restored gold: 319,982 visits, 3,851 orders, $522,574.73, 120 days
```

## 7. The agent can only read gold

Tried from the agent's container, on a separate copy of the database and storage:

| Tried | Result |
|---|---|
| Read both versions of gold | 5,000 and 10,000 rows, as written |
| Change a table, or the list of versions, also with "read-only" switched off | Refused |
| Open the databases of silver, `serving`, Lakekeeper or Airflow | Refused |
| Read the files of silver or bronze, or write one to gold | Refused |

## 8. Tests

| Command | Result |
|---|---|
| `make test` | 130 tests of the pipeline and 200 of the agent pass, no lint or type warnings |
| `make test-lake` | 17 tests pass. They build all 15 gold and 3 silver tables with dbt, and run every dbt test |
| `make evals` | 38 of 38 answers right ([report](../agent/evals/report.md)) |
| Secret scan (gitleaks 8.30.1) | No secrets in the whole history |
