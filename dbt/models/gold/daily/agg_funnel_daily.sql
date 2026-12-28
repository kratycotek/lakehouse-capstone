-- One row per day, channel and device. A visit counts for every step it reached, even if it skipped one (decision 19).
select
    session_date,
    channel_key,
    device_key,
    sum(visits) as sessions,
    count(*) filter (has_product_view) as sessions_with_view,
    count(*) filter (has_add_to_cart) as sessions_with_cart,
    count(*) filter (has_checkout) as sessions_with_checkout,
    count(*) filter (has_purchase) as sessions_with_purchase,
    -- Cart abandonment needs both in the same visit. Some buyers have no recorded add to cart.
    count(*) filter (has_add_to_cart and has_purchase) as sessions_with_cart_and_purchase
from {{ ref('fct_sessions') }}
group by session_date, channel_key, device_key
