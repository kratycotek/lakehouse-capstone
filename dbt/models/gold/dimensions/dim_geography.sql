-- One row per place, as detailed as Google recorded it.
select
    {{ geography_key() }} as geography_key,
    max(continent) as continent,
    max(subcontinent) as subcontinent,
    country,
    region,
    metro,
    city
from {{ ref('slv_sessions') }}
group by country, region, metro, city
