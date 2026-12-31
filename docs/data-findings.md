# Data findings

Things we found in the Google Analytics data that aren't obvious, and how to check them again.
What we decided because of them is in [decisions.md](decisions.md).

**Periods:** "4 months" is 1 November 2016 to 28 February 2017 (319,982 visits, read from BigQuery). "3 days" is
30 November to 2 December 2016 (12,386 visits, in silver). "12 months" is all of Google's sample, 1 August 2016 to 1 August 2017.

| # | Finding | Period | Decision |
|---|---|---|---|
| 1 | On 94 of 120 days, visits from Google are recorded with the source "(direct)" | 4 months | 14 |
| 2 | 41% of revenue is in visits flagged as direct that Google credits to another channel | 4 months | 13 |
| 3 | An order ID is not unique | 3 days | 12 |
| 4 | Orders with the same ID add up to more than their visit | 12 months | 10, 12 |
| 5 | 92% of product rows were only shown on a page | 3 days | 11 |
| 6 | 28% of visits fall on another date in UTC | 4 months | silver-design.md |
| 7 | A product often has one SKU when viewed and another when bought | 4 months | 15 |
| 8 | On 23 February 2017, orders repeat the price of their last product | 12 months | 11 |

## 1. On 94 days, visits from Google are recorded with the source "(direct)"
On 94 of the 120 days, the source "google" doesn't appear at all. On the other 26 days it appears 27,396 times. There is
nothing in between.

These visits did come from Google search. Compare Organic Search visits on both kinds of days:

| | 94 days without "google" | 26 days with "google" |
|---|---|---|
| Visits | 97,485 | 25,663 |
| Source "(direct)" | 95,798 | 0 |
| Source is another search engine, such as Yahoo | 1,687 | 363 |
| The previous page was a Google page | 88% | 89% |
| Bought something | 0.93% | 0.74% |
| Pages viewed by buyers | 28.5 | 28.6 |

**Could people have bought straight from the search page?** The data doesn't support it: 99% of these visits bought nothing,
and buyers viewed as many pages in the shop as on the other days.

**What it means:** Google's channel says how the visit arrived. The source has a different value on these days for the same
kind of visit. For Paid Search the campaign name is missing too. We keep both columns as Google gives them.
**Why it differs is unknown.** We found nothing about it in Google's documentation.

```sql
-- bigquery
SELECT date,
  COUNTIF(trafficSource.source = 'google') AS source_google,
  COUNTIF(channelGrouping = 'Organic Search') AS search_visits
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
GROUP BY date ORDER BY date
```

## 2. Direct visits credited to an earlier channel
When someone comes back directly, Google keeps the channel that brought them in before and sets the flag `isTrueDirect`. Of
38,557 such return visits that we could compare, all but 2 had the same channel as the visit before.

About $212,600 of $522,575 is in these visits. With "direct whenever flagged", Direct would have $385,240 instead of $172,594.
This is an upper limit, because Google also sets the flag when two visits in a row have the same source.

```sql
-- bigquery
SELECT channelGrouping, COUNT(*) AS visits, COUNTIF(trafficSource.isTrueDirect) AS flagged,
  ROUND(SUM(totals.totalTransactionRevenue) / 1e6) AS revenue,
  ROUND(SUM(IF(trafficSource.isTrueDirect, totals.totalTransactionRevenue, 0)) / 1e6) AS revenue_flagged
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
GROUP BY channelGrouping ORDER BY revenue DESC
```

## 3. An order ID is not unique
152 recorded transactions have only 148 order IDs. Four IDs appear twice, each time in one visit, 5 to 17 minutes apart, with
a different basket and amount. The confirmation page also repeats without an amount, so counting purchase hits gives 310.

```sql
-- silver
SELECT transaction_id, count(*) AS purchases, string_agg(transaction_revenue_usd::VARCHAR, ' and ') AS amounts
FROM silver.ga.slv_hits
WHERE transaction_revenue_usd IS NOT NULL
GROUP BY transaction_id HAVING count(*) > 1 ORDER BY transaction_id
```

## 4. Orders with the same ID add up to more than their visit
In our 4 months, every order amount is a whole $1 to $9 higher than its goods (price x quantity). The extra is split evenly over the products, so it is
also in product revenue. It never equals shipping, tax or both. **What it stands for is unknown.**

When someone buys twice in one visit, both orders get the same ID, and Google's visit total counts the extra only once. Order
`ORD201612022292`:

| Order | Goods | Extra | Order amount |
|---|---|---|---|
| Shirt | $29.99 | $6 | $35.99 |
| Jacket and T-shirt | $115.98 | $6 | $121.98 |
| Added up | $145.97 | $12 | $157.97 |
| **Google's visit total** | $145.97 | **$6** | **$151.97** |

Over the 4 months, adding up the orders gives $523,169.73 and the visits $522,574.73, so $595 less. In the 3 days it is $17.

**Checked on all 12 months.** We found the rule in our 4 months and then tested it on the other 9:

| Period | Visits with several orders | Added up equals the visit | Extra counted once equals the visit |
|---|---|---|---|
| November 2016 to February 2017 | 100 | 0 | 100 |
| August to October 2016 | 112 | 0 | 112 |
| March to 1 August 2017 | 138 | 0 | 138 |

With one order in a visit, the order always equals the visit.

**Limit:** in August and September 2016, 42 orders have no amount, so the order counts would not match there.

```sql
-- bigquery
WITH orders AS (
  SELECT CONCAT(fullVisitorId, visitId, date) AS visit, totals.totalTransactionRevenue / 1e6 AS visit_revenue,
    h.transaction.transactionRevenue / 1e6 AS revenue,
    (SELECT SUM(p.productRevenue - p.productPrice * p.productQuantity) / 1e6 FROM UNNEST(h.product) AS p
     WHERE p.productRevenue IS NOT NULL) AS extra
  FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
  WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228' AND h.transaction.transactionRevenue IS NOT NULL
),
visits AS (
  SELECT visit, COUNT(*) AS orders, ANY_VALUE(visit_revenue) AS visit_revenue, SUM(revenue) AS added_up,
    SUM(revenue) - (COUNT(*) - 1) * MAX(extra) AS extra_once
  FROM orders GROUP BY visit
)
SELECT orders > 1 AS several_orders, COUNT(*) AS visits, COUNTIF(ABS(added_up - visit_revenue) < 0.005) AS added_up_ties,
  COUNTIF(ABS(extra_once - visit_revenue) < 0.005) AS extra_once_ties
FROM visits GROUP BY several_orders
```

## 5. Most product rows are only impressions
152,085 of 164,742 product rows were shown in a list and nothing else. Without a filter, product interest looks 13 times
too high.

```sql
-- silver
SELECT is_impression, count(*) AS product_rows FROM silver.ga.slv_hit_products GROUP BY is_impression ORDER BY 2 DESC
```

## 6. Google's date is not the UTC date
Google's date follows Los Angeles time for every one of the 319,982 visits. In UTC, 88,953 visits (28%) fall on another day.
On 6 November 2016 the clocks went back, so that day has 25 hours. A fixed "UTC minus 8 hours" is wrong for 867 visits.

```sql
-- bigquery
SELECT COUNT(*) AS visits,
  COUNTIF(DATE(TIMESTAMP_SECONDS(visitStartTime), 'America/Los_Angeles') != PARSE_DATE('%Y%m%d', date)) AS wrong_la,
  COUNTIF(DATE(TIMESTAMP_SECONDS(visitStartTime)) != PARSE_DATE('%Y%m%d', date)) AS wrong_utc,
  COUNTIF(DATE(TIMESTAMP_SECONDS(visitStartTime), 'Etc/GMT+8') != PARSE_DATE('%Y%m%d', date)) AS wrong_minus_8
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
```

## 7. A product often has one SKU when viewed and another when bought
The product page usually records a general SKU, and the purchase records the SKU of the exact size or color. For example, "Google
Men's 100% Cotton Short Sleeve Hero Tee White" is viewed as `GGOEGAAX0104` and bought in size L as `GGOEGAAQ010415`.

Of 11,322 purchased product lines, this many can be found among the products viewed at any time in the four months:

| Match by | Lines | Revenue |
|---|---|---|
| SKU | 49.8% | 56.3% |
| Name | 96.6% | 95.6% |
| Name without punctuation, spaces and capitals | 97.5% | 96.0% |

**There is a pattern in the code.** `GGOEGBMB073599` was bought and `GGOEGAAX0735` was viewed: the four-digit number stays the
same, and the general page usually starts with `GGOEGAAX`. The last two digits are usually the size (13 SM, 14 MD, 15 LG, 16 XL,
99 mostly no choice of size). This is our own observation. We found no public specification.

**Every bought SKU can be traced to one viewed SKU, except for 12 products (0.7% of lines).** Several sizes lead to the same viewed SKU, so it is
many-to-one. Each step only handles what the steps before it didn't find:

| Step | Bought SKUs | Lines found in total | Revenue found in total |
|---|---|---|---|
| 1. Same cleaned name | 804 | 97.6% | 96.1% |
| 2. Same four-digit number | 21 | 98.7% | 98.3% |
| 3. By hand: 7 names such as "Yoga Mat Purple", viewed as "Yoga Mat" | 7 | 99.3% | 99.3% |
| No view in these four months: 12 products | 33 | | |

The name and the number can be checked against each other for 602 bought SKUs, and they agree on all 602. For 4 SKUs the name
fits two viewed SKUs, and we take the one with more views.

**Why 12 products have no view:** 9 of them do have views, but only before November or after February. That also confirms the
number pattern: the name leads to the view, and the four digits are the same for all 9. Only 3 products (7 lines, 0.06%) have no
view in the whole year: Android Baby Esssentials Set, Android Men's Pep Rally Tee Navy and Android Women's Badge Tee Light Charcoal.

**Other fields don't help.** Every purchase is recorded on `/ordercompleted.html`, so page path, variant and list name match no
view at all.

By SKU, 202 of 359 viewed products look as if nobody bought them. For 169 of those, the same name was bought. With the full mapping,
only 21 are left.

```sql
-- bigquery
WITH p AS (
  SELECT h.eCommerceAction.action_type AS action, p.productSKU AS sku, TRIM(p.v2ProductName) AS name, p.productRevenue AS revenue
  FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h, UNNEST(h.product) AS p
  WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228'
)
SELECT COUNT(*) AS bought_lines,
  ROUND(100 * COUNTIF(sku IN (SELECT sku FROM p WHERE action = '2')) / COUNT(*), 1) AS sku_viewed,
  ROUND(100 * COUNTIF(name IN (SELECT name FROM p WHERE action = '2')) / COUNT(*), 1) AS name_viewed
FROM p WHERE action = '6' AND revenue IS NOT NULL
```

## 8. On 23 February 2017, orders repeat the price of their last product
Between 8:29 and 13:56 Pacific, 11 orders have the price and quantity of the **last product in the list** on every line. These are all
orders with more than one product line in that period. The order amounts are right. Order `ORD201702232123`:

| Product | At the first checkout step | On the order |
|---|---|---|
| YouTube Men's Fleece Hoodie | $44.79 | $1.59 |
| YouTube Women's Fleece Hoodie | $44.79 | $1.59 |
| YouTube Custom Decals (last) | $1.59 | $1.59 |
| Goods + extra | $91.17 + $6 = **$97.17** | $4.77 + $6 = $10.77 |
| **Google's order amount** | **$97.17** | $97.17 |

**How we know:** in 10 of the 11 orders, other orders have the last product at exactly that price. In the other one, it was that price in
the visitor's own cart. The visits show correct prices first and repeated ones from a checkout step on. For 4 orders, the prices and
quantities from earlier in the visit give the order amount to the cent.

**Cause:** the shop's checkout pages probably sent wrong product details for a few hours. The data can't prove that.

| | 11 orders |
|---|---|
| Order amounts (tie to the visits) | $843.53 |
| Product revenue on the lines | $916.27 |

Order and visit revenue are not affected. Product revenue is $72.74 too high in total, and single products can be far off. We keep
Google's values, because only some orders can be repaired with certainty. `product_lines_match_order` warns about these orders.

From October 2016 on, this is the only day on which product lines and order amounts differ. In August and September 2016 they differ on
42 days.

```sql
-- bigquery
SELECT date, COUNT(*) AS orders, ROUND(SUM(order_revenue), 2) AS order_revenue, ROUND(SUM(product_revenue), 2) AS product_revenue
FROM (
  SELECT date, h.transaction.transactionRevenue / 1e6 AS order_revenue,
    (SELECT SUM(p.productRevenue) / 1e6 FROM UNNEST(h.product) AS p) AS product_revenue
  FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
  WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228' AND h.transaction.transactionRevenue IS NOT NULL
)
WHERE ABS(order_revenue - product_revenue) > 0.02
GROUP BY date
```

## 9. Google doesn't record a view on a product's full page
The shop shows a product in two ways, and only one of them is recorded as a product view (action type 2). From November 2016 to February 2017:

| How a product was opened | Page views | Recorded as a view |
|---|---|---|
| Quick view, a popup | 106,998 | 106,998 |
| Full page, an address that ends in `.axd` | 59,216 | 0 |

**These are product pages.** 712 of the 900 addresses match a product name. The most visited of the others are products too, such as
"Malibu Sunglasses" and "14 oz Jumbo Ceramic Mug".

**How we found it:** in February, 53,883 of 62,192 visits had no recorded view, but 762 of them still reached the cart, the checkout or a purchase.
621 of those 762 had opened a full page.

**What it means:** counting only action type 2 makes it look as if fewer people see a product, and as if more of them continue to the cart.

```sql
-- bigquery
SELECT REGEXP_CONTAINS(h.page.pagePath, r'\.axd') AS full_page, h.eCommerceAction.action_type, COUNT(*) AS page_views
FROM `bigquery-public-data.google_analytics_sample.ga_sessions_*`, UNNEST(hits) AS h
WHERE _TABLE_SUFFIX BETWEEN '20161101' AND '20170228' AND h.type = 'PAGE'
  AND (REGEXP_CONTAINS(h.page.pagePath, r'\.axd') OR h.eCommerceAction.action_type = '2')
GROUP BY 1, 2 ORDER BY 3 DESC
```
