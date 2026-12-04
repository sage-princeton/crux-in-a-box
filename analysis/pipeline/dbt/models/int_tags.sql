select distinct tag_id, namespace, name, value_type, value_json from {{ ref('int_tag_values') }}
