select v.project_id, t.* from {{ ref('int_source_values') }} v, unnest(tools) as definitions(t)
