-- Each day's totals must appear twice: once from silver, once from gold. Any row returned here is a failure.
with visits as (
    select session_date, count(*) as sessions, sum(transactions) as transactions, sum(revenue_usd) as revenue_usd
    from {{ ref('slv_sessions') }}
    where {{ only_days('session_date') }}
    group by session_date

    union all

    select session_date, count(*), sum(transactions), sum(revenue_usd)
    from {{ ref('fct_sessions') }}
    group by session_date
),

products as (
    select session_date, count(*) as product_rows, sum(product_revenue_usd) as product_revenue_usd
    from {{ ref('slv_hit_products') }}
    where {{ only_days('session_date') }}
    group by session_date

    union all

    select session_date, count(*), sum(product_revenue_usd)
    from {{ ref('fct_product_events') }}
    group by session_date
)

select 'visits' as compared, session_date, count(*) as found
from visits
group by session_date, sessions, transactions, revenue_usd
having count(*) <> 2

union all

select 'products', session_date, count(*)
from products
group by session_date, product_rows, coalesce(product_revenue_usd, 0)
having count(*) <> 2
