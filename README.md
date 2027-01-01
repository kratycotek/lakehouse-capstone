# Web Analytics Lakehouse + AI

Four months of visits to the Google Merchandise Store, from BigQuery to a Power BI report and a chat assistant. Both use the same data and the same
definitions.

| Which channel earns the most? | Referral |
|---|---|
| BigQuery | $223,509.44 |
| Power BI | $223,509.44 |
| Assistant | $223,509.44 |

## How it works

```mermaid
flowchart TB
    BQ[(BigQuery)] -->|one day per run| B
    subgraph lake [Lakehouse, run by Airflow]
        direction LR
        B[Bronze<br/>Iceberg] -->|dbt| S[Silver<br/>DuckLake] -->|dbt| G[Gold<br/>DuckLake]
    end
    G -->|only if it equals BigQuery| P[(PostgreSQL)] --> R[Power BI report]
    G -->|same version, or an older one| A[Chat assistant]
    O[/Ossie file: metrics/] --> R & A
```

| Layer | What it holds | Why this format |
|---|---|---|
| Bronze | The source as it is | Iceberg is open, any engine can read it |
| Silver | Visits, hits and products as flat tables | DuckLake changes several tables in one transaction |
| Gold | 8 dimensions, 4 facts, 3 daily tables | Same, and every version stays readable for 14 days |
| `serving` | A copy of gold for the report | Power BI can't read DuckLake |

| Document | Read it for |
|---|---|
| [Design decisions](docs/decisions.md) | Why we built it like this, and what breaks if you change it |
| [Data decisions](docs/data-decisions.md) | What the data looks like, with queries |
| [Data model](docs/data-model.md) | Tables, keys and metrics |
| [Runbook](docs/runbook.md) | Something failed |
| [Evidence](docs/evidence.md) | Proof that the numbers are right |
| [Presentation](docs/presentation.md) | The demo |

## The report

![Overview page, February 2017](docs/screenshots/overview.png)

<details><summary>The other four pages</summary>

**Channels**
![Channels page](docs/screenshots/channels.png)

**Audience**
![Audience page](docs/screenshots/audience.png)

**Funnel**
![Funnel page](docs/screenshots/funnel.png)

**Products**
![Products page](docs/screenshots/products.png)
</details>

## Set it up from a clean clone

> [!IMPORTANT]
> You need Docker with 8 GB of memory, `make`, the [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) and a Google Cloud project. For the last
> two steps also Power BI Desktop (Windows) and a Claude account. The public data fits in Google's free tier.

1. Log in to Google. Do this before starting the containers, because they use this login.
   ```bash
   gcloud auth application-default login
   ```
2. Create `.env` with random passwords, then put your project in `GCP_PROJECT_ID`. `FIRST_DAY` and `LAST_DAY` are the days to load.
   ```bash
   cp .env.example .env
   for key in $(grep -oE '^[A-Z_]+(PASSWORD|KEY|SECRET)=$' .env); do sed -i "s|^$key\$|$key$(openssl rand -hex 24)|" .env; done
   echo "AIRFLOW_UID=$(id -u)" >> .env      # so the container can read your Google login
   ```
3. Start everything. The first time takes a few minutes.
   ```bash
   make up
   ```
4. Switch on the pipelines.
   ```bash
   for dag in transform publish maintenance; do docker compose exec airflow-scheduler airflow dags unpause $dag -y; done
   ```
5. Load the four months, about 45 minutes. It's done when `publish` is green in Airflow.
   ```bash
   make backfill
   ```
6. Open `powerbi/ga_analytics.pbip` in Power BI Desktop and click Refresh. Log in as `serving` with `SERVING_DB_PASSWORD`.
7. For the assistant, put a token from `claude setup-token` in `.env` and run `make up` again.

| Address | What |
|---|---|
| http://localhost:8080 | Airflow |
| http://localhost:8501 | The agent |
| http://localhost:9001 | Files (Silo), login `SILO_ROOT_USER` |
| `localhost:5432`, database `serving` | Tables for Power BI |

Everything listens on this computer only. Airflow has no login for that reason.

<details><summary>Versions</summary>

| Part | Version | Pinned in |
|---|---|---|
| Airflow | 3.4.1 | `airflow/Dockerfile` |
| DuckDB, dbt Core, dbt-duckdb | 1.5.6, 1.12.8, 1.12.0 | `pyproject.toml`, `uv.lock` |
| PyIceberg, Lakekeeper (Iceberg catalog) | 0.12.0, 0.13.9 | `uv.lock`, `lakekeeper/compose.yml` |
| Silo (MinIO fork), PostgreSQL | 2026-12-07, 17.12 | `minio/compose.yml`, `postgres/compose.yml` |
| Ossie | 0.3.0.dev0, converter at one commit | `semantic/`, `pyproject.toml` |
| Claude Agent SDK | see lockfile | `agent/uv.lock` |
</details>

## Tests

| Command | What it checks | Time |
|---|---|---|
| `make test` | Lint, types, unit tests, and SQL against DAX for every metric | 1 minute |
| `make test-lake` | The whole pipeline on a small made-up lake | 10 minutes |
| `make evals` | 38 questions to the real assistant ([last result](agent/evals/report.md)) | 5 minutes, about $1 |

CI runs the first two on every pull request and looks for secrets in the Git history.

## What we ran into

| Problem | What we did |
|---|---|
| The shop has three revenues: $522,574.73 by visit, $523,169.73 by order, $523,242.47 by product | We report the first and explain the others ([10](docs/data-decisions.md#10-revenue-is-the-visit-total)) |
| Google doesn't record a view on a full product page | Those pages count as views now ([19](docs/data-decisions.md#19-a-full-product-page-is-a-view)) |
| People view one SKU and buy another | We link them. 202 "never bought" products became 21 ([15](docs/data-decisions.md#15-products-are-matched-by-parent)) |
| Many sales have no recorded view | Sales per view only counts sales after a view. 15 products in February were wrongly "rarely bought" ([35](docs/data-decisions.md#35-some-products-have-too-few-views-and-adds)) |
| An old run could publish half of a newer one | Every table remembers which run built it ([21](docs/decisions.md#21-gold-is-all-or-nothing)) |

## Self-reflection

### 1. Why is bronze in Iceberg and silver/gold in DuckLake? What would you change in production?

Bronze is in Iceberg because it's the raw data that everything else is rebuilt from. Other teams can read it with their own tools, such as Snowflake,
without pulling it from BigQuery again.

Silver and gold are in DuckLake because all the tables are published together. If a publish fails, the current version still points to the last
successful one, and not to 7 of the 15 tables.

In production I wouldn't run this on a laptop, because an unreliable machine would have to be on all the time. I'd use something like Snowflake, so
that backups are automatic and everyone in the office who is authorized can use the data. Airflow and the agent would still need their own server.
The downsides are that vendor lock-in is real with Snowflake, and that our setup now is cheaper.

### 2. Where does each format keep its metadata, and how did you verify it?

Iceberg keeps its metadata in files in Silo, next to the data. DuckLake keeps it in tables in PostgreSQL.

I verified it by asking for both. The Iceberg catalog gave me the address of a metadata file in the bronze bucket. In PostgreSQL I could see the Parquet
files of gold, and the version in which each one was added. If I lost PostgreSQL, the Iceberg layer would be easier to get back.

### 3. What happens if a day is loaded twice, or not at all?

If a day is loaded twice, the visits don't double, because the new load replaces that day and is not added to it. We did this with 1 December 2016, and
the totals stayed the same.

If a day in the middle is not loaded, publish notices, because it compares our days with the ones in BigQuery, up to our newest day. Meanwhile, Power BI
shows the last good version. That's better because it doesn't report less or more than what really happened. A day that is simply not there yet doesn't
stop anything.

### 4. Why would a stakeholder trust a number from the agent?

They see the exact SQL query that ran. If the agent can't verify a number, it doesn't show it at all. If they open Power BI next to it, they see the same
number, because both use the same measures and the same version of the data.

They should not simply trust it when we don't have a measure for the question. The agent then writes its own query, and the answer says "not a governed
metric, not confirmed".

### 5. What breaks first at 100 times the data volume?

Loading from BigQuery fails first, because of our own 100 MB safety limit. A day would be 2.2 GB instead of 22 MB.

If I fix that, memory is next: dbt would have to build 500 million product rows with 2 GB per task. I would build a few days at a time instead of all of
them, so that not everything has to be in memory at once. That's slower, but it costs nothing. With money, I'd use a bigger engine such as Snowflake.
