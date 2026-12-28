-- With one order in a visit, the order and the visit must have the same revenue. Any row returned here is a failure.
select session_key, any_value(visits.revenue_usd) as expected, sum(orders.order_revenue_usd) as found
from {{ ref('fct_sessions') }} as visits
inner join {{ ref('fct_transactions') }} as orders using (session_key)
group by session_key
having count(*) = 1 and sum(orders.order_revenue_usd) <> any_value(visits.revenue_usd)
