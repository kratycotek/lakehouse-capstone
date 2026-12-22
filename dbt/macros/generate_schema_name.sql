{# Use the schema name exactly as written. By default dbt would create "main_ga" instead of "ga". #}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name or target.schema }}
{%- endmacro %}
