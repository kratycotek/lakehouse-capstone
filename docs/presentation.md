# Presentation: 12 minutes and questions

| Minutes | Part | What to show |
|---|---|---|
| 0-1 | The shop's problem. Marketing, finance and the web team each have their own number | Three revenues for one shop: $522,574.73, $523,169.73, $523,242.47 |
| 1-3 | The architecture | The diagram in the README. Why Iceberg first, DuckLake after, PostgreSQL last |
| 3-5 | Live: the pipeline | Airflow: clear one day of `ingest_ga`, then follow `transform` and `publish`. The totals stay the same |
| 5-7 | Live: the report | Overview for February: revenue +9.3%. Then 14 February: one order of $17,860. Without it, revenue would have fallen |
| 7-9 | Live: the agent | "Why did revenue change last month?" matches the waterfall. "What was December's revenue in the data we had on ..., and what is it now?" shows time travel: open the SQL, it names both versions. "Delete all visits" is refused |
| 9-11 | Deep dive: how do we know a number is right? | 762 visits reached the cart without a product view. Google never records the full product page. [Decision 19](data-decisions.md#19-a-full-product-page-is-a-view) |
| 11-12 | What I would build next | An evaluation with an open-source model, views per product page, alerts for unusual days |

## Before you start

- `make up`, and check that all containers are healthy. Log in to Google again: the login lasts only some hours.
- Open Airflow, the report (refreshed) and the agent, each in its own window. Ask the agent one question, so the first answer is quick.
- Time travel needs a version that still exists. Ask the agent "Which older versions of the data do we have?" and choose a moment.
- If the internet fails: `docs/evidence.md` and `agent/evals/report.md` have the results.

## Questions that will come

| Question | Where the answer is |
|---|---|
| Why two table formats? | README, "How it works" |
| Which SQL ran for this answer? | "Show SQL" under each table. It is the exact text ([25](decisions.md#25-the-agent-queries-gold-at-a-fixed-version)) |
| Why Claude and not an open-source model? | [Decision 27](decisions.md#27-the-agent-runs-on-claude) |
| What if a day is loaded twice? | `docs/evidence.md`, part 2 |
| How do you stop the agent from inventing numbers? | [Decision 32](decisions.md#32-no-number-without-a-query) |
| Where do you differ from the guide? | [The table at the end of the design decisions](decisions.md#where-we-differ-from-the-guide) |
