"""The calculated part of the Power BI model, checked without Power BI."""

import re
from pathlib import Path

import pytest
import yaml
from report_model import COMPARED, OssieFile, report_tables
from tmdl import write_model

OSSIE = Path(__file__).parents[1] / "semantic" / "ga_analytics.ossie.yaml"
# DAX refuses these as variable names, and only says so when the model is opened in Power BI.
RESERVED = {"average", "before", "current", "day", "first", "last", "max", "min", "month", "now", "previous"}


@pytest.fixture(scope="module")
def ossie():
    return OssieFile.model_validate(yaml.safe_load(OSSIE.read_text()))


@pytest.fixture(scope="module")
def measures(ossie):
    [report] = [table for table in report_tables(ossie) if table["name"] == "Report"]
    shown_as = "formatStringDefinition"
    return {
        m["name"]: m["expression"] + m.get(shown_as, {"expression": ""})["expression"]
        for m in report["measures"]
    }


def test_every_measure_that_is_used_exists(ossie, measures):
    known = measures.keys() | {metric.name for metric in ossie.metrics}
    for name, dax in measures.items():
        without_text = re.sub(r'"[^"]*"', "", dax)
        used = set(re.findall(r"(?<![\w'\]])\[([a-z][^\]]*)\]", without_text))
        assert used <= known, name


def test_no_variable_has_a_reserved_name(measures):
    for name, dax in measures.items():
        assert not RESERVED & {variable.lower() for variable in re.findall(r"\bVAR (\w+)", dax)}, name


def test_every_comparison_has_a_verdict_in_words(measures):
    for name, basis in COMPARED.items():
        verdict = measures[f"{name} verdict"]
        assert all(word in verdict for word in ("Better", "Worse", f"Too few {basis.words}"))


def test_a_measure_is_written_as_text_that_power_bi_reads(tmp_path):
    measure = {"name": "days before", "expression": "VAR a = 1\n        RETURN a", "formatString": "#,0"}
    table = {"name": "Report", "columns": [], "partitions": [], "measures": [measure]}
    link = {"name": "a_to_b", "fromTable": "a", "fromColumn": "b key", "toTable": "b", "toColumn": "key"}
    write_model(
        tmp_path / "definition", 1702, {"tables": [table], "relationships": [link], "expressions": []}
    )
    text = (tmp_path / "definition/tables/Report.tmdl").read_text()
    assert "\tmeasure 'days before' =\n\t\t\t\tVAR a = 1\n\t\t\t\tRETURN a\n\t\tformatString: #,0\n" in text
    assert "fromColumn: a.'b key'" in (tmp_path / "definition/relationships.tmdl").read_text()


def test_a_higher_bounce_rate_is_worse(measures):
    assert "IF(change < 0, 1, -1)" in measures["bounce_rate verdict"]
    assert "IF(change > 0, 1, -1)" in measures["revenue verdict"]
