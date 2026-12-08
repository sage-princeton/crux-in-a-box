-- The two multisets must agree, catching bad aggregates and duplicate Gold rows.
with expected as (
    select r.snapshot_id, r.prompt_name, r.prompt_hash, lower(trim(f.category)) as category,
        e.project_id, e.observation_id, e.payload_id, e.field, e.source_sha256, e.byte_start, e.byte_end,
        count(distinct f.finding_id) as findings, list(distinct f.finding_id order by f.finding_id) as finding_ids,
        list(distinct r.model order by r.model) as models
    from journal.main.int_scan_findings f join journal.main.int_scan_evidence e using (finding_id)
    join journal.main.int_scan_attempts a using (attempt_id)
    join journal.main.int_scan_requests q using (work_id)
    join journal.main.int_scan_runs r using (run_id)
    where f.validation_state = 'validated'
    group by all
), actual as (
    select snapshot_id, prompt_name, prompt_hash, category, project_id, observation_id, payload_id, field,
        source_sha256, byte_start, byte_end, findings, finding_ids, models
    from journal.main.gold_scan_events
), extra as (select * from actual except all select * from expected),
missing as (select * from expected except all select * from actual)
select 'extra gold row' as defect from extra
union all
select 'missing gold row' from missing