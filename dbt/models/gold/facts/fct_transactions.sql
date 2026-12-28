-- One row per recorded purchase: a hit with an order amount. Confirmation pages without an amount are left out.
-- Total revenue comes from fct_sessions. Orders with the same ID in one visit add up to more (decision 10).
with order_lines as (
    select
        hit_key,
        -- Every order is $1 to $9 above its goods, split evenly over the products. It isn't shipping or tax (finding 4).
        cast(sum(product_revenue_usd - product_price_usd * quantity) as decimal(12, 2)) as extra_usd
    from {{ ref('slv_hit_products') }}
    where product_revenue_usd is not null
    group by hit_key
)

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
    order_lines.extra_usd, -- already part of order_revenue_usd
    hits.transaction_tax_usd as tax_usd, -- not part of order_revenue_usd
    hits.transaction_shipping_usd as shipping_usd -- not part of order_revenue_usd
from {{ ref('slv_hits') }} as hits
inner join {{ ref('fct_sessions') }} as visits using (session_key)
left join order_lines using (hit_key)
where hits.transaction_revenue_usd is not null
