"""Build the Power BI model from the Ossie file. Run it with "make powerbi" after every change to that file.

It replaces the model completely, so never change measures or relationships in Power BI itself. The report pages are
in powerbi/ga_analytics.Report, which this script never touches.
"""

import warnings
from pathlib import Path
from typing import NotRequired, TypedDict, cast

import yaml
from ossie_microsoft import (  # pyright: ignore[reportMissingTypeStubs]
    convert_ossie_to_semantic_model,  # pyright: ignore[reportUnknownVariableType]
)
from report_model import Column, OssieFile, Partition, Relationship, Source, Table, period_link, report_tables
from tmdl import write_model

ROOT = Path(__file__).parents[1]
OSSIE = ROOT / "semantic" / "ga_analytics.ossie.yaml"
PROJECT = ROOT / "powerbi"
NAME = "ga_analytics"

SERVER, DATABASE, SCHEMA = "localhost:5432", "serving", "serving"  # as seen from Windows
# Without the option, Power BI follows the foreign keys from table to table and back: "A cyclic reference".
CONNECTION = "    Source = PostgreSQL.Database(Server, Database, [CreateNavigationProperties = false]),"
DATE_TABLE = "dim_date"


class Parameter(TypedDict):
    name: str
    kind: str
    expression: str


class ModelContent(TypedDict):
    tables: list[Table]
    relationships: list[Relationship]
    annotations: NotRequired[list[dict[str, str]]]
    expressions: NotRequired[list[Parameter]]


class PowerBiModel(TypedDict):
    compatibilityLevel: int
    model: ModelContent


def convert() -> PowerBiModel:
    """Return the converted model. Fail if the converter couldn't translate a metric or field."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # what matters is checked below
        model = cast(PowerBiModel, cast(object, convert_ossie_to_semantic_model(OSSIE.read_text())))
    for table in model["model"]["tables"]:
        for item in [*table.get("measures", []), *table["columns"]]:
            if item.get("expression") == "BLANK()":
                raise SystemExit(
                    f"{table['name']}.{item['name']} needs its own DAX expression in the Ossie file"
                )
    return model


def adapt(model: PowerBiModel) -> PowerBiModel:
    """Read from our PostgreSQL instead of Microsoft's cloud, and mark the calendar."""
    # Two parameters, to change in Power BI under "Transform data > Edit parameters". They replace Microsoft's cloud.
    model["model"]["expressions"] = [_parameter("Server", SERVER), _parameter("Database", DATABASE)]
    # Without this, Power BI adds a hidden calendar for every date column. We have dim_date.
    model["model"]["annotations"] = [{"name": "__PBI_TimeIntelligenceEnabled", "value": "0"}]
    for table in model["model"]["tables"]:
        query = [
            "let",
            CONNECTION,
            f'    Data = Source{{[Schema="{SCHEMA}", Item="{table["name"]}"]}}[Data]',
            "in",
            "    Data",
        ]
        table["partitions"] = [_import(table["name"], query)]
        if table["name"] == DATE_TABLE:
            table["dataCategory"] = "Time"
    model["model"]["tables"].append(_release_table())
    return model


def _release_table() -> Table:
    """What the publish DAG copied last, and when it was compared with BigQuery."""
    columns = {"gold_version": "int64", "days_checked": "int64", "checked_at": "dateTime"}
    query = [
        "let",
        CONNECTION,
        f'    Data = Source{{[Schema="{SCHEMA}", Item="release"]}}[Data],',
        '    Selected = Table.SelectColumns(Data, {"gold_version", "days_checked", "checked_at"})',
        "in",
        "    Selected",
    ]
    return Table(
        name="release",
        isHidden=True,
        columns=[
            Column(name=name, sourceColumn=name, dataType=kind, summarizeBy="none")
            for name, kind in columns.items()
        ],
        partitions=[_import("release", query)],
    )


def _import(name: str, query: list[str]) -> Partition:
    return Partition(name=name, mode="import", source=Source(type="m", expression=query))


def _parameter(name: str, value: str) -> Parameter:
    settings = 'meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'
    return Parameter(name=name, kind="m", expression=f'"{value}" {settings}')


def build() -> PowerBiModel:
    model = adapt(convert())
    ossie = OssieFile.model_validate(yaml.safe_load(OSSIE.read_text()))
    model["model"]["tables"] += report_tables(ossie)
    model["model"]["relationships"].append(period_link())
    return model


if __name__ == "__main__":
    built = build()
    definition = PROJECT / f"{NAME}.SemanticModel" / "definition"
    write_model(definition, built["compatibilityLevel"], built["model"])
    print(f"Written to {definition}")
