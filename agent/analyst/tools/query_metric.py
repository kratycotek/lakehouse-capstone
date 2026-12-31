"""query_metric: calculate metrics. The caller chooses names and dates; the Ossie file supplies the formula."""

import datetime as dt
from calendar import monthrange

from analyst.catalog import Catalog
from analyst.lake import Lake
from analyst.rows import Row
from analyst.semantic.compiler import Compiler, Side, literal
from analyst.semantic.model import SemanticModel
from analyst.semantic.request import BadRequest, Filter, MetricRequest, Period, Value
from analyst.tools.results import Result, result_id
from analyst.tools.source import find_source

DESCRIPTION = (
    "Calculate one or more metrics for a period, split and filtered as you like. Use this for every number that a metric "
    "covers. compare_with calculates the change against another period, and compare_as_of against an older version of the data."
)
ORDERS = "orders"
FEW = 30
SUGGESTIONS = 10


async def query_metric(request: MetricRequest, catalog: Catalog, lake: Lake) -> Result:
    model = catalog.model
    asked = request.model_copy(update={"metrics": _with_counts(request.metrics, model)})
    _ = Compiler(asked, model, Side(asked.period, 0))  # refuses unknown names before anything is read
    this = await find_source(asked.period, asked.as_of, catalog, lake)
    earlier = None
    if asked.compare_with or asked.compare_as_of:
        days, moment = asked.compare_with or asked.period, asked.compare_as_of or asked.as_of
        earlier = await find_source(days, moment, catalog, lake)
    sources = [this, earlier] if earlier else [this]
    asked = await _spelled_filters(asked, model, this.side.version, lake)
    compiler = Compiler(asked, model, this.side, earlier.side if earlier else None)
    sql = compiler.compile()
    rows = await lake.query(sql)
    state = "; compared with ".join(dict.fromkeys(source.label for source in sources))
    warnings = [warning for source in sources for warning in source.warnings]
    return Result(
        id=result_id(sql, state),
        kind="metrics",
        sql=sql,
        rows=rows[: asked.limit],
        cut_off=len(rows) > asked.limit,
        period=", compared with ".join(dict.fromkeys(str(source.side.period) for source in sources)),
        period_days=_lengths([source.side.period for source in sources], compiler.per_month),
        metrics=asked.metrics,
        warnings=[*dict.fromkeys(warnings), *few(rows[: asked.limit], _counts(request.metrics, model))],
        filtered_on=[str(value) for item in asked.filters for value in item.values],
        datasets=compiler.datasets,
        state=state,
        release=catalog.state,
    )


def _lengths(periods: list[Period], per_month: bool) -> list[int]:
    """How long the periods are, or month by month, with the one before the first."""
    if not per_month:
        return [period.days for period in periods]
    days = [periods[0].start - dt.timedelta(days=1), periods[0].start]
    while (following := (days[-1] + dt.timedelta(days=31)).replace(day=1)) <= periods[0].end:
        days.append(following)
    return [monthrange(day.year, day.month)[1] for day in days]


def _counts(metrics: list[str], model: SemanticModel) -> list[str]:
    """The metrics that count what these averages and rates rest on, such as visits for a bounce rate."""
    known = [model.metrics[name] for name in metrics if name in model.metrics]
    counted = {metric.expression.sql: name for name, metric in model.metrics.items() if not metric.is_ratio}
    names = [ORDERS] if ORDERS in model.metrics and any(metric.rests_on_orders for metric in known) else []
    names += [counted[metric.denominator] for metric in known if metric.denominator in counted]
    return list(dict.fromkeys(names))


def _with_counts(metrics: list[str], model: SemanticModel) -> list[str]:
    return list(dict.fromkeys([*metrics, *_counts(metrics, model)]))


def few(rows: list[Row], counts: list[str]) -> list[str]:
    """A warning for each row whose average or rate rests on too little."""
    warnings: list[str] = []
    for row in rows:
        for name in counts:
            found = [row[column] for column in (name, f"{name}_before") if column in row]
            small = [value for value in found if isinstance(value, int | float) and value < FEW]
            if small:
                who = ", ".join(value for value in row.values() if isinstance(value, str)) or "This result"
                warnings.append(f"{who}: the average or rate rests on only {_counted(min(small), name)}")
                break
    return warnings


def _counted(count: float, metric: str) -> str:
    noun = {"sessions": "visits"}.get(metric, metric.replace("_", " "))
    return f"{count} {noun.removesuffix('s') if count == 1 else noun}"


async def _spelled_filters(
    request: MetricRequest, model: SemanticModel, version: int, lake: Lake
) -> MetricRequest:
    """The same request with every filter value spelled as in the data: "organic search" is "Organic Search" there."""
    filters = [await _spelled(item, model, version, lake) for item in request.filters]
    return request.model_copy(update={"filters": filters})


async def _spelled(item: Filter, model: SemanticModel, version: int, lake: Lake) -> Filter:
    name, _, field = item.field.partition(".")
    dataset = model.datasets[name]
    if dataset.visible_fields[field].datatype != "String":
        return item
    values = f'SELECT DISTINCT "{field}" AS value FROM {dataset.at(version)}'
    found: list[Value] = []
    for value in item.values:
        text = f"lower({literal(str(value))})"
        rows = await lake.query(f'{values} WHERE lower("{field}") = {text}')
        if not rows:
            similar = await lake.query(
                f'{values} WHERE strpos(lower("{field}"), {text}) > 0 ORDER BY 1 LIMIT {SUGGESTIONS}'
            )
            shown = similar or await lake.query(f"{values} ORDER BY 1 LIMIT {SUGGESTIONS}")
            names = [row["value"] for row in shown]
            which = "Similar" if similar else "Some"
            raise BadRequest(f"{item.field} has no value '{value}'. {which} values: {names}")
        found += [str(row["value"]) for row in rows]
    return item.model_copy(update={"values": found})
