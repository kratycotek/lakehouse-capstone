{# A size or color is bought under another SKU than the page that was viewed (decision 15). dim_product and fct_product_events share these rules. #}

{# GGOEGBMB073599 was viewed as GGOEGAAX0735: same four digits, and an X before them #}
{% macro same_number(bought_sku, viewed_sku) -%}
    substr({{ bought_sku }}, 9, 4) = substr({{ viewed_sku }}, 9, 4)
    and {{ bought_sku }} like 'GGOE%' and length({{ bought_sku }}) = 14
    and {{ viewed_sku }} like 'GGOE___X%' and length({{ viewed_sku }}) = 12
{%- endmacro %}

{# The ones that neither the name nor the number can link #}
{% macro matched_by_hand() -%}
    select *
    from (
        values
            ('GGOEGBRP037599', 'GGOEGAAX0213'), -- Yoga Mat Purple
            ('GGOEGBMC073699', 'GGOEGAAX0735'), -- Google Collapsible Duffel Blue
            ('GGOEGOCB078299', 'GGOEGAAX0781'), -- Google Leather Journal-Black
            ('GGOEGHPL003214', 'GGOEGAAX0031'), -- Google Stretch Fit Hat M/L Navy
            ('GGOEGHPL003315', 'GGOEGAAX0031'), -- Google Stretch Fit Hat L/XL Navy
            ('GGOEAHPJ004314', 'GGOEGAAX0042'), -- Android Stretch Fit Hat M/L
            ('GGOEAHPJ004415', 'GGOEGAAX0042') -- Android Stretch Fit Hat L/XL
    ) as pairs (product_sku, parent_sku)
{%- endmacro %}
