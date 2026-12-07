select 'observations' as invalid_model from {{ ref('int_observations') }} group by project_id, observation_id having count(*) != 1
union all
select 'traces' from {{ ref('int_traces') }} group by project_id, trace_id having count(*) != 1
union all
select 'sessions' from {{ ref('int_sessions') }} group by project_id, session_id having count(*) != 1
union all
select 'tag_assignments' from {{ ref('int_tag_assignments') }} group by project_id, entity_type, entity_id, tag_id, origin having count(*) != 1
