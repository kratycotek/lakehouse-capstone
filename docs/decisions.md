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
and $25,133.79 (hits). The $17 comes from 4 visits with two orders under one ID. Every order amount
includes an extra of $1 to $9, and Google's visit total counts it once per order ID. Details:
[data-findings.md](data-findings.md), finding 4.

**Remember:** an order ID is not unique: 152 recorded transactions, 148 order IDs.

## 11. Product revenue is Google's amount, with 6 decimals
**Decision:** `product_revenue_usd` keeps Google's amount and is rounded only when shown. Price and quantity are stored too.

**Example:** a $1.99 decal has $5.49 of product revenue. The $3.50 is its share of the order's extra (finding 4).
It isn't shipping or tax, and we don't know what it stands for.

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

**How the tables tie together:** four tests compare `fct_transactions` with `fct_sessions`. Every visit has the same number of orders in
both. With one order, the revenue is equal. With several, the orders never add up to less than the visit, and they equal it when the
extra is counted once per order ID.

## 13. Reports use Google's channel, and silver keeps the "came back directly" flag
**Decision:** `channel` is Google's own label. `is_true_direct` shows visits that Google thinks were really direct.

**Example:** a visitor came through Paid Search at 8:03, came back at 9:52 with the flag set, and spent $261.93. Google gives
the sale to Paid Search, and so do we.

**Why:** it matches BigQuery and shows which channel brought the customer in. The choice matters: from November to February,
about $212,600 of $522,575 (41%) is in flagged visits that Google credits to another channel.

**Remember:** the flag is not proof. Google also sets it when two visits in a row have the same source.

## 14. Channel is the main number, source and campaign are shown with a note
**Decision:** Google's data is authoritative, so we store `channel`, `source`, `medium` and `campaign` as given. Only missing
text becomes "Unknown". Totals and trends use `channel`. The acquisition report also shows source and campaign, with a note.

**Example:** on 18 November 98% of Organic Search visits have the source "(direct)", on 19 November 0%, and on 20 November 97%.

**Why:** on 94 of 120 days the source "google" never appears, and those visits say "(direct)", although 88% of the search
visits came from a Google page. A trend by source would show Google search disappearing and coming back. The reason is unknown.
Details: [data-findings.md](data-findings.md).

**The note:** on those 94 days, visits from Google have the source "(direct)", and no Paid Search visit has a campaign name.

## 15. A product keeps its SKU and links to its product page
**Decision:** `dim_product` has one row per SKU, as Google recorded it. `parent_sku` is the SKU of the product page people viewed,
and `parent_match` says how we found it: same SKU, same name, same four-digit number, or by hand (7 SKUs). Products without a view
on the loaded days share the lowest SKU with the same name.

**Example:** the white Hero Tee is viewed as `GGOEGAAX0104` and bought in size L as `GGOEGAAQ010415`. Both have the parent
`GGOEGAAX0104`.

**Why:** by SKU, 202 of 359 viewed products look as if nobody bought them. By parent, it is 21. Details:
[data-findings.md](data-findings.md), finding 7.

**Remember:** compare views with purchases by `parent_sku`, never by `product_sku`. `agg_product_daily` has one row per date,
SKU, channel, device and place, so the report can filter products by all of them, and
ratios such as "bought per view" are defined only in Ossie.

**Checked on other months:** the number is only used when the name finds nothing. From November to February it links 22 bought SKUs,
and all look right. From August to November one link looks wrong (1 line, $16.69), so check new links when adding months.

Figures in decisions 16 to 20 are from November 2016 to February 2017, unless stated.

## 16. A product's category is the one recorded at checkout
**Decision:** `product_category` comes from checkout and purchase rows. If there is none, we use the category of the same product
page, then the menu the visitor clicked through, then "Unknown".

**Example:** many YouTube shirts are opened from the menu "Shop by Brand/YouTube", but at checkout their category is "Apparel".

**Why:** every bought SKU has exactly one category at checkout, so past sales don't move when days are added. The menu only says
how a visitor got to the product.

**Remember:** 64 of 11,322 purchased lines have a placeholder instead of a category. We ignore the placeholder.

## 17. We load November 2016 to February 2017
**Decision:** these are our four months, 319,982 visits. Only 30 November to 2 December is loaded so far.

**Why:** it is the guide's example and has both Black Friday and Christmas. August to November was the other option, but there:
- 37 visits have an order without revenue (here: none)
- 3 August has no orders at all (here: the lowest day has 4)
- only about a third of the purchased lines have a category
- what order revenue includes changes during August and September

## 18. Paid means Google's advertising channels
**Decision:** `is_paid` is true for Paid Search, Display and Other Advertising. Affiliates are not paid.

**Example:** a visit through Paid Search is paid, also when Google recorded no medium.

**Why:** using the medium ("cpc" or "cpm") finds only 4,795 of 13,356 paid visits. Affiliates hardly matter: 4,705 visits and one
order of $30.99.

## 19. The funnel counts every step a visit reached
**Decision:** `fct_sessions` has one flag each for product view, add to cart, checkout and purchase. A visit counts for a step even
if it skipped an earlier one. Purchase means that the visit has an order, the same rule as conversion.

**Example:** a visitor opens a product, adds it to the cart and leaves. The visit counts for view and cart.

**Why:** 669 of 3,719 buying visits have no recorded product view (action type 2). If every earlier step were required, the funnel would lose at least 18%
of the buyers and disagree with conversion.

**What counts as a product view (changed on 31 December 2026):** opening a product in the quick view, or on its full page. The guide's rule, action
type 2, covers only the quick view: Google never recorded a view on a full page ([data-findings.md](data-findings.md), finding 9). In February this
raises the visits that saw a product from 13.4% to 21.6%.

**Not changed:** `product_views` per product still counts only quick views, because a full page has no SKU of its own. The report says so.

## 20. A visit without a landing page gets the "Unknown" page
**Decision:** the landing page is the page of the hit that Google marked as the entrance. If there is none, the visit links to an
"Unknown" row in `dim_page`.

**Example:** on 30 December a visit has a single "Add to Cart" click and no page view, so it has no entrance.

**Why:** 27 visits have no entrance. With this row, every kind of join keeps them. They have no orders, but the same rule protects
revenue if that changes. The first hit is not a good replacement: in 755 visits it isn't the entrance.

## 21. Gold is published completely or not at all
**Decision:** all gold tables are built and tested in `gold.candidates` first. If one table or test fails, gold keeps its complete
previous version. Silver works differently: there, each day passes or fails on its own (decision 6).

**Example:** `agg_product_daily` fails its test. Power BI still shows the previous version of every table, also of the ones that passed.

**Why:** gold tables are read together. With new dimensions next to old facts, a visitor could have 3 sessions in `dim_visitor` and
only 2 in `fct_sessions`. A failed gold test also points to a mistake in our SQL more often than to one bad day.

**How it runs:** one task per table, two at a time, because each can use 2 GB of memory.

| Step | What it does |
|---|---|
| `find_days` | Finds the days whose silver data or gold SQL changed. If there are none, gold stops here |
| `dimensions` | Rebuilds them completely, because one row can summarize many days |
| `facts` | Builds only the changed days. `fct_sessions` goes first, because the others take their keys from it |
| `daily` | Builds only the changed days, from the facts |
| `check` | Runs every gold test, also the ones that compare tables with each other and with silver |
| `publish` | Shows everything at once and records the days in `gold.ga.load_control` |

**Full refresh:** when every day has to be rebuilt, for example after a change in the gold SQL, the tables are replaced completely.

## 22. Power BI only gets numbers that equal BigQuery
**Decision:** the `publish` DAG runs when gold has new data, and once a day. Each step runs only if the one before it passed:

| Step | What it does |
|---|---|
| `reconcile` | Compares sessions, orders and revenue of every day with BigQuery and stores the result in `gold.ga.reconciliation` |
| `check_ossie` | Checks that the Ossie file is valid and that its columns, keys and metrics work on gold |
| `copy` | Copies the tables and columns named in the Ossie file to PostgreSQL, in the schema `serving` |

**Why per day:** if $100 of December 1 is counted on December 2, the four-month total is still right. Per day, both are wrong.

**Why after gold is published:** BigQuery being unreachable must not stop gold. A wrong number can be in gold for a while, but it
never reaches Power BI.

**One version for all steps:** `reconcile` remembers which DuckLake version of gold it compared, and `copy` reads that same version,
even if gold changes in between.

**Everything at once:** the new tables are filled in `serving_next` and then swapped in one transaction. If something fails, Power BI
keeps the previous tables.

**Cost:** BigQuery bills 10 MB per run, its minimum. 1 TB a month is free.

**Ossie version:** Ossie is still a draft. We use `0.3.0.dev0`, with its schema stored in `semantic/`, because the Power BI converter
expects that version.

## 23. Old versions are kept for 14 days
**Decision:** the `maintenance` DAG runs every Monday. For bronze, silver and gold it does three steps, in this order:

| Step | What it does |
|---|---|
| `merge_files` | Combines small files. The rows stay the same, including their batch ID, so silver doesn't rebuild |
| `expire_versions` | Forgets versions older than 14 days. The current one always stays |
| `delete_files` | Deletes files that no remaining version uses |

**Example:** loading bronze day by day gave 120 files for only 90 MB.

**Why 14 days:** long enough to notice a mistake and go back, and storage doesn't keep growing. Forever would also work at this
size, but silver keeps a copy of every rebuilt day.

**How deleting stays safe:**
- Files younger than one day always stay, because a running query or load may need them.
- If a file that bronze needs isn't in the list of files, nothing is deleted.
- If the number of rows changed while merging, the run stops before anything is deleted.
- Nothing can load or build in a layer while it is being cleaned.

**Remember:** a version older than 14 days can't be restored. Reloading the day from BigQuery always works.

## 24. Keys are 64-bit integers
**Decision:** every key we make ourselves is a `BIGINT`: the MD5 of the natural key, shortened to 63 bits (`to_key` macro). Google's own
IDs, such as `visitor_id`, stay as Google gives them.

**Why not text:** we first stored the MD5 as 32 characters. In `fct_product_events` the keys took 222 of 244 MB.

| Measured on 120 days | Text | Integer |
|---|---|---|
| `fct_sessions` in PostgreSQL | 68 MB | 36 MB |
| Its index | 18 MB | 7 MB |
| Joining hits to sessions in DuckDB | 163 ms | 46 ms |

**Why not 1, 2, 3:** we rebuild single days. The same visit must get the same key again, or the rebuilt day no longer matches the
other tables.

**Can two rows get the same key?** With 5 million rows the chance is about 1 in a million. The uniqueness tests would find it.

**Foreign keys:** `publish` also creates the relationships from the Ossie file in PostgreSQL. It refuses a visit whose day, channel,
device or place doesn't exist, and other tools can see how the tables belong together.

## 25. The AI agent reads what Power BI reads
**Decision:** the agent reads the PostgreSQL schema `serving`, which `publish` fills only after gold equals BigQuery (decision 22). The guide lets it query gold directly. This way the agent and Power BI can't disagree about the data, and the agent never shows unchecked numbers.

`publish` also stores the Ossie file it checked, in `serving.release`. The agent takes its formulas from there, not from the file in the repository.

**Example:** someone changes the formula of `revenue`. Until the next `publish`, the agent keeps the old formula. If the new one names a column that gold doesn't have, `publish` fails and the agent keeps working with the old one.

Power BI gets a new formula only after `make powerbi` and a refresh, so do both in the same release.

**What `serving` can't do:** it holds only the latest copy. For "what did this number look like last week?" the agent reads an old version of
gold (decision 29).

## 26. The agent's answers about dates, changes and small numbers
**Decision:**
- **"Last month"** is the last complete month with data. The data ends on 28 February 2017, so that is February 2017.
- **Dates without data** are refused: "That date does not exist in the data range. Did you mean December 2016?" An answer of 0 would look like a real result.
- **Months of different length:** a comparison shows the total and the amount per day, because January has three days more than February.
- **Fewer than 30 orders:** an average or rate gets a warning. Affiliates has an average order of $30.99, but from one order.
- **"Why did revenue drop?"** The change is split into days, visits per day, orders per visit and revenue per order. The parts add up to the whole change. This shows what changed, not why. We don't use `conversion_rate` here, because it counts a visit with three orders once (1.16%), while orders per visit counts all three (1.20%).
- **No metric fits:** the agent may write its own SELECT, and the answer says "not a governed metric, not confirmed".

## 27. The agent runs on Claude
**Decision:** the agent uses the Claude Agent SDK. The guide asks for an open-source model through Groq or Ollama.

**Why:** we could reuse a tested agent, including its chat page. Groq's free plan allows 100 requests a day, and one question needs two
or more. Ollama needs more memory than this machine has left next to the lakehouse.

**What we give up:** questions and query results leave the machine, and every question costs a little. The data is Google's public sample.

**The model can be replaced:** its name is a setting (`AGENT_MODEL`). Formulas, dates, limits and warnings are in our own code and in
Ossie, not in the model.

**The page** is one HTML file instead of React, TypeScript and Tailwind, because it already does what we need.

## 28. The report has five pages, and conflicting numbers get their own name
**Decision:** one page per business question: overview, channels, audience, funnel and products. Every comparison says "Better" or
"Worse" in words.

**Example (December 2016):** four pairs of numbers looked wrong, but each measures something else:

| Numbers | Why they differ | In the report |
|---|---|---|
| 74.6% and 70.8% of carts lost | 180 of 1,395 buying visits have no recorded add to cart | 74.6%, with the 180 explained next to it |
| Revenue $167,324.05 and $167,566.05 | 40 visits have several orders, and each order repeats a small extra (finding 4) | "Revenue" and "Product sales", with the $242.00 shown |
| Referral: 734 orders and 6.39% conversion | 696 visits bought something, and 26 of them bought more than once | "Buying visits" and "Orders" side by side |
| Order lines per 100 views above 100 | 1,341 of 3,900 product purchases have no recorded view in that visit | Views and order lines are shown, and it isn't called conversion |

**Comparing periods:** "Comparing by" decides whether the list shows months or weeks. Only complete ones can be chosen or compared.
Power BI keeps the old choice after switching, so a month then stands for its last full week, and a week for its month. A text over the list shows the period that is really used.

**Verdicts:** totals of months are judged per day, and a change under 1% is "about the same". Orders, visits, carts or views must reach a
minimum in both periods: 30 orders or order lines (decision 26), 100 of the others. Days are compared with the same weekday.

**Few measures:** a change and a verdict are numbers with a text as their format, and the visuals color them by their sign. So each compared
metric needs three measures (before, change, verdict) instead of six.

**Where it is defined:** metrics are only in Ossie. `semantic/report_model.py` generates the comparisons from them. The guide asks for
month-over-month measures in Ossie too, but then each metric would need a second formula that can go out of step.

## 29. The agent can look at older versions of gold
**Status:** decided on 30 December 2026, not built yet. The mentor asked for it.

**Decision:** normal questions still go to `serving` (decision 25). Only when someone asks for the data as it was at an earlier moment does
the agent read gold at that version. It can also list the versions that exist.

**Example:** "What was December's revenue, as we saw it on 28 December at 15:30?" Gold then held only 30 November to 2 December. Today it
holds all of December: $167,324.05. The old number wasn't wrong, the data was incomplete, so the answer must name the days that were loaded.

| Question | Decision | Why |
|---|---|---|
| Which layers? | Only gold | Silver isn't made for questions, and the guide forbids AI on bronze |
| Which formula? | Today's, from Ossie | A difference then comes from the data, not from the definition |
| Which moment? | A date and time. The last version before it is used | Nobody knows version numbers |
| A version that `publish` never compared with BigQuery? | Answer, with the label "not checked against BigQuery" | Most versions were never checked, because `publish` compares only the newest |

**Every answer about the past shows** the version, its time, the days it held, the label if it wasn't checked, and today's number next to it.

**What has to be added:**
- `publish` records each version it has checked. Today it stores only the last one.
- Two read-only logins: one for gold's catalog in PostgreSQL, one for the gold bucket. Neither can reach bronze or silver.

**Limits:** versions older than 14 days are gone (decision 23). A column that an old version doesn't have can't be asked for there, and the
agent says so.

**Tested:** the agent's own SQL ran unchanged on six old versions of gold, in 0.2 to 0.3 seconds each.

**Not to be confused with** a question about an earlier period. "Revenue in December" is a filter on the date and needs no old version.

## 30. Every pull request compares the SQL and DAX of each metric
**Decision:** CI turns the DAX back into SQL with the Ossie converter, and runs both formulas on the same test rows. They must give the same
number for all metrics. If the converter can't translate a formula exactly, the check fails as well.

**Example:** the DAX for cart abandonment was once `1 - DIVIDE(...)`. Without any carts it gave 100%, while SQL gave nothing. Two formulas
can look the same and still differ in such a case, so the test rows include a group without carts and one without views.

**A blank isn't a zero:** for visits without any order, SQL gives 0. The DAX first gave a blank, because no row was left after its filter. It now
goes over all visits and adds 0 where the flag is false: `SUMX(fct_sessions, IF(fct_sessions[has_purchase], fct_sessions[visits], 0))`.
The test fails if only one of the two is blank.

**Why not a real DAX engine:** it only exists inside Power BI, and GitHub can't run that. The guide allows for this. On 31 December we ran the
17 visit metrics in Power BI's own engine for every country and month, and they equal SQL, blanks included.

**What it doesn't check:** the comparisons, titles and colors in `semantic/report_model.py`. Those need Power BI.

CI also runs all tests, lint and type checks, and fails if the Power BI model in Git doesn't match the Ossie file.

# Differences from the project guide
Bronze loading all 15 columns is explained in decision 2.

| The guide | What we do | Why |
|---|---|---|
| dbt incremental models | dbt builds candidates, and Python replaces the changed days in one transaction | Days are tested before anyone sees them, and one bad day doesn't stop the others |
| `transform` runs when bronze changes | It also runs every hour | SQL changes and failed days are picked up without anyone starting a run |
| Silver removes duplicates | A duplicate key fails that day | A duplicate means that something went wrong, so we want to see it |
| Code in `ingestion/` | Code in `airflow/dags/lakehouse/` | Airflow can import it directly, and bronze and silver share the same connections |
| A product view is action type 2 | A product's full page counts too | Decision 19 |
| The agent queries gold | It reads `serving`, the checked copy of gold, and gold itself only for older versions | Decisions 25 and 29 |
| An open-source model through Groq or Ollama, and a React page | Claude, and one HTML page | Decision 27 |

`parent_sku` and `parent_match` are extra columns that the guide doesn't mention (decision 15).

Choices the guide leaves open: **Lakekeeper** as the Iceberg catalog, and **Silo** (`pgsty/silo`, approved by the mentor) as the
MinIO image.
