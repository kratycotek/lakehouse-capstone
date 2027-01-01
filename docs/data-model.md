# Data model

Gold is a star schema. For all the columns, run `make dbt-docs`. The metrics are in
[`semantic/ga_analytics.ossie.yaml`](../semantic/ga_analytics.ossie.yaml).

## The tables and how they connect

```mermaid
erDiagram
    dim_date ||--o{ fct_sessions : session_date
    dim_visitor ||--o{ fct_sessions : visitor_id
    dim_channel ||--o{ fct_sessions : channel_key
    dim_device ||--o{ fct_sessions : device_key
    dim_geography ||--o{ fct_sessions : geography_key
    dim_page ||--o{ fct_sessions : landing_page_key
    fct_sessions ||--o{ fct_hits : session_key
    fct_sessions ||--o{ fct_transactions : session_key
    fct_sessions ||--o{ fct_product_events : session_key
    fct_hits ||--o{ fct_product_events : hit_key
    dim_page ||--o{ fct_hits : page_key
    dim_ecommerce_action ||--o{ fct_hits : action_type
    dim_product ||--o{ fct_product_events : product_sku
    dim_product ||--o{ dim_product : parent_sku

    fct_sessions {
        bigint session_key PK "visitor + visit ID + date"
        date session_date FK
        int visits
        int transactions
        decimal revenue_usd "official revenue"
        bool has_product_view
        bool has_add_to_cart
        bool has_checkout
        bool has_purchase
        bool is_bounce
    }
    fct_hits {
        bigint hit_key PK "session + hit number"
        bigint session_key FK
        text action_type FK
    }
    fct_transactions {
        bigint transaction_key PK "the hit of the order"
        text transaction_id "not unique"
        decimal order_revenue_usd
        decimal tax_usd
        decimal shipping_usd
    }
    fct_product_events {
        bigint product_event_key PK "hit + position"
        text product_sku FK
        int product_views
        int add_to_carts
        int purchase_lines
        int purchase_lines_after_view
        int units_sold
        decimal product_revenue_usd
    }
```

Some links are left out of the picture. The [bus matrix](#bus-matrix) has all of them.

## One row is ...

| Table | One row per | Rows |
|---|---|---|
| `slv_sessions` | visit per day | 319,982 |
| `slv_hits` | page view or event | 1,381,209 |
| `slv_hit_products` | product on a hit | 5,009,728 |
| `fct_sessions` | visit per day | 319,982 |
| `fct_hits` | page view or event | 1,381,209 |
| `fct_product_events` | product on a hit, also those only shown | 5,009,728 |
| `fct_transactions` | recorded purchase | 3,851 |
| `agg_daily_channel` | day, channel and device | 22,834 |
| `agg_funnel_daily` | day, channel and device | 22,834 |
| `agg_product_daily` | day, SKU, channel, device and place | 84,231 |

A visit over midnight is on both days, like at Google, so the date is part of its key.

## Bus matrix

| | `fct_sessions` | `fct_hits` | `fct_product_events` | `fct_transactions` |
|---|---|---|---|---|
| `dim_date` | ✓ | ✓ | ✓ | ✓ |
| `dim_visitor` | ✓ | ✓ | ✓ | ✓ |
| `dim_channel` | ✓ | ✓ | ✓ | ✓ |
| `dim_device` | ✓ | ✓ | ✓ | ✓ |
| `dim_geography` | ✓ | ✓ | ✓ | ✓ |
| `dim_page` | landing page | ✓ | ✓ | |
| `dim_product` | | | ✓ | |
| `dim_ecommerce_action` | | ✓ | ✓ | |

## Keys

A hash of the natural key ([24](decisions.md#24-keys-are-64-bit-integers)). Dates, visitor IDs and SKUs stay as they are. dbt tests that every key is
unique and exists in the table it points to.

## The main metrics

| Metric | Definition | Watch out |
|---|---|---|
| Sessions | Visits with interaction (`totals.visits` = 1) | |
| Users | Different visitor IDs | Can't be added up across days or channels |
| Revenue | Google's total per visit, without tax and shipping | Never add up orders or products instead ([10](data-decisions.md#10-revenue-is-the-visit-total)) |
| Conversion rate | Visits with at least one order / visits | A visit with three orders counts once |
| Average order value | Revenue / orders | |
| Bounce rate | Visits that Google counted as a bounce / visits | |
| Cart abandonment | Visits with a cart and no order / visits with a cart | Orders without a recorded cart are left out |

The other 15 are in the Ossie file, and the month-over-month versions of 11 of them.
