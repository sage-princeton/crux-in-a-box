{{ config(post_hook=[
    'alter table ' ~ this ~ ' add primary key (project_id, observation_id)',
    'alter table ' ~ this ~ ' alter column thread_id set not null'
]) }}

select * from {{ source('phase_3_stateful_facts', 'int_turns') }}