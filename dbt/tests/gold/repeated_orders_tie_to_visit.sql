-- Google counts the extra once per order ID, so without the repeats the orders must equal the visit.
-- Any row returned here is a failure.
with order_ids as (
    select
        session_key,
        transaction_id,
        count(*) as orders,
        sum(order_revenue_usd) - sum(extra_usd) + max(extra_usd) as revenue
    from {{ ref('fct_transactions') }}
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
