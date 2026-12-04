-- The repeated generation revisions share one model dimension.
select 'model identity' as violation
where (select count(*) from {{ ref('int_models') }}) <> 1
   or not exists (
       select 1 from {{ ref('int_models') }} where model_name = 'smoke-model'
   )
