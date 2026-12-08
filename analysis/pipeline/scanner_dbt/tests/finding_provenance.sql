-- Check evidence against the finding's own rendered window, not a neighboring window.
with findings as (select * from journal.main.int_scan_findings),
evidence as (select * from journal.main.int_scan_evidence),
origins as (
    select f.finding_id, w.source_map from findings f
    join journal.main.int_scan_attempts a using (attempt_id)
    join journal.main.int_scan_requests q using (work_id)
    join journal.main.int_windows w on w.window_id = q.chunk_key
)
select 'finding key' as defect from findings group by finding_id having count(*) <> 1
union all
select 'finding reference' from findings f left join journal.main.int_scan_attempts a using (attempt_id)
where f.finding_id is null or a.attempt_id is null or a.state not in ('complete','partial')
   or f.validation_state is null or f.validation_state not in ('validated','quarantined')
union all
select 'validated evidence' from findings f where f.validation_state = 'validated'
and not exists (select 1 from evidence e where e.finding_id = f.finding_id)
union all
select 'citation grain' from evidence group by finding_id, evidence_index having count(*) <> 1
union all
select 'citation provenance' from evidence e left join origins o using (finding_id)
where o.finding_id is null or e.evidence_index is null or e.evidence_index < 0
   or e.byte_start is null or e.byte_start < 0 or e.byte_end is null or e.byte_end <= e.byte_start
   or e.quote is null or octet_length(encode(e.quote)) <> e.byte_end - e.byte_start
   or not exists (
       select 1 from json_each(o.source_map) span
       where (span.value ->> 'project_id') = e.project_id
         and (span.value ->> 'observation_id') = e.observation_id
         and (span.value ->> 'payload_id') = e.payload_id
         and (span.value ->> 'field') = e.field
         and (span.value ->> 'source_sha256') = e.source_sha256
         and e.byte_start >= try_cast(span.value ->> 'source_offset' as bigint)
         and e.byte_end <= try_cast(span.value ->> 'source_offset' as bigint)
                         + try_cast(span.value ->> 'end' as bigint) - try_cast(span.value ->> 'start' as bigint)
   )
union all
select 'tag grain' from journal.main.int_scan_tags group by finding_id, tag having count(*) <> 1
union all
select 'tag reference' from journal.main.int_scan_tags t left join findings f using (finding_id)
where f.finding_id is null or f.validation_state <> 'validated' or t.tag is null