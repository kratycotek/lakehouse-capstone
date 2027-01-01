-- One row per product per hit. Add up the counting columns, never count the rows: 92% were only shown in a list.
with product_rows as (
    select
        products.*,
        hits.action_type,
        {{ page_key() }} as page_key,
        hits.action_type = '6' and products.product_revenue_usd is not null and not products.is_impression as is_purchase -- repeated pages have no revenue
    from {{ ref('slv_hit_products') }} as products
    inner join {{ ref('slv_hits') }} as hits using (hit_key)
    where {{ only_days('products.session_date') }} and {{ only_days('hits.session_date') }}
)

select
    -- Keys
    product_rows.hit_product_key as product_event_key,
    product_rows.hit_key, -- for a purchase, the same as transaction_key
    product_rows.session_key,
    product_rows.session_date,
    visits.visitor_id,
    visits.channel_key,
    visits.device_key,
    visits.geography_key,
    product_rows.page_key,
    product_rows.action_type,
    product_rows.product_sku,

    product_rows.is_impression,
    product_rows.is_click,

    -- Numbers to add up, 0 when it didn't happen
    cast(product_rows.action_type = '2' and not product_rows.is_impression as integer) as product_views,
    cast(product_rows.action_type = '3' and not product_rows.is_impression as integer) as add_to_carts,
    cast(product_rows.is_purchase as integer) as purchase_lines,
    case when product_rows.is_purchase then product_rows.quantity else 0 end as units_sold,
    case when product_rows.is_purchase then product_rows.product_revenue_usd else 0 end as product_revenue_usd,

    product_rows.product_price_usd -- never add this up. The price of one, but at checkout (action 5) usually of the whole line
from product_rows
inner join {{ ref('fct_sessions') }} as visits using (session_key)
