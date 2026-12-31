from analyst.reply.charts import fit_chart
from analyst.rows import Row
from app.contract import Chart

ROWS: list[Row] = [
    {"country": "Canada", "device": "desktop", "revenue": 10.0},
    {"country": "Canada", "device": "mobile", "revenue": 1.0},
    {"country": "Mexico", "device": "desktop", "revenue": 5.0},
]


def test_one_device_is_not_drawn_as_the_whole_country():
    chart = Chart(type="bar", x="country", y=["revenue"])
    assert fit_chart(chart, ROWS) is None
    assert fit_chart(chart.model_copy(update={"series": "device"}), ROWS)
