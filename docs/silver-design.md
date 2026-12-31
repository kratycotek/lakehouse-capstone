# Silver design

Three tables, one dbt task each. Why it works like this: [decisions 5 and 6](decisions.md#5-a-control-table-decides-what-to-rebuild).

```mermaid
flowchart LR
    F[find_days] --> A[slv_sessions<br/>319,982] --> B[slv_hits<br/>1,381,209] --> C[slv_hit_products<br/>5,009,728] --> P[publish]
    F -.->|nothing changed| X[stop]
```

## When is a day rebuilt?

`load_control` has one row for each time a day was published or failed. Rows are only added.

| What happened | What differs from the last published row | Result |
|---|---|---|
| New day | there is no row | build it |
| Bronze loaded again | `bronze_batch_id` | rebuild that day |
| SQL changed, or changed back | `rules_version` | rebuild all days |
| Last run failed | still the old row | try again |
| Nothing | nothing | stop |

`rules_version` is a hash of the parsed SQL (`sqlglot`), so comments and spacing don't count. We tried a regex. It missed two real changes inside quotes.

The new days and their control rows are written in one transaction, so the two can't disagree.

## Tests before publishing

| Could go wrong | Test |
|---|---|
| Same visit twice | `session_key` is unique |
| Rows lost or multiplied | Counts equal bronze |
| Money converted wrongly | Revenue per day equals bronze |
| Hit without a visit | Every hit has a session, every product a hit |

## What does empty mean?

> [!TIP]
> Nothing happened: **0**. Couldn't be measured: **NULL**. Text is missing: **"Unknown"**.

| Column | Empty in the source | Silver |
|---|---|---|
| `transactions`, `revenue_usd` | 98.8% | 0, no order |
| `is_bounce` | 51.4% | false |
| `is_new_visitor` | 22.3% | false, a returning visitor |
| `pageviews` | 27 visits | 0, only events |
| `time_on_site_s` | 48.7% | NULL, nearly all are bounces |
| `transaction_revenue_usd` on a hit | hits without an amount | NULL ([9](data-decisions.md#9-a-hit-without-an-amount-is-null)) |
| tax and shipping on a hit | also some orders | NULL |
| `region`, `city`, `campaign`, ... | varies | "Unknown" |
| `sales_region` | 24.0% | "Unknown" |

An average of `time_on_site_s` leaves out the visits that weren't measured.
