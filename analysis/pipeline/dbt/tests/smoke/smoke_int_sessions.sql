-- One session owns both selected observations and their shared trace.
select 'session identity and counts' as violation
where (select count(*) from {{ ref('int_sessions') }}) <> 1
   or not exists (
       select 1 from {{ ref('int_sessions') }}
       where session_id = 'smoke-run' and observation_count = 2 and trace_count = 1
   )
