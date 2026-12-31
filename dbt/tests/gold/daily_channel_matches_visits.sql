-- Each row of the daily table must appear twice: once from the visits, once from the daily table. Any row returned here is a failure.
with totals as (
    select
        session_date, channel_key, device_key,
        sum(visits) as sessions,
        sum(if(is_new_visitor, visits, 0)) as new_visitor_sessions,
        sum(pageviews) as pageviews,
        sum(if(is_bounce, visits, 0)) as bounced_sessions,
        sum(if(has_purchase, visits, 0)) as sessions_with_purchase,
        sum(transactions) as transactions,
        sum(revenue_usd) as revenue_usd
    from {{ ref('fct_sessions') }}
    group by session_date, channel_key, device_key

    union all

    select
        session_date, channel_key, device_key,
        sum(sessions),
        sum(new_visitor_sessions),
        sum(pageviews),
        sum(bounced_sessions),
        sum(sessions_with_purchase),
        sum(transactions),
        sum(revenue_usd)
    from {{ ref('agg_daily_channel') }}
    group by session_date, channel_key, device_key
)

select *, count(*) as found
from totals
group by all
having count(*) <> 2
