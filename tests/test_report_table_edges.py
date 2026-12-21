"""Edge cases of the report table: depth, non-answers, columns and refusals."""

from decimal import Decimal

import pytest

from finmodel import (
    Block,
    ComputedLine,
    InputLine,
    Model,
    Rounding,
    SpecError,
    Statement,
    Table,
    Timeline,
    Workbook,
    render_csv,
    render_markdown,
    tabulate_report,
)
from finmodel.render import REPORT_LABEL


def cash_flow(label: str = "Cash flow") -> Statement:
    return Statement(
        id="cash_flow",
        label=label,
        rounding=Rounding(2),
        children=[
            InputLine(id="receipts", label="Receipts", unit="USD"),
            InputLine(id="payments", label="Payments", unit="USD"),
            ComputedLine(
                id="net_cash_flow",
                label="Net cash flow",
                formula="receipts - payments",
            ),
        ],
    )


def metrics() -> Statement:
    return Statement(
        id="metrics",
        label="Metrics",
        rounding=Rounding(2),
        children=[
            Block(
                id="volume",
                label="Volume",
                children=[
                    InputLine(
                        id="customers",
                        label="Customers",
                        unit="count",
                        rounding=Rounding(0),
                    ),
                    InputLine(id="bookings", label="Bookings", unit="USD"),
                ],
            ),
            ComputedLine(
                id="bookings_per_customer",
                label="Bookings per customer",
                formula="bookings / customers",
            ),
        ],
    )


def flows(timeline: Timeline, receipts: str = "100", payments: str = "40") -> dict:
    return {
        month.id: {"receipts": Decimal(receipts), "payments": Decimal(payments)}
        for month in timeline.months
    }


@pytest.fixture
def report():
    timeline = Timeline(2026)
    books = Workbook(models=[Model(cash_flow()), Model(metrics())])
    return books.run(
        timeline,
        {
            "cash_flow": flows(timeline),
            "metrics": {
                month.id: {"customers": Decimal(0), "bookings": Decimal("10")}
                for month in timeline.months
            },
        },
    )


def test_a_block_nests_one_level_under_the_statement_header(report):
    table = tabulate_report(report, periods=["2026-01"])
    assert [(row.id, row.depth) for row in table.rows] == [
        ("cash_flow", 0),
        ("receipts", 1),
        ("payments", 1),
        ("net_cash_flow", 1),
        ("metrics", 0),
        ("volume", 1),
        ("customers", 2),
        ("bookings", 2),
        ("bookings_per_customer", 1),
    ]
    assert table.row("volume").is_header
    lines = render_markdown(table).splitlines()
    assert any(line.startswith("| " + "  " + "**Volume**") for line in lines)
    assert any(
        line.startswith("| " + "  " * 2 + "Customers (count)") for line in lines
    )
    assert "customers,Customers,2,count,0" in render_csv(table)


def test_a_statement_header_holds_no_amount_in_any_column(report):
    table = tabulate_report(report, periods=["2026-01", "2026"])
    header = table.row("metrics")
    assert header.amounts == (None, None)
    assert header.cells == ("", "")
    assert table.amount("metrics", "2026") is None


def test_a_non_answer_states_its_reason_in_every_column(report):
    table = tabulate_report(report, periods=["2026-01", "2026-Q1", "2026"])
    assert table.row("bookings_per_customer").cells == (
        ("n/a (division by zero)",) * 3
    )
    assert render_csv(table).splitlines()[-1] == (
        "bookings_per_customer,Bookings per customer,1,,"
        "n/a (division by zero),n/a (division by zero),n/a (division by zero)"
    )


def test_columns_follow_the_periods_given_whatever_their_span(report):
    table = tabulate_report(
        report,
        periods=[report.timeline.full_year, "2026-Q1", report.timeline.months[0]],
    )
    assert table.columns == ("2026", "2026-Q1", "2026-01")
    assert table.amount("receipts", "2026") == Decimal("1200.00")
    assert table.amount("receipts", "2026-Q1") == Decimal("300.00")
    assert table.amount("receipts", "2026-01") == Decimal("100.00")


def test_a_period_of_another_year_is_refused(report):
    with pytest.raises(SpecError, match="unknown period '2027'"):
        tabulate_report(report, periods=[Timeline(2027).full_year])


def test_a_narrowed_table_knows_only_the_columns_it_shows(report):
    table = tabulate_report(report, periods=["2026-Q1"])
    assert table.columns == ("2026-Q1",)
    with pytest.raises(SpecError, match="unknown column '2026-01'"):
        table.amount("receipts", "2026-01")
    with pytest.raises(SpecError, match="unknown row 'ghost'"):
        table.row("ghost")


def test_the_table_is_labelled_report_unless_one_is_stated(report):
    assert tabulate_report(report).label == REPORT_LABEL == "Report"


def test_a_pipe_in_a_statement_label_does_not_break_the_header_row():
    timeline = Timeline(2026)
    books = Workbook(models=[Model(cash_flow("Cash | flow"))])
    report = books.run(timeline, {"cash_flow": flows(timeline)})
    table = tabulate_report(report, periods=["2026"], label="Report | 2026")
    lines = render_markdown(table).splitlines()
    assert lines[0].startswith("| Report \\| 2026")
    assert lines[2].startswith("| **Cash \\| flow**")


def test_a_table_of_no_rows_still_writes_its_header():
    table = Table(label="Nothing")
    assert render_markdown(table) == "| Nothing |\n| :------ |\n"
    assert render_csv(table) == "id,label,depth,unit\n"
