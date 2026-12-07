select observation_id from {{ ref('int_observations') }}
where latency_seconds < 0 or time_to_first_token_seconds < 0
or input_cost_source not in ('reported','calculated','unknown')
or output_cost_source not in ('reported','calculated','unknown')
or total_cost_source not in ('reported','calculated','unknown')
