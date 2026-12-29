-- Every hit must have as many rows in slv_hit_products as products in bronze. Any row returned here is a failure.
-- Both sides are counted before they are joined: joining the product rows themselves needs too much memory for 4 months.
with bronze as (
    select hit_key, len(hit.product) as products
    from {{ ref('stg_hits') }}
    where len(hit.product) > 0
),

silver as (
    select hit_key, count(*) as products
    from {{ ref('slv_hit_products') }}
    group by hit_key
)

select hit_key, bronze.products as expected, silver.products as found
from bronze
full join silver using (hit_key)
where bronze.products is distinct from silver.products
