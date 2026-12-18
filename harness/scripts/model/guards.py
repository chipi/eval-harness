"""A guard on another dataset (RFC-042 B4): what an axis that names `dataset: <id>` reads of an arm.

The guard reads the same system's arm on that dataset, under the label the arm itself is read under (`runs/<ds>/<system>`
beside `runs/<other>/<system>`, `linux/<ds>/<system>` beside `linux/<other>/<system>`): an arm with no run there is "not
measured on the guard", never read under another label. `axes.decide` takes a reader as `guard_reads`, so the goal page, a
round's evidence, a promotion and the progression chart ask one place.

A reader is LIVE (every run the arm has on the guard dataset now) or FROZEN (only the runs a closed round recorded, in its
`guards: [{axis, dataset, runs}]`: a run made there after the round closed changes nothing the round shows). It keeps what it
read, `record()`, which `round-close` stores."""

from __future__ import annotations

from typing import Any

from evaluation_harness.axes import GuardRead
from evaluation_harness.model import runs as model_runs


def arm_on(arm: str, dataset: str) -> str | None:
    """The arm of the same system and label on `dataset` (`<prefix>/<dataset>/<system>`), None for an id that is not one."""
    parts = arm.rsplit("/", 2)
    return f"{parts[0]}/{dataset}/{parts[2]}" if len(parts) == 3 else None


def added_in(adapter: Any, arms: Any) -> frozenset[str]:
    """The metrics added to any of the arms' runs (`evh run add-metrics`, RFC-042 E): what `axes.decide` takes as `added`, so
    a limit or a tie-break on one decides nothing. Empty for an adapter that cannot say (a project's own)."""
    of = getattr(adapter, "added_metrics", None)
    return frozenset(k for a in arms for k in of(a)) if callable(of) else frozenset()


def sheet_reads(adapter: Any, model: dict) -> Any:
    """A sheet's guard reader (`_sheet.footer`'s `guard_reads`): the sheet's arms are its tokens, each read as the arm its
    score is read in. None when the sheet's goal has no guard on another dataset."""
    goal = model.get("_goal")
    if not goal or not dataset_axes(goal):
        return None
    arm_id = {a["token"]: model_runs.arm_of(d, m) for a, (d, m) in zip(model["arms"], model["_runs"])}
    reads = Reads(adapter)
    return lambda axis, token: reads(axis, arm_id[token])


def dataset_axes(goal: dict) -> list[dict]:
    """The goal's axes that read another dataset."""
    from evaluation_harness import axes  # noqa: PLC0415

    return [a for a in axes.axes_of(goal) if a.get("dataset") and a["role"] != "ignore"]


class Reads:
    """The guard reads of one decision: `reads(axis, arm)` is a GuardRead. `adapter` is the whole adapter (never one a round
    narrowed to its own runs). `recorded`: None reads live; else the round's `guards` record, which the reader holds to, and
    `round_id` names the round in what it says. `own`: the adapter the decision's own arms are read through (a round's view
    of its runs), which also answers for a guard on the decision's own dataset: that is no other dataset, nothing to record."""

    def __init__(
        self, adapter: Any, recorded: list[dict] | None = None, round_id: str = "", own: Any = None
    ) -> None:
        self.adapter = adapter
        self.own = own if own is not None else adapter
        self.round_id = round_id
        self.frozen = None if recorded is None else {g["axis"]: set(g.get("runs") or []) for g in recorded}
        self._known: set[str] | None = None
        self._read: dict[str, tuple[str, set[str]]] = {}

    def _arms(self) -> set[str]:
        if self._known is None:
            self._known = set(self.adapter.arms())
        return self._known

    def _live_runs(self, arm: str) -> set[str] | None:
        """The ids of the runs an arm has now; None for an adapter that cannot say (a project's own)."""
        dirs = getattr(self.adapter, "_dirs", None)
        return {model_runs.run_of(d).name for d in dirs(arm)} if callable(dirs) else None

    def __call__(self, axis: dict, arm: str) -> GuardRead:
        name, ds = axis["name"], axis["dataset"]
        self._read.setdefault(name, (ds, set()))
        gid = arm_on(arm, ds)
        if gid == arm:
            return GuardRead(self.own.scores(arm), arm, added=added_in(self.own, [arm]))
        # Said alike whatever the live arm has: a closed round's reasons must not show a run made after it closed.
        none = f"no run of it on {ds}" + (
            f" among those {self.round_id} recorded" if self.frozen is not None else ""
        )
        if gid is None or gid not in self._arms():
            return GuardRead(None, gid or arm, (), none)
        live = self._live_runs(gid)
        if self.frozen is None:
            runs = live if live is not None else set()
            adapter = self.adapter
        else:
            kept = self.frozen.get(name, set())
            runs = kept if live is None else kept & live
            if not runs:
                return GuardRead(None, gid, (), none)
            narrow = getattr(self.adapter, "only_runs", None)
            adapter = narrow({gid: runs}) if callable(narrow) and live is not None else self.adapter
        self._read[name][1].update(runs)
        return GuardRead(adapter.scores(gid), gid, tuple(sorted(runs)), added=added_in(adapter, [gid]))

    def record(self) -> list[dict[str, Any]]:
        """`guards: [{axis, dataset, runs}]` as the decision read them, runs sorted: what a round stores when it closes."""
        return [{"axis": n, "dataset": ds, "runs": sorted(r)} for n, (ds, r) in self._read.items()]
