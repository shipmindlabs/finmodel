"""A whole model: the statement, the balances it carries, the checks it passes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from finmodel.checks import Check, CheckResult, Checklist
from finmodel.formula import Value
from finmodel.periods import Carry, PeriodicModel, Results, Rollup, Timeline
from finmodel.spec import Statement

__all__ = ["Model"]


@dataclass(frozen=True)
class Model:
    """One statement with everything it needs to run a year and prove itself."""

    statement: Statement
    carries: Sequence[Carry] = ()
    rollups: Mapping[str, Rollup | str] = field(default_factory=dict)
    checks: Sequence[Check] = ()
    _periodic: PeriodicModel = field(init=False, repr=False, compare=False)
    _checklist: Checklist = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        periodic = PeriodicModel(self.statement, self.carries, self.rollups)
        checklist = Checklist(self.statement, self.checks)
        object.__setattr__(self, "carries", periodic.carries)
        object.__setattr__(self, "checks", checklist.checks)
        object.__setattr__(
            self,
            "rollups",
            {line_id: Rollup(rollup) for line_id, rollup in self.rollups.items()},
        )
        object.__setattr__(self, "_periodic", periodic)
        object.__setattr__(self, "_checklist", checklist)

    @property
    def periodic(self) -> PeriodicModel:
        return self._periodic

    @property
    def checklist(self) -> Checklist:
        return self._checklist

    def run(
        self,
        timeline: Timeline,
        values: Mapping[str, Mapping[str, Value]],
        opening: Mapping[str, Value] | None = None,
    ) -> Results:
        """Compute every period of a year, as the periodic model underneath does."""
        return self._periodic.run(timeline, values, opening)

    def verify(self, results: Results) -> dict[str, tuple[CheckResult, ...]]:
        """Run the checks over every computed period, keyed by period id."""
        return self._checklist.verify_periods(results)
