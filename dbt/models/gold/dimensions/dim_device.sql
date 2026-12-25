-- One row per combination of device, browser and operating system.
select distinct
    {{ device_key() }} as device_key,
    device_category,
    browser,
    operating_system,
    device_category in ('mobile', 'tablet') as is_mobile -- Google counts tablets as mobile too
from {{ ref('slv_sessions') }}
