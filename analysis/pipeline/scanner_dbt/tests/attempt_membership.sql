-- Every native POST is journaled; acknowledged history can lack wire/ordinal metadata.
with attempts as (select * from journal.main.int_scan_attempts),
items as (select * from journal.main.int_scan_batch_items),
batches as (select * from journal.main.int_scan_batches),
membership as (
    select batch_key, count(*) as members, count(ordinal) as positioned,
        min(ordinal) as first_position, max(ordinal) as last_position
    from items group by batch_key
)
select 'attempt key' as defect from attempts group by attempt_id having count(*) <> 1
union all
select 'attempt reference' from attempts a left join journal.main.int_scan_requests q using (work_id)
where a.attempt_id is null or q.work_id is null or (a.state = 'submitted' and a.batch_id is null)
union all
select 'unmapped receipt' from attempts a left join items i using (attempt_id)
where a.batch_id is not null and i.attempt_id is null
union all
select 'orphan batch usage' from journal.main.scan_batch_usage u
left join batches b on b.remote_batch_id = u.batch_id where b.batch_key is null
union all
select 'batch key' from batches group by batch_key having count(*) <> 1
union all
select 'receipt key' from batches where remote_batch_id is not null
group by remote_batch_id having count(*) <> 1
union all
select 'manifest count/positions' from batches b left join membership m using (batch_key)
where b.batch_key is null or b.model is null or b.state is null
   or m.members is null or b.item_count is distinct from m.members
   or (b.wire_bytes is not null and (b.wire_bytes not between 1 and 200000000 or m.positioned <> m.members))
   or (m.positioned <> 0 and (m.positioned <> m.members or m.first_position <> 0 or m.last_position <> m.members - 1))
   or (b.wire_bytes is null and b.remote_batch_id is null)
union all
select 'manifest receipt' from batches
where (remote_batch_id is null and state in ('submitted','completed','failed','expired','cancelled','reconciled'))
   or (remote_batch_id is not null and state in ('dispatching','unknown','rejected','rate_limited','size_rejected'))
union all
select 'member position' from items where ordinal is not null group by batch_key, ordinal having count(*) <> 1
union all
select 'member custom id' from items group by batch_key, custom_id having count(*) <> 1
union all
select 'member work' from items group by batch_key, work_id having count(*) <> 1
union all
select 'member attempt' from items group by attempt_id having count(*) <> 1
union all
select 'member reference' from items i left join batches b using (batch_key)
left join attempts a using (attempt_id) left join journal.main.int_scan_requests q on q.work_id = i.work_id
left join journal.main.int_scan_runs r using (run_id)
where b.batch_key is null or a.attempt_id is null or q.work_id is null or r.run_id is null
   or i.custom_id is null or i.work_id is distinct from a.work_id or b.model is distinct from r.model
   or r.transport <> 'batch' or b.remote_batch_id is distinct from a.batch_id
   or (b.wire_bytes is not null and i.custom_id <> i.work_id)
   or (b.state in ('completed','failed','expired','cancelled','reconciled') and a.state = 'submitted')
union all
select 'batch snapshot' from items i join journal.main.int_scan_requests q using (work_id)
join journal.main.int_scan_runs r using (run_id) group by i.batch_key having count(distinct r.snapshot_id) <> 1
union all
select 'split parent' from batches b left join batches p on p.batch_key = b.parent_key
where b.parent_key is not null and (p.batch_key is null or p.batch_key = b.batch_key
   or p.model is distinct from b.model or p.state <> 'size_rejected')
union all
select 'split member' from batches b join items i using (batch_key)
where b.parent_key is not null and not exists (
    select 1 from items parent where parent.batch_key = b.parent_key and parent.work_id = i.work_id
)