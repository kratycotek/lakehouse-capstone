-- One row per page. A page's title can change, so we keep the latest.
with pages as (
    select hostname, page_path, page_title, hit_at_utc, hit_key
    from {{ ref('slv_hits') }}

    union all

    -- For visits without a landing page, so that joining to this table never drops them (decision 20)
    select 'Unknown', 'Unknown', 'Unknown', null, null
)

select
    {{ page_key() }} as page_key,
    hostname,
    page_path,
    arg_max(page_title, (hit_at_utc, hit_key)) as page_title,
    -- "/google+redesign/bags" and "/home?x=1" become "google+redesign" and "home"
    case
        when page_path = 'Unknown' then 'Unknown'
        else coalesce(nullif(regexp_extract(page_path, '^/([^/?]*)', 1), ''), '(root)')
    end as first_path_level
from pages
group by hostname, page_path
