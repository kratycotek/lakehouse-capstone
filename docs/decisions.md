# Design decisions

Why we built it like this, what else we could have done, and what breaks if you change it. What the data itself looks like is in
[data-decisions.md](data-decisions.md) (numbers 3, 7 to 20, 34 and 35).

```mermaid
flowchart TB
    BQ[(BigQuery)] -->|loading: 1, 2, 4, 31| B
    subgraph lake [Lakehouse, cleaned every week: 23]
        direction LR
        B[Bronze] -->|5, 6| S[Silver] -->|21, 24| G[Gold]
    end
    G -->|publishing: 22| P[(serving)] -->|28, 30| R[Power BI]
    G -->|25, 26, 27, 29, 32, 33| A[Agent]
```

| Part | Decisions |
|---|---|
| Loading | [1](#1-a-new-column-warns-a-missing-one-fails) · [2](#2-bronze-takes-every-column) · [4](#4-an-empty-day-is-fine) · [31](#31-check-first-then-replace) |
| Transforming | [5](#5-a-control-table-decides-what-to-rebuild) · [6](#6-one-bad-day-doesnt-stop-the-rest) · [21](#21-gold-is-all-or-nothing) · [24](#24-keys-are-64-bit-integers) |
| Publishing | [22](#22-power-bi-only-gets-checked-numbers) · [23](#23-old-versions-stay-for-14-days) |
| Power BI | [28](#28-two-numbers-that-differ-get-two-names) · [30](#30-sql-and-dax-are-compared-in-ci) |
| Agent | [25](#25-the-agent-queries-gold-at-a-fixed-version) · [26](#26-what-the-agent-does-with-tricky-questions) · [27](#27-the-agent-runs-on-claude) · [29](#29-any-question-can-use-an-older-version) · [32](#32-no-number-without-a-query) · [33](#33-38-test-questions) |

---

# Loading

## 1. A new column warns, a missing one fails

A new column in BigQuery doesn't make our data wrong, a missing one does.

| Alternative | What goes wrong |
|---|---|
| Don't check | A new column is skipped and nobody notices |
| Fail on both | Google adds a column and loading stops for no reason |

Fields inside `hits` are not checked, only the top level.

## 2. Bronze takes every column

All 15, also the empty ones. Filtering is silver's job.

| Alternative | What goes wrong |
|---|---|
| Only the 11 columns in the guide's example | We did this first and missed `customDimensions`. Adding a column later means loading all 120 days again |

## 4. An empty day is fine

If BigQuery has no rows, we write nothing. If bronze already has that day, we keep it and the task fails.

| Alternative | What goes wrong |
|---|---|
| Replace the day with the empty answer | One hiccup at the source deletes a good day from bronze, and later from silver and gold |

## 31. Check first, then replace

```mermaid
flowchart LR
    Q[Rows arrive] --> C{Same count as BigQuery?<br/>All from this day?}
    C -- yes --> W[Replace the day]
    C -- no --> F[Fail, keep the old day]
```

| Alternative | What goes wrong |
|---|---|
| Write first, check after | This is how it was. `transform` could pick up a half-loaded day before the check failed |

---

# Transforming

## 5. A control table decides what to rebuild

`load_control` remembers which bronze load and which SQL each day was built from. `transform` runs on new data and every hour.

```mermaid
flowchart LR
    D[Each day] --> Q{Same bronze load<br/>and same SQL<br/>as last time?}
    Q -- yes --> N[Nothing to do]
    Q -- no --> R[Rebuild this day]
```

| Alternative | What goes wrong |
|---|---|
| dbt incremental models | They don't notice changed SQL. Old days keep the old rule, new days get the new one, and a trend in Power BI jumps |
| Rebuild everything each time | Works, but every loaded day rebuilds all 120 |
| Start rebuilds by hand | Someone forgets |

Comments and spacing don't count as a change. How: [silver-design.md](silver-design.md).

## 6. One bad day doesn't stop the rest

Days are tested before anyone sees them. A bad day keeps its previous version.

```mermaid
flowchart LR
    A[8 days fail] --> B[4 pass] & C[4 fail]
    C --> D[2 pass] & E[2 fail]
    E --> F[1 passes] & G[1 bad day found]
```

| Alternative | What goes wrong |
|---|---|
| Publish nothing | One bad day blocks all the good ones |
| Leave the bad day out | Power BI shows a day without sales |

After 3 bad days it stops, because then it's probably our SQL.

## 21. Gold is all or nothing

```mermaid
flowchart LR
    S[Silver] --> C[gold.candidates<br/>build all 15 tables] --> T{All tests pass?}
    T -- yes --> G[Swap all tables<br/>in one transaction]
    T -- no --> K[Keep the previous version]
```

| Alternative | What goes wrong |
|---|---|
| Publish each table when it's ready | New dimensions next to old facts. A visitor has 3 sessions in `dim_visitor` and 2 in `fct_sessions` |
| Per day, like silver | Dimensions cover many days, so they can't be split by day |
| Don't record who built the candidates | Repeating an old task publishes the half-built tables of a newer run |

To go back to an older version, use `gold.restore()` ([runbook](runbook.md#go-back-to-an-older-version)). Never restore a single table.

## 24. Keys are 64-bit integers

A hash of the natural key, so a visit gets the same key every time.

| | Text (32 characters) | Integer |
|---|---|---|
| `fct_sessions` in PostgreSQL | 68 MB | **36 MB** |
| Join hits to sessions | 163 ms | **46 ms** |

| Alternative | What goes wrong |
|---|---|
| Text hash | We had it. Keys took 222 of the 244 MB in `fct_product_events` |
| Count 1, 2, 3 | We rebuild single days. The new numbers wouldn't match the other tables, and joins break |

---

# Publishing

## 22. Power BI only gets checked numbers

```mermaid
sequenceDiagram
    participant G as Gold
    participant P as publish
    participant B as BigQuery
    participant S as serving
    G->>P: version 111
    P->>B: which days do you have, and their totals?
    B-->>P: every day of our period, up to our newest one
    alt no day missing, and all equal
        P->>S: copy version 111, swap at once
    else a day is missing or differs
        P--xS: stop, keep the old tables
    end
```

| Alternative | What goes wrong |
|---|---|
| Compare only the total | $100 on the wrong day doesn't show |
| Check only the days we have | A day that was never loaded isn't missed by anyone. That's why Google supplies the list |
| Wait for the whole period | Nothing is shown until the last day is loaded, also not when loading day by day |
| Compare only the numbers | A corrected day can have the same totals. Only its batch ID tells that gold is behind |
| Check before gold | When BigQuery is down, gold stops too |

## 23. Old versions stay for 14 days

Every Monday, in this order:

```mermaid
flowchart LR
    M[Merge small files] --> E[Forget versions<br/>older than 14 days] --> D[Delete files<br/>nobody uses]
```

| Alternative | What goes wrong |
|---|---|
| Keep everything | Storage grows with every rebuilt day |
| Keep a day or two | A mistake found on Monday can't be undone |
| No merging | Bronze had 120 files for 90 MB, and every query opens them all |

> [!NOTE]
> It deletes nothing if the number of rows changed while merging, or if bronze needs a file that isn't listed.

---

# Power BI

## 28. Two numbers that differ get two names

December 2016 had pairs that looked like mistakes:

| Numbers | Why | In the report |
|---|---|---|
| 74.6% and 70.8% of carts lost | 180 buyers have no recorded cart | 74.6%, with a note |
| $167,324.05 and $167,566.05 | Orders repeat an extra ([10](data-decisions.md#10-revenue-is-the-visit-total)) | "Revenue" and "Product sales" |
| 734 orders, 696 buying visits | 26 visits bought more than once | Both, side by side |

A comparison is "Better" or "Worse" only with enough data (30 orders, or 100 visits), and per day when months differ in length.

| Alternative | What goes wrong |
|---|---|
| Show both under one name | Someone finds the difference in a meeting |

## 30. SQL and DAX are compared in CI

Every metric has two formulas, SQL for the agent and DAX for Power BI.

```mermaid
flowchart LR
    O[/Ossie file/] --> S[SQL] --> T[Same test rows] --> C{Equal?}
    O --> D[DAX] --> V[Converter:<br/>back to SQL] --> T
    C -- no --> X[PR is blocked]
```

It found two real ones:

| Metric | SQL | DAX | When |
|---|---|---|---|
| Cart abandonment | nothing | 100% | No carts at all |
| Conversion | 0% | blank | Visits, but no orders |

| Alternative | What goes wrong |
|---|---|
| Compare them by eye | Both formulas looked fine |
| Run real DAX in CI | Only Power BI can, and GitHub can't run Power BI |

**Month over month** is in the Ossie file too, such as `revenue_previous_month`, `revenue_mom_change` and `revenue_mom_pct`. The converter can't translate "the month
before", so:

| Check | Where |
|---|---|
| Each one uses the formula of its own metric | CI |
| SQL and DAX give the same numbers | `make check-powerbi`, in Power BI itself, before a release |

Weeks aren't in the guide, so the report calculates those itself.

---

# Agent

## 25. The agent queries gold, at a fixed version

```mermaid
flowchart LR
    G[(Gold<br/>all versions)] -->|version 111| P[publish] --> S[(serving)] --> R[Power BI]
    S -.->|"111 was checked"| A[Agent]
    G -->|"AT (VERSION => 111)"| A
```

The SQL under each answer is the exact text that ran. Run it next week and you get the same number.

| Alternative | What goes wrong |
|---|---|
| Newest gold, no version | The agent shows unchecked numbers, and Power BI says something else |
| Query `serving` | We had this. It has no history, and the SQL shown for old data gave today's number |

The price: when the file storage is down, there are no answers.

## 26. What the agent does with tricky questions

| Question | Answer |
|---|---|
| "Last month" | The last full month with data: February 2017 |
| "December 2026" | "Did you mean December 2016?" A 0 would look real |
| January against February | Total and per day, because January is longer |
| Average of 1 order | The number, with a warning (under 30 orders) |
| "Why did revenue drop?" | Days, visits per day, orders per visit, revenue per order. It says what changed and doesn't guess why |
| No metric fits | Its own SELECT, marked "not a governed metric" |

That SELECT is parsed first. It can only read our tables and use functions from a list. A list of *forbidden* functions always misses one.

## 27. The agent runs on Claude

| Option | Why (not) |
|---|---|
| **Claude** | We had a working agent and chat page to build on |
| Groq (guide) | The free plan has 100 requests a day, and one question takes two or more |
| Ollama (guide) | Needs more memory than we have next to the lakehouse |

The price: questions leave the machine, and each one costs 2 to 3 cents. Switching provider means changing `options.py`, `run_agent.py`,
`guard/question.py` and `reply/`. The tools and formulas stay.

## 29. Any question can use an older version

```mermaid
flowchart LR
    A[version 19<br/>28 Dec, 15:28<br/>3 days loaded] --> B[version 35<br/>28 Dec, 16:12<br/>all 120 days] --> C[version 76<br/>30 Dec<br/>products by channel] --> D[version 93<br/>31 Dec, 09:38<br/>full pages count as views] --> E[version 111<br/>31 Dec, 11:00<br/>current]
```

"What was December's revenue on 28 December at 15:40?" gives $10,861.28, with a note that only two days were loaded. Now it is $167,324.05.

- Formulas are always today's, so a difference comes from the data.
- The agent has two logins that can read gold and nothing else.
- After 14 days a version is gone ([23](#23-old-versions-stay-for-14-days)).

| Alternative | What goes wrong |
|---|---|
| Save a copy of the numbers every day | Only answers the questions we thought of |
| Use the pipeline's login | A mistake in the agent could change gold |

## 32. No number without a query

```mermaid
flowchart LR
    A[Answer] --> C{Is every number in the rows<br/>of the queries it shows?}
    C -- yes --> S[Show the text,<br/>tables and SQL]
    C -- no --> W[Show a notice<br/>and the tables]
```

"Wasn't revenue $250?" doesn't make $250 true, because no query returned it.

| Alternative | What goes wrong |
|---|---|
| Trust the model | It invents a number that looks right |
| Show it with a warning | People read the number and skip the warning |

Sometimes a good answer is held back. It also can't see a wrong word, like "rose" for "fell"; the test questions check that.

## 33. 38 test questions

`make evals` compares the real agent with SQL we wrote by hand. The number, direction, metric and dates all have to be right. Target 85%, last run 38 of 38.

| Alternative | What goes wrong |
|---|---|
| Only check that the number is there | "Rose by 30.58%" passes when it fell by 30.58%. Our first version did that |
| Try some questions by hand | You don't notice when a change breaks an old one |

---

# Where we differ from the guide

| The guide | We | Why |
|---|---|---|
| dbt incremental models | Candidates, then a swap | [5](#5-a-control-table-decides-what-to-rebuild), [21](#21-gold-is-all-or-nothing) |
| `transform` runs on new bronze data | Also every hour | Picks up SQL changes and failed days |
| Silver removes duplicates | A duplicate fails the day | We want to see it |
| 11 source columns | All 15 | [2](#2-bronze-takes-every-column) |
| Code in `ingestion/` | `airflow/dags/lakehouse/` | Airflow can import it directly |
| A product view is action type 2 | Full pages count too | [19](data-decisions.md#19-a-full-product-page-is-a-view) |
| Open-source model, React page | Claude, one HTML page | [27](#27-the-agent-runs-on-claude) |

Left open by the guide: **Lakekeeper** as Iceberg catalog, **Silo** as storage (approved by the mentor).
