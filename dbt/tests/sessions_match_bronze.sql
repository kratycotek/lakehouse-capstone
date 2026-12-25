-- Every day must have the same sessions and revenue as bronze. Any row returned here is a failure.
with bronze as (
    select
        date as session_date,
        count(*) as sessions,
        round(coalesce(sum(totals.totalTransactionRevenue), 0) / 1e6, 2) as revenue
    from {{ source('bronze', 'sessions') }}
    where {{ only_days('date') }}
    group by date
),

silver as (
    select session_date, count(*) as sessions, round(sum(revenue_usd), 2) as revenue
    from {{ ref('slv_sessions') }}
    group by session_date
)

select
    session_date,
    bronze.sessions as expected_sessions,
    silver.sessions as found_sessions,
    bronze.revenue as expected_revenue,
    silver.revenue as found_revenue
from bronze
full join silver using (session_date)
where bronze.sessions is distinct from silver.sessions
    or bronze.revenue is distinct from silver.revenue
