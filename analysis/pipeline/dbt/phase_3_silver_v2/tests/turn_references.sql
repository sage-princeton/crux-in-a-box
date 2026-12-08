with turns as (select * from {{ ref('int_turns') }}),
missing_items as (
    select project_id, observation_id, unnest(item_ids) as item_id from turns
    except all
    select project_id, observation_id, item_id from {{ ref('int_turn_messages') }}
), tool_occurrences as (
    select project_id, observation_id, unnest(tool_ids) as tool_id from turns
)
select t.project_id, t.observation_id from turns t
left join {{ ref('int_thread_observations') }} m using (project_id, observation_id, thread_id)
where m.thread_id is null or len(item_ids) is distinct from len(item_classes)
union all select project_id, observation_id from missing_items
union all
select o.project_id, o.observation_id from tool_occurrences o
left join {{ ref('int_turn_tools') }} t using (tool_id)
where t.tool_id is null