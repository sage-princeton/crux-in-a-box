with observations as (
    select project_id, observation_id from {{ source('phase_2_silver', 'int_observations') }}
), membership as (
    select project_id, observation_id, thread_id from {{ ref('int_thread_observations') }}
), threads as (
    select project_id, thread_id from {{ ref('int_threads') }}
), missing as (
    (select project_id, observation_id from observations)
    except all
    (select project_id, observation_id from membership)
), extra as (
    (select project_id, observation_id from membership)
    except all
    (select project_id, observation_id from observations)
)
select * from missing
union all select * from extra
union all
select m.project_id, m.observation_id from membership m
left join threads t using (project_id, thread_id)
where m.thread_id is not null and t.thread_id is null