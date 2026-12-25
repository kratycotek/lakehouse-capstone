-- One row per page. A page's title can change, so we keep the latest.
select
    {{ page_key() }} as page_key,
    hostname,
    page_path,
    arg_max(page_title, (hit_at_utc, hit_key)) as page_title,
    -- "/google+redesign/bags" and "/home?x=1" become "google+redesign" and "home"
    coalesce(nullif(regexp_extract(page_path, '^/([^/?]*)', 1), ''), '(root)') as first_path_level
from {{ ref('slv_hits') }}
group by hostname, page_path
