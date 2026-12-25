# Design decisions

## 1. A new source column warns, a missing one fails
**Decision:** before each load, compare the BigQuery table's columns with the ones we load.
- New column we don't know: log a warning and keep loading.
- Column we need is gone: fail the task.

**Why:** we ask for columns by name, so a new one would otherwise be skipped silently. A new column doesn't
make the data we load wrong, so it shouldn't stop the pipeline. A missing one does.

**Limit:** this checks top-level columns only. A new field inside `hits` is added to bronze without a warning.

## 2. Bronze takes every source column as it is
**Decision:** load all 15 columns, even the ones that are empty or hold a single value. Removing and filtering
happen in silver. Bronze only turns `date` into a real date and adds its three tracking columns.

**Why:** if we need a column later, it's already there, with nothing to download again.

**Differs from the guide:** it says to select only the columns you need, and its example query lists 11. It also
says bronze mirrors the source schema, which is the rule we follow. A full day is about 22 MB.

## 3. Missing values become "Unknown" in silver
**Decision:** sessions with no region get "Unknown", like every other missing value. Bronze keeps them as they are.

**Why:** the guide requires it, and it keeps those sessions visible in reports.

## 4. A day with no rows is not an error
**Decision:** if BigQuery returns no rows, write nothing and succeed. If bronze already has rows for that day,
keep them and fail, because the counts don't match.

**Why:** an empty answer may be a mistake at the source, and it must never delete good data.

## 5. Silver and gold run in their own DAG, driven by a control table
**Decision:** `transform` is separate from `ingest_ga`. It runs on new bronze data and every hour, and rebuilds only the
days whose bronze data or SQL changed. Comments and formatting don't count as a change.

**Why:** nobody has to remember to start a rebuild, and a SQL change never downloads bronze again.

## 6. Each day passes or fails on its own
**Decision:** days are tested before they are published. Good days go through. A bad day keeps its previous version, even
if that was built with older rules, and we log a warning.

**Why:** one bad day shouldn't hold back the others, and a missing day would look like a day with no sales.

Details for 5 and 6, and what 0, NULL and "Unknown" mean per column: [silver-design.md](silver-design.md).

# Business decisions
These change what the numbers mean, so each has an example. Figures are from 30 November to 2 December 2016.

## 7. Silver stores the ecommerce action as Google's code only
**Decision:** `slv_hits.action_type` keeps the code. If names are needed, they go in a separate dimension that every fact
table can share, not in silver.

**Example:** add to cart is stored as `3` and a purchase as `6`.

**Why:** naming the actions is a business choice. Kept in one dimension, a name can change without rebuilding silver.
The project guide lists this dimension in gold as `dim_ecommerce_action`.

**Remember:** don't count orders with `action_type = '6'`. That gives 310 hits, because confirmation pages repeat, but only
152 transactions were recorded.

## 8. Missing event text is "Unknown", also on page views
**Decision:** `event_category` and `event_action` are "Unknown" whenever Google gives no text.

**Example:** opening `/home` is a page view, so its event category is "Unknown".

**Why:** in this project NULL means "could not be measured", which would be wrong here.

**Remember:** filter on `hit_type = 'EVENT'` first. Of 43,798 hits with an "Unknown" category, only 500 are events.

## 9. A hit without an order amount has NULL revenue, not 0
**Decision:** `transaction_revenue_usd` is NULL when the hit recorded no amount.

**Example:** one visitor's $25.98 order shows its confirmation page twice, and only the first has the amount. With 0 on the
second, the average order would be $12.99 instead of $25.98.

**Why:** 0 would look like a second, free order.

## 10. Official revenue is the session total
**Decision:** every revenue report uses `slv_sessions.revenue_usd`. Revenue on hits is only for looking at single orders.

**Example:** order `ORD201612022292` was recorded twice, with $35.99 and $121.98. Added up that is $157.97, but Google's
total for the visit is $151.97. We report $151.97.

**Why:** Power BI and the agent must give the same answer. Over the three days the two methods give $25,116.79 (sessions)
and $25,133.79 (hits). The $17 comes from 4 visits where one order ID was recorded twice. We don't know why Google's
totals are lower there.

**Remember:** an order ID is not unique: 152 recorded transactions, 148 order IDs.

## 11. Product revenue is Google's amount, with 6 decimals
**Decision:** `product_revenue_usd` keeps Google's amount and is rounded only when shown. Price and quantity are stored too.

**Example:** a $1.99 decal has $5.49 of product revenue. The extra $3.50 looks like its share of shipping and tax.

**Why:** Google's amounts add up to the order. Rounding each row to cents makes the three-day total 13 cents too high.

**Remember:** to compare products, price x quantity is fairer. Also leave out rows with `is_impression`: 92% of product
rows were only shown, not clicked or bought.

## 12. An order is a recorded transaction, not an order ID
**Decision:** orders are counted as Google's transactions. `fct_transactions` gets one row per recorded purchase, with the
hit's key.

**Example:** order ID `ORD201612022292` appears twice in one visit: a shirt for $35.99 and, five minutes later, a jacket and
a T-shirt for $121.98. That is two orders.

**Why:** in all 4 repeated IDs the basket and the amount are different, and the purchases are 5 to 17 minutes apart. It also
matches BigQuery: 152 orders for the first three days, not 148. Average order value is $165.24.

## 13. Reports use Google's channel, and silver keeps the "came back directly" flag
**Decision:** `channel` is Google's own label. `is_true_direct` shows visits that Google thinks were really direct.

**Example:** a visitor came through Paid Search at 8:03, came back at 9:52 with the flag set, and spent $261.93. Google gives
the sale to Paid Search, and so do we.

**Why:** it matches BigQuery and shows which channel brought the customer in. The choice matters: from November to February,
about $212,600 of $522,575 (41%) is in flagged visits that Google credits to another channel.

**Remember:** the flag is not proof. Google also sets it when two visits in a row have the same source.

## 14. Reports by channel, never by source or medium
**Decision:** `source`, `medium` and `campaign` stay in silver, but channel reports use `channel` only.

**Example:** on 18 November 98% of Organic Search visits have the source "(direct)", on 19 November 0%, and on 20 November 97%.

**Why:** the source is missing for whole days at a time, so this is a fault in the data and not visitor behaviour. From
November to February 94 days are affected and 26 are not, with nothing in between. The channel is still right: 6,545 of the
8,561 affected Paid Search visits have a Google ad click ID, and all 23,023 affected Referral visits have the page that
linked to us. Google doesn't document the cause.

**Remember:** campaign names are lost too. On the affected days no Paid Search visit has one, so campaign reports must say
that they are incomplete. For Referral the source is often missing on normal days as well.
