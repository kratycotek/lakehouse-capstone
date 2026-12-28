-- Each day's totals must appear twice: once from the visits, once from the daily table. Any row returned here is a failure.
with totals as (
    select
        session_date,
        sum(visits) as sessions,
        count(*) filter (is_new_visitor) as new_visitor_sessions,
        sum(pageviews) as pageviews,
        count(*) filter (is_bounce) as bounced_sessions,
        count(*) filter (has_purchase) as sessions_with_purchase,
        sum(transactions) as transactions,
        sum(revenue_usd) as revenue_usd
    from {{ ref('fct_sessions') }}
    group by session_date

    union all

    select
        session_date,
        sum(sessions),
        sum(new_visitor_sessions),
        sum(pageviews),
        sum(bounced_sessions),
        sum(sessions_with_purchase),
        sum(transactions),
        sum(revenue_usd)
    from {{ ref('agg_daily_channel') }}
    group by session_date
)

select *, count(*) as found
from totals
group by all
having count(*) <> 2
