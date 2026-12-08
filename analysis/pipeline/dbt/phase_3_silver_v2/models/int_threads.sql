select project_id, thread_kind, source_id, thread_id
from {{ source('phase_3_stateful_facts', 'int_threads') }}