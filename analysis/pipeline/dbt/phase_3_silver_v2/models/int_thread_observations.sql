select project_id, observation_id, thread_id, anchor_observation_id, assignment_evidence
from {{ source('phase_3_stateful_facts', 'int_thread_observations') }}