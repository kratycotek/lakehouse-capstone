"""What the report needs besides the Ossie file: periods, verdicts, button lists and sentences.

No metric is defined here. Month over month comes from the Ossie file. Weeks are our own addition, so they are calculated
here, by the same rules: percentages change in points, totals are also compared per day, and averages need enough orders.
Verdicts are always written out, so no meaning depends on a color.
"""

from collections.abc import Iterable
from typing import Literal, NamedTuple, NotRequired, TypedDict

from pydantic import BaseModel

LOWER_IS_BETTER = {"bounce_rate", "cart_abandonment_rate", "lost_cart_visits"}
MIN_VIEWS = 100  # below this, "rarely bought" says little about a product
# The chosen month as a plain filter on the calendar. The metrics in the Ossie file don't know the report's list of periods.
PREVIOUS = "_previous_month"
THE_MONTH = "REMOVEFILTERS(Period), DATESBETWEEN(dim_date[date_day], SELECTEDVALUE(Period[Start]), EOMONTH(SELECTEDVALUE(Period[Start]), 0))"
SAME = 0.01  # a smaller relative change is called "about the same"


class Basis(NamedTuple):
    """How much data a verdict needs in both periods. One visit must not make a country "Worse"."""

    metric: str
    minimum: int
    words: str


ORDERS, LINES = Basis("orders", 30, "orders"), Basis("order_lines", 30, "order lines")  # 30: decision 26
VISITS, CARTS = Basis("sessions", 100, "visits"), Basis("cart_visits", 100, "carts")
# The metrics that the report compares with the period before.
COMPARED = {
    "revenue": ORDERS,
    "conversion_rate": ORDERS,
    "average_order_value": ORDERS,
    "sessions": VISITS,
    "users": VISITS,
    "bounce_rate": VISITS,
    "cart_abandonment_rate": CARTS,
    "product_revenue": LINES,
    "units_sold": LINES,
    "product_views": Basis("product_views", 100, "views"),
}

SPLITS = {
    "Channel": "'dim_channel'[channel]",
    "Device": "'dim_device'[device_category]",
    "Country": "'dim_geography'[country]",
}
PLACES = {
    "Country": "'dim_geography'[country]",
    "Browser": "'dim_device'[browser]",
}
SHOWN = {
    "Revenue": "revenue",
    "Visits": "sessions",
    "Orders": "orders",
    "Conversion": "conversion_rate",
    "Bounce rate": "bounce_rate",
}
STEPS = {
    "All visits": "sessions",
    "Product view": "product_view_visits",
    "Add to cart": "cart_visits",
    "Checkout": "checkout_visits",
    "Purchase": "purchase_visits",
}
GAPS = ("Never bought", "Rarely bought")
MIN_VISITS = {"100 visits": 100, "500 visits": 500, "1,000 visits": 1000}


class Driver(NamedTuple):
    name: str
    ratio: str
    up: str
    down: str


DRIVERS = (
    Driver("Days in the period", "DIVIDE([days], [days before])", "more days", "fewer days"),
    Driver(
        "Visits per day",
        "DIVIDE(DIVIDE([sessions], [days]), DIVIDE([sessions before], [days before]))",
        "more visits per day",
        "fewer visits per day",
    ),
    Driver(
        "Orders per visit",
        "DIVIDE(DIVIDE([orders], [sessions]), DIVIDE([orders before], [sessions before]))",
        "more orders per visit",
        "fewer orders per visit",
    ),
    Driver(
        "Revenue per order",
        "DIVIDE(DIVIDE([revenue], [orders]), DIVIDE([revenue before], [orders before]))",
        "larger orders",
        "smaller orders",
    ),
)


class Source(TypedDict):
    type: Literal["m", "calculated"]
    expression: str | list[str]


class Partition(TypedDict):
    name: str
    mode: Literal["import"]
    source: Source


class Column(TypedDict):
    """A column in Microsoft's model format. The converter adds more keys, which we leave alone."""

    name: str
    dataType: str
    sourceColumn: NotRequired[str]
    expression: NotRequired[str]
    summarizeBy: NotRequired[str]
    type: NotRequired[str]
    isHidden: NotRequired[bool]
    formatString: NotRequired[str]
    sortByColumn: NotRequired[str]
    relatedColumnDetails: NotRequired[dict[str, list[dict[str, str]]]]
    extendedProperties: NotRequired[list[dict[str, object]]]


class Measure(TypedDict):
    name: str
    expression: str
    displayFolder: NotRequired[str]
    formatString: NotRequired[str]
    formatStringDefinition: NotRequired[dict[str, str]]


class Table(TypedDict):
    name: str
    columns: list[Column]
    partitions: list[Partition]
    measures: NotRequired[list[Measure]]
    isHidden: NotRequired[bool]
    dataCategory: NotRequired[str]


class Relationship(TypedDict):
    name: str
    fromTable: str
    fromColumn: str
    toTable: str
    toColumn: str
    fromCardinality: NotRequired[str]
    toCardinality: NotRequired[str]
    crossFilteringBehavior: NotRequired[str]


class OssieExpression(BaseModel):
    sql: str


class OssieFormat(BaseModel):
    formatString: str


class OssieExtension(BaseModel):
    data: OssieFormat


class OssieMetric(BaseModel):
    name: str
    expression: OssieExpression
    nonportable_extensions: list[OssieExtension]


class OssieFile(BaseModel):
    metrics: list[OssieMetric]


class Metric(NamedTuple):
    name: str
    format: str
    is_total: bool
    """Whether days can be added up. That works for visits, but not for different visitors."""

    @property
    def is_percentage(self) -> bool:
        return "%" in self.format


def report_tables(ossie: OssieFile) -> list[Table]:
    metrics = {metric.name: _read(metric) for metric in ossie.metrics}
    formats = {name: metric.format for name, metric in metrics.items()}
    needed = sorted({*COMPARED, *(basis.metric for basis in COMPARED.values())})
    folders = {
        "Period": _period(),
        "Period before": [_before(metrics[name], f"{name}{PREVIOUS}" in metrics) for name in needed],
        "Comparisons": [measure for name in COMPARED for measure in _comparison(metrics[name])],
        "Revenue change": _revenue_split(),
        "Daily chart": _daily_chart(formats),
        "Tables": _tables(),
        "Funnel": _funnel(),
        "Products": _products(),
        "Texts": [*_texts(), *_headlines()],
    }
    for folder, group in folders.items():
        for measure in group:
            measure["displayFolder"] = folder
    measures = [measure for group in folders.values() for measure in group]
    report = _calculated("Report", 'ROW("Report", BLANK())', {"Report": "string"}, hidden=["Report"])
    report["measures"] = measures
    return [
        report,
        _period_table(),
        _field_parameter("Split", SPLITS),
        _field_parameter("Place", PLACES),
        _buttons("Show", SHOWN),
        _buttons("Step", STEPS),
        _buttons("Driver", [driver.name for driver in DRIVERS]),
        _buttons("Gap", GAPS),
        _buttons("Minimum", MIN_VISITS),
    ]


def period_link() -> Relationship:
    """Choosing a period filters the calendar. A day is in a month and in a week, so both sides have repeats."""
    return Relationship(
        name="dates_of_period",
        fromTable="dim_date",
        fromColumn="date_day",
        toTable="Period",
        toColumn="Day",
        fromCardinality="many",
        toCardinality="many",
        crossFilteringBehavior="oneDirection",
    )


def _read(metric: OssieMetric) -> Metric:
    sql = metric.expression.sql
    is_total = sql.startswith("SUM(") and "/" not in sql
    return Metric(metric.name, metric.nonportable_extensions[0].data.formatString, is_total)


def _period_table() -> Table:
    """Every complete month and week (Monday to Sunday) that is loaded, with one row per day.

    The report filters it twice: Compare is "Month" or "Week", and Period is the chosen one. Power BI keeps the chosen
    month when someone switches to weeks, and an impossible pair would empty every page. So a month also stands for its
    last full week, and a week for its month. The list doesn't show those rows: Listed is false.
    """

    def rows(source: str, compare: str, label: str, start: str, order: str, *, listed: bool = True) -> str:
        span = "All" if start == "loaded_from" else compare
        return f"""SELECTCOLUMNS({source}, "Compare", "{compare}", "Period", {label}, "Listed", {str(listed).upper()}(),
                "Span", "{span}", "Start", {start}, "Day", [@day], "Period Order", {order})"""

    this_month, week_month = "EOMONTH([@day], -1) + 1", "EOMONTH([@week], -1) + 1"
    end_month = "EOMONTH([@week] + 6, -1) + 1"
    month, week = 'FORMAT([@day], "mmmm yyyy")', '"Week of " & FORMAT([@week], "d mmm yyyy")'
    end_month_name, week_order = 'FORMAT([@week] + 6, "mmmm yyyy")', "100000 + INT([@week])"
    everything = '"All loaded days"'
    parts = [
        rows("loaded", "Month", everything, "loaded_from", "0"),
        rows("loaded", "Week", everything, "loaded_from", "0"),
        rows("months", "Month", month, this_month, f"INT({this_month})"),
        rows("weeks", "Week", week, "[@week]", week_order),
        rows("last_weeks", "Week", end_month_name, "[@week]", f"INT({end_month})", listed=False),
        rows("months_of_weeks", "Month", week, week_month, week_order, listed=False),
    ]
    separator = ",\n            "
    dax = f"""VAR loaded_from = MIN(fct_sessions[session_date])
        VAR loaded_to = MAX(fct_sessions[session_date])
        VAR loaded = SELECTCOLUMNS(
            FILTER(ALL(dim_date[date_day]), dim_date[date_day] >= loaded_from && dim_date[date_day] <= loaded_to),
            "@day", dim_date[date_day], "@week", dim_date[date_day] - WEEKDAY(dim_date[date_day], 3))
        VAR months = FILTER(loaded, {this_month} >= loaded_from && EOMONTH([@day], 0) <= loaded_to)
        VAR weeks = FILTER(loaded, [@week] >= loaded_from && [@week] + 6 <= loaded_to)
        VAR last_weeks = FILTER(weeks, [@week] + 13 > EOMONTH([@week] + 6, 0))
        VAR months_of_weeks = FILTER(
            CROSSJOIN(DISTINCT(SELECTCOLUMNS(weeks, "@week", [@week])), SELECTCOLUMNS(months, "@day", [@day])),
            {this_month} = {week_month})
        RETURN UNION(
            {separator.join(parts)})"""
    columns = {
        "Compare": "string",
        "Period": "string",
        "Listed": "boolean",
        "Span": "string",
        "Start": "dateTime",
        "Day": "dateTime",
        "Period Order": "int64",
    }
    table = _calculated("Period", dax, columns, hidden=["Listed", "Span", "Start", "Day", "Period Order"])
    table["columns"][1]["sortByColumn"] = "Period Order"
    return table


def _period() -> list[Measure]:
    start = "SELECTEDVALUE(Period[Start])"
    # After switching between months and weeks, the slicer itself still shows the old choice.
    on_the_page = f"""SWITCH([kind], "Month", FORMAT({start}, "mmmm yyyy"), "Week", "Week of " & FORMAT({start}, "d mmm yyyy"),
            "All loaded days")"""
    compared = 'IF([can compare], "Compared with " & [name before], "Nothing earlier to compare")'
    reason = (
        """IF([kind] = "All", "Choose a month or week to compare", "No complete period before this one")"""
    )
    return [
        _measure("period on the page", on_the_page),
        _measure(
            "compared with",
            compared,
        ),
        _measure("kind", 'IF(HASONEVALUE(Period[Period]), SELECTEDVALUE(Period[Span], "All"), "All")'),
        _measure(
            "start before", f'SWITCH([kind], "Month", EDATE({start}, -1), "Week", {start} - 7)', "d mmmm yyyy"
        ),
        _measure(
            "can compare",
            '[kind] <> "All" && [start before] >= CALCULATE(MIN(fct_sessions[session_date]), REMOVEFILTERS())',
        ),
        _measure("days", f'SWITCH([kind], "Month", DAY(EOMONTH({start}, 0)), "Week", 7)', "#,0"),
        _measure("days before", f"IF([can compare], INT({start} - [start before]))", "#,0"),
        _measure("no comparison", reason),
        _measure(
            "name before", 'IF([kind] = "Month", FORMAT([start before], "mmmm yyyy"), "the week before")'
        ),
    ]


def _month_or_week(month: str, week: str) -> str:
    """The metric of the Ossie file for a month, our own calculation for a week."""
    return f"""IF([kind] = "Month", CALCULATE([{month}], {THE_MONTH}), {week})"""


def _before(metric: Metric, in_ossie: bool) -> Measure:
    by_dates = f"""CALCULATE([{metric.name}], REMOVEFILTERS(Period), REMOVEFILTERS(dim_date),
            DATESBETWEEN(dim_date[date_day], starts, ends))"""
    value = _month_or_week(f"{metric.name}{PREVIOUS}", by_dates) if in_ossie else by_dates
    dax = f"""VAR starts = [start before]
        VAR ends = SELECTEDVALUE(Period[Start]) - 1
        RETURN IF([can compare], {value})"""
    return _measure(f"{metric.name} before", dax, metric.format)


def _comparison(metric: Metric) -> list[Measure]:
    """Two numbers per metric that are shown as text. The visuals color them by their sign.

    change: the difference with the period before. verdict: 1 is better, -1 is worse, 0 is neither.
    """
    name, basis = metric.name, COMPARED[metric.name]
    values = f"VAR this_period = [{name}] VAR last_period = [{name} before]"
    relative = "DIVIDE(this_period - last_period, last_period)"
    daily = "DIVIDE(DIVIDE(this_period, [days]), DIVIDE(last_period, [days before])) - 1"
    difference = _month_or_week(f"{name}_mom_change", "this_period - last_period")
    amount = (
        f'FORMAT(ABS({difference}) * 100, "0.00") & " points"'
        if metric.is_percentage
        else f'FORMAT(ABS({_month_or_week(f"{name}_mom_pct", relative)}), "0.0%")'
    )
    change = f"""{values}
        RETURN IF(NOT [can compare] || ISBLANK(last_period), 0, {difference})"""
    change_text = f"""{values}
        RETURN SWITCH(TRUE(),
            NOT [can compare], [no comparison],
            ISBLANK(last_period), "Nothing to compare in " & [name before],
            last_period = 0, {_arrow("this_period")} & "from 0",
            {_arrow("this_period - last_period")} & {amount} & " from "
                & FORMAT(last_period, "{metric.format.replace(chr(92), "")}"))"""

    too_few = f"MIN([{basis.metric}], [{basis.metric} before]) < {basis.minimum}"
    other_length = "[days] <> [days before]"
    nothing_before = "ISBLANK(last_period) || last_period = 0"
    not_judged = f"NOT [can compare] || {nothing_before} || {too_few}"
    if name == "users":  # they can't be compared per day
        not_judged += f" || {other_length}"
    better = "change < 0" if name in LOWER_IS_BETTER else "change > 0"
    verdict = f"""{values} VAR change = {daily if metric.is_total else relative}
        RETURN IF({not_judged} || ABS(change) < {SAME}, 0, IF({better}, 1, -1))"""
    per_day = f"""& IF({other_length}, ": " & {_arrow(daily)} & FORMAT(ABS({daily}), "0.0%") & " per day")"""
    verdict_text = f"""{values}
        RETURN SWITCH(TRUE(),
            NOT [can compare] || {nothing_before}, "Not compared",
            {too_few}, "Too few {basis.words} to judge",
            {f'{other_length}, "Periods differ in length",' if name == "users" else ""}
            SWITCH([{name} verdict], 1, "Better", -1, "Worse", "About the same") {per_day if metric.is_total else ""})"""
    return [
        _measure(
            f"{name} change",
            change,
            dynamic_format=_as_text(change_text),
        ),
        _measure(f"{name} verdict", verdict, dynamic_format=_as_text(verdict_text)),
    ]


def _as_text(text: str) -> str:
    """A format that shows this text instead of the number, for positive, negative and zero."""
    return f"""VAR shown_text = UNICHAR(34) & ({text}) & UNICHAR(34)
        RETURN shown_text & ";" & shown_text & ";" & shown_text"""


def _arrow(change: str) -> str:
    return f'SWITCH(TRUE(), {change} > 0, "▲ ", {change} < 0, "▼ ", "")'


def _daily_chart(formats: dict[str, str]) -> list[Measure]:
    values = ", ".join(f'"{label}", [{name}]' for label, name in SHOWN.items())
    format_strings = ", ".join(f'"{label}", "{formats[name]}"' for label, name in SHOWN.items())
    dynamic_format = f"SWITCH([shown], {format_strings})"
    # Weekends sell less, so a day is compared with the same weekday, not with the same date.
    earlier = """VAR shift = IF([kind] = "Week", -7, -28)
        RETURN IF([kind] <> "All",
            CALCULATE([shown value], REMOVEFILTERS(Period), DATEADD(dim_date[date_day], shift, DAY)))"""
    title = """[shown] & " per day" & SWITCH([kind],
            "Month", ", next to the same weekday 4 weeks earlier",
            "Week", ", next to the same weekday 1 week earlier")"""
    return [
        _measure("shown", 'SELECTEDVALUE(Show[Show], "Revenue")'),
        _measure("shown value", f"SWITCH([shown], {values})", dynamic_format=dynamic_format),
        _measure("shown value same weekday", earlier, dynamic_format=dynamic_format),
        _measure("title daily", title),
    ]


def _revenue_split() -> list[Measure]:
    """Split a change in revenue into its parts, like explain_change in the agent.

    Growth adds up on a logarithmic scale, so the parts add up to the whole change, in any order.
    """
    cases = ", ".join(f'"{driver.name}", LN({driver.ratio})' for driver in DRIVERS)
    effect = f"""VAR this_period = [revenue]
        VAR last_period = [revenue before]
        VAR scale = IF(this_period = last_period, this_period,
            DIVIDE(this_period - last_period, LN(DIVIDE(this_period, last_period))))
        RETURN IF(this_period > 0 && last_period > 0,
            SUMX(VALUES(Driver[Driver]), scale * SWITCH(Driver[Driver], {cases})))"""
    difference = "IF([can compare], [revenue] - [revenue before])"
    return [
        _measure("effect on revenue", effect, r"+\$#,0;-\$#,0;\$0"),
        _measure("revenue difference", difference, r"""▲ +\$#,0;▼ -\$#,0;\$0"""),
    ]


def _tables() -> list[Measure]:
    minimum = ", ".join(f'"{label}", {visits}' for label, visits in MIN_VISITS.items())
    rank = """IF(HASONEVALUE(dim_geography[country]) && [enough visits] = 1,
            RANKX(FILTER(ALLSELECTED(dim_geography[country]), [enough visits] = 1), [conversion_rate], , DESC, SKIP))"""
    campaigns = """VAR unnamed = CALCULATE([sessions], KEEPFILTERS(dim_channel[campaign] = "Unknown"))
        RETURN FORMAT(unnamed, "#,0") & " of " & FORMAT([sessions], "#,0") & " visits (" & FORMAT(DIVIDE(unnamed, [sessions]), "0.0%")
            & ") have no campaign name and are left out." """
    return [
        _measure(
            "share of visits", "DIVIDE([sessions], CALCULATE([sessions], ALLSELECTED(dim_channel)))", "0.0%"
        ),
        _measure(
            "share of revenue", "DIVIDE([revenue], CALCULATE([revenue], ALLSELECTED(dim_channel)))", "0.0%"
        ),
        _measure("campaign note", campaigns),
        _measure("minimum visits", f"SWITCH(SELECTEDVALUE(Minimum[Minimum]), {minimum}, 500)", "#,0"),
        _measure("enough visits", "IF([sessions] >= [minimum visits], 1)", "0"),
        _measure("rank", rank, "0"),
        _measure(
            "title countries",
            '"Countries ranked by conversion, with at least " & FORMAT([minimum visits], "#,0") & " visits"',
        ),
    ]


def _funnel() -> list[Measure]:
    names = list(STEPS)
    values = ", ".join(f'"{step}", [{metric}]' for step, metric in STEPS.items())
    earlier = ", ".join(f'"{step}", [{STEPS[names[k]]}]' for k, step in enumerate(names[1:]))
    carts = """FORMAT([lost_cart_visits], "#,0") & " of " & FORMAT([cart_visits], "#,0") & " visits with a cart ended without an order. "
            & IF([purchase_visits_without_cart] > 0, "The funnel shows " & FORMAT([purchase_visits], "#,0")
                & " purchases, because " & FORMAT([purchase_visits_without_cart], "#,0")
                & " of them have no recorded add to cart.") """
    return [
        _measure("visits at step", f"SWITCH(SELECTEDVALUE(Step[Step]), {values})", "#,0"),
        _measure("visits at step before", f"SWITCH(SELECTEDVALUE(Step[Step]), {earlier})", "#,0"),
        _measure(
            "fewer than step before",
            "IF(NOT ISBLANK([visits at step before]), [visits at step before] - [visits at step])",
            "#,0",
        ),
        _measure("cart note", carts),
    ]


def _products() -> list[Measure]:
    # Decision 35: many sales have no recorded view. So a product is only "rarely bought" if all its sales together are still too few.
    gap = f"""VAR usual = CALCULATE([order_lines_per_100_views], REMOVEFILTERS(dim_product))
        RETURN IF(SELECTEDVALUE(Gap[Gap], "Never bought") = "Never bought",
            IF([product_views] > 0 && [units_sold] = 0, 1),
            IF([units_sold] > 0 && [product_views] >= {MIN_VIEWS} && DIVIDE(100 * [order_lines], [product_views]) < usual / 2, 1))"""
    title = f"""IF(SELECTEDVALUE(Gap[Gap], "Never bought") = "Never bought", "Viewed, never bought in this period",
            "Viewed, rarely bought in this period (at least {MIN_VIEWS} views, under half the usual sales per view)")"""
    # Decision 11: that day also repeats order amounts, so the two causes can't be split here.
    note = """VAR extra = ROUND([product_revenue] - [revenue], 2)
        VAR wrong_prices = ROUND(CALCULATE([product_revenue] - [revenue], KEEPFILTERS(dim_date[date_day] = DATE(2017, 2, 23))), 2) <> 0
        RETURN SWITCH(TRUE(),
            ISCROSSFILTERED(dim_product), "Only part of the products is selected. Category doesn't filter visits.",
            extra = 0, "Product sales equal revenue in this selection.",
            "Product sales are revenue (" & FORMAT([revenue], "$#,0.00") & ") plus " & FORMAT(extra, "$#,0.00")
                & ". Google repeats a small amount when a visit has several orders"
                & IF(wrong_prices, ", and recorded some wrong prices on 23 February.", "."))"""
    return [
        _measure("in product gap", gap, "0"),
        *(
            _measure(
                f"share of {label}",
                f"DIVIDE([{name}], CALCULATE([{name}], ALLSELECTED(dim_product)))",
                "0.0%",
            )
            for label, name in (("product views", "product_views"), ("product sales", "product_revenue"))
        ),
        _measure("title product gap", title),
        _measure("product revenue note", note),
    ]


def _texts() -> list[Measure]:
    ups = ", ".join(f'"{driver.name}", "{driver.up}"' for driver in DRIVERS)
    downs = ", ".join(f'"{driver.name}", "{driver.down}"' for driver in DRIVERS)
    # An effect below half a percent of revenue isn't worth a word.
    headline = f"""VAR this_period = [revenue]
        VAR last_period = [revenue before]
        VAR effects = FILTER(ADDCOLUMNS(VALUES(Driver[Driver]), "@effect", [effect on revenue]),
            ABS([@effect]) >= last_period * 0.005)
        VAR helped = CONCATENATEX(TOPN(2, FILTER(effects, [@effect] > 0), ABS([@effect]), DESC), SWITCH(Driver[Driver], {ups}), " and ", [@effect], DESC)
        VAR hurt = CONCATENATEX(TOPN(2, FILTER(effects, [@effect] < 0), ABS([@effect]), DESC), SWITCH(Driver[Driver], {downs}), " and ", [@effect], ASC)
        VAR rose = this_period > last_period
        VAR per_day = DIVIDE(DIVIDE(this_period, [days]), DIVIDE(last_period, [days before])) - 1
        VAR opposite = IF(rose, per_day < 0, per_day > 0)
        VAR stronger = IF(rose, helped, hurt)
        VAR weaker = IF(rose, hurt, helped)
        RETURN IF(NOT [can compare] || NOT this_period > 0 || NOT last_period > 0,
            "Revenue was " & FORMAT(this_period + 0, "$#,0") & " from " & FORMAT([orders] + 0, "#,0") & " orders. " & IF([can compare], "No orders to compare with", [no comparison]) & ".",
            "Revenue " & IF(rose, "rose ", "fell ") & FORMAT(ABS(DIVIDE(this_period, last_period) - 1), "0.0%")
                & " to " & FORMAT(this_period, "$#,0") & " from " & [name before]
                & IF(opposite, ", but " & IF(rose, "fell ", "rose ") & FORMAT(ABS(per_day), "0.0%") & " per day")
                & IF(stronger <> "", ": " & stronger & IF(weaker <> "", " outweighed " & weaker)) & ".")"""
    waterfall = """IF(ISBLANK([effect on revenue]), "Why revenue changed: " & LOWER(IF([can compare], "No orders to compare with", [no comparison])),
            "Why revenue changed by " & FORMAT([revenue difference], "+$#,0;-$#,0") & " from " & [name before])"""
    footer = """"Showing " & FORMAT(MIN(Period[Day]), "d mmmm yyyy") & " to " & FORMAT(MAX(Period[Day]), "d mmmm yyyy")
            & "  |  Data verified " & FORMAT(MAX(release[checked_at]), "d mmmm yyyy")
            & "  |  Loaded: " & FORMAT(CALCULATE(MIN(fct_sessions[session_date]), REMOVEFILTERS()), "d mmmm yyyy")
            & " to " & FORMAT(CALCULATE(MAX(fct_sessions[session_date]), REMOVEFILTERS()), "d mmmm yyyy")"""
    return [
        _measure("headline", headline),
        _measure("title waterfall", waterfall),
        _measure(
            "title change",
            'IF([can compare], "Where the change came from", "Where the change came from: not compared")',
        ),
        _measure("footer", footer),
    ]


def _headlines() -> list[Measure]:
    """One sentence per page that answers its question."""
    channels = """VAR best = TOPN(1, VALUES(dim_channel[channel]), [revenue], DESC)
        VAR channel = MAXX(best, dim_channel[channel])
        VAR earned = MAXX(best, [revenue])
        VAR visits_there = MAXX(best, [sessions])
        RETURN IF(earned > 0, channel & " brought the most revenue: " & FORMAT(earned, "$#,0") & ", or "
            & FORMAT(DIVIDE(earned, [revenue]), "0%") & " of the total from " & FORMAT(DIVIDE(visits_there, [sessions]), "0%")
            & " of the visits.", "No revenue in this selection.")"""
    audience = """CONCATENATEX(VALUES(dim_device[device_category]),
            dim_device[device_category] & " " & FORMAT([conversion_rate] + 0, "0.00%"), ", ", [conversion_rate], DESC)"""
    funnel = """VAR without_view = [sessions] - [product_view_visits]
        RETURN FORMAT(without_view, "#,0") & " of " & FORMAT([sessions], "#,0") & " visits ("
            & FORMAT(DIVIDE(without_view, [sessions]), "0%") & ") didn't open a product." """
    products = """VAR best = TOPN(1, VALUES(dim_product[product_category]), [product_revenue], DESC)
        VAR sold = MAXX(best, [product_revenue])
        RETURN IF(sold > 0, MAXX(best, dim_product[product_category]) & " sells the most: " & FORMAT(sold, "$#,0") & ", or "
            & FORMAT(DIVIDE(sold, [product_revenue]), "0%") & " of product sales.", "Nothing was sold in this selection.")"""
    return [
        _measure("headline channels", channels),
        _measure("headline audience", f'"Conversion rate by device: " & {audience} & "."'),
        _measure("headline funnel", funnel),
        _measure("headline products", products),
    ]


def _measure(name: str, dax: str, format_string: str = "", dynamic_format: str = "") -> Measure:
    measure = Measure(name=name, expression=dax)
    if format_string:
        measure["formatString"] = format_string
    if dynamic_format:
        measure["formatStringDefinition"] = {"expression": dynamic_format}
    return measure


def _calculated(name: str, dax: str, columns: dict[str, str], hidden: Iterable[str]) -> Table:
    """A table that Power BI calculates itself. The columns are listed in the order of the DAX result."""
    unnamed = dax.startswith("{")  # Power BI calls the columns of a plain list Value1, Value2 and so on
    return Table(
        name=name,
        columns=[
            Column(
                type="calculatedTableColumn",
                name=column,
                dataType=kind,
                sourceColumn=f"[Value{position}]" if unnamed else f"[{column}]",
                summarizeBy="none",
                isHidden=column in hidden,
            )
            for position, (column, kind) in enumerate(columns.items(), 1)
        ],
        partitions=[Partition(name=name, mode="import", source=Source(type="calculated", expression=dax))],
    )


def _buttons(name: str, labels: Iterable[str]) -> Table:
    """A list to choose from. It isn't linked to the data: measures look at what is selected."""
    rows = ", ".join(f'("{label}", {position})' for position, label in enumerate(labels))
    order = f"{name} Order"
    table = _calculated(name, f"{{{rows}}}", {name: "string", order: "int64"}, hidden=[order])
    table["columns"][0]["sortByColumn"] = order
    return table


def _field_parameter(name: str, fields: dict[str, str]) -> Table:
    """Buttons that change the column a chart is split by. Power BI recognizes them by ParameterMetadata."""
    rows = ", ".join(
        f'("{label}", NAMEOF({field}), {position})' for position, (label, field) in enumerate(fields.items())
    )
    columns = {name: "string", f"{name} Fields": "string", f"{name} Order": "int64"}
    table = _calculated(name, f"{{{rows}}}", columns, hidden=list(columns)[1:])
    label, field = table["columns"][:2]
    label["sortByColumn"] = field["sortByColumn"] = f"{name} Order"
    label["relatedColumnDetails"] = {"groupByColumns": [{"groupingColumn": f"{name} Fields"}]}
    metadata = {"version": 3, "kind": 2}
    field["extendedProperties"] = [{"type": "json", "name": "ParameterMetadata", "value": metadata}]
    return table
