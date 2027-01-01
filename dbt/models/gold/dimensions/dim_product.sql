-- One row per SKU. parent_sku links the size or color that was bought to the product page that was viewed (decision 15).
with product_rows as (
    select
        products.product_sku,
        products.product_name,
        products.product_brand,
        {{ clean_name('products.product_name') }} as clean_name,
        products.product_category,
        hits.action_type,
        (hits.hit_at_utc, products.hit_product_key) as recorded_at, -- the key only breaks ties
        hits.action_type = '2' and not products.is_impression as is_view
    from {{ ref('slv_hit_products') }} as products
    inner join {{ ref('slv_hits') }} as hits using (hit_key)
),

skus as (
    select
        product_sku,
        arg_max(product_name, recorded_at) as product_name,
        arg_max(product_brand, recorded_at) as product_brand,
        arg_max(clean_name, recorded_at) as clean_name,
        -- Checkout and purchase have one real category. Elsewhere it is the menu path the visitor clicked through.
        -- Values starting with a dollar sign are placeholders the website forgot to fill in.
        arg_max(product_category, recorded_at) filter (
            action_type in ('5', '6') and product_category <> 'Unknown' and not starts_with(product_category, '$')
        ) as sales_category,
        count(*) filter (is_view) as views
    from product_rows
    group by product_sku
),

-- The most frequent menu of each SKU. Equal counts are decided by name, so a rebuild always gives the same answer.
menus as (
    select product_sku, first(menu order by found desc, menu) as menu_category
    from (
        select product_sku, split_part(product_category, '/', 2) as menu, count(*) as found
        from product_rows
        where product_category like 'Home/%/%' and product_category not like 'Home/Shop by Brand/%'
        group by all
    ) as counted
    group by product_sku
),

sku_names as (
    select distinct product_sku, clean_name
    from product_rows
    where clean_name <> 'unknown'
),

by_hand as (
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
),

-- Every viewed SKU that could be the parent. Step 1 wins over step 2, and so on.
candidates as (
    select product_sku, product_sku as parent_sku, 1 as step, 'exact' as parent_match
    from skus

    union all

    select names.product_sku, viewed_names.product_sku, 2, 'name'
    from sku_names as names
    inner join sku_names as viewed_names using (clean_name)

    union all

    -- GGOEGBMB073599 was viewed as GGOEGAAX0735: same four digits, and an X before them
    select skus.product_sku, viewed.product_sku, 3, 'number'
    from skus
    inner join skus as viewed on substr(skus.product_sku, 9, 4) = substr(viewed.product_sku, 9, 4)
    where skus.product_sku like 'GGOE%' and length(skus.product_sku) = 14
        and viewed.product_sku like 'GGOE___X%' and length(viewed.product_sku) = 12

    union all

    select product_sku, parent_sku, 4, 'manual'
    from by_hand
),

best as (
    select candidates.product_sku, candidates.parent_sku, candidates.parent_match
    from candidates
    inner join skus as viewed on candidates.parent_sku = viewed.product_sku
    where viewed.views > 0
    qualify row_number() over (
        partition by candidates.product_sku
        order by candidates.step, viewed.views desc, candidates.parent_sku
    ) = 1
),

with_family as (
    select
        skus.*,
        menus.menu_category,
        best.parent_sku,
        best.parent_match,
        -- SKUs with the same name belong together. One without a name stays alone.
        case when skus.clean_name = 'unknown' then skus.product_sku else skus.clean_name end as family
    from skus
    left join best using (product_sku)
    left join menus using (product_sku)
),

with_parent as (
    select
        * exclude (parent_sku, parent_match),
        coalesce(
            parent_sku,
            min(parent_sku) over (partition by family), -- another SKU with this name has a parent
            min(product_sku) over (partition by family) -- nobody viewed it on the loaded days: share the lowest SKU
        ) as parent_sku,
        coalesce(
            parent_match,
            case when min(parent_sku) over (partition by family) is not null then 'name' end,
            'no view'
        ) as parent_match
    from with_family
),

-- The most frequent category among the sizes and colors of a product page, chosen in the same way
parent_categories as (
    select
        parent_sku,
        first(category order by found desc, category) filter (kind = 'sales') as sales_category,
        first(category order by found desc, category) filter (kind = 'menu') as menu_category
    from (
        select parent_sku, 'sales' as kind, sales_category as category, count(*) as found
        from with_parent
        where sales_category is not null
        group by all

        union all

        select parent_sku, 'menu', menu_category, count(*)
        from with_parent
        where menu_category is not null
        group by all
    ) as counted
    group by parent_sku
)

select
    product_sku,
    product_name,
    -- A product page is never bought itself, so it takes the category of its sizes and colors.
    coalesce(
        with_parent.sales_category,
        parent_categories.sales_category,
        with_parent.menu_category,
        parent_categories.menu_category,
        'Unknown'
    ) as product_category,
    product_brand,
    parent_sku,
    parent_match,
    -- One readable name for all sizes and colors of a product page
    coalesce(
        max(product_name) filter (product_sku = parent_sku) over (partition by parent_sku),
        product_name
    ) as product_page
from with_parent
left join parent_categories using (parent_sku)
