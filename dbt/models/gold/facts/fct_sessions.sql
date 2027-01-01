-- One row per visit per day. No rates here: conversion and bounce rate are defined in Ossie.
with hit_summary as (
    select
        session_key,
        arg_min({{ page_key() }}, hit_number) filter (is_entrance) as landing_page_key,
        -- Google records a view only in the quick view. The full page of a product ends in .axd (decision 19).
        bool_or(action_type = '2' or (hit_type = 'PAGE' and page_path like '%.axd%')) as has_product_view,
        bool_or(action_type = '3') as has_add_to_cart,
        bool_or(action_type = '5') as has_checkout
    from {{ ref('slv_hits') }}
    where {{ only_days('session_date') }}
    group by session_key
)

select
    -- Keys
    session_key,
    session_date,
    visitor_id,
    {{ channel_key() }} as channel_key,
    {{ device_key() }} as device_key,
    {{ geography_key() }} as geography_key,
    -- A visit with only events has no landing page, so it gets the "Unknown" page
    coalesce(landing_page_key, {{ page_key("'Unknown'", "'Unknown'") }}) as landing_page_key,

    -- Numbers to add up
    visits,
    pageviews,
    hits,
    time_on_site_s, -- NULL when Google couldn't measure it
    transactions,
    revenue_usd,

    -- Funnel: every step the visit reached, even if it skipped an earlier one (decision 19)
    coalesce(has_product_view, false) as has_product_view,
    coalesce(has_add_to_cart, false) as has_add_to_cart,
    coalesce(has_checkout, false) as has_checkout,
    transactions > 0 as has_purchase,

    is_bounce,
    is_new_visitor,
    is_true_direct
from {{ ref('slv_sessions') }}
left join hit_summary using (session_key)
where {{ only_days('session_date') }}
