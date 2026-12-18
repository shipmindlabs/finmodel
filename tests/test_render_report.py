"""A whole report in one table: every statement, under a header of its own."""

from decimal import Decimal

import pytest

from finmodel import (
    Block,
    Carry,
    ComputedLine,
    InputLine,
    Model,
    Rounding,
    SpecError,
    Statement,
    Timeline,
    Workbook,
    render_csv,
    render_markdown,
    tabulate_report,
)


@pytest.fixture
def report():
    cash_flow = Statement(
        id="cash_flow",
        label="Cash flow",
        rounding=Rounding(2),
        children=[
            InputLine(id="opening_cash", label="Opening cash"),
            InputLine(id="receipts", label="Receipts", unit="USD"),
            InputLine(id="payments", label="Payments", unit="USD"),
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
    )
    balance_sheet = Statement(
        id="balance_sheet",
        label="Balance sheet",
        rounding=Rounding(2),
        children=[
            InputLine(id="cash", label="Cash"),
            InputLine(id="equity", label="Equity"),
        ],
    )
    books = Workbook(
        models=[
            Model(
                cash_flow,
                carries=[
                    Carry(
                        opening="opening_cash",
                        closing="closing_cash",
                        movement="net_cash_flow",
                    )
                ],
            ),
            Model(balance_sheet, rollups={"cash": "last", "equity": "last"}),
        ]
    )
    timeline = Timeline(2026)
    closings = [Decimal(1000 + 60 * number) for number in range(1, 13)]
    return books.run(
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


def test_a_report_becomes_one_table_of_every_statement(report):
    table = tabulate_report(report, periods=["2026-Q1", "2026"])
    assert table.label == "Report"
    assert table.columns == ("2026-Q1", "2026")
    assert [row.id for row in table.rows] == [
        "cash_flow",
        "opening_cash",
        "receipts",
        "payments",
        "net_cash_flow",
        "closing_cash",
        "balance_sheet",
        "cash",
        "equity",
    ]
    assert table.row("cash_flow").is_header
    assert table.row("balance_sheet").is_header
    assert table.row("receipts").depth == 1
    assert table.row("receipts").unit == "USD"
    assert table.amount("cash_flow", "2026") is None
    assert table.amount("closing_cash", "2026-Q1") == Decimal("1180.00")
    assert table.amount("closing_cash", "2026") == Decimal("1720.00")
    assert table.amount("cash", "2026") == Decimal("1720.00")


def test_the_columns_default_to_every_period_computed(report):
    table = tabulate_report(report)
    assert table.columns == tuple(period.id for period in report.periods)
    assert table.columns[0] == "2026-01"
    assert table.columns[-1] == "2026"


def test_periods_may_be_given_as_periods(report):
    table = tabulate_report(report, periods=report.timeline.quarters)
    assert table.columns == ("2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4")


def test_the_label_of_the_table_may_be_stated(report):
    assert tabulate_report(report, label="FY 2026").label == "FY 2026"


def test_the_report_table_writes_as_markdown(report):
    lines = render_markdown(tabulate_report(report, periods=["2026-Q1"])).splitlines()
    assert lines[0].startswith("| Report")
    assert any(line.startswith("| **Cash flow**") for line in lines)
    assert any(line.startswith("|   Receipts (USD)") for line in lines)
    assert any(line.startswith("| **Balance sheet**") for line in lines)


def test_the_report_table_writes_as_csv(report):
    lines = render_csv(tabulate_report(report, periods=["2026-Q1", "2026"])).splitlines()
    assert lines[0] == "id,label,depth,unit,2026-Q1,2026"
    assert "cash_flow,Cash flow,0,,," in lines
    assert "receipts,Receipts,1,USD,300.00,1200.00" in lines
    assert "cash,Cash,1,,1180.00,1720.00" in lines


def test_a_period_outside_the_timeline_is_refused(report):
    with pytest.raises(SpecError, match="unknown period '2026-13'"):
        tabulate_report(report, periods=["2026-13"])


def test_a_table_of_no_periods_is_refused(report):
    with pytest.raises(SpecError, match="must show at least one period"):
        tabulate_report(report, periods=[])


def test_two_statements_may_not_show_the_same_row_id():
    first = Statement(
        id="first",
        label="First",
        children=[InputLine(id="receipts", label="Receipts")],
    )
    second = Statement(
        id="second",
        label="Second",
        children=[
            Block(
                id="receipts",
                label="Receipts",
                children=[InputLine(id="other_receipts", label="Other receipts")],
            )
        ],
    )
    books = Workbook(models=[Model(first), Model(second)])
    timeline = Timeline(2026)
    report = books.run(
        timeline,
        {
            "first": {
                month.id: {"receipts": Decimal("1")} for month in timeline.months
            },
            "second": {
                month.id: {"other_receipts": Decimal("2")} for month in timeline.months
            },
        },
    )
    with pytest.raises(
        SpecError, match="row 'receipts' is shown by both 'first' and 'second'"
    ):
        tabulate_report(report)
