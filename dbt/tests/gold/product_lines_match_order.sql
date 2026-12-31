-- The product lines of an order must add up to the order. Google itself is wrong for eleven orders of
-- 23 February 2017 (decision 11). Exactly those differences are allowed, so any other one still fails.
with known (transaction_id, difference) as (
    values
        ('ORD201702232076', -16.93), ('ORD201702232123', -86.40), ('ORD201702232140', -2.00), ('ORD201702232147', -1.60),
        ('ORD201702232173', 16.73), ('ORD201702232181', 7.86), ('ORD201702232192', 182.92), ('ORD201702232198', -0.96),
        ('ORD201702232201', 103.08), ('ORD201702232209', -136.97), ('ORD201702232209', 7.01)
),

differences as (
    select
        orders.transaction_key,
        any_value(orders.transaction_id) as transaction_id,
        any_value(orders.session_date) as session_date,
        any_value(orders.order_revenue_usd) as expected,
        sum(lines.product_revenue_usd) as found
    from {{ ref('fct_transactions') }} as orders
    left join {{ ref('fct_product_events') }} as lines
        on lines.hit_key = orders.transaction_key and lines.purchase_lines = 1
    group by orders.transaction_key
    having coalesce(abs(found - expected), 1) >= 0.005
)

select differences.*
from differences
left join known
    on differences.session_date = date '2017-02-23'
    and differences.transaction_id = known.transaction_id
    and abs(differences.found - differences.expected - known.difference) < 0.005
where known.transaction_id is null
