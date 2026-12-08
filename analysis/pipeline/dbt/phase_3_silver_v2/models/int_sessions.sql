select * exclude (selected_start_time, selected_end_time, observation_count, trace_count)
from {{ source('phase_2_silver', 'int_sessions') }}