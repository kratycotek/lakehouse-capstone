"""The Ossie file: which metrics, tables, fields and links exist, and what they mean."""

import hashlib
from functools import cached_property
from typing import NamedTuple

import sqlglot
import yaml
from pydantic import BaseModel, Field
from sqlglot import exp


class Expression(BaseModel):
    sql: str


class AiContext(BaseModel):
    synonyms: list[str] = []


class Metadata(BaseModel):
    hidden: bool = False
    group_labels: list[str] = []


class Extension(BaseModel):
    vendor_name: str
    data: dict[str, object] = {}


class OssieField(BaseModel):
    name: str
    datatype: str = "String"
    description: str = ""
    extended_metadata: Metadata = Metadata()

    @property
    def visible(self) -> bool:
        return not self.extended_metadata.hidden


class Dataset(BaseModel):
    name: str
    primary_key: list[str] = []
    description: str = ""
    ai_context: AiContext = AiContext()
    fields: list[OssieField]

    @cached_property
    def visible_fields(self) -> dict[str, OssieField]:
        return {field.name: field for field in self.fields if field.visible}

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
        return any("%" in str(e.data.get("formatString", "")) for e in self.nonportable_extensions)

    @cached_property
    def formula(self) -> exp.Expr:
        return sqlglot.parse_one(self.expression.sql, dialect="postgres")

    @property
    def tables(self) -> set[str]:
        return {column.table for column in self.formula.find_all(exp.Column)}

    @property
    def is_ratio(self) -> bool:
        return self.formula.find(exp.Div) is not None

    @property
    def is_total(self) -> bool:
        """Whether days can be added up. That works for visits, but not for different visitors."""
        return isinstance(self.formula, exp.Sum)

    @property
    def column(self) -> str:
        """Its name in a result, where shares are given out of 100."""
        return f"{self.name}_pct" if self.is_percentage else self.name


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
