"""Several statements over one timeline, and the checks that tie them together."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from finmodel.checks import Check, CheckError, CheckResult
from finmodel.formula import Amount, Value
from finmodel.model import Model
from finmodel.periods import Period, Results, Timeline
from finmodel.spec import SpecError, Statement

__all__ = ["Report", "Workbook"]


@dataclass(frozen=True)
class Workbook:
    """Statements that share a timeline, and the identities that cross them.

    Line ids are flat across a workbook, the way they are flat across one
    statement, so a check between two statements names two lines rather than
    two statements.
    """

    models: Sequence[Model] = ()
    checks: Sequence[Check] = ()
    _models: dict[str, Model] = field(
        init=False, repr=False, compare=False, default_factory=dict
    )
    _owners: dict[str, str] = field(
        init=False, repr=False, compare=False, default_factory=dict
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "models", tuple(self.models))
        object.__setattr__(self, "checks", tuple(self.checks))
        if not self.models:
            raise SpecError("a workbook must hold at least one model")
        models: dict[str, Model] = {}
        owners: dict[str, str] = {}
        for model in self.models:
            statement = model.statement
            if statement.id in models:
                raise SpecError(f"duplicate statement id {statement.id!r}")
            models[statement.id] = model
            for line in statement.lines:
                if line.id in owners:
                    raise SpecError(
                        f"line {line.id!r} is stated by both "
                        f"{owners[line.id]!r} and {statement.id!r}"
                    )
                owners[line.id] = statement.id
        seen: set[str] = set()
        for check in self.checks:
            if check.id in seen:
                raise SpecError(f"duplicate check id {check.id!r}")
            seen.add(check.id)
            for reference in check.references:
                if reference not in owners:
                    raise SpecError(
                        f"check {check.id!r} references unknown line {reference!r}"
                    )
        object.__setattr__(self, "_models", models)
        object.__setattr__(self, "_owners", owners)

    @property
    def statements(self) -> tuple[Statement, ...]:
        return tuple(model.statement for model in self.models)

    def model(self, statement_id: str) -> Model:
        try:
            return self._models[statement_id]
        except KeyError:
            raise SpecError(f"unknown statement {statement_id!r}") from None

    def owner(self, line_id: str) -> str:
        """The id of the statement that states a line."""
        try:
            return self._owners[line_id]
        except KeyError:
            raise SpecError(f"unknown line {line_id!r}") from None

    def run(
        self,
        timeline: Timeline,
        values: Mapping[str, Mapping[str, Mapping[str, Value]]],
        opening: Mapping[str, Mapping[str, Value]] | None = None,
    ) -> "Report":
        """Compute every statement over the same timeline, keyed by statement id."""
        openings = dict(opening or {})
        self._refuse_strangers(values, "values")
        self._refuse_strangers(openings, "opening balances")
        missing = [
            statement_id for statement_id in self._models if statement_id not in values
        ]
        if missing:
            raise SpecError("no values for " + ", ".join(missing))
        return Report(
            self,
            timeline,
            {
                statement_id: model.run(
                    timeline, values[statement_id], openings.get(statement_id)
                )
                for statement_id, model in self._models.items()
            },
        )

    def run_checks(self, amounts: Mapping[str, Value]) -> tuple[CheckResult, ...]:
        """Run the checks between the statements over one period's amounts."""
        return tuple(check.run(amounts) for check in self.checks)

    def verify_checks(
        self, amounts: Mapping[str, Value], where: str | None = None
    ) -> tuple[CheckResult, ...]:
        """Run them and refuse the period on the first one that fails."""
        results = self.run_checks(amounts)
        for result in results:
            if not result.ok:
                raise CheckError(result, where)
        return results

    def _refuse_strangers(self, given: Mapping[str, object], noun: str) -> None:
        unknown = sorted(set(given) - set(self._models))
        if unknown:
            raise SpecError(
                f"{noun} given for statements the workbook does not hold: "
                + ", ".join(unknown)
            )


class Report:
    """Every statement of a workbook, computed over one timeline."""

    def __init__(
        self,
        workbook: Workbook,
        timeline: Timeline,
        results: Mapping[str, Results],
    ) -> None:
        self._workbook = workbook
        self._timeline = timeline
        self._results = dict(results)

    @property
    def workbook(self) -> Workbook:
        return self._workbook

    @property
    def timeline(self) -> Timeline:
        return self._timeline

    @property
    def periods(self) -> tuple[Period, ...]:
        return self._timeline.periods

    def results(self, statement_id: str) -> Results:
        """What one statement computed, as it would have computed on its own."""
        try:
            return self._results[statement_id]
        except KeyError:
            raise SpecError(f"unknown statement {statement_id!r}") from None

    def frame(self, period: Period | str) -> dict[str, Amount]:
        """Every line of every statement for one period, keyed by line id."""
        combined: dict[str, Amount] = {}
        for results in self._results.values():
            combined.update(results[period])
        return combined

    def amount(self, period: Period | str, line_id: str) -> Amount:
        """One line of one period, whichever statement states it."""
        return self._results[self._workbook.owner(line_id)].amount(period, line_id)

    def check(self) -> dict[str, tuple[CheckResult, ...]]:
        """Run every check over every period, reporting instead of refusing."""
        return {period.id: self._checked(period, False) for period in self.periods}

    def verify(self) -> dict[str, tuple[CheckResult, ...]]:
        """Run them and refuse with a `CheckError` naming the period that broke."""
        return {period.id: self._checked(period, True) for period in self.periods}

    def _checked(self, period: Period, verify: bool) -> tuple[CheckResult, ...]:
        found: list[CheckResult] = []
        for statement_id, results in self._results.items():
            checklist = self._workbook.model(statement_id).checklist
            amounts = results[period]
            found.extend(
                checklist.verify(amounts, period.id)
                if verify
                else checklist.run(amounts)
            )
        frame = self.frame(period)
        found.extend(
            self._workbook.verify_checks(frame, period.id)
            if verify
            else self._workbook.run_checks(frame)
        )
        return tuple(found)
