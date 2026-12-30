"""query_metric: calculate metrics. The caller chooses names and dates; the Ossie file supplies the formula."""

import datetime as dt

from analyst.rows import Row
from analyst.semantic.catalog import Catalog, Database
from analyst.semantic.compiler import SCHEMA, Compiler, Query
from analyst.semantic.model import SemanticModel
from analyst.semantic.periods import within
from analyst.semantic.request import BadRequest, Filter, MetricRequest, Value
from analyst.tools.results import Result, result_id

DESCRIPTION = (
    "Calculate one or more metrics for a period, split and filtered as you like. Use this for every number "
    "that a metric covers. compare_with calculates the change against another period for you."
)
ORDERS = "orders"
FEW_ORDERS = 30
SUGGESTIONS = 10


async def query_metric(request: MetricRequest, catalog: Catalog, database: Database) -> Result:
    model = catalog.model
    period = within(request.period, catalog.loaded)
    other = within(request.compare_with, catalog.loaded) if request.compare_with else None
    asked = request.model_copy(
        update={"period": period, "compare_with": other, "metrics": _with_orders(request.metrics, model)}
    )
    query = Compiler(asked, model).compile()  # refuses unknown names before anything reads the database
    if asked.filters:
        filters = [await _spelled(item, model, database) for item in asked.filters]
        query = Compiler(asked.model_copy(update={"filters": filters}), model).compile()
    rows = await database.query(query.sql, list(query.values))
    warnings = [] if (period, other) == (request.period, request.compare_with) else [ONLY_LOADED]
    if asked.metrics != request.metrics or any(model.metrics[name].is_ratio for name in asked.metrics):
        warnings += few_orders(rows[: asked.limit])
    sql = readable(query)
    return Result(
        id=result_id(sql, catalog.state),
        governed=True,
        sql=sql,
        rows=rows[: asked.limit],
        cut_off=len(rows) > asked.limit,
        period=f"{period}, compared with {other}" if other else str(period),
        metrics=asked.metrics,
        warnings=warnings,
        state=catalog.state,
    )


ONLY_LOADED = "Part of the period has no data; this covers only the days that do"


def _with_orders(metrics: list[str], model: SemanticModel) -> list[str]:
    """Add the number of orders to an average or rate of visits, to see how much it rests on."""
    orders = model.metrics.get(ORDERS)
    if orders is None or ORDERS in metrics:
        return metrics
    known = [model.metrics[name] for name in metrics if name in model.metrics]
    wanted = any(metric.is_ratio and metric.tables == orders.tables for metric in known)
    return [*metrics, ORDERS] if wanted else metrics


def few_orders(rows: list[Row]) -> list[str]:
    """A warning for each row whose average or rate rests on too few orders."""
    warnings: list[str] = []
    for row in rows:
        counts = [row[name] for name in (ORDERS, f"{ORDERS}_before") if name in row]
        few = [count for count in counts if isinstance(count, int | float) and count < FEW_ORDERS]
        if few:
            who = ", ".join(value for value in row.values() if isinstance(value, str)) or "This result"
            warnings.append(f"{who}: the average or rate rests on only {_orders(min(few))}")
    return warnings


def _orders(count: float) -> str:
    return "1 order" if count == 1 else f"{count} orders"


async def _spelled(item: Filter, model: SemanticModel, database: Database) -> Filter:
    """Use the database's own spelling: "organic search" finds nothing where it says "Organic Search"."""
    dataset, _, field = item.field.partition(".")
    if model.datasets[dataset].visible_fields[field].datatype != "String":
        return item
    values = f'SELECT DISTINCT "{field}" AS value FROM {SCHEMA}.{dataset}'
    found: list[Value] = []
    for value in item.values:
        rows = await database.query(f'{values} WHERE lower("{field}") = lower(%s)', [str(value)])
        if not rows:
            similar = await database.query(
                f'{values} WHERE strpos(lower("{field}"), lower(%s)) > 0 ORDER BY 1 LIMIT {SUGGESTIONS}',
                [str(value)],
            )
            shown = similar or await database.query(f"{values} ORDER BY 1 LIMIT {SUGGESTIONS}")
            names = [row["value"] for row in shown]
            which = "Similar" if similar else "Some"
            raise BadRequest(f"{item.field} has no value '{value}'. {which} values: {names}")
        found += [str(row["value"]) for row in rows]
    return item.model_copy(update={"values": found})


def readable(query: Query) -> str:
    """The SQL with its values filled in, to show and to run again by hand."""
    first, *parts = query.sql.split("%s")
    filled = "".join(_literal(value) + part for value, part in zip(query.values, parts, strict=True))
    return (first + filled).replace("%%", "%")


def _literal(value: Value | dt.date) -> str:
    return str(value) if isinstance(value, int | float) else "'" + str(value).replace("'", "''") + "'"
