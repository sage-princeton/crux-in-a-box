{{ config(materialized='view') }}

with ordered_items as (
    select project_id, observation_id, thread_id,
           generate_subscripts(item_ids, 1) as item_position,
           unnest(item_ids) as item_id, unnest(item_classes) as item_class
    from {{ ref('int_turns') }}
)
select project_id, observation_id, thread_id, item_position, item_id, item_class, body
from ordered_items join {{ ref('int_turn_items') }} using (item_id)