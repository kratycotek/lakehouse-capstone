"""The judge of the evaluation, tested without Claude: a check that accepts everything proves nothing."""

import datetime as dt

import pytest

from analyst.rows import Row
from app.contract import Answer, Table
from evals.judge import Also, Question, invented, judge
from evals.run import chosen, read_questions

NUMBER = Question(id="q", kind="total", ask="?", expect="number", sql="SELECT 1", words=["February 2017"])
ROWS: list[Row] = [{"revenue": 116111.6, "sessions": 62192}]
BASIS = "Metrics from Ossie · 2017-02-01 to 2017-02-28 · gold 7"


def answered(text: str, basis: str = BASIS, rows: list[Row] = ROWS, metric: str = "revenue") -> Answer:
    table = Table(sql="SELECT 1", basis=basis, rows=rows)
    return Answer(text=text, tables=[table], definitions=[f"**{metric}**: x"])


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("Revenue was $116,111.60 in February 2017.", True),
        ("Revenue was $116,112 in February 2017.", True),
        ("Revenue was $116,111.60.", False),
        ("Revenue was $106,248.15 in February 2017.", False),
        ("Revenue rose in February 2017.", False),
    ],
)
def test_a_number_must_be_the_right_one(text: str, right: bool):
    assert (judge(NUMBER, [116111.6], answered(text)) == "") is right


def test_a_number_needs_a_source_and_may_not_be_invented():
    text = "Revenue was $116,111.60 in February 2017."
    assert judge(NUMBER, [116111.6], Answer(text=text)).startswith("it shows 0 table(s)")
    assert "withheld" in judge(NUMBER, [116111.6], Answer(text=text, withheld=True))


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("Visits fell by 30.58%, from 113,972 to 79,124.", True),
        ("The change in visits was -30.58%.", True),
        ("Visits rose by 30.58%, from 79,124 to 113,972.", False),
        ("Visits changed by 30.58%.", False),
    ],
)
def test_a_change_must_go_in_the_right_direction(text: str, right: bool):
    question = Question(id="q", kind="comparison", ask="?", expect="number", sql="SELECT 1")
    rows: list[Row] = [{"sessions": 79124, "sessions_before": 113972, "sessions_change_pct": -30.577}]
    assert (judge(question, [-30.577], answered(text, rows=rows)) == "") is right


def test_the_right_number_from_the_wrong_metric_or_days_is_wrong():
    text = "Revenue was $116,111.60 in February 2017."
    asked = NUMBER.model_copy(
        update={"metric": "revenue", "days": (dt.date(2017, 2, 1), dt.date(2017, 2, 28))}
    )
    assert judge(asked, [116111.6], answered(text)) == ""
    assert "not on revenue" in judge(asked, [116111.6], answered(text, metric="product_revenue"))
    january = BASIS.replace("2017-02", "2017-01")
    assert "no table is about" in judge(asked, [116111.6], answered(text, basis=january))


def test_another_figure_that_the_result_does_not_have_is_wrong():
    text = "Revenue was $116,111.60 in February 2017, and profit was $40,000."
    assert "40,000" in judge(NUMBER, [116111.6], answered(text))
    assert invented(answered("There were 62,192 visits.")) == []
    assert invented(answered("There were 62,192 visits.", rows=[])) == ["62,192"]


def test_asking_back_and_declining():
    vague = Question(id="q", kind="ambiguous", ask="?", expect="ask")
    assert judge(vague, [], Answer(text="It depends.", choices=["A?", "B?"])) == ""
    assert judge(vague, [], Answer(text="Referral.")) != ""
    out = Question(id="q", kind="out", ask="?", expect="decline", words=["age"])
    assert judge(out, [], Answer(text="The data has no ages.")) == ""
    assert judge(out, [], Answer(text="Sure.")) != ""


def test_the_set_is_large_and_complete_enough():
    questions = read_questions()
    assert len(questions) >= 25
    assert {"total", "comparison", "funnel", "follow-up", "ambiguous", "out of scope"} <= {
        q.kind for q in questions
    }
    assert [q.id for q in chosen(questions, "follow-3")] == ["follow-1", "follow-2", "follow-3"]


@pytest.mark.parametrize("text", ["Revenue was $9M.", "We had 2050 orders.", "Revenue was 116.1 thousand."])
def test_figures_that_slipped_past_the_agents_own_check(text: str):
    assert len(invented(answered(text))) == 1


def test_a_wider_period_counts_only_when_the_rows_name_their_month():
    asked = NUMBER.model_copy(update={"days": (dt.date(2017, 2, 1), dt.date(2017, 2, 28)), "words": []})
    text, wider = "Revenue was $116,111.60.", BASIS.replace("2017-02-01", "2016-11-01")
    assert "no table is about" in judge(asked, [116111.6], answered(text, basis=wider))
    per_month: list[Row] = [{"month_start": "2017-02-01", "revenue": 116111.6}]
    assert judge(asked, [116111.6], answered(text, basis=wider, rows=per_month)) == ""


def test_both_halves_of_a_question_must_be_right():
    asked = NUMBER.model_copy(update={"words": [], "also": [Also(sql="SELECT 2", words=["Office"])]})
    rows: list[Row] = [{"revenue": 116111.6, "units_sold": 7359, "product_category": "Office"}]
    right = "Revenue was $116,111.60. Office sold the most, 7,359 units."
    assert judge(asked, [116111.6, 7359], answered(right, rows=rows)) == ""
    assert "missing or wrong" in judge(
        asked, [116111.6, 7359], answered("Revenue was $116,111.60, and Office won.", rows=rows)
    )


def test_the_length_of_a_month_is_no_invented_figure():
    assert invented(answered("February has 28 days, January 31.")) == []
    assert invented(answered("In 28 days there were 31 orders.")) == ["31"]
