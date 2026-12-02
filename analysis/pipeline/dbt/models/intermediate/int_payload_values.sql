select p.* from {{ ref('int_source_values') }}, unnest(payloads) as values_list(p)
