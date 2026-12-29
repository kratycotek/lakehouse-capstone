"""Build the Power BI model from the Ossie file. Run it with "make powerbi" after every change to that file.

It replaces the model completely, so never change measures or relationships in Power BI itself. The report pages are
in a separate folder that this script creates once and then leaves alone.
"""

import json
import warnings
from pathlib import Path

from ossie_microsoft import convert_ossie_to_semantic_model

ROOT = Path(__file__).parents[1]
OSSIE = ROOT / "semantic" / "ga_analytics.ossie.yaml"
PROJECT = ROOT / "powerbi"
NAME = "ga_analytics"

SERVER, DATABASE, SCHEMA = "localhost:5432", "serving", "serving"  # as seen from Windows
DATE_TABLE = "dim_date"


def convert() -> dict:
    """Return the converted model. Fail if the converter couldn't translate a metric or field."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # what matters is checked below
        model = convert_ossie_to_semantic_model(OSSIE.read_text())
    for table in model["model"]["tables"]:
        for item in table.get("measures", []) + table["columns"]:
            if item.get("expression") == "BLANK()":
                raise SystemExit(
                    f"{table['name']}.{item['name']} needs its own DAX expression in the Ossie file"
                )
    return model


def adapt(model: dict) -> dict:
    """Read from our PostgreSQL instead of Microsoft's cloud, and mark the calendar."""
    model["model"].pop("expressions", None)  # the connection to Microsoft's cloud
    # Without this, Power BI adds a hidden calendar for every date column. We have dim_date.
    model["model"]["annotations"] = [{"name": "__PBI_TimeIntelligenceEnabled", "value": "0"}]
    for table in model["model"]["tables"]:
        query = [
            "let",
            f'    Source = PostgreSQL.Database("{SERVER}", "{DATABASE}"),',
            f'    Data = Source{{[Schema="{SCHEMA}", Item="{table["name"]}"]}}[Data]',
            "in",
            "    Data",
        ]
        table["partitions"] = [
            {"name": table["name"], "mode": "import", "source": {"type": "m", "expression": query}}
        ]
        if table["name"] == DATE_TABLE:
            table["dataCategory"] = "Time"
    return model


def write(model: dict) -> None:
    model_folder, report_folder = PROJECT / f"{NAME}.SemanticModel", PROJECT / f"{NAME}.Report"
    write_json(model_folder / "model.bim", model)
    write_json(model_folder / "definition.pbism", {"version": "1.0", "settings": {}})
    if report_folder.exists():
        return
    link = {"byPath": {"path": f"../{model_folder.name}"}}
    write_json(report_folder / "definition.pbir", {"version": "1.0", "datasetReference": link})
    page = {"name": "page1", "displayName": "Page 1", "displayOption": 1, "width": 1280, "height": 720}
    page |= {"config": "{}", "filters": "[]", "visualContainers": []}
    write_json(report_folder / "report.json", {"config": "{}", "layoutOptimization": 0, "sections": [page]})
    artifacts = [{"report": {"path": report_folder.name}}]
    write_json(PROJECT / f"{NAME}.pbip", {"version": "1.0", "artifacts": artifacts, "settings": {}})


def write_json(path: Path, content: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, indent=2) + "\n")


if __name__ == "__main__":
    write(adapt(convert()))
    print(f"Written to {PROJECT}")
