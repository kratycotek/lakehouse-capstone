-- The product lines of an order must add up to the order. Only a warning, because of 23 February 2017 (finding 8).
{{ config(severity='warn') }}

select
    orders.transaction_key,
    any_value(orders.order_revenue_usd) as expected,
    sum(lines.product_revenue_usd) as found
from {{ ref('fct_transactions') }} as orders
left join {{ ref('fct_product_events') }} as lines
    on lines.hit_key = orders.transaction_key and lines.purchase_lines = 1
group by orders.transaction_key
having coalesce(abs(sum(lines.product_revenue_usd) - any_value(orders.order_revenue_usd)), 1) >= 0.005
