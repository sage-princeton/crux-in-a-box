create table if not exists int_scan_batches (
    batch_key varchar primary key,
    model varchar not null,
    remote_batch_id varchar unique,
    wire_bytes bigint check (wire_bytes > 0 and wire_bytes <= 200000000),
    item_count bigint not null check (item_count > 0),
    state varchar not null,
    created_at timestamptz not null default current_timestamp,
    parent_key varchar,
    status_code integer
);

create table if not exists int_scan_batch_items (
    batch_key varchar not null,
    ordinal bigint check (ordinal >= 0),
    custom_id varchar not null,
    work_id varchar not null,
    attempt_id varchar not null,
    primary key (batch_key, custom_id),
    unique (batch_key, ordinal),
    unique (batch_key, work_id)
);