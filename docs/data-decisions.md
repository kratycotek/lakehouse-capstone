# Data decisions

What the Google Analytics data looks like, and what we did about it. Every table below is the result of the query folded under it, run on 31 December 2026
or 1 January 2027, in BigQuery unless it says otherwise. "3 days" is 30 November to 2 December 2016, "4 months" is November 2016 to February 2017.

The numbers skip because code and tests refer to them. The other ones are in [decisions.md](decisions.md).

| Topic | Decisions |
|---|---|
| Orders and revenue | [9](#9-a-hit-without-an-amount-is-null) · [10](#10-revenue-is-the-visit-total) · [11](#11-product-revenue-keeps-googles-amount) · [12](#12-an-order-id-is-not-an-order) |
| Channels | [13](#13-we-use-googles-channel) · [14](#14-the-source-is-shown-with-a-note) · [18](#18-paid-comes-from-the-channel) |
| Products and funnel | [7](#7-the-action-stays-a-code) · [15](#15-products-are-matched-by-parent) · [16](#16-the-category-comes-from-checkout) · [19](#19-a-full-product-page-is-a-view) · [35](#35-some-products-have-too-few-views-and-adds) |
| Missing data and dates | [3](#3-missing-text-is-unknown) · [8](#8-page-views-have-no-event-text) · [17](#17-november-to-february) · [20](#20-visits-without-a-landing-page) · [34](#34-a-day-is-googles-day) |

```mermaid
flowchart LR
    V[Visit<br/>revenue: $151.97] --> H1[Hit: order<br/>$35.99] & H2[Hit: order, same ID<br/>$121.98]
    H1 --> P1[Shirt]
    H2 --> P2[Jacket] & P3[T-shirt]
    V -.- D10([decisions 10, 13, 14, 34])
    H2 -.- D12([decisions 7, 9, 12, 19, 20, 35])
    P3 -.- D15([decisions 11, 15, 16])
```

---

## 3. Missing text is "Unknown"

| Region in the source (4 months) | Visits |
|---|---|
| not available in demo dataset | 181,005 |
| California | 35,821 |
| New York | 8,371 |
| (not set) | 8,096 |

All of Google's ways to say "nothing" become `Unknown` in silver. Bronze keeps the original.

**If you skip it:** one missing region shows up as three different ones in Power BI, and a join on an empty value loses the visit.

<details><summary>BigQuery</summary>

```sql
SELECT geoNetwork.region AS region, COUNT(*) AS visits
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
GROUP BY region ORDER BY visits DESC LIMIT 4
```
</details>

## 7. The action stays a code

| Code | Meaning | Hits (3 days) | With an order amount |
|---|---|---|---|
| 2 | product view | 3,549 | 0 |
| 3 | add to cart | 1,261 | 0 |
| 5 | checkout | 998 | 0 |
| 6 | purchase | **310** | **152** |

Silver keeps the code. The names are in `dim_ecommerce_action`, so renaming one doesn't rebuild silver.

**If you skip it:** counting code 6 gives 310 orders. There are 152, because confirmation pages repeat.

<details><summary>BigQuery</summary>

```sql
SELECT h.eCommerceAction.action_type AS code, COUNT(*) AS hits, COUNT(h.transaction.transactionRevenue) AS with_amount
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
WHERE _TABLE_SUFFIX BETWEEN '20161130' AND '20161202'
GROUP BY code ORDER BY CAST(code AS INT64)
```
</details>

## 8. Page views have no event text

| Type | Event text | Hits (3 days) |
|---|---|---|
| EVENT | filled | 6,850 |
| EVENT | empty | 500 |
| PAGE | empty | 43,298 |

Empty becomes `Unknown`. NULL is kept for things that couldn't be measured.

**If you skip it:** a report on "Unknown" events is 99% page views. Filter on `hit_type = 'EVENT'` first.

<details><summary>BigQuery</summary>

```sql
SELECT h.type, h.eventInfo.eventCategory IS NULL AS no_text, COUNT(*) AS hits
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
WHERE _TABLE_SUFFIX BETWEEN '20161130' AND '20161202'
GROUP BY 1, 2 ORDER BY 1, 2
```
</details>

## 9. A hit without an amount is NULL

| Hit | Page | Order | Amount |
|---|---|---|---|
| 29 | /ordercompleted.html | ORD201611303224 | $25.98 |
| 30 | /ordercompleted.html | ORD201611303224 | *empty* |

The visitor reloaded the confirmation page. The second hit stays NULL.

**If you use 0 instead:** the average order becomes $12.99, half of the real one.

<details><summary>BigQuery</summary>

```sql
SELECT h.hitNumber, h.page.pagePath, h.transaction.transactionId AS order_id, h.transaction.transactionRevenue / 1e6 AS amount
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
WHERE _TABLE_SUFFIX BETWEEN '20161130' AND '20161202'
  AND h.eCommerceAction.action_type = '6' AND totals.totalTransactionRevenue = 25980000
ORDER BY fullVisitorId, h.hitNumber
```
</details>

## 10. Revenue is the visit total

One visit, two orders with the same ID:

| | Goods | Extra | Amount |
|---|---|---|---|
| Order 1 | $29.99 | $6 | $35.99 |
| Order 2 | $115.98 | $6 | $121.98 |
| Orders added up | $145.97 | $12 | $157.97 |
| Google's visit total | $145.97 | $6 | **$151.97** |

Every order has an extra of $1 to $9. Google repeats it per order and counts it once per visit. We don't know what it is; it isn't tax or shipping.

| 4 months | Total |
|---|---|
| Visits (what we report) | **$522,574.73** |
| Orders | $523,169.73 |

**If you add up orders:** you are $595 too high, and Power BI and the agent can disagree.

<details><summary>BigQuery</summary>

```sql
SELECT totals.totalTransactionRevenue / 1e6 AS google_total, h.transaction.transactionId AS order_id,
  h.transaction.transactionRevenue / 1e6 AS order_amount,
  (SELECT SUM(p.productPrice * p.productQuantity) / 1e6 FROM UNNEST(h.product) AS p WHERE p.productRevenue IS NOT NULL) AS goods
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
WHERE _TABLE_SUFFIX BETWEEN '20161130' AND '20161202'
  AND h.transaction.transactionId = 'ORD201612022292' AND h.transaction.transactionRevenue IS NOT NULL;

SELECT SUM((SELECT SUM(h.transaction.transactionRevenue) FROM UNNEST(hits) AS h)) / 1e6 AS orders,
  SUM(totals.totalTransactionRevenue) / 1e6 AS visits
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
```
</details>

## 11. Product revenue keeps Google's amount

| Product | Price | Quantity | Product revenue |
|---|---|---|---|
| YouTube Custom Decals | $1.99 | 1 | $5.49 |

The other $3.50 is this product's share of the extra from decision 10. We store all decimals and round only when showing it.

Two things to watch:

| Only shown in a list? | Product rows (3 days) |
|---|---|
| yes | 152,085 |
| no | 12,657 |

**If you count every row:** product interest looks 13 times too high. Leave out `is_impression`.

> [!WARNING]
> On 23 February 2017 the shop recorded wrong prices for some hours. 11 orders have the price of their last product on every line, which makes product
> revenue $72.74 too high. Visit revenue is fine.

| Order ORD201702232123 | First checkout step | On the order |
|---|---|---|
| Men's Fleece Hoodie | $44.79 | $1.59 |
| Women's Fleece Hoodie | $44.79 | $1.59 |
| Custom Decals (last) | $1.59 | $1.59 |

We keep Google's values, since only some orders can be repaired for sure. The dbt test `product_lines_match_order` allows exactly these 11.

<details><summary>BigQuery</summary>

```sql
SELECT p.v2ProductName AS product, p.productPrice / 1e6 AS price, p.productQuantity AS quantity, p.productRevenue / 1e6 AS product_revenue
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h, UNNEST(h.product) AS p
WHERE _TABLE_SUFFIX BETWEEN '20161130' AND '20161202' AND p.productPrice = 1990000 AND p.productRevenue = 5490000 LIMIT 1;

SELECT IFNULL(p.isImpression, FALSE) AS only_shown, COUNT(*) AS product_rows
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h, UNNEST(h.product) AS p
WHERE _TABLE_SUFFIX BETWEEN '20161130' AND '20161202'
GROUP BY 1;

SELECT p.v2ProductName AS product, h.eCommerceAction.action_type AS action, h.eCommerceAction.step, p.productPrice / 1e6 AS price
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_20170223`, UNNEST(hits) AS h, UNNEST(h.product) AS p
WHERE EXISTS (SELECT 1 FROM UNNEST(hits) AS x WHERE x.transaction.transactionId = 'ORD201702232123')
  AND h.eCommerceAction.action_type IN ('5', '6')
ORDER BY h.hitNumber, product
```
</details>

## 12. An order ID is not an order

| Order ID | Amounts | Minutes apart |
|---|---|---|
| ORD201611303352 | $123.14 and $46.37 | 12 |
| ORD201612013013 | $46.96 and $16.48 | 7 |
| ORD201612022292 | $35.99 and $121.98 | 5 |
| ORD201612022417 | $72.70 and $77.68 | 17 |

Different baskets, different amounts, so these are separate orders. `fct_transactions` has one row per recorded purchase.

**If you count IDs:** you get 148 orders for the 3 days. BigQuery says 152.

<details><summary>BigQuery</summary>

```sql
SELECT h.transaction.transactionId AS order_id,
  STRING_AGG(CAST(h.transaction.transactionRevenue / 1e6 AS STRING), ' and ' ORDER BY h.hitNumber) AS amounts,
  ROUND((MAX(h.time) - MIN(h.time)) / 60000) AS minutes_apart
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
WHERE _TABLE_SUFFIX BETWEEN '20161130' AND '20161202' AND h.transaction.transactionRevenue IS NOT NULL
GROUP BY order_id HAVING COUNT(*) > 1 ORDER BY order_id
```
</details>

## 13. We use Google's channel

When someone comes back directly, Google keeps the channel that brought them in earlier and sets a flag.

| Channel (4 months) | Revenue | Of which "came back directly" |
|---|---|---|
| Referral | $223,509 | $145,770 |
| Direct | $172,594 | $172,594 |
| Organic Search | $100,094 | $59,403 |
| Paid Search | $16,198 | $3,535 |
| Display | $8,509 | $3,726 |

We report Google's channel and keep the flag as `is_true_direct`.

**If you call every flagged visit Direct:** Direct goes from $172,594 to about $385,240, and nothing matches BigQuery any more.

<details><summary>BigQuery</summary>

```sql
SELECT channelGrouping AS channel, ROUND(SUM(totals.totalTransactionRevenue) / 1e6) AS revenue,
  ROUND(SUM(IF(trafficSource.isTrueDirect, totals.totalTransactionRevenue, 0)) / 1e6) AS came_back_directly
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
GROUP BY channel ORDER BY revenue DESC
```
</details>

## 14. The source is shown with a note

| Day | Organic Search visits | Source "(direct)" | Source "google" |
|---|---|---|---|
| 18 November | 1,053 | 1,028 | 0 |
| 19 November | 870 | 0 | 857 |
| 20 November | 975 | 946 | 0 |

This happens on 94 of the 120 days. The visits did come from Google, but the source says "(direct)". We found no explanation.

Totals and trends use `channel`. The report shows source and campaign with a note.

**If you make a trend by source:** Google search disappears and comes back from one day to the next.

<details><summary>BigQuery</summary>

```sql
SELECT date, COUNT(*) AS search_visits, COUNTIF(trafficSource.source = '(direct)') AS says_direct,
  COUNTIF(trafficSource.source = 'google') AS says_google
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161118' AND '20161120' AND channelGrouping = 'Organic Search'
GROUP BY date ORDER BY date
```
</details>

## 15. Products are matched by parent

The same white Hero Tee:

| | SKU | Rows (4 months) |
|---|---|---|
| Viewed | GGOEGAAX**0104** | 3,474 |
| Bought, size L | GGOEGAAQ**0104**15 | 101 |
| Bought, size M | GGOEGAAQ**0104**14 | 69 |
| Bought, size XL | GGOEGAAQ**0104**16 | 66 |

People view one SKU and buy another. `dim_product` keeps both and links them with `parent_sku`:

```mermaid
flowchart LR
    A[Bought SKU] --> B{Same SKU<br/>viewed?} -- no --> C{Same name?} -- no --> D{Same 4 digits?} -- no --> E{In our list<br/>of 7?} -- no --> F[No view<br/>12 products]
    B & C & D & E -- yes --> P[parent_sku]
```

**If you compare by `product_sku`:** 202 of 359 viewed products look as if nobody bought them. With the parent it is 21.

The four digits are our own observation, so check new links when adding months.

<details><summary>BigQuery</summary>

```sql
SELECT h.eCommerceAction.action_type AS action, p.productSKU AS sku, COUNT(*) AS n_rows
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h, UNNEST(h.product) AS p
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
  AND p.v2ProductName = "Google Men's 100% Cotton Short Sleeve Hero Tee White"
  AND (h.eCommerceAction.action_type = '2' OR p.productRevenue IS NOT NULL)
GROUP BY 1, 2 ORDER BY 1, 3 DESC
```
</details>

## 16. The category comes from checkout

One product, the YouTube Men's Hero Tee Black:

| | Category | Rows (4 months) |
|---|---|---|
| Viewed | Home/Shop by Brand/YouTube/ | 838 |
| Viewed | Home/Apparel/Men's/Men's-T-Shirts/ | 451 |
| Viewed | ${escCatTitle} | 166 |
| Bought | **Apparel** | 148 |

While browsing, the category is only the menu someone clicked. At checkout every SKU has one, so we use that.

**If you use the menu:** sales move to another category when more days are loaded.

<details><summary>BigQuery</summary>

```sql
SELECT h.eCommerceAction.action_type AS action, p.v2ProductCategory AS category, COUNT(*) AS n_rows
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h, UNNEST(h.product) AS p
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
  AND p.v2ProductName = "YouTube Men's Short Sleeve Hero Tee Black" AND h.eCommerceAction.action_type IN ('2', '6')
GROUP BY 1, 2 ORDER BY 1, 3 DESC
```
</details>

## 17. November to February

| Month | Visits | Orders | Orders without revenue |
|---|---|---|---|
| August 2016 | 74,759 | 1,241 | **26** |
| September | 71,032 | 904 | **11** |
| October | 97,506 | 919 | 0 |
| **November** | 113,972 | 955 | 0 |
| **December** | 79,124 | 1,450 | 0 |
| **January 2017** | 64,694 | 713 | 0 |
| **February** | 62,192 | 733 | 0 |

The bold months are ours. They have Black Friday and Christmas, and no gaps.

To choose other days, see [the runbook](runbook.md#choose-another-period).

**If you take August to November:** 37 visits have an order without revenue, and 3 August has no orders at all.

<details><summary>BigQuery</summary>

```sql
SELECT SUBSTR(date, 1, 6) AS month, COUNT(*) AS visits, SUM(totals.transactions) AS orders,
  COUNTIF(totals.transactions > 0 AND totals.totalTransactionRevenue IS NULL) AS orders_without_revenue
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20160801' AND '20170228'
GROUP BY month ORDER BY month
```
</details>

## 18. Paid comes from the channel

| Channel (4 months) | Visits | Medium says "cpc" or "cpm" |
|---|---|---|
| Paid Search | 10,657 | 2,096 |
| Display | 2,699 | 2,699 |
| Affiliates | 4,705 | 0 |

`is_paid` is true for Paid Search, Display and Other Advertising. Affiliates are not paid; they brought one order of $30.99.

**If you use the medium:** you find 4,795 of 13,356 paid visits.

<details><summary>BigQuery</summary>

```sql
SELECT channelGrouping AS channel, COUNT(*) AS visits, COUNTIF(trafficSource.medium IN ('cpc', 'cpm')) AS medium_says_paid
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228' AND channelGrouping IN ('Paid Search', 'Display', 'Affiliates')
GROUP BY channel ORDER BY visits DESC
```
</details>

## 19. A full product page is a view

| How the product was opened | Page views (4 months) | Recorded as a view |
|---|---|---|
| Quick view (popup) | 107,095 | 107,095 |
| Full page (`.axd`) | 59,216 | **0** |

We found this because 762 visits in February reached the cart without seeing a product. 621 of them had opened a full page.

In our funnel both count, and a visit counts for every step it reached, even if one before it is missing.

**If you only use action type 2:** February shows 8,309 visits with a product view. It is 13,439. If you also require every earlier step, at least 18% of
the buyers disappear.

`product_views` per product still counts quick views only, because a full page has no SKU.

<details><summary>BigQuery</summary>

```sql
SELECT IF(REGEXP_CONTAINS(h.page.pagePath, r'\.axd'), 'full page (.axd)', 'quick view') AS opened_as,
  COUNT(*) AS page_views, COUNTIF(h.eCommerceAction.action_type = '2') AS recorded_as_view
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228' AND h.type = 'PAGE'
  AND (REGEXP_CONTAINS(h.page.pagePath, r'\.axd') OR h.eCommerceAction.action_type = '2')
GROUP BY 1
```
</details>

## 20. Visits without a landing page

| Visits (4 months) | No entrance | First hit isn't the entrance |
|---|---|---|
| 319,982 | 27 | 803 |

These 27 only have events, such as a single "Add to Cart". They link to an "Unknown" page.

**If you leave the link empty:** an inner join on `dim_page` drops them. **If you use the first hit instead:** it is wrong for hundreds of visits.

<details><summary>BigQuery</summary>

```sql
SELECT COUNT(*) AS visits, COUNTIF(NOT EXISTS (SELECT 1 FROM UNNEST(hits) AS h WHERE h.isEntrance)) AS no_entrance,
  COUNTIF((SELECT h.isEntrance IS NULL FROM UNNEST(hits) AS h ORDER BY h.hitNumber LIMIT 1)) AS first_hit_is_not_the_entrance
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
```
</details>

## 34. A day is Google's day

| Visits (4 months) | On another day in UTC |
|---|---|
| 319,982 | 88,953 (28%) |

Google uses Los Angeles time. `session_date` keeps that day, and `started_at_utc` has the exact time.

**If you group by the UTC date:** no day matches BigQuery. Subtracting a fixed 8 hours doesn't work either, because the clocks changed on 6 November.

<details><summary>BigQuery</summary>

```sql
SELECT COUNT(*) AS visits, COUNTIF(DATE(TIMESTAMP_SECONDS(visitStartTime)) != PARSE_DATE('%Y%m%d', date)) AS other_day_in_utc
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
```
</details>

## 35. Some products have too few views and adds

| Quick view recorded before the purchase | Order lines (4 months) | No "add to cart" recorded |
|---|---|---|
| Yes | 7,782 | 53 (0.7%) |
| No | 3,540 | **2,592 (73%)** |

We found this through one visit on 2 December 2016. It bought a red T-shirt and a grey shirt, and has no "add to cart" for either. Both times the visitor came from
the page "Shop by brand: Google":

| Times the page was opened | Most products recorded | White T-shirt | Red T-shirt | Grey shirt |
|---|---|---|---|---|
| 15,543 | 12 | 15,543 | **0** | **0** |

So when Google misses the add, it usually missed the view too. Our explanation is that products further down a list loaded later, without tracking. We couldn't
check that against the old website.

Orders and revenue aren't affected, because they come from the purchase. We don't add the missing views or adds ourselves, but we don't compare sales with
views that were never recorded either. `purchase_lines_after_view` counts an order line only if the product was opened in the quick view earlier in the same visit:

| February 2017 | All order lines | Only after a quick view |
|---|---|---|
| Order lines | 2,060 | 1,182 |
| Per 100 quick views | 9.6 | **5.5** |
| Products above 100 | 71 of 288 | **0** |

"Rarely bought" in the report gives a product the benefit of the doubt: all its sales together must be under half of the usual 5.5. That list went from 29 products to 14.

It is the same visit, not the same visitor, because gold rebuilds single days and can't look back at earlier ones.

**If you divide all order lines by the views:** Google Sunglasses has 176 sales per 100 views, and the "usual" rate becomes so high that 15 products in February look
rarely bought only because of other products.

<details><summary>BigQuery: views and adds before a purchase</summary>

```sql
WITH products AS (
  SELECT fullVisitorId AS visitor, visitStartTime * 1000 + h.time AS happened_at, h.eCommerceAction.action_type AS action,
    REGEXP_REPLACE(LOWER(p.v2ProductName), r'[^a-z0-9]', '') AS product, p.productRevenue IS NOT NULL AS bought
  FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h, UNNEST(h.product) AS p
  WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228' AND h.eCommerceAction.action_type IN ('2', '3', '6') AND p.isImpression IS NULL
), lines AS (
  SELECT b.visitor, b.happened_at, b.product, COUNTIF(e.action = '2') > 0 AS quick_view, COUNTIF(e.action = '3') > 0 AS added, COUNT(DISTINCT b.n) AS n
  FROM (SELECT *, ROW_NUMBER() OVER () AS n FROM products WHERE action = '6' AND bought) AS b
  LEFT JOIN products AS e ON e.visitor = b.visitor AND e.product = b.product AND e.happened_at <= b.happened_at AND e.action IN ('2', '3')
  GROUP BY b.visitor, b.happened_at, b.product
)
SELECT quick_view, SUM(n) AS lines_sold, SUM(IF(added, 0, n)) AS no_add, ROUND(100 * SUM(IF(added, 0, n)) / SUM(n), 1) AS pct
FROM lines GROUP BY quick_view ORDER BY quick_view
```
Products are matched by name here.
</details>

<details><summary>BigQuery: the brand page</summary>

```sql
SELECT COUNT(*) AS opened, MAX(shown) AS most_shown, SUM(tee) AS red_tee, SUM(henley) AS grey_shirt, SUM(white) AS white_tee FROM (
  SELECT (SELECT COUNTIF(isImpression) FROM UNNEST(h.product)) AS shown,
    (SELECT COUNTIF(isImpression AND v2ProductName LIKE '%Cotton Short Sleeve Hero Tee Red') FROM UNNEST(h.product)) AS tee,
    (SELECT COUNTIF(isImpression AND v2ProductName LIKE '%Vintage Henley Grey/Black') FROM UNNEST(h.product)) AS henley,
    (SELECT COUNTIF(isImpression AND v2ProductName LIKE '%Cotton Short Sleeve Hero Tee White') FROM UNNEST(h.product)) AS white
  FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
  WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228' AND h.type = 'PAGE' AND LOWER(h.page.pagePath) = '/google+redesign/shop+by+brand/google')
WHERE shown > 0
```
</details>

<details><summary>DuckDB, on gold: February before and after</summary>

```sql
WITH products AS (
  SELECT product_page, sum(product_views) AS views, sum(purchase_lines) AS lines, sum(purchase_lines_after_view) AS after_view
  FROM gold.ga.agg_product_daily JOIN gold.ga.dim_product USING (product_sku)
  WHERE session_date BETWEEN '2017-02-01' AND '2017-02-28'
  GROUP BY product_page
), usual AS (
  SELECT sum(lines) / sum(views) AS before, sum(after_view) / sum(views) AS after FROM products
)
SELECT sum(lines) AS lines, sum(after_view) AS lines_after_view,
  round(100 * any_value(usual.before), 1) AS per_100_before, round(100 * any_value(usual.after), 1) AS per_100_after,
  count(*) FILTER (WHERE lines > 0) AS products_sold,
  count(*) FILTER (WHERE lines > views) AS above_100_before, count(*) FILTER (WHERE after_view > views) AS above_100_after,
  count(*) FILTER (WHERE lines > 0 AND views >= 100 AND lines / views < usual.before / 2) AS rarely_before,
  count(*) FILTER (WHERE lines > 0 AND views >= 100 AND lines / views < usual.after / 2) AS rarely_after
FROM products, usual
```
</details>
