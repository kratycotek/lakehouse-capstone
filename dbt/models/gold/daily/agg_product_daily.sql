-- One row per day, SKU, channel, device and country, so every slicer in the report works on products too. Compare views with purchases by parent_sku from dim_product (decision 15).
select
    session_date,
    product_sku,
    channel_key,
    device_key,
    geography_key,
    cast(sum(product_views) as bigint) as product_views,
    cast(sum(add_to_carts) as bigint) as add_to_carts,
    cast(sum(purchase_lines) as bigint) as purchase_lines,
    cast(sum(purchase_lines_after_view) as bigint) as purchase_lines_after_view,
    cast(sum(units_sold) as bigint) as units_sold,
    sum(product_revenue_usd) as product_revenue_usd
from {{ ref('fct_product_events') }}
where product_views + add_to_carts + purchase_lines > 0 -- leaves out products that were only shown
group by session_date, product_sku, channel_key, device_key, geography_key
