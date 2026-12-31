-- Each row of the daily table must appear twice: once from the visits, once from the daily table. Any row returned here is a failure.
with totals as (
    select
        session_date, channel_key, device_key,
        sum(visits) as sessions,
        sum(if(has_product_view, visits, 0)) as sessions_with_view,
        sum(if(has_add_to_cart, visits, 0)) as sessions_with_cart,
        sum(if(has_checkout, visits, 0)) as sessions_with_checkout,
        sum(if(has_purchase, visits, 0)) as sessions_with_purchase,
        sum(if(has_add_to_cart and has_purchase, visits, 0)) as sessions_with_cart_and_purchase
    from {{ ref('fct_sessions') }}
    group by session_date, channel_key, device_key

    union all

    select
        session_date, channel_key, device_key,
        sum(sessions),
        sum(sessions_with_view),
        sum(sessions_with_cart),
        sum(sessions_with_checkout),
        sum(sessions_with_purchase),
        sum(sessions_with_cart_and_purchase)
    from {{ ref('agg_funnel_daily') }}
    group by session_date, channel_key, device_key
)

select *, count(*) as found
from totals
group by all
having count(*) <> 2
