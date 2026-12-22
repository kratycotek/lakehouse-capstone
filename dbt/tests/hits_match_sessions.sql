-- Every session must have as many rows in slv_hits as Google counted. Any row returned here is a failure.
select s.session_key, s.hits as expected, count(h.hit_key) as found
from {{ ref('slv_sessions') }} as s
left join {{ ref('slv_hits') }} as h on h.session_key = s.session_key
group by s.session_key, s.hits
having count(h.hit_key) <> s.hits
