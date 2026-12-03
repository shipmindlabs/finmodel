"""A spec as plain data: what loads, what dumps, and what is refused."""

import json
from decimal import ROUND_DOWN, Decimal

import pytest

from finmodel import (
    CircularReferenceError,
    Line,
    Rounding,
    SpecError,
    Statement,
    dump_statement,
    load_statement,
)
from finmodel.loader import MAX_NESTING

SPEC = {
    "id": "pnl",
    "label": "Profit and loss",
    "rounding": {"digits": 2},
    "children": [
        {
            "kind": "block",
            "id": "revenue",
            "label": "Revenue",
            "children": [
                {
                    "kind": "input",
                    "id": "subscriptions",
                    "label": "Subscriptions",
                    "unit": "USD",
                },
                {"kind": "input", "id": "services", "label": "Services"},
                {
                    "kind": "computed",
                    "id": "total_revenue",
                    "label": "Total revenue",
                    "formula": "subscriptions + services",
                },
            ],
        },
        {"kind": "input", "id": "cogs", "label": "Cost of revenue", "unit": "USD"},
        {
            "kind": "computed",
            "id": "gross_profit",
            "label": "Gross profit",
            "formula": "total_revenue - cogs",
        },
        {
            "kind": "computed",
            "id": "gross_margin",
            "label": "Gross margin",
            "formula": "gross_profit / total_revenue",
            "rounding": {"digits": 4},
        },
    ],
}


def spec(**changes) -> dict:
    """A fresh copy of the spec above, with the keys given replaced."""
    return {**json.loads(json.dumps(SPEC)), **changes}


def nested(levels: int) -> dict:
    node = {"kind": "input", "id": "a", "label": "A"}
    for level in reversed(range(levels)):
        node = {
            "kind": "block",
            "id": f"b{level}",
            "label": f"B{level}",
            "children": [node],
        }
    return {"id": "deep", "label": "Deep", "children": [node]}


def test_a_loaded_spec_is_the_statement_it_describes():
    statement = load_statement(SPEC)
    assert isinstance(statement, Statement)
    assert [node.id for node, _ in statement.walk()] == [
        "revenue",
        "subscriptions",
        "services",
        "total_revenue",
        "cogs",
        "gross_profit",
        "gross_margin",
    ]
    assert statement.evaluation_order == (
        "total_revenue",
        "gross_profit",
        "gross_margin",
    )
    assert statement.line("subscriptions").unit == "USD"
    assert statement.line("services").unit is None
    assert statement.rounding_of("cogs") == Rounding(2)
    assert statement.rounding_of("gross_margin") == Rounding(4)


def test_a_loaded_spec_computes_like_any_other():
    amounts = load_statement(SPEC).evaluate(
        {
            "subscriptions": Decimal(800),
            "services": Decimal(200),
            "cogs": Decimal(200),
        }
    )
    assert amounts["total_revenue"] == Decimal("1000.00")
    assert amounts["gross_profit"] == Decimal("800.00")
    assert amounts["gross_margin"] == Decimal("0.8000")


def test_data_that_was_loaded_dumps_back_unchanged():
    assert dump_statement(load_statement(SPEC)) == SPEC


def test_a_statement_round_trips_through_json(pnl_statement, balance_sheet_statement):
    for statement in (pnl_statement, balance_sheet_statement):
        data = json.loads(json.dumps(dump_statement(statement)))
        assert load_statement(data) == statement


def test_a_rounding_mode_is_stated_by_name():
    statement = load_statement(spec(rounding={"digits": 0, "mode": "ROUND_DOWN"}))
    assert statement.rounding == Rounding(0, ROUND_DOWN)
    assert dump_statement(statement)["rounding"] == {"digits": 0, "mode": "ROUND_DOWN"}


def test_an_unknown_rounding_mode_is_refused():
    with pytest.raises(SpecError, match="rounding of statement 'pnl' is invalid"):
        load_statement(spec(rounding={"digits": 2, "mode": "ROUND_SOMEHOW"}))


def test_rounding_must_state_integer_digits():
    for digits in ("2", 2.0, None, True):
        with pytest.raises(SpecError, match="must state integer digits"):
            load_statement(spec(rounding={"digits": digits}))


def test_unknown_keys_are_refused_where_they_appear():
    with pytest.raises(SpecError, match="unknown keys in statement 'pnl': 'periods'"):
        load_statement(spec(periods=12))
    data = spec()
    data["children"][1]["formla"] = "total_revenue"
    with pytest.raises(SpecError, match="unknown keys in input line 'cogs': 'formla'"):
        load_statement(data)
    with pytest.raises(
        SpecError, match="unknown keys in rounding of statement 'pnl': 'scale'"
    ):
        load_statement(spec(rounding={"digits": 2, "scale": 3}))


def test_a_child_must_state_a_kind_the_format_names():
    data = spec()
    del data["children"][1]["kind"]
    with pytest.raises(SpecError, match="child 1 of statement 'pnl' must state a kind"):
        load_statement(data)
    data = spec()
    data["children"][1]["kind"] = "line"
    with pytest.raises(SpecError, match="'block', 'input' or 'computed', got 'line'"):
        load_statement(data)


def test_a_child_must_be_a_mapping():
    data = spec()
    data["children"][1] = "cogs"
    with pytest.raises(SpecError, match="child 1 of statement 'pnl' must be a mapping"):
        load_statement(data)


def test_children_must_be_stated_as_a_list():
    with pytest.raises(SpecError, match="statement 'pnl' must state its children"):
        load_statement({"id": "pnl", "label": "Profit and loss"})
    with pytest.raises(SpecError, match="children of statement 'pnl' must be a list"):
        load_statement(spec(children={"cogs": {}}))
    data = spec()
    data["children"][0]["children"] = []
    with pytest.raises(SpecError, match="block 'revenue' must contain at least one"):
        load_statement(data)


def test_ids_labels_units_and_formulas_must_be_text():
    with pytest.raises(SpecError, match="statement must have a string 'id'"):
        load_statement({"label": "Profit and loss", "children": []})
    data = spec()
    data["children"][1]["label"] = 7
    with pytest.raises(SpecError, match="input line 'cogs' must have a string 'label'"):
        load_statement(data)
    data = spec()
    data["children"][1]["unit"] = 1
    with pytest.raises(SpecError, match="unit of input line 'cogs' must be a string"):
        load_statement(data)
    data = spec()
    data["children"][2].pop("formula")
    with pytest.raises(SpecError, match="'gross_profit' must have a string 'formula'"):
        load_statement(data)


def test_a_statement_must_be_a_mapping():
    with pytest.raises(SpecError, match="a statement must be a mapping, got list"):
        load_statement([])


def test_a_loaded_spec_is_validated_like_a_hand_written_one():
    data = spec()
    data["children"][2]["formula"] = "total_revenue - cgos"
    with pytest.raises(SpecError, match="references unknown line 'cgos'"):
        load_statement(data)
    data = spec()
    data["children"][2]["formula"] = "gross_margin + 1"
    with pytest.raises(CircularReferenceError):
        load_statement(data)
    data = spec()
    data["children"][1]["id"] = "cost of revenue"
    with pytest.raises(SpecError, match="must be an identifier"):
        load_statement(data)
    data = spec()
    data["children"][2]["formula"] = "total_revenue -"
    with pytest.raises(SpecError, match="formula of 'gross_profit' is invalid"):
        load_statement(data)


def test_nesting_is_bounded():
    statement = load_statement(nested(MAX_NESTING - 1))
    assert max(depth for _, depth in statement.walk()) == MAX_NESTING - 1
    with pytest.raises(SpecError, match=f"nests deeper than {MAX_NESTING} levels"):
        load_statement(nested(MAX_NESTING))


def test_a_line_that_is_neither_input_nor_computed_cannot_be_dumped():
    statement = Statement(id="s", label="S", children=[Line(id="a", label="A")])
    with pytest.raises(SpecError, match="neither an input nor a computed line"):
        dump_statement(statement)
