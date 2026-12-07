select distinct project_id, entity_type, entity_id, tag_id, origin
from {{ ref('int_tag_values') }}
