with components as (
select f.*, v.has_input, v.has_output, v.input_payload_id, v.output_payload_id,
    v.configuration_payload_id, v.invocation_configuration_payload_id, v.pricing_payload_id, v.tool_id, v.is_tool,
    {{ component_cost('input') }} as input_cost_usd,
    {{ component_cost('output') }} as output_cost_usd
from {{ ref('int_observation_facts') }} f join {{ ref('int_source_values') }} v using(project_id, observation_id)
), metrics as (
select *, coalesce(reported_total_cost,
    try_cast(json_extract_string(cost_details, '$.total') as decimal(38,18)),
    case when total_price is not null and input_price is null and output_price is null
              and input_cost_usd is null and output_cost_usd is null then total_price
         when input_cost_usd is not null and output_cost_usd is not null then
        input_cost_usd + output_cost_usd
        + coalesce((select sum(try_cast(value as decimal(38,18))) from json_each(cost_details)
                    where key not in ('input','output','total')
                      and not starts_with(key,'input_') and not starts_with(key,'output_')), total_price, 0) end) as total_cost_usd
from components
)
select project_id, observation_id, trace_id, parent_observation_id, session_id, environment, user_id,
    name, type, level, status_message, version, start_time, end_time, updated_at, created_at, completion_start_time,
    model_key, tool_id, is_root, is_tool, has_input, has_output, input_payload_id, output_payload_id,
    configuration_payload_id, invocation_configuration_payload_id, pricing_payload_id,
    input_usage, output_usage, total_usage,
    coalesce(reported_latency, case when end_time >= start_time then epoch(end_time-start_time) end) as latency_seconds,
    coalesce(reported_ttft, case when completion_start_time >= start_time then epoch(completion_start_time-start_time) end) as time_to_first_token_seconds,
    input_cost_usd, output_cost_usd, total_cost_usd,
    {% for role in ['input','output','total'] %}
    case when reported_{{ role }}_cost is not null then 'reported'
         when {{ role }}_cost_usd is not null then 'calculated' else 'unknown' end as {{ role }}_cost_source,
    {% endfor %}
    coalesce((select json_group_object(key,value) from json_each(usage_details) where key is not null
        and not (key='input' and try_cast(value as bigint) is not distinct from input_usage)
        and not (key='output' and try_cast(value as bigint) is not distinct from output_usage)
        and not (key='total' and try_cast(value as bigint) is not distinct from total_usage)), '{}'::json)::varchar as usage_breakdown_json,
    coalesce((select json_group_object(key,value) from json_each(cost_details) where key is not null
        and not (key='input' and try_cast(value as decimal(38,18)) is not distinct from input_cost_usd)
        and not (key='output' and try_cast(value as decimal(38,18)) is not distinct from output_cost_usd)
        and not (key='total' and try_cast(value as decimal(38,18)) is not distinct from total_cost_usd)), '{}'::json)::varchar as cost_breakdown_usd_json,
    _bronze_object_key, _source_row, _source_sha256
from metrics
