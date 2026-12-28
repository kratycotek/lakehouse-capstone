-- One row per day, channel and device. Only numbers that can be added up: visitors and rates are calculated in Ossie.
select
    session_date,
    channel_key,
    device_key,
    sum(visits) as sessions,
    count(*) filter (is_new_visitor) as new_visitor_sessions,
    sum(pageviews) as pageviews,
    count(*) filter (is_bounce) as bounced_sessions,
    count(*) filter (has_purchase) as sessions_with_purchase, -- for the conversion rate
    sum(transactions) as transactions, -- for the average order value
    sum(revenue_usd) as revenue_usd
from {{ ref('fct_sessions') }}
group by session_date, channel_key, device_key
