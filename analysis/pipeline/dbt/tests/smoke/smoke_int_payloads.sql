-- Only the four selected IO values remain; obsolete output is excluded.
select 'selected typed payloads' as violation
where (select count(*) from {{ ref('int_payloads') }}) <> 4
   or exists (
       select 1 from {{ ref('int_payloads') }} where body = '{"answer":"old"}'
   )
   or not exists (
       select 1 from {{ ref('int_payloads') }}
       where value_type = 'dict' and body = '{"answer":"new"}'
   )
