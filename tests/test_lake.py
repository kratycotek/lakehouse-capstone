"""The real pipeline from bronze to gold: our code, every dbt model and every dbt test, on a DuckLake in a folder.

Slow, because dbt starts for every table. Run it with "make test-lake".
"""

import copy
import datetime as dt
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
import yaml
from lake.visits import MONDAY, MONDAY_VISITS, SUNDAY, SUNDAY_VISITS, bronze, order

from lakehouse import control, gold, semantic, silver
from lakehouse.gold import build as gold_build
from lakehouse.silver import build as silver_build

pytestmark = pytest.mark.lake
ROOT = Path(__file__).parents[1]
LAYERS = ("bronze", "silver", "gold")


class Lake:
    """Three DuckLakes in one folder. Every connection sees what the others and dbt have written."""

    def __init__(self, folder: Path):
        self.folder: Path = folder

    def connect(self) -> duckdb.DuckDBPyConnection:
        con = duckdb.connect()
        for layer in LAYERS:
            path = f"ducklake:sqlite:{self.folder}/{layer}.sqlite"
            con.execute(f"ATTACH '{path}' AS {layer} (DATA_PATH '{self.folder}/{layer}/')")
        return con

    def load(self, day: dt.date, visits: list[dict], batch: str) -> None:
        con = self.connect()
        rows = bronze(visits, batch)
        con.execute("CREATE SCHEMA IF NOT EXISTS bronze.ga")
        con.execute("CREATE TABLE IF NOT EXISTS bronze.ga.sessions AS SELECT * FROM rows LIMIT 0")
        con.execute("DELETE FROM bronze.ga.sessions WHERE date = ?", [day])
        con.execute("INSERT INTO bronze.ga.sessions SELECT * FROM rows")
        assert rows.num_rows == len(visits)

    def rows(self, sql: str) -> list[tuple]:
        return self.connect().execute(sql).fetchall()

    def content(self) -> dict[str, list[tuple]]:
        """Everything that is published. The batch ID and the keys that count nothing stay in."""
        tables = [*(f"silver.ga.{t}" for t in silver_build.TABLES)]
        tables += [f"gold.ga.{t}" for t in (*gold_build.DIMENSIONS, *gold_build.FACTS, *gold_build.DAILY)]
        return {table: sorted(map(str, self.rows(f"SELECT * FROM {table}"))) for table in tables}


def use(patch: pytest.MonkeyPatch, lake: Lake) -> None:
    patch.setenv("LAKE_DIR", str(lake.folder))
    patch.setenv("FIRST_DAY", "2016-11-01")
    patch.setenv("LAST_DAY", "2017-02-28")
    patch.setenv("DBT_PROJECT_DIR", str(ROOT / "dbt"))
    patch.setenv("DBT_PROFILES_DIR", str(ROOT / "tests" / "lake"))
    patch.setenv("DBT_LOG_PATH", str(lake.folder / "logs"))
    for module in (silver_build, gold_build):
        patch.setattr(module, "connect", lake.connect)


@pytest.fixture(scope="module")
def lake(tmp_path_factory):
    """Both days, built once from bronze to gold."""
    lake = Lake(tmp_path_factory.mktemp("lake"))
    lake.load(SUNDAY, SUNDAY_VISITS, "batch1")
    lake.load(MONDAY, MONDAY_VISITS, "batch1")
    with pytest.MonkeyPatch.context() as patch:
        use(patch, lake)
        silver.build_silver("run1")
        gold.build_gold("run1")
        yield lake


def test_visits_orders_and_revenue(lake):
    found = lake.rows(
        "SELECT session_date, sum(visits), sum(transactions), sum(revenue_usd) FROM gold.ga.fct_sessions GROUP BY 1 ORDER BY 1"
    )
    # The visit over midnight counts on both days, like at Google.
    assert found == [(SUNDAY, 4, 2, Decimal(56)), (MONDAY, 1, 0, Decimal(0))]


def test_the_day_is_googles_and_the_time_is_utc(lake):
    found = lake.rows(
        "SELECT session_date, started_at_utc FROM silver.ga.slv_sessions WHERE visitor_id = '0014' ORDER BY 1"
    )
    assert found == [(day, dt.datetime(2016, 11, 7, 7, 30)) for day in (SUNDAY, MONDAY)]


def test_unnesting_multiplies_nothing(lake):
    counts = [lake.rows(f"SELECT count(*) FROM silver.ga.{table}")[0][0] for table in silver_build.TABLES]
    assert counts == [6, 7 + 2 + 1 + 2 + 1 + 1, 2 + 1 + 1 + 1 + 1 + 1 + 1 + 1]


def test_two_orders_with_one_id_stay_two_orders(lake):
    found = lake.rows(
        "SELECT transaction_id, order_revenue_usd FROM gold.ga.fct_transactions ORDER BY 2 DESC"
    )
    assert found == [("ORD1", Decimal(36)), ("ORD1", Decimal(26))]  # together $6 more than the visit


def test_impressions_and_reloaded_pages_are_not_sales(lake):
    found = lake.rows(
        "SELECT p.product_page, sum(product_views), sum(add_to_carts), sum(purchase_lines), sum(units_sold), sum(product_revenue_usd)::INTEGER"
        " FROM gold.ga.agg_product_daily JOIN gold.ga.dim_product p USING (product_sku) GROUP BY 1 ORDER BY 1"
    )
    assert found == [("Mug", 0, 0, 1, 2, 26), ("White Shirt", 1, 1, 1, 1, 36)]


def test_a_sale_without_a_recorded_view_is_kept_apart(lake):
    found = lake.rows(
        "SELECT product_sku, purchase_lines, purchase_lines_after_view FROM gold.ga.fct_product_events"
        " WHERE purchase_lines = 1 ORDER BY 1"
    )
    # The shirt was viewed under another SKU. Nobody opened the mug (decision 35).
    assert found == [("GGOEGAAQ010415", 1, 1), ("GGOEGDHC0740", 1, 0)]


def test_a_full_product_page_counts_as_a_view_of_the_visit(lake):
    found = lake.rows(
        "SELECT visitor_id, has_product_view, has_add_to_cart, has_checkout, has_purchase"
        " FROM gold.ga.fct_sessions WHERE session_date = DATE '2016-11-06' ORDER BY 1"
    )
    assert found == [
        ("0011", True, True, True, True),
        ("0012", True, False, False, False),
        ("0013", False, False, False, False),
        ("0014", False, False, False, False),
    ]


def test_a_visit_without_interaction_counts_nowhere(lake):
    daily = "SELECT sum(sessions), sum({}) FROM gold.ga.{} WHERE session_date = DATE '2016-11-07'"
    assert lake.rows(daily.format("bounced_sessions", "agg_daily_channel")) == [(1, 1)]
    assert lake.rows(daily.format("sessions_with_cart", "agg_funnel_daily")) == [(1, 0)]


def test_placeholders_become_unknown(lake):
    assert lake.rows("SELECT DISTINCT region, metro, city, country FROM gold.ga.dim_geography") == [
        ("Unknown", "Unknown", "Unknown", "United States")
    ]


def test_the_ossie_file_fits_the_real_tables(lake):
    assert semantic.find_problems(lake.connect(), semantic.load_model(), "gold") == []


def test_every_model_and_column_is_described(lake):
    described = {}
    for file in [*ROOT.glob("dbt/models/silver/_*.yml"), *ROOT.glob("dbt/models/gold/*/_*.yml")]:
        for model in yaml.safe_load(file.read_text())["models"]:
            described[model["name"]] = {c["name"] for c in model["columns"] if c.get("description")}
    con = lake.connect()
    tables = [("silver", name) for name in silver_build.TABLES]
    tables += [("gold", name) for name in (*gold_build.DIMENSIONS, *gold_build.FACTS, *gold_build.DAILY)]
    missing = {}
    for layer, name in tables:
        columns = {row[0] for row in con.execute(f"DESCRIBE {layer}.ga.{name}").fetchall()}
        if columns != described.get(name):
            missing[name] = sorted(columns ^ described.get(name, set()))
    assert missing == {}


def test_every_staging_model_is_described():
    described = {
        m["name"]: m for m in yaml.safe_load((ROOT / "dbt/models/staging/_staging.yml").read_text())["models"]
    }
    assert described.keys() == {file.stem for file in ROOT.glob("dbt/models/staging/*.sql")}
    for model in described.values():
        assert model["description"]
        assert all(column.get("description") for column in model["columns"]), model["name"]


def test_running_again_finds_nothing_to_do(lake):
    assert silver_build.find_days("run2") is None
    assert gold_build.find_days("run2") is None


# The tests below change the lake, each on its own copy.


@pytest.fixture
def copied(lake, tmp_path, monkeypatch):
    """A fresh lake with the same data. DuckLake stores full paths, so the files can't just be copied."""
    fresh = Lake(tmp_path)
    fresh.load(SUNDAY, SUNDAY_VISITS, "batch1")
    fresh.load(MONDAY, MONDAY_VISITS, "batch1")
    use(monkeypatch, fresh)
    silver.build_silver("run1")
    return fresh


def test_reloading_the_same_day_changes_no_number(copied):
    gold.build_gold("run1")
    before = copied.content()
    ((version,),) = copied.rows("SELECT max(snapshot_id) FROM ducklake_snapshots('gold')")
    copied.load(SUNDAY, SUNDAY_VISITS, "batch2")
    silver.build_silver("run2")
    gold.build_gold("run2")
    after = copied.content()
    assert {name: str(rows).replace("batch2", "batch1") for name, rows in after.items()} == {
        name: str(rows) for name, rows in before.items()
    }
    # A corrected day replaces only itself.
    corrected = copy.deepcopy(SUNDAY_VISITS)[:-1]
    copied.load(SUNDAY, corrected, "batch3")
    silver.build_silver("run3")
    gold.build_gold("run3")
    counts = dict(copied.rows("SELECT session_date, count(*) FROM gold.ga.fct_sessions GROUP BY 1"))
    assert counts == {SUNDAY: 3, MONDAY: 2}
    # Going back takes every table, and the next run knows that Sunday must be built again.
    gold.restore(version)
    assert {t: r for t, r in copied.content().items() if t.startswith("gold")} == {
        t: r for t, r in before.items() if t.startswith("gold")
    }
    plan = gold_build.find_days("run4")
    assert plan is not None and list(plan["versions"]) == [str(SUNDAY)]


def test_only_the_known_wrong_orders_may_differ_from_their_lines(copied):
    day = dt.date(2017, 2, 23)
    copied.load(day, [order(day, "ORD201702232140", 36.98, on_the_line=34.98)], "batch1")
    silver.build_silver("run2")
    gold.build_gold("run2")
    copied.load(day, [order(day, "ORD201702232140", 36.98, on_the_line=30)], "batch2")
    silver.build_silver("run3")
    with pytest.raises(RuntimeError, match="product_lines_match_order"):
        gold.build_gold("run3")


def test_bronze_that_changes_during_a_build_is_not_mixed_in(copied):
    copied.load(SUNDAY, SUNDAY_VISITS, "batch2")
    plan = silver_build.find_days("run2")
    silver_build.build_table(plan, "slv_sessions")
    copied.load(SUNDAY, SUNDAY_VISITS, "batch3")
    for table in ("slv_hits", "slv_hit_products"):
        silver_build.build_table(plan, table)
    with pytest.raises(RuntimeError, match="planned bronze loads"):
        silver_build.publish_days(plan, all_tables_passed=True)
    assert copied.rows("SELECT DISTINCT bronze_batch_id FROM silver.ga.slv_sessions") == [("batch1",)]


def test_an_old_run_can_not_publish_the_tables_of_a_newer_one(copied):
    copied.load(SUNDAY, SUNDAY_VISITS, "batch2")
    old = silver_build.find_days("run2")
    silver.build_silver("run2")
    copied.load(MONDAY, MONDAY_VISITS, "batch2")
    silver.build_silver("run3")
    before = copied.rows("SELECT * FROM silver.ga.slv_sessions ORDER BY ALL")
    with pytest.raises(RuntimeError, match="run2 did not build"):
        silver_build.publish_days(old, all_tables_passed=True)
    assert copied.rows("SELECT * FROM silver.ga.slv_sessions ORDER BY ALL") == before
    assert control.last_published(copied.connect(), "silver")[MONDAY][0] == "batch2"


def test_another_period_shows_only_its_own_days_in_every_table(copied, monkeypatch):
    gold.build_gold("run1")
    monkeypatch.setenv("FIRST_DAY", str(MONDAY))
    silver.build_silver("run2")
    gold.build_gold("run2")
    for layer, tables in (("silver", silver_build.TABLES), ("gold", (*gold_build.FACTS, *gold_build.DAILY))):
        for table in tables:
            days = {day for (day,) in copied.rows(f"SELECT DISTINCT session_date FROM {layer}.ga.{table}")}
            assert days <= {MONDAY}, table
    visitors = copied.rows("SELECT visitor_id FROM gold.ga.dim_visitor ORDER BY 1")
    assert visitors == [("0014",), ("0015",)]  # nobody who came only on Sunday
    assert copied.rows("SELECT count(DISTINCT date) FROM bronze.ga.sessions") == [(2,)]
