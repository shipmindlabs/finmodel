"""A whole model as plain data: statement, carried balances, rollups and checks."""

import json
from decimal import Decimal

import pytest

from finmodel import (
    Carry,
    CheckError,
    Model,
    Rollup,
    SpecError,
    Timeline,
    dump_model,
    load_model,
    load_statement,
)

SPEC = {
    "statement": {
        "id": "cash_flow",
        "label": "Cash flow",
        "rounding": {"digits": 2},
        "children": [
            {"kind": "input", "id": "opening_cash", "label": "Opening cash"},
            {"kind": "input", "id": "receipts", "label": "Receipts", "unit": "USD"},
            {"kind": "input", "id": "payments", "label": "Payments", "unit": "USD"},
            {"kind": "input", "id": "headcount", "label": "Headcount"},
            {
                "kind": "computed",
                "id": "net_cash_flow",
                "label": "Net cash flow",
                "formula": "receipts - payments",
            },
            {
                "kind": "computed",
                "id": "closing_cash",
                "label": "Closing cash",
                "formula": "opening_cash + net_cash_flow",
            },
        ],
    },
    "carries": [
        {
            "opening": "opening_cash",
            "closing": "closing_cash",
            "movement": "net_cash_flow",
        }
    ],
    "rollups": {"headcount": "last"},
    "checks": [
        {
            "id": "cash_reconciles",
            "label": "Cash reconciles",
            "left": "closing_cash",
            "right": "opening_cash + receipts - payments",
            "tolerance": "0.01",
        }
    ],
}


def spec() -> dict:
    return json.loads(json.dumps(SPEC))


def monthly(timeline: Timeline) -> dict:
    return {
        month.id: {
            "receipts": Decimal(100 * number),
            "payments": Decimal("40"),
            "headcount": Decimal(number),
        }
        for number, month in enumerate(timeline.months, start=1)
    }


def computed(model: Model):
    timeline = Timeline(2026)
    return timeline, model.run(
        timeline, monthly(timeline), opening={"opening_cash": Decimal("500")}
    )


def test_a_model_loads_the_statement_and_everything_around_it():
    model = load_model(spec())
    assert model.statement.id == "cash_flow"
    assert model.carries == (
        Carry(opening="opening_cash", closing="closing_cash", movement="net_cash_flow"),
    )
    assert model.rollups == {"headcount": Rollup.LAST}
    assert [check.id for check in model.checks] == ["cash_reconciles"]
    assert model.checks[0].tolerance == Decimal("0.01")


def test_the_rollups_the_model_states_are_the_ones_it_runs_with():
    model = load_model(spec())
    assert model.periodic.rollup_of("headcount") is Rollup.LAST
    assert model.periodic.rollup_of("receipts") is Rollup.SUM
    assert model.periodic.rollup_of("opening_cash") is Rollup.FIRST


def test_a_model_runs_a_year_and_verifies_every_period():
    model = load_model(spec())
    timeline, results = computed(model)
    assert results.amount("2026-01", "closing_cash") == Decimal("560.00")
    assert results.amount(timeline.full_year, "headcount") == Decimal("12.00")
    checked = model.verify(results)
    assert len(checked) == len(timeline.periods)
    assert all(result.ok for items in checked.values() for result in items)


def test_a_period_that_stops_reconciling_is_named():
    data = spec()
    data["checks"][0]["left"] = "closing_cash + 1"
    model = load_model(data)
    _, results = computed(model)
    with pytest.raises(CheckError) as error:
        model.verify(results)
    assert error.value.where == "2026-01"
    assert error.value.result.difference == Decimal("1.00")


def test_a_model_round_trips_through_plain_data():
    model = load_model(spec())
    assert dump_model(model) == SPEC
    assert load_model(dump_model(model)) == model


def test_a_model_may_state_nothing_but_its_statement():
    model = load_model({"statement": spec()["statement"]})
    assert (model.carries, model.rollups, model.checks) == ((), {}, ())
    assert dump_model(model) == {"statement": SPEC["statement"]}


def test_rollups_are_the_same_stated_as_text_or_as_the_enum():
    statement = load_statement(spec()["statement"])
    assert Model(statement, rollups={"headcount": "last"}) == Model(
        statement, rollups={"headcount": Rollup.LAST}
    )


def test_a_model_must_state_its_statement():
    with pytest.raises(SpecError, match="must state its statement"):
        load_model({"carries": []})
    with pytest.raises(SpecError, match="a model must be a mapping, got list"):
        load_model([])


def test_a_key_the_format_does_not_name_is_refused():
    with pytest.raises(SpecError, match="unknown keys in model: 'periods'"):
        load_model({**spec(), "periods": 2026})
    with pytest.raises(SpecError, match="unknown keys in carry 0: 'balance'"):
        load_model({**spec(), "carries": [{"opening": "a", "balance": "b"}]})
    with pytest.raises(SpecError, match="unknown keys in check 'c': 'both'"):
        load_model({**spec(), "checks": [{"id": "c", "both": "x"}]})


def test_the_parts_of_a_model_must_be_lists_and_mappings():
    with pytest.raises(SpecError, match="carries of a model must be a list"):
        load_model({**spec(), "carries": {"opening": "opening_cash"}})
    with pytest.raises(SpecError, match="checks of a model must be a list"):
        load_model({**spec(), "checks": "none"})
    with pytest.raises(SpecError, match="rollups of a model must be a mapping"):
        load_model({**spec(), "rollups": []})
    with pytest.raises(SpecError, match="carry 0 must be a mapping, got str"):
        load_model({**spec(), "carries": ["opening_cash"]})
    with pytest.raises(SpecError, match="check 0 must be a mapping, got int"):
        load_model({**spec(), "checks": [1]})


def test_a_carry_a_rollup_and_a_check_are_read_against_the_statement():
    with pytest.raises(SpecError, match="unknown line 'reserve'"):
        load_model(
            {**spec(), "carries": [{"opening": "reserve", "closing": "closing_cash"}]}
        )
    with pytest.raises(SpecError, match="unknown rollup 'average' for line 'headcount'"):
        load_model({**spec(), "rollups": {"headcount": "average"}})
    with pytest.raises(SpecError, match="unknown line 'goodwill'"):
        load_model(
            {
                **spec(),
                "checks": [
                    {
                        "id": "c",
                        "label": "C",
                        "left": "goodwill",
                        "right": "closing_cash",
                    }
                ],
            }
        )


def test_a_tolerance_is_read_as_an_exact_amount():
    data = spec()
    data["checks"][0]["tolerance"] = 0.5
    assert load_model(data).checks[0].tolerance == Decimal("0.5")
    data["checks"][0]["tolerance"] = "half"
    with pytest.raises(SpecError, match="tolerance of check 'cash_reconciles' is not"):
        load_model(data)
    data["checks"][0]["tolerance"] = [1]
    with pytest.raises(SpecError, match="tolerance of check 'cash_reconciles' must be"):
        load_model(data)


def test_a_text_field_of_a_carry_must_be_text():
    with pytest.raises(SpecError, match="carry 0 must have a string 'closing'"):
        load_model({**spec(), "carries": [{"opening": "opening_cash"}]})
    with pytest.raises(SpecError, match="movement of carry 0 must be a string"):
        load_model(
            {
                **spec(),
                "carries": [
                    {
                        "opening": "opening_cash",
                        "closing": "closing_cash",
                        "movement": 1,
                    }
                ],
            }
        )
