{# The keys of the gold dimensions. Facts use the same macros, so both sides always match. #}
{% macro channel_key() -%}
    {{ to_key("concat_ws('|', channel, source, medium, campaign, keyword, ad_content)") }}
{%- endmacro %}

{% macro device_key() -%}
    {{ to_key("concat_ws('|', device_category, browser, operating_system)") }}
{%- endmacro %}

{% macro geography_key() -%}
    {{ to_key("concat_ws('|', country, region, metro, city)") }}
{%- endmacro %}

{% macro page_key(hostname='hostname', page_path='page_path') -%}
    {{ to_key("concat_ws('|', " ~ hostname ~ ", " ~ page_path ~ ")") }}
{%- endmacro %}
