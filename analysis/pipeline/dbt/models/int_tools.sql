select * from {{ ref('int_tool_values') }}
qualify row_number() over (partition by project_id, tool_id order by tool_name) = 1
