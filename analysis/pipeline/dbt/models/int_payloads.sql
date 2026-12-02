with winners as (
    select value_row_key from {{ ref('int_payload_values') }}
    qualify row_number() over (partition by payload_id order by value_row_key) = 1
)
select p.* exclude(value_row_key) from {{ ref('int_payload_values') }} p
join winners using (value_row_key)
