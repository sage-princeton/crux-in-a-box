select b.* exclude(filename), i.bronze_object_key as _bronze_object_key
from {{ source('bronze', 'observations') }} b
left join {{ ref('bronze_inventory') }} i on b.filename = i.local_path
