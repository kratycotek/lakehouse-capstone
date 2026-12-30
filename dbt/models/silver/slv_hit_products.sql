-- One row per product per hit. About 92% are impressions: products that were only shown in a list.
with products as (
    select
        hit_key,
        session_key,
        date,
        hit.hitNumber as hit_number,
        _batch_id,
        unnest(hit.product) as product, -- a hit with 2 products becomes 2 rows, a hit with none disappears
        generate_subscripts(hit.product, 1) as product_position -- 1, 2, 3... within the hit
    from {{ ref('stg_hits') }}
)

select
    {{ to_key("hit_key || '|' || product_position") }} as hit_product_key,
    hit_key, -- links to slv_hits
    session_key, -- links to slv_sessions
    hit_number,
    product_position,
    date as session_date, -- the session's reporting day (Pacific)

    -- Product
    product.productSKU as product_sku,
    {{ or_unknown('product.v2ProductName') }} as product_name,
    {{ or_unknown('product.v2ProductCategory') }} as product_category,
    {{ or_unknown('trim(product.productVariant)') }} as product_variant, -- Google has " MD" with a space in front
    {{ or_unknown('product.productBrand') }} as product_brand,
    {{ or_unknown('product.productListName') }} as list_name, -- where it was shown, for example "Search Results"

    -- Leave impressions out of every product count, funnel and revenue number.
    coalesce(product.isImpression, false) as is_impression,
    coalesce(product.isClick, false) as is_click,

    -- Amounts. NULL when this row recorded none.
    cast(product.productPrice / 1e6 as decimal(12, 2)) as product_price_usd,
    product.productQuantity as quantity,
    -- Google's amount, which is higher than price x quantity. 6 decimals, so round only when showing it.
    cast(product.productRevenue / 1e6 as decimal(18, 6)) as product_revenue_usd,

    _batch_id as bronze_batch_id
from products
