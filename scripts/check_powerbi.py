"""Compare every metric in Power BI's own engine with its SQL, before a release. Writes docs/evidence-powerbi.md.

Open the project in Power BI Desktop, refresh it, and run "make check-powerbi" in WSL. It only reads.
"""

import base64
import csv
import datetime as dt
import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import duckdb
import yaml

ROOT = Path(__file__).parents[1]
OSSIE = ROOT / "semantic" / "ga_analytics.ossie.yaml"
REPORT = ROOT / "docs" / "evidence-powerbi.md"
DEVICE, MONTH = "dim_device.device_category", "dim_date.month_start"
CLOSE = 0.0005  # Power BI keeps money with four decimals
QUERY = Path(__file__).with_suffix(".ps1")


class Metric(NamedTuple):
    name: str
    sql: str

    @property
    def fact(self) -> str:
        return "agg_product_daily" if "agg_product_daily" in self.sql else "fct_sessions"


Key = tuple[str, str]
Values = dict[tuple[str, Key], float | None]


def read_metrics() -> list[Metric]:
    metrics: list[dict[str, dict[str, str]]] = yaml.safe_load(OSSIE.read_text())["metrics"]
    return [Metric(str(metric["name"]), metric["expression"]["sql"]) for metric in metrics]


def from_power_bi(metrics: list[Metric]) -> Values:
    columns = ", ".join(f'"{metric.name}", [{metric.name}]' for metric in metrics)
    groups = "CROSSJOIN(VALUES(dim_date[month_start]), VALUES(dim_device[device_category]))"
    dax = f"EVALUATE ADDCOLUMNS({groups}, {columns})"
    # Windows doesn't run script files from a WSL folder, so PowerShell gets the text itself.
    script = base64.b64encode(QUERY.read_text().encode("utf-16-le")).decode()
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-EncodedCommand", script],
        input=dax,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise SystemExit(f"Power BI didn't answer: {done.stderr.strip() or done.stdout.strip()}")
    rows = list(csv.reader(done.stdout.splitlines(), delimiter="\t"))
    found: Values = {}
    for month, device, *values in rows:
        for metric, value in zip(metrics, values, strict=True):
            found[metric.name, (month, device)] = float(value) if value else None
    return found


def from_sql(metrics: list[Metric]) -> Values:
    con = duckdb.connect()
    con.load_extension("postgres")
    password = os.environ["SERVING_DB_PASSWORD"].replace("'", "''")
    con.execute(f"CREATE SECRET (TYPE postgres, HOST 'localhost', USER 'serving', PASSWORD '{password}')")
    con.execute("ATTACH 'dbname=serving' AS pg (TYPE postgres, READ_ONLY)")
    con.execute("USE pg.serving")
    found: Values = {}
    for metric in metrics:
        # The window of a month-over-month metric must stay within one device.
        sql = metric.sql.replace("OVER (", f"OVER (PARTITION BY {DEVICE} ")
        rows = con.execute(f"""
            SELECT strftime({MONTH}, '%Y-%m-%d'), {DEVICE}, {sql} FROM {metric.fact}
            JOIN dim_date ON dim_date.date_day = {metric.fact}.session_date
            JOIN dim_device ON dim_device.device_key = {metric.fact}.device_key
            GROUP BY {MONTH}, {DEVICE}""").fetchall()
        for month, device, value in rows:
            found[metric.name, (month, device)] = None if value is None else float(value)
    return found


def differences(sql: Values, power_bi: Values) -> list[str]:
    """Only where there are visits. Power BI also knows the empty months of the calendar."""
    wrong: list[str] = []
    for key, expected in sql.items():
        shown = power_bi.get(key)
        same = shown is expected or (
            shown is not None and expected is not None and abs(shown - expected) <= CLOSE
        )
        if not same:
            name, (month, device) = key
            wrong.append(f"{name}, {month}, {device}: SQL {expected}, Power BI {shown}")
    return wrong


def main() -> int:
    metrics = read_metrics()
    sql = from_sql(metrics)
    wrong = differences(sql, from_power_bi(metrics))
    result = "All equal." if not wrong else f"{len(wrong)} differ."
    lines = [
        "# Power BI against SQL",
        "",
        f"Made by `make check-powerbi` on {dt.date.today():%-d %B %Y}, in Power BI's own engine.",
        "",
        f"{len(metrics)} metrics, per month and device: {len(sql):,} values. {result}",
        "",
        "| Revenue, desktop | Month before | Change | Change in % |",
        "|---|---|---|---|",
    ]
    for month in sorted({month for _, (month, _) in sql}):
        shown = [
            sql[f"revenue{kind}", (month, "desktop")]
            for kind in ("", "_previous_month", "_mom_change", "_mom_pct")
        ]
        cells = [f"{value:,.2f}" if value is not None else "" for value in shown[:3]]
        percent = f"{shown[3]:.1%}" if shown[3] is not None else ""
        lines.append(f"| {month[:7]}: {' | '.join([*cells, percent])} |")
    REPORT.write_text("\n".join([*lines, *(f"\n- {line}" for line in wrong)]) + "\n")
    print("\n".join([result, *wrong[:20]]))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
