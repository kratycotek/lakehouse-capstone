# Runbook

Start here:

```bash
docker compose exec airflow-scheduler grep -rh "FAILED FOR GOOD" /opt/airflow/logs | tail -5
```

```mermaid
flowchart TD
    A{Which DAG is red?} -->|ingest_ga| B{Login error?}
    B -->|yes| B1[Log in to Google,<br/>clear the task]
    B -->|no| B2[Clear the task once.<br/>Bronze still has the old day]
    A -->|transform| C{One day or all?}
    C -->|one or two days| C1[Look at the day.<br/>The others are published]
    C -->|3 days, or gold| C2[Probably our SQL.<br/>Undo or fix it]
    A -->|publish| D[Load the day it names again.<br/>Power BI keeps the old numbers]
```

<details><summary>All messages and what to do</summary>

| What you see | What it means | What to do |
|---|---|---|
| `Reauthentication is needed` | Your Google login has expired | `gcloud auth application-default login`, then clear the failed task |
| `ingest_ga`: "... rows but ... arrived. Bronze was not changed." | BigQuery's answer was incomplete. The old data is still there | Clear the task. If it repeats, look at the day in BigQuery |
| `transform`, silver: "... day(s) failed their checks" | Those days keep their previous version. The others are published | The log names the dbt test. Fix the data or the SQL. The next hourly run tries again |
| `transform`, silver: "This looks like a mistake in the SQL" | Three days failed, so it stopped | Undo or fix the last change in `dbt/models/silver` |
| `transform`, silver: "doesn't have the planned bronze loads" | Bronze was loaded again during the build | Nothing. The next run builds those days again |
| "... did not build the current candidates" | You repeated an old task after a newer run | Start a new run instead of clearing the old task |
| `transform`, gold: "Gold keeps its previous version" | A test failed, so nothing was published | As for silver. Gold is published completely or not at all |
| `publish`: "Gold doesn't have the latest load of ... day(s)" | A day was loaded again, but `transform` hasn't finished or failed on it | Wait for `transform`. If it failed, start there. `publish` runs again by itself |
| `make backfill`: "is not inside the period" or "Google has no data" | The days don't fit `.env`, or Google doesn't have them | [Choose another period](#choose-another-period) |
| `publish`: "... difference(s) with BigQuery" | A day is missing or wrong. Power BI and the agent keep the last good data | The line names day and metric. Load the day again: `make backfill FROM=... TO=...` |
| `publish`: "The Ossie file doesn't fit gold" | It names a column that gold doesn't have | Fix the file or the model, then run `publish` again |
| The agent: "the database can't be reached" or "gold can't be reached" | PostgreSQL or the file storage is down | `make up` |
| The agent: "this version of gold is no longer kept" | `publish` hasn't run for 14 days, and maintenance removed the version it released | `docker compose exec airflow-scheduler airflow dags trigger publish` |
| Power BI: "A cyclic reference" | The model wasn't built with `make powerbi` | Run it and open the project again |
</details>

## Load days again

```bash
make backfill FROM=2016-12-03 TO=2016-12-06     # only loads what is missing or failed
docker compose exec airflow-scheduler airflow tasks clear ingest_ga -s 2016-12-03 -e 2016-12-03 -y     # also a good day
```
Loading a day twice is safe, it gets replaced.

## Choose another period

1. Change `FIRST_DAY` and `LAST_DAY` in `.env`. Google has 1 August 2016 to 1 August 2017.
2. `make up`, then `make backfill`.

| Days | What happens |
|---|---|
| New ones | Loaded from Google |
| Outside the new period | Gone from silver, gold, Power BI and the agent. Bronze keeps them, so going back doesn't download them again |

The old period stays visible until the new one is complete. Two things are only right for November to February: the note about "(direct)" on the Channels page,
and the questions of `make evals`.

## Rebuild everything

This happens by itself when a dbt model changes, at the next full hour. To force it:
```bash
docker compose exec -T airflow-scheduler python -c "from lakehouse.lake import connect; con = connect(); [con.execute(f'DELETE FROM {layer}.ga.load_control') for layer in ('silver', 'gold')]"
docker compose exec airflow-scheduler airflow dags trigger transform
```

## Go back to an older version

> [!CAUTION]
> Never restore a single table. Facts and dimensions would be from different versions.

1. Fix the cause first (undo the SQL, or load the right day). Otherwise the next `transform` brings the mistake back.
2. Stop new builds, and wait until no `transform` is running:
   ```bash
   docker compose exec airflow-scheduler airflow dags pause transform -y
   ```
3. Find the version. `release_log` has those that equalled BigQuery:
   ```bash
   docker compose exec -T airflow-scheduler python -c "from lakehouse.lake import connect; print(connect().sql('SELECT * FROM gold.ga.release_log ORDER BY published_at DESC'))"
   ```
4. Go back to it, here to version 93:
   ```bash
   docker compose exec -T airflow-scheduler python -c "from lakehouse import gold; gold.restore(93)"
   ```
5. Check it and show it to Power BI and the agent, then switch the builds on again:
   ```bash
   docker compose exec airflow-scheduler airflow dags trigger publish
   docker compose exec airflow-scheduler airflow dags unpause transform -y
   ```

`publish` refuses a version without the latest load of a day. Then let `transform` run first: it builds only what is different.

## Back up and restore

```bash
scripts/backup.sh backups/today            # PostgreSQL's lists of versions, then the files they point to
scripts/check_backup.sh backups/today      # restores gold into an empty database and counts
```
A backup takes about 4 GB. Last checked on 31 December 2026.

## Give the agent its logins for gold in an existing lakehouse

Put a value for `LAKE_READER_DB_PASSWORD` and `LAKE_READER_STORAGE_PASSWORD` in `.env`, and `AGENT_TIMEZONE`. Then run `docker compose up -d --build --wait`.
The logins are created at the start. No data changes.

## Release a changed metric

1. Change `semantic/ga_analytics.ossie.yaml` on a branch: description, SQL and DAX.
2. `make powerbi`, and open a pull request. CI compares SQL and DAX.
   Then refresh the report and run `make check-powerbi`, which compares them in Power BI itself.
3. Merge, and tag the release: `git tag -a semantic-v1.1 -m "..." && git push --tags`.
4. `publish` gives the agent the new definition. In Power BI, open the project again and refresh.

## Every week

`maintenance` runs on Monday. If it says that rows changed or files are missing, nothing was deleted. Find out why before you clear it.
