-- One row per combination of where visitors came from. Reports use channel; source and campaign need a note (decision 14).
select distinct
    {{ channel_key() }} as channel_key,
    channel,
    source,
    medium,
    campaign,
    keyword,
    ad_content,
    -- Google's advertising channels (decision 18). By channel, because Google often has no medium for paid clicks.
    channel in ('Paid Search', 'Display', 'Other Advertising') as is_paid
from {{ ref('slv_sessions') }}
