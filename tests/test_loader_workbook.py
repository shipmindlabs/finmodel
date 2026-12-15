"""A workbook as plain data: several models, and the checks that cross them."""

import json
from decimal import Decimal

import pytest

from finmodel import Rollup, SpecError, Timeline, dump_workbook, load_workbook

WORKBOOK = {
    "models": [
        {
            "statement": {
                "id": "cash_flow",
                "label": "Cash flow",
                "rounding": {"digits": 2},
                "children": [
                    {"kind": "input", "id": "opening_cash", "label": "Opening cash"},
                    {
                        "kind": "input",
                        "id": "receipts",
                        "label": "Receipts",
                        "unit": "USD",
                    },
                    {
                        "kind": "input",
                        "id": "payments",
                        "label": "Payments",
                        "unit": "USD",
                    },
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
        },
        {
            "statement": {
                "id": "balance_sheet",
                "label": "Balance sheet",
                "rounding": {"digits": 2},
                "children": [
                    {"kind": "input", "id": "cash", "label": "Cash"},
                    {"kind": "input", "id": "equity", "label": "Equity"},
                ],
            },
            "rollups": {"cash": "last", "equity": "last"},
            "checks": [
                {
                    "id": "sheet_balances",
                    "label": "Sheet balances",
                    "left": "cash",
                    "right": "equity",
                }
            ],
        },
    ],
    "checks": [
        {
            "id": "cash_reconciles",
            "label": "Cash reconciles",
            "left": "cash",
            "right": "closing_cash",
        }
    ],
}


def data() -> dict:
    """A fresh copy of the data, as a file would hand it over."""
    return json.loads(json.dumps(WORKBOOK))


def test_a_workbook_loads_from_plain_data():
    books = load_workbook(data())
    assert [statement.id for statement in books.statements] == [
        "cash_flow",
        "balance_sheet",
    ]
    assert books.owner("closing_cash") == "cash_flow"
    assert books.owner("equity") == "balance_sheet"
    assert [check.id for check in books.checks] == ["cash_reconciles"]
    sheet = books.model("balance_sheet")
    assert sheet.rollups["cash"] is Rollup.LAST
    assert [check.id for check in sheet.checks] == ["sheet_balances"]
    assert books.model("cash_flow").carries[0].movement == "net_cash_flow"


def test_dumping_what_was_loaded_gives_the_same_data():
    assert dump_workbook(load_workbook(data())) == data()


def test_loading_a_dump_gives_an_equal_workbook():
    books = load_workbook(data())
    assert load_workbook(dump_workbook(books)) == books


def test_the_loaded_workbook_computes_and_verifies():
    books = load_workbook(data())
    timeline = Timeline(2026)
    closings = [Decimal(1000 + 60 * number) for number in range(1, 13)]
    report = books.run(
        timeline,
        {
            "cash_flow": {
                month.id: {"receipts": Decimal("100"), "payments": Decimal("40")}
                for month in timeline.months
            },
            "balance_sheet": {
                month.id: {"cash": closing, "equity": closing}
                for month, closing in zip(timeline.months, closings)
            },
        },
        opening={"cash_flow": {"opening_cash": Decimal("1000")}},
    )
    assert report.amount("2026-Q1", "closing_cash") == Decimal("1180.00")
    assert report.amount("2026", "cash") == Decimal("1720.00")
    checked = report.verify()
    assert len(checked) == len(timeline.periods)
    assert [result.check.id for result in checked["2026"]] == [
        "sheet_balances",
        "cash_reconciles",
    ]


def test_a_workbook_must_be_a_mapping():
    with pytest.raises(SpecError, match="a workbook must be a mapping, got list"):
        load_workbook([])


def test_a_workbook_must_state_its_models():
    with pytest.raises(SpecError, match="must state its models"):
        load_workbook({})


def test_models_must_be_a_list():
    with pytest.raises(SpecError, match="models of a workbook must be a list"):
        load_workbook({"models": {}})


def test_a_model_must_be_a_mapping():
    with pytest.raises(SpecError, match="model 0 of a workbook must be a mapping"):
        load_workbook({"models": ["cash_flow"]})


def test_unknown_keys_of_a_workbook_are_refused():
    payload = data()
    payload["statements"] = []
    with pytest.raises(SpecError, match="unknown keys in workbook: 'statements'"):
        load_workbook(payload)


def test_checks_of_a_workbook_must_be_a_list():
    payload = data()
    payload["checks"] = {}
    with pytest.raises(SpecError, match="checks of a workbook must be a list"):
        load_workbook(payload)


def test_a_check_must_read_a_line_some_statement_states():
    payload = data()
    payload["checks"][0]["left"] = "goodwill"
    with pytest.raises(SpecError, match="references unknown line 'goodwill'"):
        load_workbook(payload)


def test_a_line_may_not_be_stated_by_two_statements():
    payload = data()
    payload["models"][0]["statement"]["children"].append(
        {"kind": "input", "id": "cash", "label": "Cash"}
    )
    with pytest.raises(SpecError, match="is stated by both"):
        load_workbook(payload)
