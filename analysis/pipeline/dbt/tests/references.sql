select 'observation_reference' as violation from {{ ref('int_observations') }} o
where (trace_id is not null and not exists (select 1 from {{ ref('int_traces') }} t where t.project_id=o.project_id and t.trace_id=o.trace_id))
or (session_id is not null and not exists (select 1 from {{ ref('int_sessions') }} s where s.project_id=o.project_id and s.session_id=o.session_id))
or (model_key is not null and not exists (select 1 from {{ ref('int_models') }} m where m.project_id=o.project_id and m.model_key=o.model_key))
or (tool_id is not null and not exists (select 1 from {{ ref('int_tools') }} t where t.project_id=o.project_id and t.tool_id=o.tool_id))
{% for role in ['input','output','configuration','invocation_configuration','pricing'] %}
or ({{ role }}_payload_id is not null and not exists (select 1 from {{ ref('int_payloads') }} p where p.payload_id=o.{{ role }}_payload_id))
{% endfor %}
union all
select 'tag_reference' from {{ ref('int_tag_assignments') }} a
where not exists (select 1 from {{ ref('int_tags') }} t where t.tag_id=a.tag_id)
or (entity_type='observation' and not exists (select 1 from {{ ref('int_observations') }} o where o.project_id=a.project_id and o.observation_id=a.entity_id))
or (entity_type='trace' and not exists (select 1 from {{ ref('int_traces') }} t where t.project_id=a.project_id and t.trace_id=a.entity_id))
or entity_type not in ('observation','trace')
