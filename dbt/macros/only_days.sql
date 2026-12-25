{# Limit a query to the days given with --vars. Without them, use every day. #}
{% macro only_days(column) -%}
    {%- if var('days', none) -%}
        {{ column }} in ({% for day in var('days') %}date '{{ day }}'{{ ', ' if not loop.last }}{% endfor %})
    {%- else -%}
        true
    {%- endif -%}
{%- endmacro %}
