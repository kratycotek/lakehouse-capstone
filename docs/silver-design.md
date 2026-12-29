# Silver design

Approved on 2026-12-22. Numbers come from all 319,982 sessions, November 2016 to February 2017.

## Summary
- Silver has three tables: `slv_sessions`, `slv_hits` and `slv_hit_products`, built with dbt from bronze.
- A control table records what each day was built from. A day is rebuilt only if its bronze data or our SQL changed.
- Every day is built and tested in a candidate area first. Good days are published. Bad days fail the run and keep
  their previous version.
- The `transform` DAG runs when bronze gets new data, and every hour to catch SQL changes and earlier failures.
- Empty values become 0, NULL or "Unknown", depending on what empty means for that column.

## Control table
`load_control` is a history of what was published. Rows are only added, never changed.

| Column | Meaning |
|---|---|
| `layer` | silver or gold |
| `day` | the day that was processed |
| `bronze_batch_id` | which bronze load it was built from |
| `rules_version` | fingerprint of the SQL that built it, ignoring comments and layout |
| `status` | published or failed |
| `row_count`, `run_id`, `recorded_at` | for tracing problems |

**A day needs work when its latest `published` row doesn't match the current batch ID and rules version**, or when it has
no `published` row. Only the latest one counts, so undoing a SQL change also causes a rebuild.

| Event | What differs | Result |
|---|---|---|
| New day | no row | build that day |
| Bronze day replaced | batch ID | rebuild that day |
| Silver SQL changed | rules version | rebuild every day |
| SQL change undone | rules version | rebuild every day |
| Last run failed or crashed | latest published row is missing or old | try again |
| Nothing changed | nothing | do nothing |

Gold uses the same rule and has its own table, `gold.ga.load_control`. Its version includes silver's, so a silver change also rebuilds
gold. How gold is published: [decisions.md](decisions.md), decision 21.

## Check before publishing
1. Find the days that need work.
2. Build them in a separate candidate area, `silver.candidates`.
3. Test the candidates.
4. In **one transaction**, replace those days in all three silver tables and add their `published` rows. If anything goes
   wrong, all of it is undone, so silver and the control table can never disagree.

If a test fails, dbt doesn't say which day caused it. So the days are split in half and tested again, until the bad days
stand alone. This only happens when something fails. After 3 bad days it stops, because that looks like a mistake in the
SQL. The days it didn't check keep their old version and are tried again on the next run.

**Each day passes or fails on its own.** Good days are published. A bad day keeps its previous good version, gets a
`failed` row, and makes the run fail so that someone looks at it. Gold still runs for the good days.

**After a SQL change, a bad day stays on the old rules** while the others move to the new ones. Gold keeps using that old
version, and the run logs a warning naming the day. Leaving the day out would look like a day with no sales.

## Fingerprint
All three silver tables share one fingerprint, so they are always rebuilt together and never mix versions within a day.
It covers the staging models and macros too, but not the tests: changing a test doesn't rebuild anything.

Parse the SQL with `sqlglot` and hash the parsed form, not the text. Comments, spaces and keyword case then don't count, but any
change in logic does. A regex was tested too: it missed two real changes inside quoted text and reacted to harmless
spacing.

## When it runs
| Trigger | Catches |
|---|---|
| New bronze data (asset event) | new and replaced days |
| Every hour | SQL changes and earlier failures |

The first step only asks the control table whether there is work. If not, the run ends there.
New and changed days are built together. This replaces "new days first": a full rebuild is short, and one pass keeps the
DAG simple.

The `transform` DAG shows silver as a task group, one task per table:

```
find_days -> slv_sessions -> slv_hits -> slv_hit_products -> publish
```

- `find_days` returns the days that are in bronze but not finished in silver. If there are none, the rest is skipped.
- Each table task builds and tests its table. A test that compares two tables runs with the later one.
- `publish` also runs after a failed table: it finds the bad days, publishes the good ones and fails the run.
- Each task logs every SQL file and test it ran, with its result and time.
- A new level in the data needs a dbt model and its name in `TABLES`. A new source gets its own DAG.

Bronze and transform are separate DAGs because `ingest_ga` stops after its last date, handles one day per run, and
must not download again when only SQL changes.

## Tests on the candidates
| What could go wrong | Test |
|---|---|
| Duplicate session | `session_key` is unique and not null |
| Rows lost or multiplied | sessions, hits and products match the counts in bronze |
| Money converted wrongly | daily revenue matches bronze |
| Orphans | every hit has a session, every product has a hit |

## What empty means
Rule: use 0 (or false) when nothing happened, NULL when it could not be measured, "Unknown" when text is missing.

| Column | Empty in source | Silver | Why |
|---|---|---|---|
| `transactions`, `revenue_usd` | 98.8% | 0 | no order; both are always empty together |
| `is_bounce` | 51.4% | false | not a bounce |
| `is_new_visitor` | 22.3% | false | returning visitor; matches `visitNumber` exactly |
| `pageviews` | 27 sessions | 0 | only events, no page |
| `time_on_site_s` | 48.7% | NULL | not measured; 99.8% of these are bounces |
| `city`, `metro`, `region`, `campaign`, ... | varies | "Unknown" | missing text |
| `sales_region` | 24.0% | "Unknown" | no custom dimension on the session |
| `event_category`, `event_action` | page views and some events | "Unknown" | missing text; `hit_type` shows whether there was an event |
| `transaction_revenue_usd` (hits) | hits without an amount | NULL | 0 would look like a free order and lower the average |
| `transaction_tax_usd`, `transaction_shipping_usd` (hits) | also some orders | NULL | Google recorded none; on the first three days 46 of 152 orders have no tax |
| `medium = (none)` | not empty | "(none)" | real value: direct traffic |

The source never contains 0 for time on site, orders or revenue, so turning empty into 0 hides nothing.
Averages of `time_on_site_s` leave out sessions that were not measured, and must say so.

## Dates and times
- `started_at_utc` is stored in UTC, so it can be compared with other data.
- `session_date` is Google's reporting day in Pacific time. **Daily numbers must use `session_date`**: on the first three
  days, 28% of sessions have a different date in UTC, and totals by UTC date would not match BigQuery.
