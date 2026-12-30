import pytest

from analyst.guard.numbers import unsupported_numbers
from analyst.rows import Row

ROWS: list[Row] = [
    {
        "channel": "Referral",
        "revenue": 223509.44,
        "conversion_rate_pct": 4.92,
        "change_pct": -3.5,
        "orders": 1761,
    }
]


@pytest.mark.parametrize(
    ("answer", "missing"),
    [
        ("Referral earned $223,509.44 from 1 Nov 2016 to 28 Feb 2017.", []),
        ("It converted 4.9% and fell by 3.5%.", []),
        ("Referral earned $223,510, with 1,761 orders.", ["223,510"]),
        ("That is 57% of the total.", ["57"]),
        ("Covers 2016-11-01 to 2017-02-28.", []),
        ("You asked about more than 250 pageviews.", []),
    ],
)
def test_finds_numbers_that_no_query_returned(answer: str, missing: list[str]):
    assert unsupported_numbers(answer, ROWS, given=["250"]) == missing
