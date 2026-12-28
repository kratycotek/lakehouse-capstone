-- Each day's totals must appear twice: once from the events, once from the daily table. Any row returned here is a failure.
with totals as (
    select
        session_date,
        sum(product_views) as product_views,
        sum(add_to_carts) as add_to_carts,
        sum(purchase_lines) as purchase_lines,
        sum(units_sold) as units_sold,
        sum(product_revenue_usd) as product_revenue_usd
    from {{ ref('fct_product_events') }}
    where product_views + add_to_carts + purchase_lines > 0
    group by session_date

    union all

    select
        session_date,
        sum(product_views),
        sum(add_to_carts),
        sum(purchase_lines),
        sum(units_sold),
        sum(product_revenue_usd)
    from {{ ref('agg_product_daily') }}
    group by session_date
)

select *, count(*) as found
from totals
group by all
having count(*) <> 2
