"""Turn a metric request into SQL. Every formula, table and join comes from the Ossie file."""

import datetime as dt
from typing import NamedTuple

from sqlglot import exp

from analyst.semantic.model import Metric, Relationship, SemanticModel
from analyst.semantic.request import BadRequest, Filter, MetricRequest, Period, Value

SCHEMA = "serving"
OPERATORS = {"is": "IN", "is_not": "NOT IN", "at_least": ">=", "at_most": "<="}


class Query(NamedTuple):
    sql: str
    values: list[Value | dt.date]


class Compiler:
    """Checks one request against the Ossie file, then writes its SQL."""

    def __init__(self, request: MetricRequest, model: SemanticModel):
        self._request: MetricRequest = request
        self._model: SemanticModel = model
        self._metrics: list[Metric] = [_find_metric(name, model) for name in request.metrics]
        self._fact: str = _only_fact(self._metrics)
        self._links: dict[str, Relationship] = model.links_from(self._fact)
        self._joined: list[str] = []
        self._dimensions: list[str] = [self._column(name) for name in request.dimensions]
        self._labels: list[str] = _labels(request.dimensions)
        self._conditions: list[str] = [self._condition(item) for item in request.filters]
        if request.sort_by and request.sort_by not in request.metrics:
            raise BadRequest(f"sort_by must be one of the requested metrics: {request.metrics}")

    def compile(self) -> Query:
        request = self._request
        if request.compare_with is None:
            query = self._one_period(request.period)
        else:
            query = self._two_periods(request.period, request.compare_with)
        ordered = f"\nORDER BY {', '.join(self._order())}" if self._labels else ""
        # One row more than asked, to notice that the result was cut off.
        return Query(f"{query.sql}{ordered}\nLIMIT {request.limit + 1}", query.values)

    def _order(self) -> list[str]:
        """The dimensions come last, so equal values are in the same order every time."""
        request = self._request
        order = [str(position + 1) for position in range(len(self._labels))]
        if request.sort_by:
            column = _find_metric(request.sort_by, self._model).column
            if request.sort_by_change and request.compare_with:
                column = f"{column}_change"
            direction = "DESC" if request.sort_order == "highest_first" else "ASC"
            order.insert(0, f'"{column}" {direction} NULLS LAST')
        return order

    def _one_period(self, period: Period) -> Query:
        names = [f'{sql} AS "{label}"' for sql, label in zip(self._dimensions, self._labels, strict=True)]
        names += [f'{_formula(metric)} AS "{metric.column}"' for metric in self._metrics]
        lines = [
            f"SELECT {', '.join(names)}",
            f"FROM {SCHEMA}.{self._fact} AS {self._fact}",
            *(f"JOIN {SCHEMA}.{name} AS {name} ON {_on(self._links[name])}" for name in self._joined),
            f"WHERE {' AND '.join([f'{self._day_column()} BETWEEN %s AND %s', *self._conditions])}",
        ]
        if self._dimensions:
            lines.append(f"GROUP BY {', '.join(self._dimensions)}")
        values = [value for item in self._request.filters for value in item.values]
        return Query("\n".join(lines), [period.start, period.end, *values])

    def _two_periods(self, period: Period, other: Period) -> Query:
        """Calculate both periods, then the change. A channel that is missing in one of them still shows."""
        current, earlier = self._one_period(period), self._one_period(other)
        columns = [f'"{label}"' for label in self._labels]
        for metric in self._metrics:
            columns += _comparison(metric, period, other)
        keys = ", ".join(f'"{label}"' for label in self._labels)
        join = f"FULL JOIN earlier USING ({keys})" if self._labels else "CROSS JOIN earlier"
        sql = (
            f"WITH this AS (\n{current.sql}\n), earlier AS (\n{earlier.sql}\n)\n"
            f"SELECT {', '.join(columns)}\nFROM this {join}"
        )
        return Query(sql, current.values + earlier.values)

    def _column(self, name: str) -> str:
        """Check a dataset.field name, and remember that its table must be joined."""
        dataset, _, field = name.partition(".")
        if dataset != self._fact and dataset not in self._links:
            raise BadRequest(f"Unknown dataset in '{name}'. Available: {[self._fact, *self._links]}")
        visible = self._model.datasets[dataset].visible_fields
        if field not in visible:
            raise BadRequest(f"Unknown field '{name}'. {dataset} has: {list(visible)}")
        if dataset != self._fact and dataset not in self._joined:
            self._joined.append(dataset)
        return f'{dataset}."{field}"'

    def _condition(self, item: Filter) -> str:
        operator = OPERATORS[item.operator]
        if operator in ("IN", "NOT IN"):
            marks = f"({', '.join(['%s'] * len(item.values))})"
        elif len(item.values) == 1:
            marks = "%s"
        else:
            raise BadRequest(f"{item.operator} takes one value")
        return f"{self._column(item.field)} {operator} {marks}"

    def _day_column(self) -> str:
        for name, link in self._links.items():
            if self._model.datasets[name].is_calendar:
                return f'{self._fact}."{link.from_columns[0]}"'
        raise BadRequest(f"{self._fact} has no link to a calendar")


def _find_metric(name: str, model: SemanticModel) -> Metric:
    if name not in model.metrics:
        raise BadRequest(f"Unknown metric '{name}'. Available: {list(model.metrics)}")
    return model.metrics[name]


def _formula(metric: Metric) -> str:
    sql = metric.expression.sql.replace("%", "%%")  # psycopg reads a single % as a placeholder
    if metric.is_percentage:
        return f"100.0 * ({sql})"
    return sql if metric.is_ratio else f"COALESCE({sql}, 0)"  # no visits at all is 0 visits


def _comparison(metric: Metric, period: Period, other: Period) -> list[str]:
    """Both values and the change, also per day when a total covers periods of different length."""
    new, old = f'this."{metric.column}"', f'earlier."{metric.column}"'
    if not metric.is_ratio:
        new, old = f"COALESCE({new}, 0)", f"COALESCE({old}, 0)"
    columns = _change(metric.column, new, old, relative=not metric.is_percentage)
    if metric.is_total and period.days != other.days:
        per_day = (f"{new} / {period.days}.0", f"{old} / {other.days}.0")
        columns += _change(f"{metric.column}_per_day", *per_day, relative=True)
    return columns


def _change(name: str, new: str, old: str, relative: bool) -> list[str]:
    columns = [f'{new} AS "{name}"', f'{old} AS "{name}_before"', f'{new} - {old} AS "{name}_change"']
    if relative:  # from 1% to 1.5% is half a point more; "+50%" would mislead
        columns.append(f'100.0 * ({new} - {old}) / NULLIF({old}, 0) AS "{name}_change_pct"')
    return columns


def _on(link: Relationship) -> str:
    pairs = zip(link.from_columns, link.to_columns, strict=True)
    return " AND ".join(f'{link.source}."{a}" = {link.target}."{b}"' for a, b in pairs)


def _only_fact(metrics: list[Metric]) -> str:
    """The one table all these metrics are calculated from."""
    facts = {column.table for metric in metrics for column in metric.formula.find_all(exp.Column)}
    if len(facts) != 1:
        raise BadRequest(f"These metrics come from different tables {sorted(facts)}: ask for them one by one")
    return facts.pop()


def _labels(names: list[str]) -> list[str]:
    """The short field names, or the full ones where two tables share a name."""
    short = [name.partition(".")[2] for name in names]
    return [s if short.count(s) == 1 else name for s, name in zip(short, names, strict=True)]
