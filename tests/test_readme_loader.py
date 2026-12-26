"""The README section on plain data: its snippets run, its errors read as quoted."""

import ast
import io
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from finmodel import (
    Rounding,
    SpecError,
    Timeline,
    dump_model,
    dump_statement,
    load_model,
    load_statement,
    load_workbook,
)
from finmodel.loader import MAX_NESTING

README = Path(__file__).parent.parent / "README.md"
HEADING = "A model and a workbook as plain data"


def section() -> str:
    text = README.read_text(encoding="utf-8")
    return text.split(f"\n## {HEADING}\n", 1)[1].split("\n## ", 1)[0]


def blocks(language: str) -> list[str]:
    return re.findall(
        rf"^```{language}\n(.*?)^```$", section(), re.DOTALL | re.MULTILINE
    )


def run(snippet: str, namespace: dict) -> list[tuple[str, str]]:
    """Run a snippet, pairing what each expression gives with the comment under it."""
    lines = snippet.splitlines()
    pairs = []
    for node in ast.parse(snippet).body:
        source = ast.get_source_segment(snippet, node)
        if not isinstance(node, ast.Expr):
            exec(source, namespace)
            continue
        printed = io.StringIO()
        with redirect_stdout(printed):
            value = eval(source, namespace)
        given = printed.getvalue().rstrip("\n") if value is None else repr(value)
        pairs.append((given, lines[node.end_lineno].removeprefix("# ")))
    return pairs


def line(line_id: str = "receipts", **changes) -> dict:
    return {"kind": "input", "id": line_id, "label": "A line", **changes}


def statement(statement_id: str = "cash_flow", **changes) -> dict:
    return {"id": statement_id, "label": "A statement", "children": [line()], **changes}


def nested(count: int) -> dict:
    """A statement holding one line under `count` blocks, the outermost being b1."""
    node = line()
    for level in range(count, 0, -1):
        node = {
            "kind": "block",
            "id": f"b{level}",
            "label": "A block",
            "children": [node],
        }
    return statement(children=[node])


def test_the_snippets_give_what_the_readme_shows(tmp_path, monkeypatch):
    [document] = blocks("json")
    (tmp_path / "cash_flow.json").write_text(document, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    model_snippet, workbook_snippet = blocks("python")
    namespace: dict = {}

    pairs = run(model_snippet, namespace)
    assert [given for given, _ in pairs] == [
        "Decimal('480.00')",
        "Decimal('8320.00')",
        "Cash adds up: closing_cash - opening_cash 7320.00 "
        "vs net_cash_flow 7320.00 (holds)",
        "True",
    ]
    assert [given for given, _ in pairs] == [comment for _, comment in pairs]

    pairs = run(workbook_snippet, namespace)
    assert [given for given, _ in pairs] == [
        "Decimal('1480.00')",
        "Decimal('8320.00')",
        "['cash_adds_up', 'sheet_balances', 'cash_reconciles']",
        "True",
    ]
    assert [given for given, _ in pairs] == [comment for _, comment in pairs]
    assert len(namespace["checked"]) == len(namespace["timeline"].periods)


REFUSED = [
    (
        load_statement,
        statement(currency="USD"),
        "unknown keys in statement 'cash_flow': 'currency'",
    ),
    (
        load_statement,
        statement(children=[line(formula="payments")]),
        "unknown keys in input line 'receipts': 'formula'",
    ),
    (
        load_statement,
        statement(rounding={"places": 2}),
        "unknown keys in rounding of statement 'cash_flow': 'places'",
    ),
    (
        load_model,
        {"statement": statement(), "opening": {}},
        "unknown keys in model: 'opening'",
    ),
    (
        load_workbook,
        {"statements": []},
        "unknown keys in workbook: 'statements'",
    ),
    (
        load_statement,
        {"id": "cash_flow", "label": "Cash flow"},
        "statement 'cash_flow' must state its children",
    ),
    (
        load_statement,
        statement(children=[line(kind="line")]),
        "child 0 of statement 'cash_flow' must state a kind of "
        "'block', 'input' or 'computed', got 'line'",
    ),
    (
        load_statement,
        statement(children=[line("net_cash_flow", kind="computed")]),
        "computed line 'net_cash_flow' must have a string 'formula', got None",
    ),
    (
        load_statement,
        statement(rounding={"digits": "2"}),
        "rounding of statement 'cash_flow' must state integer digits, got '2'",
    ),
    (load_model, {}, "a model must state its statement"),
    (load_workbook, {}, "a workbook must state its models"),
    (load_workbook, {"models": []}, "a workbook must hold at least one model"),
    (
        load_workbook,
        {"models": [{"statement": statement()}, {"statement": statement()}]},
        "duplicate statement id 'cash_flow'",
    ),
    (
        load_workbook,
        {
            "models": [
                {"statement": statement()},
                {"statement": statement("balance_sheet")},
            ]
        },
        "line 'receipts' is stated by both 'cash_flow' and 'balance_sheet'",
    ),
    (
        load_workbook,
        {
            "models": [{"statement": statement()}],
            "checks": [
                {
                    "id": "cash_reconciles",
                    "label": "Cash reconciles",
                    "left": "goodwill",
                    "right": "receipts",
                }
            ],
        },
        "check 'cash_reconciles' references unknown line 'goodwill'",
    ),
    (
        load_statement,
        nested(MAX_NESTING),
        "block 'b64' nests deeper than 64 levels",
    ),
]


@pytest.mark.parametrize(
    ("load", "data", "message"), REFUSED, ids=[message for _, _, message in REFUSED]
)
def test_the_errors_read_as_the_readme_quotes_them(load, data, message):
    with pytest.raises(SpecError) as error:
        load(data)
    assert str(error.value) == message
    assert f"| `{message}` |" in section()


def test_every_error_the_readme_quotes_is_covered():
    table = section().split("| The data says | The error reads |\n| --- | --- |\n", 1)[1]
    rows = table.split("\n\n", 1)[0].splitlines()
    assert len(rows) == len(REFUSED)


def test_a_statement_without_values_is_refused_as_quoted():
    books = load_workbook(
        {
            "models": [
                {"statement": statement()},
                {"statement": statement("balance_sheet", children=[line("cash")])},
            ]
        }
    )
    with pytest.raises(SpecError) as error:
        books.run(Timeline(2026), {"cash_flow": {}})
    assert str(error.value) == "no values for balance_sheet"
    assert "`no values for balance_sheet`" in section()


def test_nesting_is_allowed_up_to_the_bound():
    assert MAX_NESTING == 64
    data = nested(MAX_NESTING - 1)
    assert dump_statement(load_statement(data)) == data


def test_a_rounding_mode_is_named_like_the_decimal_constant():
    data = statement(rounding={"digits": 0, "mode": "ROUND_DOWN"})
    loaded = load_statement(data)
    assert loaded.rounding == Rounding(0, "ROUND_DOWN")
    assert str(loaded.evaluate({"receipts": "1.9"})["receipts"]) == "1"
    assert dump_statement(loaded) == data
    assert '`{"digits": 0, "mode": "ROUND_DOWN"}`' in section()


def test_a_dump_leaves_the_defaults_out():
    check = {"id": "same", "label": "Same", "left": "receipts", "right": "receipts"}
    loose = {**check, "id": "loose"}
    model = load_model(
        {
            "statement": statement(rounding={"digits": 2, "mode": "ROUND_HALF_UP"}),
            "carries": [],
            "checks": [{**check, "tolerance": 0}, {**loose, "tolerance": 0.05}],
        }
    )
    assert dump_model(model) == {
        "statement": statement(rounding={"digits": 2}),
        "checks": [check, {**loose, "tolerance": "0.05"}],
    }
