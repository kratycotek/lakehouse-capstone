-- One row per hit: a page view or an event.
select
    hit_key,
    session_key, -- links to slv_sessions
    hit.hitNumber as hit_number,
    date as session_date, -- the session's reporting day (Pacific)
    to_timestamp(visitStartTime + hit.time / 1000) at time zone 'UTC' as hit_at_utc, -- hit.time is milliseconds since the session started
    hit.time as ms_since_session_start,
    hit.type as hit_type,

    -- Page
    {{ or_unknown('hit.page.hostname') }} as hostname,
    {{ or_unknown('hit.page.pagePath') }} as page_path,
    {{ or_unknown('hit.page.pageTitle') }} as page_title,
    coalesce(hit.isEntrance, false) as is_entrance,
    coalesce(hit.isExit, false) as is_exit,

    hit.eCommerceAction.action_type as action_type, -- Google's code: 3 = add to cart, 6 = purchase

    -- Event. Page views have none, so they are "Unknown" too: filter on hit_type = 'EVENT' before counting.
    {{ or_unknown('hit.eventInfo.eventCategory') }} as event_category,
    {{ or_unknown('hit.eventInfo.eventAction') }} as event_action,

    -- Order. Only for looking at single orders: official revenue is slv_sessions.revenue_usd.
    hit.transaction.transactionId as transaction_id,
    cast(hit.transaction.transactionRevenue / 1e6 as decimal(12, 2)) as transaction_revenue_usd, -- NULL when this hit recorded no amount
    cast(hit.transaction.transactionTax / 1e6 as decimal(12, 2)) as transaction_tax_usd,
    cast(hit.transaction.transactionShipping / 1e6 as decimal(12, 2)) as transaction_shipping_usd,

    _batch_id as bronze_batch_id
from {{ ref('stg_hits') }}
