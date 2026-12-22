-- Every hit must have as many rows in slv_hit_products as products in bronze. Any row returned here is a failure.
select h.hit_key, len(h.hit.product) as expected, count(p.hit_key) as found
from {{ ref('stg_hits') }} as h
left join {{ ref('slv_hit_products') }} as p on p.hit_key = h.hit_key
group by all
having count(p.hit_key) <> coalesce(len(h.hit.product), 0)
