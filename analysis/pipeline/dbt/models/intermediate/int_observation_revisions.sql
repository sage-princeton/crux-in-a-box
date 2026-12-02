with winners as (
select source_row from {{ ref('stg_langfuse') }}
qualify row_number() over (
    partition by project_id, observation_id
    order by try_cast(updated_at as timestamptz) desc nulls last,
             source_sha256 desc, source_row desc
) = 1
)
select b.* from {{ ref('stg_langfuse') }} b join winners using(source_row)
