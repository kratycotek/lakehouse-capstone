-- Bronze sessions plus session_key. The key is made once here, so all three silver tables share the same one.
select
    {{ to_key("fullVisitorId || '|' || visitId || '|' || date") }} as session_key,
    *
from {{ source('bronze', 'sessions') }}
where {{ only_days('date') }}
