{{ config(post_hook=[
    'alter table ' ~ this ~ ' add primary key (item_id)',
    'alter table ' ~ this ~ ' alter column body set not null'
]) }}

select item_id, body from {{ source('phase_3_stateful_facts', 'int_turn_items') }}