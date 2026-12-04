select distinct project_id, model_key, model_name, langfuse_model_id, matched_model_id
from {{ ref('int_observation_facts') }} where model_key is not null
