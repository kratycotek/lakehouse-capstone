-- Every order amount has an extra above price x quantity. Google counts it once per order ID, so without the repeats
-- the orders must equal the visit. Any row returned here is a failure.
with order_extras as (
    select
        hit_key as transaction_key,
        cast(sum(product_revenue_usd - product_price_usd * units_sold) as decimal(12, 2)) as extra_usd
    from {{ ref('fct_product_events') }}
    where purchase_lines = 1
    group by hit_key
),

order_ids as (
    select
        session_key,
        transaction_id,
        count(*) as orders,
        sum(order_revenue_usd) - sum(extra_usd) + max(extra_usd) as revenue
    from {{ ref('fct_transactions') }}
    left join order_extras using (transaction_key)
    group by session_key, transaction_id
),

expected as (
    select session_key, sum(revenue) as revenue
    from order_ids
    group by session_key
    having max(orders) > 1
)

select session_key, visits.revenue_usd as visit_revenue, expected.revenue as from_orders
from expected
inner join {{ ref('fct_sessions') }} as visits using (session_key)
where expected.revenue is distinct from visits.revenue_usd
