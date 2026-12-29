-- One row per hit, with hit_key. slv_hits and slv_hit_products both start here, so they share the same key.
with hits as (
    select
        session_key,
        date,
        visitStartTime,
        _batch_id,
        unnest(hits) as hit -- turns one session with 10 hits into 10 rows
    from {{ ref('stg_sessions') }}
)

select
    {{ to_key("session_key || '|' || hit.hitNumber") }} as hit_key,
    *
from hits
