-- One row per day, channel and device. A visit counts for every step it reached, even if it skipped one (decision 19).
select
    session_date,
    channel_key,
    device_key,
    sum(visits) as sessions,
    sum(if(has_product_view, visits, 0)) as sessions_with_view,
    sum(if(has_add_to_cart, visits, 0)) as sessions_with_cart,
    sum(if(has_checkout, visits, 0)) as sessions_with_checkout,
    sum(if(has_purchase, visits, 0)) as sessions_with_purchase,
    -- Cart abandonment needs both in the same visit. Some buyers have no recorded add to cart.
    sum(if(has_add_to_cart and has_purchase, visits, 0)) as sessions_with_cart_and_purchase
from {{ ref('fct_sessions') }}
group by session_date, channel_key, device_key
