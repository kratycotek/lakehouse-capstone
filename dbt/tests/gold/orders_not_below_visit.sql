-- The orders of a visit can add up to more than the visit, never to less. Any row returned here is a failure.
select session_key, any_value(visits.revenue_usd) as visit_revenue, sum(orders.order_revenue_usd) as found
from {{ ref('fct_sessions') }} as visits
inner join {{ ref('fct_transactions') }} as orders using (session_key)
group by session_key
having sum(orders.order_revenue_usd) < any_value(visits.revenue_usd)
