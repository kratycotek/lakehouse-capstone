"""Every metric has an SQL and a DAX formula in the Ossie file. Both must give the same number.

There is no DAX engine outside Power BI, so the Ossie converter translates the DAX back to SQL. It refuses a formula that
it can't translate exactly. Then both versions run on the same rows.
"""

import itertools

import duckdb
import pytest
import yaml
from build_powerbi import OSSIE, convert
from ossie_microsoft import convert_semantic_model_to_ossie

FLAGS = ("has_product_view", "has_add_to_cart", "has_checkout", "has_purchase", "is_bounce")
METRICS = {m["name"]: m["expression"]["sql"] for m in yaml.safe_load(OSSIE.read_text())["metrics"]}


def without_annotations(part):
    """The converter can store the original SQL in an annotation. Reading that back would prove nothing."""
    if isinstance(part, dict):
        return {key: without_annotations(value) for key, value in part.items() if key != "annotations"}
    return [without_annotations(item) for item in part] if isinstance(part, list) else part


@pytest.fixture(scope="module")
def translated():
    """The DAX of every metric as SQL. The converter lists a metric in its table, or in the model as a whole."""
    model = yaml.safe_load(
        convert_semantic_model_to_ossie(without_annotations(convert()), translate_dax=True)
    )
    metrics = [*model.get("metrics", []), *(m for d in model["datasets"] for m in d.get("metrics", []))]
    return {metric["name"]: metric["expression"].get("sql") for metric in metrics}


@pytest.fixture(scope="module")
def con():
    """One visit per combination of flags. Its weight is a power of two, so every other selection has another sum."""
    con = duckdb.connect()
    columns = ", ".join(f"{flag} BOOLEAN" for flag in FLAGS)
    con.execute(
        f"CREATE TABLE fct_sessions (part VARCHAR, visitor_id VARCHAR, visits BIGINT, transactions BIGINT, "
        f"revenue_usd DECIMAL(18, 2), {columns})"
    )
    for number, flags in enumerate(itertools.product((True, False), repeat=len(FLAGS))):
        orders = 1 + number % 3 if flags[FLAGS.index("has_purchase")] else 0
        # "no carts" checks a rate whose denominator is zero, "no flags" a count of nothing
        parts = {
            "all": True,
            "no carts": not flags[FLAGS.index("has_add_to_cart")],
            "no flags": not any(flags),
        }
        for part, belongs in parts.items():
            if belongs:
                row = [part, f"visitor {number // 2}", 2**number, orders, orders * 10.25, *flags]
                con.execute(f"INSERT INTO fct_sessions VALUES ({', '.join('?' * len(row))})", row)
    con.execute("""
        CREATE TABLE agg_product_daily AS SELECT * FROM (VALUES
            ('all', 100, 7, 3, 5, 61.5), ('all', 11, 2, 1, 1, 9.99), ('no views', 0, 0, 2, 4, 20.0)
        ) AS t (part, product_views, add_to_carts, purchase_lines, units_sold, product_revenue_usd)""")
    return con


@pytest.mark.parametrize("name", METRICS)
def test_sql_and_dax_give_the_same_number(name, con, translated):
    dax_as_sql = translated[name]
    assert dax_as_sql, f"The converter can't translate the DAX of {name} exactly, so it can't be compared"
    table = "agg_product_daily" if "agg_product_daily" in METRICS[name] else "fct_sessions"
    rows = con.execute(
        f"SELECT part, {METRICS[name]}, {dax_as_sql} FROM {table} GROUP BY part ORDER BY part"
    ).fetchall()
    assert len(rows) >= 2
    for part, from_sql, from_dax in rows:
        if from_sql is None or from_dax is None:  # a blank isn't a zero
            assert from_sql is from_dax, part
        else:
            assert float(from_sql) == pytest.approx(float(from_dax), rel=1e-12), part
