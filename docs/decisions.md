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
