"""A workbook: two statements over one timeline, and the checks between them."""

from decimal import Decimal

import pytest

from finmodel import (
    Carry,
    Check,
    CheckError,
    ComputedLine,
    InputLine,
    Model,
    Rollup,
    Rounding,
    SpecError,
    Statement,
    Timeline,
    Workbook,
)

OPENING = {"cash_flow": {"opening_cash": Decimal(1000)}}


def cash_flow_model() -> Model:
    return Model(
        statement=Statement(
            id="cash_flow",
            label="Cash flow",
            rounding=Rounding(2),
            children=[
                InputLine(id="opening_cash", label="Opening cash"),
                InputLine(id="receipts", label="Receipts"),
                InputLine(id="payments", label="Payments"),
                ComputedLine(
                    id="net_cash_flow",
                    label="Net cash flow",
                    formula="receipts - payments",
                ),
                ComputedLine(
                    id="closing_cash",
                    label="Closing cash",
                    formula="opening_cash + net_cash_flow",
                ),
            ],
        ),
        carries=[
            Carry(
                opening="opening_cash",
                closing="closing_cash",
                movement="net_cash_flow",
            )
        ],
    )


def balance_sheet_model() -> Model:
    return Model(
        statement=Statement(
            id="balance_sheet",
            label="Balance sheet",
            rounding=Rounding(2),
            children=[
                InputLine(id="cash", label="Cash"),
                InputLine(id="receivables", label="Receivables"),
                ComputedLine(
                    id="total_assets",
                    label="Total assets",
                    formula="cash + receivables",
                ),
                InputLine(id="payables", label="Payables"),
                InputLine(id="equity", label="Equity"),
            ],
        ),
        rollups=dict.fromkeys(("cash", "receivables", "payables", "equity"), Rollup.LAST),
        checks=[
            Check.balances(
                assets="total_assets", liabilities="payables", equity="equity"
            )
        ],
    )


def books() -> Workbook:
    return Workbook(
        models=[cash_flow_model(), balance_sheet_model()],
        checks=[Check.reconciles(cash="cash", closing="closing_cash")],
    )


def tiny(statement_id: str, line_id: str) -> Model:
    return Model(
        statement=Statement(
            id=statement_id,
            label="Tiny",
            children=[InputLine(id=line_id, label="A line")],
        )
    )


def monthly(timeline: Timeline) -> dict:
    cash = Decimal(1000)
    flows: dict[str, dict] = {}
    sheets: dict[str, dict] = {}
    for number, month in enumerate(timeline.months, start=1):
        receipts = Decimal(100 * number)
        payments = Decimal(40)
        cash += receipts - payments
        flows[month.id] = {"receipts": receipts, "payments": payments}
        sheets[month.id] = {
            "cash": cash,
            "receivables": Decimal(200),
            "payables": Decimal(50),
            "equity": cash + Decimal(150),
        }
    return {"cash_flow": flows, "balance_sheet": sheets}


def drifting(timeline: Timeline) -> dict:
    values = monthly(timeline)
    february = values["balance_sheet"]["2026-02"]
    february["cash"] += Decimal(5)
    february["equity"] += Decimal(5)
    return values


def result_of(results, check_id: str):
    return next(result for result in results if result.check.id == check_id)


def test_a_workbook_runs_every_statement_over_one_timeline():
    timeline = Timeline(2026)
    report = books().run(timeline, monthly(timeline), opening=OPENING)
    assert report.results("cash_flow").amount("2026-01", "closing_cash") == Decimal(
        "1060.00"
    )
    assert report.amount("2026-Q1", "closing_cash") == Decimal("1480.00")
    assert report.amount("2026-Q1", "cash") == Decimal("1480.00")
    assert report.amount("2026", "closing_cash") == Decimal("8320.00")
    assert report.frame("2026")["total_assets"] == Decimal("8520.00")


def test_a_frame_holds_every_line_of_every_statement():
    timeline = Timeline(2026)
    report = books().run(timeline, monthly(timeline), opening=OPENING)
    assert set(report.frame("2026-01")) == {
        "opening_cash",
        "receipts",
        "payments",
        "net_cash_flow",
        "closing_cash",
        "cash",
        "receivables",
        "total_assets",
        "payables",
        "equity",
    }


def test_every_period_passes_its_own_checks_and_the_ones_between():
    timeline = Timeline(2026)
    report = books().run(timeline, monthly(timeline), opening=OPENING)
    checked = report.verify()
    assert list(checked) == [period.id for period in timeline.periods]
    assert [result.check.id for result in checked["2026-Q1"]] == [
        "balance_sheet_balances",
        "cash_reconciles",
    ]
    assert all(result.ok for results in checked.values() for result in results)


def test_a_check_between_statements_names_the_period_it_broke_in():
    timeline = Timeline(2026)
    report = books().run(timeline, drifting(timeline), opening=OPENING)
    with pytest.raises(CheckError) as error:
        report.verify()
    assert error.value.where == "2026-02"
    assert error.value.result.check.id == "cash_reconciles"
    assert error.value.result.difference == Decimal("5.00")


def test_check_reports_every_period_without_refusing():
    timeline = Timeline(2026)
    checked = books().run(timeline, drifting(timeline), opening=OPENING).check()
    assert not result_of(checked["2026-02"], "cash_reconciles").ok
    assert result_of(checked["2026-02"], "balance_sheet_balances").ok
    assert result_of(checked["2026-01"], "cash_reconciles").ok
    assert result_of(checked["2026-Q1"], "cash_reconciles").ok


def test_the_workbook_says_which_statement_states_a_line():
    workbook = books()
    assert [statement.id for statement in workbook.statements] == [
        "cash_flow",
        "balance_sheet",
    ]
    assert workbook.owner("closing_cash") == "cash_flow"
    assert workbook.owner("total_assets") == "balance_sheet"
    assert workbook.model("cash_flow").statement.id == "cash_flow"
    with pytest.raises(SpecError, match="unknown line 'ghost'"):
        workbook.owner("ghost")
    with pytest.raises(SpecError, match="unknown statement 'ghost'"):
        workbook.model("ghost")


def test_a_workbook_must_hold_a_model():
    with pytest.raises(SpecError, match="at least one model"):
        Workbook()


def test_two_statements_may_not_state_the_same_line():
    with pytest.raises(SpecError, match="line 'cash' is stated by both"):
        Workbook(models=[tiny("first", "cash"), tiny("second", "cash")])


def test_duplicate_statement_ids_are_refused():
    with pytest.raises(SpecError, match="duplicate statement id 'same'"):
        Workbook(models=[tiny("same", "a"), tiny("same", "b")])


def test_a_check_between_statements_must_read_lines_that_exist():
    with pytest.raises(SpecError, match="check 'c' references unknown line 'ghost'"):
        Workbook(
            models=[tiny("first", "a")],
            checks=[Check(id="c", label="C", left="a", right="ghost")],
        )


def test_duplicate_check_ids_are_refused():
    check = Check(id="same", label="Same", left="a", right="a")
    with pytest.raises(SpecError, match="duplicate check id 'same'"):
        Workbook(models=[tiny("first", "a")], checks=[check, check])


def test_values_must_cover_exactly_the_statements_of_the_workbook():
    timeline = Timeline(2026)
    values = monthly(timeline)
    with pytest.raises(SpecError, match="no values for balance_sheet"):
        books().run(timeline, {"cash_flow": values["cash_flow"]}, opening=OPENING)
    values["ghost"] = {}
    with pytest.raises(SpecError, match="values given for statements"):
        books().run(timeline, values, opening=OPENING)


def test_opening_balances_are_stated_per_statement():
    timeline = Timeline(2026)
    with pytest.raises(SpecError, match="opening balances given for statements"):
        books().run(timeline, monthly(timeline), opening={"ghost": {}})
    report = books().run(timeline, monthly(timeline))
    assert report.amount("2026-01", "opening_cash") == Decimal("0.00")


def test_a_report_refuses_a_statement_it_does_not_hold():
    timeline = Timeline(2026)
    report = books().run(timeline, monthly(timeline), opening=OPENING)
    with pytest.raises(SpecError, match="unknown statement 'ghost'"):
        report.results("ghost")
