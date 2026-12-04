select 'bronze_count_changed' as violation
where (select count(*) from {{ ref('stg_langfuse') }}) != (select count(*) from {{ source('bronze','observations') }})
