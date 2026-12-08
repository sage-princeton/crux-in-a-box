select * exclude (selected_start_time, selected_end_time, observation_count, tool_call_count, selected_root_count)
from {{ source('phase_2_silver', 'int_traces') }}