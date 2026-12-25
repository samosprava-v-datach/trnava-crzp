from datetime import date
from decimal import Decimal

import pytest

from trnava.format import change, short_money
from trnava.overview import hundred, months, overview, treemap
from trnava.topics import OTHER, classify


@pytest.mark.parametrize(
    "subject, ico, topic",
    [
        ("údržba zelene 5/2015", "1", "zelen"),
        ("El.energie 11/2026", "1", "energie"),
        ("prevádzka a údržba VO", "1", "energie"),  # public lighting
        ("Manuál reklamy vo verejnom záujme", "1", "kultura"),
        ("zimná údržba", "1", "cesty"),
        ("modernizácia park. automatov", "1", "cesty"),  # parking, not a park
        ("čistenie komunikácií", "1", "odpad"),
        ("stavebné práce ZŠ Gorkého", "1", "skoly"),
        ("Obnova národnej kultúrnej pamiatky", "1", "stavby"),
        ("služby 7/2023", "31449697", "odpad"),  # the supplier decides
        ("údržba zelene", "31449697", "zelen"),  # the subject is stronger than the supplier
        ("služby", "1", "ostatne"),
        (None, "1", "ostatne"),
    ],
)
def test_topic_of_an_invoice(subject, ico, topic):
    assert classify(subject, {ico}).id == topic


def test_euros_out_of_a_hundred_always_add_up():
    assert hundred([Decimal(1)] * 3) == [34, 33, 33]
    assert sum(hundred([Decimal(n) for n in (997, 1, 1, 1, 7, 13)])) == 100
    assert hundred([]) == [] and hundred([Decimal(0)]) == [0]


def test_treemap_areas_match_the_values_and_stay_inside():
    values = [50.0, 20.0, 15.0, 10.0, 4.9, 0.1]
    boxes = treemap(values, 1120, 470)
    for value, box in zip(values, boxes, strict=True):
        assert box["w"] * box["h"] / 100 == pytest.approx(value, abs=0.2)
        assert box["x"] + box["w"] <= 100.05 and box["y"] + box["h"] <= 100.05
    assert treemap([], 1120, 470) == []


def invoice(day, amount, subject="odvoz odpadu"):
    return {"date": day, "amount": Decimal(amount), "topic": classify(subject, set())}


def test_running_year_is_compared_with_the_same_days_only():
    years = {2025: [invoice(date(2025, 3, 1), 100), invoice(date(2025, 11, 1), 900)], 2026: [invoice(date(2026, 3, 1), 150)]}
    assert overview(years, 2026, newest=2026)["change"] == 50
    assert overview(years, 2026, newest=2027)["change"] == -850


def test_first_year_of_the_data_is_not_compared():
    years = {2011: [invoice(date(2011, 9, 1), 100)], 2012: [invoice(date(2012, 9, 1), 100)]}
    assert overview(years, 2012, newest=2026)["change"] is None
    assert months(years, 2012)[8]["before"] is None


def test_topic_with_only_credit_notes_is_listed_but_has_no_piece():
    found = overview({2026: [invoice(date(2026, 1, 1), 100), invoice(date(2026, 1, 2), -20, "el.energia")]}, 2026, 2026)
    assert [row["topic"].id for row in found["pieces"]] == ["odpad"] and found["pieces"][0]["euros"] == 100
    assert [row["topic"].id for row in found["topics"]] == ["odpad", "energie"]


def test_unsorted_topic_is_last_in_the_table():
    found = overview({2026: [invoice(date(2026, 1, 1), 100), invoice(date(2026, 1, 2), 500, "služby")]}, 2026, 2026)
    assert found["topics"][-1]["topic"] is OTHER


def test_short_amounts():
    assert short_money(Decimal("27888676.31")) == "27,9\u00a0mil.\u00a0€"
    assert short_money(Decimal("999600")) == "1,0\u00a0mil.\u00a0€" and short_money(Decimal("363600")) == "364\u00a0tis.\u00a0€"
    assert change(Decimal("-1500")) == "−2\u00a0tis.\u00a0€" and change(Decimal(12)) == "+12\u00a0€"
