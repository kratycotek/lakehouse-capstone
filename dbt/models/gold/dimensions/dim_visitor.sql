-- One row per visitor, rebuilt completely each time (SCD type 1: only the current state, no history).
-- Everything is about the days we loaded, not the visitor's whole past at Google.
select
    visitor_id,
    min(session_date) as first_seen_date,
    max(session_date) as last_seen_date,
    arg_min(channel, (started_at_utc, session_key)) as first_channel,
    sum(visits) as lifetime_sessions,
    -- True for all visits of a buyer, also the ones before the first purchase.
    bool_or(transactions > 0) as is_purchaser
from {{ ref('slv_sessions') }}
group by visitor_id
