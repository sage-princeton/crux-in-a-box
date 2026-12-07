-- One physical copy of the log text and source map per window, independent of scanner runs.
create table if not exists scan_snapshot (snapshot_id varchar primary key, source_hash varchar not null);
create table if not exists scan_chunks (
    chunk_key varchar primary key, snapshot_id varchar not null, ordinal integer not null,
    token_start bigint not null, token_end bigint not null, log_text varchar not null, source_map json not null,
    unique (snapshot_id, ordinal)
);
create view if not exists int_windows as
select chunk_key as window_id, snapshot_id, ordinal, token_start, token_end, log_text, source_map from scan_chunks;