-- Silver keeps the latest generation and the distinct tool call.
select 'latest observation and payload' as violation
where (select count(*) from {{ ref('int_observations') }}) <> 2
   or not exists (
       select 1 from {{ ref('int_observations') }} o
       join {{ ref('int_payloads') }} p on p.payload_id = o.output_payload_id
       where o.observation_id = 'generation' and o.total_usage = 5
         and o.latency_seconds = 2 and o._source_row = 1
         and json_extract_string(p.body, '$.answer') = 'new'
   )
