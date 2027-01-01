"""Read the Ossie file, and check that it is valid and fits the tables in gold."""

import hashlib
import json
import os
from pathlib import Path
from typing import NamedTuple

import duckdb
import jsonschema
import yaml

SEMANTIC_DIR = Path(os.environ.get("SEMANTIC_DIR", Path(__file__).parents[3] / "semantic"))
MODEL = SEMANTIC_DIR / "ga_analytics.ossie.yaml"
SCHEMA = (
    SEMANTIC_DIR / "ossie-schema-0.3.0.dev0.json"
)  # Ossie is still a draft, so we keep the version we use

# The DuckDB types that gold uses, and what Ossie calls them.
TYPES = {
    "VARCHAR": "String",
    "BIGINT": "Integer",
    "DECIMAL": "Decimal",
    "DOUBLE": "Float",
    "BOOLEAN": "Boolean",
    "DATE": "Date",
    "TIMESTAMP": "DateTime",
}


class OssieFile(NamedTuple):
    text: str
    model: dict
    digest: str
    """Tells whether the file changed between two tasks."""


def read_ossie() -> OssieFile:
    text = MODEL.read_text()
    return OssieFile(text, yaml.safe_load(text), hashlib.sha256(text.encode()).hexdigest())


def load_model() -> dict:
    return read_ossie().model


def dataset_sql(dataset: dict, catalog: str) -> str:
    """Return the query for one dataset, with the names from the Ossie file. The source is schema.table."""
    fields = ", ".join(f'{field["expression"]["sql"]} AS "{field["name"]}"' for field in dataset["fields"])
    return f"SELECT {fields} FROM {catalog}.{dataset['source']}"


def find_problems(con: duckdb.DuckDBPyConnection, model: dict, catalog: str) -> list[str]:
    """Return everything that is wrong with the model; an empty list means all good."""
    schema = json.loads(SCHEMA.read_text())
    errors = jsonschema.Draft202012Validator(schema).iter_errors(model)
    if problems := [f"{error.json_path}: {error.message}" for error in errors]:
        return problems  # the checks below need a valid file

    # LIMIT 0 reads no data, but DuckDB still looks up every table, column and function.
    def try_out(name: str, sql: str) -> bool:
        try:
            con.execute(f"{sql} LIMIT 0")
        except duckdb.Error as error:
            problems.append(f"{name}: {str(error).splitlines()[0]}")
            return False
        return True

    datasets = {dataset["name"]: dataset for dataset in model["datasets"]}
    working = [name for name, d in datasets.items() if try_out(name, dataset_sql(d, catalog))]
    if len(working) < len(datasets):
        return problems  # otherwise every metric would complain about the same table
    for name, dataset in datasets.items():
        columns = con.execute(f"DESCRIBE {dataset_sql(dataset, catalog)}").fetchall()
        for field, column in zip(dataset["fields"], columns, strict=True):
            kind = column[1].split("(")[0]
            if TYPES.get(kind) != field.get("datatype"):
                problems.append(
                    f"{name}.{field['name']}: gold has {kind}, Ossie says {field.get('datatype')}"
                )
    tables = ", ".join(f"({dataset_sql(d, catalog)}) AS {name}" for name, d in datasets.items())
    for metric in model.get("metrics", []):
        formula = metric["expression"]["sql"]
        per_month = " GROUP BY dim_date.month_start" if " OVER (" in formula else ""  # month over month
        try_out(metric["name"], f"SELECT {formula} FROM {tables}{per_month}")

    fields = {name: {field["name"] for field in d["fields"]} for name, d in datasets.items()}
    for name, dataset in datasets.items():
        if unknown := set(dataset.get("primary_key", [])) - fields[name]:
            problems.append(f"{name}: primary key {sorted(unknown)} is not a field")
    for link in model.get("relationships", []):
        for side in ("from", "to"):
            if unknown := set(link[f"{side}_columns"]) - fields.get(link[side], set()):
                problems.append(f"{link['name']}: {link[side]} has no field {sorted(unknown)}")
    return problems
