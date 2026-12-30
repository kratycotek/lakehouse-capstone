-- No day may be stored twice in a daily table. Any row returned here is a failure.
select 'agg_daily_channel' as daily_table, session_date, count(*) as found
from {{ ref('agg_daily_channel') }}
group by session_date, channel_key, device_key
having count(*) > 1

union all

select 'agg_funnel_daily', session_date, count(*)
from {{ ref('agg_funnel_daily') }}
group by session_date, channel_key, device_key
having count(*) > 1

union all

select 'agg_product_daily', session_date, count(*)
from {{ ref('agg_product_daily') }}
group by session_date, product_sku, channel_key, device_key, geography_key
having count(*) > 1
