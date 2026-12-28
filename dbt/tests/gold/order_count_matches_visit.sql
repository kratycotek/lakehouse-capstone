-- Every visit must have as many orders in fct_transactions as Google counted. Any row returned here is a failure.
select session_key, visits.transactions as expected, count(orders.transaction_key) as found
from {{ ref('fct_sessions') }} as visits
left join {{ ref('fct_transactions') }} as orders using (session_key)
group by session_key, visits.transactions
having count(orders.transaction_key) <> visits.transactions
