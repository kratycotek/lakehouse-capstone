-- One row per session per day.
select
    session_key,
    date as session_date, -- Google's reporting day, in the shop's time zone (Pacific), not UTC
    fullVisitorId as visitor_id,
    visitId as visit_id,
    visitNumber as visit_number,

    to_timestamp(visitStartTime) at time zone 'UTC' as started_at_utc,

    -- How the visitor arrived
    {{ or_unknown('channelGrouping') }} as channel, -- the official one for reports, not source
    coalesce(trafficSource.isTrueDirect, false) as is_true_direct, -- Google thinks they came back by themselves
    {{ or_unknown('trafficSource.source') }} as source,
    {{ or_unknown('trafficSource.medium') }} as medium,
    {{ or_unknown('trafficSource.campaign') }} as campaign,
    {{ or_unknown('trafficSource.keyword') }} as keyword,
    {{ or_unknown('trafficSource.adContent') }} as ad_content,

    -- Device
    {{ or_unknown('device.deviceCategory') }} as device_category,
    {{ or_unknown('device.browser') }} as browser,
    {{ or_unknown('device.operatingSystem') }} as operating_system,

    -- Place
    {{ or_unknown('geoNetwork.continent') }} as continent,
    {{ or_unknown('geoNetwork.subContinent') }} as subcontinent,
    {{ or_unknown('geoNetwork.country') }} as country,
    {{ or_unknown('geoNetwork.region') }} as region,
    {{ or_unknown('geoNetwork.metro') }} as metro,
    {{ or_unknown('geoNetwork.city') }} as city,
    -- customDimensions is a list of numbered slots. The shop stores its sales region in slot 4.
    {{ or_unknown('list_filter(customDimensions, slot -> slot.index = 4)[1].value') }} as sales_region,

    -- What happened. 0 = it didn't happen, NULL = it couldn't be measured.
    coalesce(totals.visits, 0) as visits, -- the guide counts sessions where this is 1
    coalesce(totals.pageviews, 0) as pageviews,
    coalesce(totals.hits, 0) as hits,
    totals.timeOnSite as time_on_site_s,
    coalesce(totals.transactions, 0) as transactions,
    cast(coalesce(totals.totalTransactionRevenue, 0) / 1e6 as decimal(12, 2)) as revenue_usd,
    coalesce(totals.bounces, 0) = 1 as is_bounce,
    coalesce(totals.newVisits, 0) = 1 as is_new_visitor,

    -- Which bronze load this row came from. The control table will need it.
    _batch_id as bronze_batch_id
from {{ ref('stg_sessions') }}
