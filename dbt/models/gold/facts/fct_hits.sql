-- One row per hit: a page view or an event. No revenue here, it is in the other three facts.
with hits as (
    select *, {{ page_key() }} as page_key
    from {{ ref('slv_hits') }}
    where {{ only_days('session_date') }}
)

select
    -- Keys
    hits.hit_key,
    hits.session_key,
    hits.session_date,
    visits.visitor_id,
    visits.channel_key,
    visits.device_key,
    visits.geography_key,
    hits.page_key,
    hits.action_type,

    hits.hit_number,
    hits.hit_at_utc,
    hits.hit_type,
    hits.event_category, -- "Unknown" on page views
    hits.event_action,
    hits.is_entrance,
    hits.is_exit,

    -- Numbers to add up
    cast(hits.hit_type = 'PAGE' as integer) as page_views,
    cast(hits.hit_type = 'EVENT' as integer) as events
from hits
inner join {{ ref('fct_sessions') }} as visits using (session_key)
