# Data findings

Things we found in the Google Analytics data that aren't obvious, and how to check them again.
What we decided because of them is in [decisions.md](decisions.md).

**Periods:** "4 months" is 1 November 2016 to 28 February 2017 (319,982 visits, read from BigQuery). "3 days" is
30 November to 2 December 2016 (12,386 visits, in silver).

| # | Finding | Period | Decision |
|---|---|---|---|
| 1 | The traffic source is missing for whole days at a time | 4 months | 14 |
| 2 | 41% of revenue is in visits flagged as direct that Google credits to another channel | 4 months | 13 |
| 3 | An order ID is not unique | 3 days | 12 |
| 4 | Revenue from hits is $17 higher than from visits | 3 days | 10 |
| 5 | 92% of product rows were only shown on a page | 3 days | 11 |
| 6 | 28% of visits fall on another date in UTC | 4 months | silver-design.md |

## 1. The traffic source is missing for whole days
On 94 of the 120 days, at least 96% of Organic Search visits and all Paid Search visits have the source "(direct)". On the
other 26 days none do. There is nothing in between: 18 November 98%, 19 November 0%, 20 November 97%.

Visitors don't behave like that, so it is a fault in the data. The channel is still right: 6,545 of the 8,561 affected Paid
Search visits have a Google ad click ID. Campaign names are lost on those days too. **Cause: unknown.** We found nothing in
Google's documentation.

```sql
-- bigquery
SELECT date,
  ROUND(COUNTIF(channelGrouping = 'Organic Search' AND trafficSource.source = '(direct)')
    / COUNTIF(channelGrouping = 'Organic Search'), 2) AS search_without_source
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

## 4. Hits and visits give different revenue
Hits add up to $25,133.79 and visits to $25,116.79. The $17 comes only from the 4 visits in finding 3. **Cause: unknown.**

```sql
-- silver
SELECT (SELECT sum(transaction_revenue_usd) FROM silver.ga.slv_hits) AS from_hits,
  (SELECT sum(revenue_usd) FROM silver.ga.slv_sessions) AS from_visits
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
