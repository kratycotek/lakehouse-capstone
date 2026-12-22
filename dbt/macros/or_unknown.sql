{# Replace missing text, and Google's placeholders for missing text, with "Unknown". #}
{% macro or_unknown(column) -%}
    case
        when {{ column }} is null then 'Unknown'
        when {{ column }} in ('', '(not set)', '(not provided)', 'not available in demo dataset') then 'Unknown'
        else {{ column }}
    end
{%- endmacro %}
