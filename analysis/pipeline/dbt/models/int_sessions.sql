select project_id, session_id, min(start_time) as selected_start_time,
    max(end_time) as selected_end_time, count(*) as observation_count,
    count(distinct trace_id) as trace_count, 'selected_observations' as coverage_scope
from {{ ref('int_observation_facts') }} where session_id is not null
group by project_id, session_id
