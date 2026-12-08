-- Check stable identities, natural grains, and inventory and prompt references.
with windows as (select * from journal.main.int_windows),
runs as (select * from journal.main.int_scan_runs),
requests as (select * from journal.main.int_scan_requests)
select 'window key' as defect from windows group by window_id having count(*) <> 1
union all
select 'window grain' from windows group by snapshot_id, ordinal having count(*) <> 1
union all
select 'window metadata' from windows w left join journal.main.scan_snapshot s using (snapshot_id)
where s.snapshot_id is null or w.window_id is null or w.ordinal is null or w.ordinal < 0
   or w.token_start is null or w.token_start < 0 or w.token_end is null or w.token_end <= w.token_start
   or json_type(w.source_map) is distinct from 'ARRAY'
union all
select 'run key' from runs group by run_id having count(*) <> 1
union all
select 'run reference' from runs r left join journal.main.scan_snapshot s using (snapshot_id)
left join journal.main.scan_prompts p using (prompt_hash)
where r.run_id is null or s.snapshot_id is null or p.prompt_hash is null or r.model is null
   or r.prompt_name is null or r.transport is null or r.transport not in ('sync', 'batch')
union all
select 'request key' from requests group by work_id having count(*) <> 1
union all
select 'request grain' from requests group by run_id, chunk_key having count(*) <> 1
union all
select 'request reference' from requests q left join runs r using (run_id)
left join windows w on w.window_id = q.chunk_key
where q.work_id is null or r.run_id is null or w.window_id is null or r.snapshot_id <> w.snapshot_id