{# Turn text into a whole number of 63 bits. The same text always gives the same number, also after a rebuild. #}
{% macro to_key(text) -%}
    cast(md5_number_lower({{ text }}) >> 1 as bigint)
{%- endmacro %}
