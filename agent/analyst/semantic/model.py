"""The Ossie file: which metrics, tables, fields and links exist, and what they mean."""

import hashlib
from functools import cached_property
from typing import NamedTuple

import sqlglot
import yaml
from pydantic import BaseModel, Field
from sqlglot import exp

GOLD = "gold"


class Expression(BaseModel):
    sql: str


class AiContext(BaseModel):
    synonyms: list[str] = []


class Metadata(BaseModel):
    hidden: bool = False
    group_labels: list[str] = []


class PowerBiFormat(BaseModel):
    format_string: str = Field(default="", alias="formatString")


class Extension(BaseModel):
    vendor_name: str
    data: PowerBiFormat


class OssieField(BaseModel):
    name: str
    expression: Expression
    datatype: str = "String"
    description: str = ""
    extended_metadata: Metadata = Metadata()

    @property
    def visible(self) -> bool:
        return not self.extended_metadata.hidden


class Dataset(BaseModel):
    name: str
    source: str
    """The table in gold, as schema.table."""
    primary_key: list[str] = []
    description: str = ""
    ai_context: AiContext = AiContext()
    fields: list[OssieField]

    @cached_property
    def visible_fields(self) -> dict[str, OssieField]:
        return {field.name: field for field in self.fields if field.visible}

    @property
    def table(self) -> str:
        return self.source.rpartition(".")[2]

    def at(self, version: int) -> str:
        """This table in one version of gold, as DuckDB reads it."""
        return f"{GOLD}.{self.source} AS {self.name} AT (VERSION => {version})"

    @property
    def is_calendar(self) -> bool:
        types = {field.name: field.datatype for field in self.fields}
        return [types.get(key) for key in self.primary_key] == ["Date"]


class Relationship(BaseModel):
    name: str
    source: str = Field(alias="from")
    target: str = Field(alias="to")
    from_columns: list[str]
    to_columns: list[str]


class Metric(BaseModel):
    name: str
    description: str = ""
    ai_context: AiContext = AiContext()
    extended_metadata: Metadata = Metadata()
    expression: Expression
    nonportable_extensions: list[Extension] = []

    @property
    def is_percentage(self) -> bool:
        return any("%" in extension.data.format_string for extension in self.nonportable_extensions)

    @cached_property
    def formula(self) -> exp.Expr:
        return sqlglot.parse_one(self.expression.sql, dialect="duckdb")

    @property
    def tables(self) -> set[str]:
        """The tables it adds up. The calendar that a month-over-month metric looks back in isn't one of them."""
        months = {
            id(column) for order in self.formula.find_all(exp.Order) for column in order.find_all(exp.Column)
        }
        return {column.table for column in self.formula.find_all(exp.Column) if id(column) not in months}

    @property
    def month(self) -> exp.Column | None:
        """For a month-over-month metric, the field that holds the month."""
        order = window.find(exp.Order) if (window := self.formula.find(exp.Window)) else None
        return order.find(exp.Column) if order else None

    def split_by(self, dimensions: list[str]) -> str:
        """Its SQL. Looking a month back stays within one channel, device and so on."""
        formula = self.formula.copy()
        for window in formula.find_all(exp.Window):
            window.set("partition_by", [sqlglot.parse_one(name, dialect="duckdb") for name in dimensions])
        return formula.sql(dialect="duckdb")

    @property
    def is_ratio(self) -> bool:
        return self.formula.find(exp.Div) is not None

    @property
    def rests_on_orders(self) -> bool:
        """Whether few orders make this ratio unreliable, however many visits there are."""
        columns = {column.name for column in self.formula.find_all(exp.Column)}
        return self.is_ratio and bool(columns & {"transactions", "has_purchase"})

    @property
    def denominator(self) -> str:
        """What a ratio is divided by, as SQL. Empty for a total."""
        division = self.formula.find(exp.Div)
        if division is None:
            return ""
        nullif = division.find(exp.Nullif)  # NULLIF(x, 0) only prevents dividing by zero
        below = next(nullif.iter_expressions()) if nullif else list(division.iter_expressions())[1]
        return below.sql(dialect="duckdb")

    @property
    def is_total(self) -> bool:
        """Whether days can be added up. That works for visits, but not for different visitors."""
        return isinstance(self.formula, exp.Sum)

    @property
    def column(self) -> str:
        """Its name in a result, where shares are given out of 100."""
        if not self.is_percentage or self.name.endswith("_pct"):
            return self.name
        return f"{self.name}_points" if self.name.endswith("_change") else f"{self.name}_pct"


class SemanticModel(NamedTuple):
    version: str
    """Changes with every edit of the file, so an answer shows which definitions it used."""
    datasets: dict[str, Dataset]
    metrics: dict[str, Metric]
    relationships: list[Relationship]

    @property
    def calendar_link(self) -> Relationship:
        """The link from the fact table to the calendar."""
        return next(link for link in self.relationships if self.datasets[link.target].is_calendar)

    def day_link(self, dataset: str) -> Relationship | None:
        """The link from this table to the calendar, if its rows have a day."""
        links = self.links_from(dataset).values()
        return next((link for link in links if self.datasets[link.target].is_calendar), None)

    def links_from(self, dataset: str) -> dict[str, Relationship]:
        return {link.target: link for link in self.relationships if link.source == dataset}


class OssieFile(BaseModel):
    datasets: list[Dataset]
    metrics: list[Metric] = []
    relationships: list[Relationship] = []


def read_model(text: str) -> SemanticModel:
    file = OssieFile.model_validate(yaml.safe_load(text))
    return SemanticModel(
        version=hashlib.sha256(text.encode()).hexdigest()[:8],
        datasets={dataset.name: dataset for dataset in file.datasets},
        metrics={metric.name: metric for metric in file.metrics},
        relationships=file.relationships,
    )
