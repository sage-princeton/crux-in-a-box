select f.project_id, f.trace_id,
    first(f.trace_name order by f.updated_at desc nulls last, f._source_sha256 desc, f._source_row desc)
        filter (where f.trace_name is not null) as trace_name,
    first(f.release order by f.updated_at desc nulls last, f._source_sha256 desc, f._source_row desc)
        filter (where f.release is not null) as release,
    min(f.start_time) as selected_start_time, max(f.end_time) as selected_end_time,
    count(*) as observation_count, count_if(v.is_tool) as tool_call_count,
    count_if(f.is_root) as selected_root_count, 'selected_observations' as coverage_scope
from {{ ref('int_observation_facts') }} f join {{ ref('int_source_values') }} v using(project_id, observation_id)
where f.trace_id is not null group by f.project_id, f.trace_id
