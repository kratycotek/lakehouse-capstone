-- One row per day and SKU. Compare views with purchases by parent_sku from dim_product (decision 15).
select
    session_date,
    product_sku,
    sum(product_views) as product_views,
    sum(add_to_carts) as add_to_carts,
    sum(purchase_lines) as purchase_lines,
    sum(units_sold) as units_sold,
    sum(product_revenue_usd) as product_revenue_usd
from {{ ref('fct_product_events') }}
where product_views + add_to_carts + purchase_lines > 0 -- leaves out products that were only shown
group by session_date, product_sku
