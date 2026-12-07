create table if not exists scan_snapshot (snapshot_id varchar primary key, source_hash varchar not null);
create table if not exists scan_chunks (
    chunk_key varchar primary key, snapshot_id varchar not null, ordinal integer not null,
    token_start bigint not null, token_end bigint not null, log_text varchar not null, source_map json not null,
    unique (snapshot_id, ordinal)
);
create table if not exists scan_prompts (
    prompt_hash varchar primary key, base varchar not null, question varchar not null
);
create table if not exists scan_batch_usage (
    batch_id varchar primary key, cost_usd decimal(18,8), usage json
);
create table if not exists int_scan_runs (
    run_id varchar primary key, snapshot_id varchar not null, model varchar not null,
    prompt_name varchar not null, prompt_hash varchar not null, transport varchar not null
);
create table if not exists int_scan_windows (
    work_id varchar primary key, run_id varchar not null, chunk_key varchar not null, state varchar not null,
    saturated boolean not null default false, unique (run_id, chunk_key)
);
create table if not exists int_scan_attempts (
    attempt_id varchar primary key, work_id varchar not null, state varchar not null,
    request_hash varchar not null, batch_id varchar, response_id varchar, reserved_usd decimal(18,8) not null,
    cost_usd decimal(18,8), usage json, response json, error varchar,
    created_at timestamptz not null default current_timestamp, finished_at timestamptz
);
create table if not exists int_scan_findings (
    finding_id varchar primary key, attempt_id varchar not null, validation_state varchar not null,
    review_status varchar not null default 'unreviewed', category varchar, finding json not null
);
create table if not exists int_scan_evidence (
    finding_id varchar not null, evidence_index integer not null, project_id varchar not null,
    observation_id varchar not null, payload_id varchar not null, field varchar not null,
    source_sha256 varchar not null, byte_start bigint not null, byte_end bigint not null, quote varchar not null,
    primary key (finding_id, evidence_index), check (byte_end > byte_start)
);
create table if not exists int_scan_tags (
    finding_id varchar not null, tag varchar not null, primary key (finding_id, tag)
);
create or replace view gold_scan_events as
select r.snapshot_id, r.prompt_name, r.prompt_hash, lower(trim(f.category)) as category,
    e.project_id, e.observation_id, e.payload_id, e.field, e.source_sha256, e.byte_start, e.byte_end,
    count(distinct f.finding_id) as findings, list(distinct f.finding_id order by f.finding_id) as finding_ids,
    list(distinct r.model order by r.model) as models
from int_scan_evidence e join int_scan_findings f using (finding_id)
join int_scan_attempts a using (attempt_id) join int_scan_windows w using (work_id)
join int_scan_runs r using (run_id)
where f.validation_state = 'validated'
group by all;