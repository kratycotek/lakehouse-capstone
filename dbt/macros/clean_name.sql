{# A product name without capitals, spaces and punctuation, so "8pc Set" and "8 pc set" are the same. #}
{% macro clean_name(column) -%}
    regexp_replace(lower(replace(replace(replace({{ column }}, '&quot;', ''), '&#39;', ''), '&amp;', '')), '[^a-z0-9]', '', 'g')
{%- endmacro %}
