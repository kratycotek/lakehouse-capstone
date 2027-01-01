-- One row per day, channel and device. Only numbers that can be added up: visitors and rates are calculated in Ossie.
select
    session_date,
    channel_key,
    device_key,
    sum(visits) as sessions,
    sum(if(is_new_visitor, visits, 0)) as new_visitor_sessions,
    sum(pageviews) as pageviews,
    sum(if(is_bounce, visits, 0)) as bounced_sessions,
    sum(if(has_purchase, visits, 0)) as sessions_with_purchase, -- for the conversion rate
    sum(transactions) as transactions, -- for the average order value
    sum(revenue_usd) as revenue_usd
from {{ ref('fct_sessions') }}
group by session_date, channel_key, device_key
