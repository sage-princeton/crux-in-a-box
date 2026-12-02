{% macro component_cost(role) %}
coalesce(f.reported_{{ role }}_cost,
    (select sum(try_cast(value as decimal(38,18))) from json_each(f.cost_details)
     where key = '{{ role }}' or starts_with(key, '{{ role }}_')),
    case when f.{{ role }}_usage is not null and f.{{ role }}_price is not null
         and not exists (select 1 from json_each(f.usage_details)
                         where starts_with(key, '{{ role }}_') and try_cast(value as double) != 0)
         then f.{{ role }}_usage * f.{{ role }}_price end)
{% endmacro %}
