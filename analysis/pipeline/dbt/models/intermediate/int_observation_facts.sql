{{ config(materialized='table') }}
with compact as (
select b.project_id, b.observation_id, b.trace_id, b.source_row, b.source_sha256,
       b._bronze_object_key, v.facts_json as source_json
from {{ ref('int_observation_revisions') }} b join {{ ref('int_source_values') }} v using(project_id, observation_id)
), extracted as (
select project_id, observation_id, trace_id,
    source_row as _source_row, source_sha256 as _source_sha256, _bronze_object_key,
    {% for target, source in {
      'parent_observation_id':'parentObservationId','trace_name':'traceName','release':'release',
      'environment':'environment','user_id':'userId','name':'name','type':'type','level':'level',
      'status_message':'statusMessage','version':'version','model_name':'model',
      'langfuse_model_id':'modelId','matched_model_id':'internalModelId'
    }.items() %}
    {% if target in ['model_name','langfuse_model_id','matched_model_id'] %}
    nullif(json_extract_string(source_json, '$.{{ source }}'), '') as {{ target }},
    {% else %}
    json_extract_string(source_json, '$.{{ source }}') as {{ target }},
    {% endif %}
    {% endfor %}
    nullif(json_extract_string(source_json, '$.sessionId'), '') as session_id,
    {% for target, source in {
      'start_time':'startTime','end_time':'endTime','updated_at':'updatedAt',
      'created_at':'createdAt','completion_start_time':'completionStartTime'
    }.items() %}
    try_cast(json_extract_string(source_json, '$.{{ source }}') as timestamptz) as {{ target }},
    {% endfor %}
    try_cast(json_extract_string(source_json, '$.isRootObservation') as boolean) as is_root,
    try_cast(json_extract_string(source_json, '$.latency') as double) as reported_latency,
    try_cast(json_extract_string(source_json, '$.timeToFirstToken') as double) as reported_ttft,
    {% for role in ['input','output','total'] %}
    try_cast(json_extract_string(source_json, '$.{{ role }}Usage') as bigint) as {{ role }}_usage,
    try_cast(json_extract_string(source_json, '$.{{ role }}Cost') as decimal(38,18)) as reported_{{ role }}_cost,
    try_cast(json_extract_string(source_json, '$.{{ role }}Price') as decimal(38,18)) as {{ role }}_price,
    {% endfor %}
    coalesce(json_extract(source_json, '$.usageDetails'), '{}'::json) as usage_details,
    coalesce(json_extract(source_json, '$.costDetails'), '{}'::json) as cost_details
from compact
)
select *, case when coalesce(model_name, langfuse_model_id, matched_model_id) is not null
    then sha256(to_json([project_id, model_name, langfuse_model_id, matched_model_id])) end as model_key
from extracted
