-- Trace facts aggregate selected observations rather than source revisions.
select 'trace name and selected counts' as violation
where (select count(*) from {{ ref('int_traces') }}) <> 1
   or not exists (
       select 1 from {{ ref('int_traces') }}
       where trace_id = 'trace' and trace_name = 'Smoke trace'
         and observation_count = 2 and tool_call_count = 1
   )
