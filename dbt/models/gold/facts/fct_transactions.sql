-- One row per recorded purchase: a hit with an order amount. Confirmation pages without an amount are left out.
-- Total revenue comes from fct_sessions. Orders with the same ID in one visit add up to more (decision 10).
select
    hits.hit_key as transaction_key,
    hits.session_key,
    hits.session_date,
    visits.visitor_id,
    visits.channel_key,
    visits.device_key,
    visits.geography_key,

    hits.transaction_id, -- not unique: a second purchase in the same visit gets the same ID
    hits.hit_at_utc as ordered_at_utc,

    hits.transaction_revenue_usd as order_revenue_usd,
    hits.transaction_tax_usd as tax_usd, -- not part of order_revenue_usd
    hits.transaction_shipping_usd as shipping_usd -- not part of order_revenue_usd
from {{ ref('slv_hits') }} as hits
inner join {{ ref('fct_sessions') }} as visits using (session_key)
where hits.transaction_revenue_usd is not null and {{ only_days('hits.session_date') }}
