"""Turn a metric request into SQL. Every formula, table and join comes from the Ossie file."""

import datetime as dt
from typing import NamedTuple

from analyst.semantic.model import Metric, Relationship, SemanticModel
from analyst.semantic.request import BadRequest, Filter, MetricRequest, Period, Value

OPERATORS = {"is": "IN", "is_not": "NOT IN", "at_least": ">=", "at_most": "<="}


class Side(NamedTuple):
    """The days to read, and the version of gold to read them from."""

    period: Period
    version: int


class Compiler:
    """Checks one request against the Ossie file, then writes its SQL: the exact text that runs, with its values in it."""

    def __init__(self, request: MetricRequest, model: SemanticModel, side: Side, earlier: Side | None = None):
        self._side: Side = side
        self._earlier: Side | None = earlier
        self._request: MetricRequest = request
        self._model: SemanticModel = model
        self._metrics: list[Metric] = [_find_metric(name, model) for name in request.metrics]
        self._fact: str = _only_fact(self._metrics)
        self._links: dict[str, Relationship] = model.links_from(self._fact)
        self._joined: list[str] = []
        self._month: str | None = self._month_field()
        names = [
            *([self._month] if self._month and self._month not in request.dimensions else []),
            *request.dimensions,
        ]
        self._dimensions: list[str] = [self._column(name) for name in names]
        self._labels: list[str] = _labels(names)
        self._conditions: list[str] = [self._condition(item) for item in request.filters]
        if request.sort_by and request.sort_by not in request.metrics:
            raise BadRequest(f"sort_by must be one of the requested metrics: {request.metrics}")

    @property
    def datasets(self) -> list[str]:
        """The tables this query reads."""
        return sorted([self._fact, *self._joined])

    @property
    def per_month(self) -> bool:
        return self._month is not None

    def compile(self) -> str:
        request = self._request
        if self._month:
            sql = self._months(self._side, self._month)
        else:
            sql = self._one(self._side) if self._earlier is None else self._two(self._side, self._earlier)
        ordered = f"\nORDER BY {', '.join(self._order())}" if self._labels else ""
        # One row more than asked, to notice that the result was cut off.
        return f"{sql}{ordered}\nLIMIT {request.limit + 1}"

    def _order(self) -> list[str]:
        """The dimensions come last, so equal values are in the same order every time."""
        request = self._request
        order = [str(position + 1) for position in range(len(self._labels))]
        if request.sort_by:
            column = _find_metric(request.sort_by, self._model).column
            if request.sort_by_change and self._earlier:
                column = f"{column}_change"
            direction = "DESC" if request.sort_order == "highest_first" else "ASC"
            order.insert(0, f'"{column}" {direction} NULLS LAST')
        return order

    def _one(self, side: Side) -> str:
        names = [f'{sql} AS "{label}"' for sql, label in zip(self._dimensions, self._labels, strict=True)]
        month = self._column(self._month) if self._month else None
        groups = [name for name in self._dimensions if name != month]
        names += [f'{_formula(metric, groups)} AS "{metric.column}"' for metric in self._metrics]
        lines = [
            f"SELECT {', '.join(names)}",
            f"FROM {self._table(self._fact, side)}",
            *(f"JOIN {self._table(name, side)} ON {_on(self._links[name])}" for name in self._joined),
            f"WHERE {' AND '.join([self._days(side.period), *self._conditions])}",
        ]
        if self._dimensions:
            lines.append(f"GROUP BY {', '.join(self._dimensions)}")
        return "\n".join(lines)

    def _months(self, side: Side, month: str) -> str:
        """Month over month: read one month more, so that the first one has a month to look back at, then leave it out."""
        start = side.period.start
        with_one_more = Period(start=(start - dt.timedelta(days=1)).replace(day=1), end=side.period.end)
        label = self._labels[self._dimensions.index(self._column(month))]
        return (
            f"WITH months AS (\n{self._one(Side(with_one_more, side.version))}\n)\n"
            f'SELECT * FROM months\nWHERE "{label}" >= {literal(start)}'
        )

    def _month_field(self) -> str | None:
        """The field to group by when a metric looks a month back. Such a metric needs whole months."""
        months = [month for metric in self._metrics if (month := metric.month)]
        if not months:
            return None
        if self._earlier or self._request.compare_with or self._request.compare_as_of:
            raise BadRequest(
                "A month-over-month metric already compares. Leave out compare_with and compare_as_of"
            )
        period = self._request.period
        if period.start.day != 1 or (period.end + dt.timedelta(days=1)).day != 1:
            raise BadRequest(
                f"A month-over-month metric needs whole months, and {period} is not. Use compare_with instead"
            )
        if any(item.field.startswith(f"{months[0].table}.") for item in self._request.filters):
            raise BadRequest(f"Choose the months with period, not with a filter on {months[0].table}")
        return f"{months[0].table}.{months[0].name}"

    def _table(self, name: str, side: Side) -> str:
        return self._model.datasets[name].at(side.version)

    def _days(self, period: Period) -> str:
        return f"{self._day_column()} BETWEEN {literal(period.start)} AND {literal(period.end)}"

    def _two(self, side: Side, other: Side) -> str:
        """Calculate both sides, then the change. A channel that is missing in one of them still shows."""
        columns = [f'"{label}"' for label in self._labels]
        for metric in self._metrics:
            columns += _comparison(metric, side.period, other.period)
        keys = ", ".join(f'"{label}"' for label in self._labels)
        join = f"FULL JOIN earlier USING ({keys})" if self._labels else "CROSS JOIN earlier"
        return (
            f"WITH this AS (\n{self._one(side)}\n), earlier AS (\n{self._one(other)}\n)\n"
            f"SELECT {', '.join(columns)}\nFROM this {join}"
        )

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
            value = f"({', '.join(map(literal, item.values))})"
        elif len(item.values) == 1:
            value = literal(item.values[0])
        else:
            raise BadRequest(f"{item.operator} takes one value")
        return f"{self._column(item.field)} {operator} {value}"

    def _day_column(self) -> str:
        for name, link in self._links.items():
            if self._model.datasets[name].is_calendar:
                return f'{self._fact}."{link.from_columns[0]}"'
        raise BadRequest(f"{self._fact} has no link to a calendar")


def literal(value: Value | dt.date) -> str:
    """A value as SQL text. Doubling the quotes is all that DuckDB needs: a backslash means nothing there."""
    return str(value) if isinstance(value, int | float) else "'" + str(value).replace("'", "''") + "'"


def _find_metric(name: str, model: SemanticModel) -> Metric:
    if name not in model.metrics:
        raise BadRequest(f"Unknown metric '{name}'. Available: {list(model.metrics)}")
    return model.metrics[name]


def _formula(metric: Metric, groups: list[str]) -> str:
    sql = metric.split_by(groups) if metric.month else metric.expression.sql
    if metric.is_percentage:
        return f"100.0 * ({sql})"
    return sql if metric.is_ratio or metric.month else f"COALESCE({sql}, 0)"  # no visits at all is 0 visits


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
    facts = {table for metric in metrics for table in metric.tables}
    if len(facts) != 1:
        raise BadRequest(f"These metrics come from different tables {sorted(facts)}: ask for them one by one")
    return facts.pop()


def _labels(names: list[str]) -> list[str]:
    """The short field names, or the full ones where two tables share a name."""
    short = [name.partition(".")[2] for name in names]
    return [s if short.count(s) == 1 else name for s, name in zip(short, names, strict=True)]
