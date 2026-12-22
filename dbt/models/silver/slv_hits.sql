-- One row per hit: a page view or an event.
with hits as (
    select
        session_key,
        date,
        visitStartTime,
        _batch_id,
        unnest(hits) as hit -- turns one session with 10 hits into 10 rows
    from {{ ref('stg_sessions') }}
)

select
    md5(session_key || '|' || hit.hitNumber) as hit_key,
    session_key, -- links to slv_sessions
    hit.hitNumber as hit_number,
    date as session_date, -- the session's reporting day (Pacific)
    to_timestamp(visitStartTime + hit.time / 1000) at time zone 'UTC' as hit_at_utc, -- hit.time is milliseconds since the session started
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

    _batch_id as bronze_batch_id
from hits
