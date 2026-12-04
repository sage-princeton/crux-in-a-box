-- Bronze retains both source revisions and the original old output.
select 'bronze occurrence fidelity' as violation
where (select count(*) from {{ ref('stg_langfuse') }}) <> 3
   or (select count(*) from {{ ref('stg_langfuse') }} where observation_id = 'generation') <> 2
   or not exists (
       select 1 from {{ ref('stg_langfuse') }}
       where json_extract_string(source_json, '$.output.answer') = 'old'
   )
