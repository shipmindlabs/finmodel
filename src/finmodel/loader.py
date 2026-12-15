"""A statement as plain data: load a spec from a mapping, write one back."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal, DecimalException
from typing import Any

from finmodel.checks import Check
from finmodel.formula import FormulaError, Rounding
from finmodel.model import Model
from finmodel.periods import Carry
from finmodel.spec import Block, ComputedLine, InputLine, Node, SpecError, Statement
from finmodel.workbook import Workbook

__all__ = [
    "MAX_NESTING",
    "dump_model",
    "dump_statement",
    "dump_workbook",
    "load_model",
    "load_statement",
    "load_workbook",
]

# A spec may arrive from a file, so the nesting it may state is bounded: a
# pathological tree is refused instead of exhausting the interpreter stack.
MAX_NESTING = 64

_BLOCK = "block"
_INPUT = "input"
_COMPUTED = "computed"

_NOUNS = {_BLOCK: "block", _INPUT: "input line", _COMPUTED: "computed line"}

_KEYS = {
    _BLOCK: frozenset({"kind", "id", "label", "children"}),
    _INPUT: frozenset({"kind", "id", "label", "rounding", "unit"}),
    _COMPUTED: frozenset({"kind", "id", "label", "rounding", "formula"}),
}

_STATEMENT_KEYS = frozenset({"id", "label", "rounding", "children"})
_ROUNDING_KEYS = frozenset({"digits", "mode"})
_MODEL_KEYS = frozenset({"statement", "carries", "rollups", "checks"})
_WORKBOOK_KEYS = frozenset({"models", "checks"})
_CARRY_KEYS = frozenset({"opening", "closing", "movement"})
_CHECK_KEYS = frozenset({"id", "label", "left", "right", "tolerance"})


def load_statement(data: Mapping[str, Any]) -> Statement:
    """Build a statement from plain data, such as what `json.load` returns."""
    if not isinstance(data, Mapping):
        raise SpecError(f"a statement must be a mapping, got {type(data).__name__}")
    where = _where("statement", data)
    _refuse_unknown(data, _STATEMENT_KEYS, where)
    return Statement(
        id=_text(data, "id", where),
        label=_text(data, "label", where),
        rounding=_rounding(data.get("rounding"), where),
        children=_children(data, where, 1),
    )


def dump_statement(statement: Statement) -> dict[str, Any]:
    """The statement as plain data: what it states, and nothing it does not."""
    data: dict[str, Any] = {"id": statement.id, "label": statement.label}
    if statement.rounding is not None:
        data["rounding"] = _dump_rounding(statement.rounding)
    data["children"] = [_dump_node(child) for child in statement.children]
    return data


def load_model(data: Mapping[str, Any]) -> Model:
    """Build a whole model from plain data: statement, carries, rollups, checks."""
    if not isinstance(data, Mapping):
        raise SpecError(f"a model must be a mapping, got {type(data).__name__}")
    _refuse_unknown(data, _MODEL_KEYS, "model")
    statement = data.get("statement")
    if statement is None:
        raise SpecError("a model must state its statement")
    return Model(
        statement=load_statement(statement),
        carries=_carries(data.get("carries")),
        rollups=_rollups(data.get("rollups")),
        checks=_checks(data.get("checks")),
    )


def dump_model(model: Model) -> dict[str, Any]:
    """The model as plain data, ready to be written to one file."""
    data: dict[str, Any] = {"statement": dump_statement(model.statement)}
    if model.carries:
        data["carries"] = [_dump_carry(carry) for carry in model.carries]
    if model.rollups:
        data["rollups"] = {
            line_id: str(rollup) for line_id, rollup in model.rollups.items()
        }
    if model.checks:
        data["checks"] = [_dump_check(check) for check in model.checks]
    return data


def load_workbook(data: Mapping[str, Any]) -> Workbook:
    """Build a workbook from plain data: the models, and the checks across them."""
    if not isinstance(data, Mapping):
        raise SpecError(f"a workbook must be a mapping, got {type(data).__name__}")
    _refuse_unknown(data, _WORKBOOK_KEYS, "workbook")
    return Workbook(
        models=_models(data.get("models")),
        checks=_checks(data.get("checks"), "a workbook"),
    )


def dump_workbook(workbook: Workbook) -> dict[str, Any]:
    """The workbook as plain data: every model, and what ties them together."""
    data: dict[str, Any] = {"models": [dump_model(model) for model in workbook.models]}
    if workbook.checks:
        data["checks"] = [_dump_check(check) for check in workbook.checks]
    return data


def _models(value: Any) -> tuple[Model, ...]:
    if value is None:
        raise SpecError("a workbook must state its models")
    models: list[Model] = []
    for position, item in enumerate(_listed(value, "models", "a workbook")):
        if not isinstance(item, Mapping):
            raise SpecError(
                f"model {position} of a workbook must be a mapping, "
                f"got {type(item).__name__}"
            )
        models.append(load_model(item))
    return tuple(models)


def _dump_node(node: Node) -> dict[str, Any]:
    if isinstance(node, Block):
        return {
            "kind": _BLOCK,
            "id": node.id,
            "label": node.label,
            "children": [_dump_node(child) for child in node.children],
        }
    data: dict[str, Any]
    if isinstance(node, InputLine):
        data = {"kind": _INPUT, "id": node.id, "label": node.label}
        if node.unit is not None:
            data["unit"] = node.unit
    elif isinstance(node, ComputedLine):
        data = {
            "kind": _COMPUTED,
            "id": node.id,
            "label": node.label,
            "formula": node.formula,
        }
    else:
        raise SpecError(f"line {node.id!r} is neither an input nor a computed line")
    if node.rounding is not None:
        data["rounding"] = _dump_rounding(node.rounding)
    return data


def _dump_rounding(rounding: Rounding) -> dict[str, Any]:
    data: dict[str, Any] = {"digits": rounding.digits}
    if rounding.mode != ROUND_HALF_UP:
        data["mode"] = rounding.mode
    return data


def _dump_carry(carry: Carry) -> dict[str, Any]:
    data: dict[str, Any] = {"opening": carry.opening, "closing": carry.closing}
    if carry.movement is not None:
        data["movement"] = carry.movement
    return data


def _dump_check(check: Check) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": check.id,
        "label": check.label,
        "left": check.left,
        "right": check.right,
    }
    if check.tolerance != Decimal(0):
        data["tolerance"] = str(check.tolerance)
    return data


def _children(data: Mapping[str, Any], where: str, depth: int) -> tuple[Node, ...]:
    if depth > MAX_NESTING:
        raise SpecError(f"{where} nests deeper than {MAX_NESTING} levels")
    children = data.get("children")
    if children is None:
        raise SpecError(f"{where} must state its children")
    if isinstance(children, (str, bytes, Mapping)) or not isinstance(children, Sequence):
        raise SpecError(f"children of {where} must be a list, got {children!r}")
    return tuple(
        _node(item, where, position, depth) for position, item in enumerate(children)
    )


def _node(item: Any, parent: str, position: int, depth: int) -> Node:
    at = f"child {position} of {parent}"
    if not isinstance(item, Mapping):
        raise SpecError(f"{at} must be a mapping, got {type(item).__name__}")
    kind = item.get("kind")
    if kind not in _NOUNS:
        raise SpecError(
            f"{at} must state a kind of 'block', 'input' or 'computed', got {kind!r}"
        )
    where = _where(_NOUNS[kind], item, at)
    _refuse_unknown(item, _KEYS[kind], where)
    node_id = _text(item, "id", where)
    label = _text(item, "label", where)
    if kind == _BLOCK:
        return Block(id=node_id, label=label, children=_children(item, where, depth + 1))
    rounding = _rounding(item.get("rounding"), where)
    if kind == _INPUT:
        return InputLine(
            id=node_id, label=label, rounding=rounding, unit=_unit(item, where)
        )
    return ComputedLine(
        id=node_id,
        label=label,
        rounding=rounding,
        formula=_text(item, "formula", where),
    )


def _rounding(value: Any, where: str) -> Rounding | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise SpecError(f"rounding of {where} must be a mapping, got {value!r}")
    _refuse_unknown(value, _ROUNDING_KEYS, f"rounding of {where}")
    digits = value.get("digits")
    if not isinstance(digits, int) or isinstance(digits, bool):
        raise SpecError(f"rounding of {where} must state integer digits, got {digits!r}")
    mode = value.get("mode")
    if mode is not None and not isinstance(mode, str):
        raise SpecError(f"rounding mode of {where} must be a string, got {mode!r}")
    try:
        return Rounding(digits) if mode is None else Rounding(digits, mode)
    except FormulaError as exc:
        raise SpecError(f"rounding of {where} is invalid: {exc}") from exc


def _unit(item: Mapping[str, Any], where: str) -> str | None:
    unit = item.get("unit")
    if unit is None or isinstance(unit, str):
        return unit
    raise SpecError(f"unit of {where} must be a string, got {unit!r}")


def _carries(value: Any) -> tuple[Carry, ...]:
    return tuple(
        _carry(item, position) for position, item in enumerate(_listed(value, "carries"))
    )


def _carry(item: Any, position: int) -> Carry:
    where = f"carry {position}"
    if not isinstance(item, Mapping):
        raise SpecError(f"{where} must be a mapping, got {type(item).__name__}")
    _refuse_unknown(item, _CARRY_KEYS, where)
    movement = item.get("movement")
    if movement is not None and not isinstance(movement, str):
        raise SpecError(f"movement of {where} must be a string, got {movement!r}")
    return Carry(
        opening=_text(item, "opening", where),
        closing=_text(item, "closing", where),
        movement=movement,
    )


def _rollups(value: Any) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise SpecError(f"rollups of a model must be a mapping, got {value!r}")
    rollups: dict[str, str] = {}
    for line_id, rollup in value.items():
        if not isinstance(line_id, str):
            raise SpecError(f"a rollup must be stated for a line id, got {line_id!r}")
        if not isinstance(rollup, str):
            raise SpecError(f"rollup of {line_id!r} must be a string, got {rollup!r}")
        rollups[line_id] = rollup
    return rollups


def _checks(value: Any, owner: str = "a model") -> tuple[Check, ...]:
    return tuple(
        _check(item, position)
        for position, item in enumerate(_listed(value, "checks", owner))
    )


def _check(item: Any, position: int) -> Check:
    at = f"check {position}"
    if not isinstance(item, Mapping):
        raise SpecError(f"{at} must be a mapping, got {type(item).__name__}")
    where = _where("check", item, at)
    _refuse_unknown(item, _CHECK_KEYS, where)
    return Check(
        id=_text(item, "id", where),
        label=_text(item, "label", where),
        left=_text(item, "left", where),
        right=_text(item, "right", where),
        tolerance=_tolerance(item.get("tolerance"), where),
    )


def _tolerance(value: Any, where: str) -> Decimal:
    if value is None:
        return Decimal(0)
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise SpecError(f"tolerance of {where} must be a number, got {value!r}")
    try:
        return Decimal(str(value))
    except DecimalException:
        raise SpecError(f"tolerance of {where} is not a number: {value!r}") from None


def _listed(value: Any, where: str, owner: str = "a model") -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Sequence):
        raise SpecError(f"{where} of {owner} must be a list, got {value!r}")
    return tuple(value)


def _text(data: Mapping[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise SpecError(f"{where} must have a string {key!r}, got {value!r}")
    return value


def _where(noun: str, data: Mapping[str, Any], fallback: str | None = None) -> str:
    identifier = data.get("id")
    if isinstance(identifier, str):
        return f"{noun} {identifier!r}"
    return noun if fallback is None else fallback


def _refuse_unknown(
    data: Mapping[str, Any], allowed: frozenset[str], where: str
) -> None:
    unknown = sorted((key for key in data if key not in allowed), key=repr)
    if unknown:
        raise SpecError(
            f"unknown keys in {where}: " + ", ".join(repr(key) for key in unknown)
        )
