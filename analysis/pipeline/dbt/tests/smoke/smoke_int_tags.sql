-- Source metadata and native Langfuse tags retain separate namespaces.
select 'namespaced tag values' as violation
where (select count(*) from {{ ref('int_tags') }}) <> 2
   or not exists (
       select 1 from {{ ref('int_tags') }}
       where namespace = 'metadata' and name = 'phase' and value_json = '"analysis"'
   )
   or not exists (
       select 1 from {{ ref('int_tags') }}
       where namespace = 'langfuse' and name = 'tag' and value_json = '"smoke"'
   )
