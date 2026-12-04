-- The tool call produces a queryable definition and parameter schema.
select 'tool definition' as violation
where (select count(*) from {{ ref('int_tools') }}) <> 1
   or not exists (
       select 1 from {{ ref('int_tools') }}
       where tool_name = 'search' and json_extract_string(parameters_json, '$.type') = 'object'
   )
