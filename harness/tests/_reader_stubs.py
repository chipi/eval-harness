"""A reader made to work a fact out itself, for test_reader_agreement.py to catch (RFC-041, PLAN 0.8.1 R3).

Each stub is what a reader looked like before the fact had one source: the catalog's `direction` answering from the name
table (the podcast project's `wer`), `runs_of_arm` keeping the runs of another reference (the averaging of silver with gold).
`apply(name)` patches the running process; `_reader_proc.py` applies one before a reader runs. A check that passes with
a stub applied checks nothing about that fact.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def catalog_direction_by_name() -> None:
    """The catalog's adapter says which way is better from the metric's name only: no goal, no declared direction, no
    declared kind (the answer `_common` gave every reader before `_runs.direction`)."""
    from evaluation_harness import _common, catalog_adapter  # noqa: PLC0415

    def direction(self: object, metric: str, dataset: str | None = None) -> str:
        if _common.lower_is_better(metric):
            return "lower"
        return "neutral" if _common.is_descriptive(metric) else "higher"

    catalog_adapter.HarnessAdapter.direction = direction  # type: ignore[method-assign]


def runs_keep_other_references() -> None:
    """An arm's runs are all the runs of its system, whichever reference each was scored against: the arm of a run before
    its dataset had a reference is averaged with the runs after (`model.runs.runs_of_arm` left them out)."""
    from evaluation_harness.model import runs  # noqa: PLC0415

    runs.runs_of_arm = lambda found: (list(found), [])  # type: ignore[assignment]


def round_limits_primary_only() -> None:
    """A round's evidence knows the goal's primary measure and no axis limit, so it says no arm is out (what
    `model.rounds` did before RFC-042 B: the goal page said an arm was out and the round promoted it)."""
    from evaluation_harness.model import rounds  # noqa: PLC0415

    limits = rounds._limits

    def primary_only(A: Any, g: dict, *args: Any, **kw: Any) -> dict:
        criteria = {k: v for k, v in (g.get("success_criteria") or {}).items() if k != "axes"}
        return limits(A, {**g, "success_criteria": criteria}, *args, **kw)

    rounds._limits = primary_only


def progression_marks_every_arm() -> None:
    """The progression chart marks every arm in play significantly better than its round's baseline, as if it ran a test of
    its own: `round-evidence` marks the leader alone, and with the verdict its paired test gave."""
    from evaluation_harness import charts  # noqa: PLC0415

    drawn = charts.progression

    def marked(*args: Any, **kw: Any) -> dict:
        out = drawn(*args, **kw)
        for r in out["rows"]:
            if r["kind"] == "arm" and r["panel"] == "quality":
                r["mark"] = "significant: better"
        return out

    charts.progression = marked


def lineage_changed_typed() -> None:
    """`evh system lineage` says every step changed the settings and the data, as an author would type it, and not the parts
    `run-compare` names between the two systems' latest runs (what a step's `changed` was before RFC-042 D read them)."""
    from evaluation_harness.ops import systems  # noqa: PLC0415

    real = systems.lineage

    def typed(*args: Any, **kw: Any) -> dict:
        out = real(*args, **kw)
        for r in out["rows"]:
            if r["changed"] and r["changed"]["changed"] is not None:
                r["changed"] = {**r["changed"], "changed": ["settings", "data"]}
        return out

    systems.lineage = typed


def added_metrics_unmarked() -> None:
    """A reader that shows the metrics `evh run add-metrics` put on a run as the run's own, with no mark (the arm page and
    `arm-show` before RFC-042 E marked them "added"): the adapter says no arm has one."""
    from evaluation_harness import catalog_adapter  # noqa: PLC0415

    catalog_adapter.HarnessAdapter.added_metrics = lambda self, arm: {}  # type: ignore[method-assign]


def conditions_without_served() -> None:
    """The conditions of an arm leave out what served its runs (an adapter that says only the declared upstream, as the
    conditions did before RFC-042 G): no arm has a served set."""
    from evaluation_harness import catalog_adapter  # noqa: PLC0415

    real = catalog_adapter._flat_conditions

    def without(fp: dict, run: dict | None = None) -> dict[str, str]:
        return {k: v for k, v in real(fp, run).items() if not k.startswith("served.")}

    catalog_adapter._flat_conditions = without


def compare_scorer_by_id() -> None:
    """A comparison tells scorers apart by their ids and not their code (what `model.compare` did before RFC-042 H): one
    script under two ids is two scorers, and a warning of different scorers."""
    from evaluation_harness.model import compare  # noqa: PLC0415

    def by_id(arms: list, got: dict) -> tuple[bool, list[str]]:
        return len({got[a].get("scorer.id") for a in arms}) > 1, []

    compare._scorer_split = by_id


def round_guards_live() -> None:
    """A closed round reads its guard on another dataset from the live arm, not the runs it recorded when it closed (what a
    reader that asked the adapter for the arm did): a run made there after the round closed moves what the round says."""
    from evaluation_harness.model import guards  # noqa: PLC0415

    real = guards.Reads.__init__

    def live(self: Any, adapter: Any, recorded: Any = None, round_id: str = "", own: Any = None) -> None:
        real(self, adapter, None, round_id, own)

    guards.Reads.__init__ = live  # type: ignore[method-assign]


STUBS: dict[str, Callable[[], None]] = {
    "catalog-direction-by-name": catalog_direction_by_name,
    "runs-keep-other-references": runs_keep_other_references,
    "round-limits-primary-only": round_limits_primary_only,
    "progression-marks-every-arm": progression_marks_every_arm,
    "lineage-changed-typed": lineage_changed_typed,
    "added-metrics-unmarked": added_metrics_unmarked,
    "conditions-without-served": conditions_without_served,
    "compare-scorer-by-id": compare_scorer_by_id,
    "round-guards-live": round_guards_live,
}


def apply(name: str) -> None:
    """Patch the running process with the stub called `name`; KeyError for an unknown name."""
    STUBS[name]()
