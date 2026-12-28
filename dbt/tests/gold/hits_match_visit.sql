-- Every visit must have as many hits and page views in fct_hits as Google counted. Any row returned here is a failure.
select
    session_key,
    visits.hits as expected_hits,
    count(hits.hit_key) as found_hits,
    visits.pageviews as expected_page_views,
    coalesce(sum(hits.page_views), 0) as found_page_views
from {{ ref('fct_sessions') }} as visits
left join {{ ref('fct_hits') }} as hits using (session_key)
group by session_key, visits.hits, visits.pageviews
having count(hits.hit_key) <> visits.hits or coalesce(sum(hits.page_views), 0) <> visits.pageviews
