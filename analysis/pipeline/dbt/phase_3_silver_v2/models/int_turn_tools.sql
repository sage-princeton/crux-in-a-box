{{ config(post_hook=[
    'alter table ' ~ this ~ ' add primary key (tool_id)',
    'alter table ' ~ this ~ ' alter column body set not null'
]) }}

select tool_id, body from {{ source('phase_3_stateful_facts', 'int_turn_tools') }}