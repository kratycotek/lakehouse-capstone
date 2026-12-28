-- Each day's totals must appear twice: once from the visits, once from the daily table. Any row returned here is a failure.
with totals as (
    select
        session_date,
        sum(visits) as sessions,
        count(*) filter (has_product_view) as sessions_with_view,
        count(*) filter (has_add_to_cart) as sessions_with_cart,
        count(*) filter (has_checkout) as sessions_with_checkout,
        count(*) filter (has_purchase) as sessions_with_purchase,
        count(*) filter (has_add_to_cart and has_purchase) as sessions_with_cart_and_purchase
    from {{ ref('fct_sessions') }}
    group by session_date

    union all

    select
        session_date,
        sum(sessions),
        sum(sessions_with_view),
        sum(sessions_with_cart),
        sum(sessions_with_checkout),
        sum(sessions_with_purchase),
        sum(sessions_with_cart_and_purchase)
    from {{ ref('agg_funnel_daily') }}
    group by session_date
)

select *, count(*) as found
from totals
group by all
having count(*) <> 2
