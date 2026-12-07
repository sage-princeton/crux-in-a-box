-- Model-independent metadata and a reconstruction recipe, without payload text.
create table if not exists scan_snapshot (snapshot_id varchar primary key, source_hash varchar not null);
create table if not exists scan_silver_paths (snapshot_id varchar primary key, source_path varchar not null);
create table if not exists scan_chunks (
    chunk_key varchar primary key, snapshot_id varchar not null, ordinal integer not null,
    token_start bigint not null, token_end bigint not null, source_map json not null,
    literal_gaps json not null, rendered_sha256 varchar not null,
    unique (snapshot_id, ordinal)
);
create or replace view int_windows as
select chunk_key as window_id, snapshot_id, ordinal, token_start, token_end, source_map from scan_chunks;