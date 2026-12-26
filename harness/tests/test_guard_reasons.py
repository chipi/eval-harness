#!/usr/bin/env python3
"""A promotion reads the goal's limits for the arm the goal page reads, and never takes "not found" for "within": $0, offline.

    python tests/test_guard_reasons.py

A beta's promotion (0.9.0) of a run out on a `false_alarm` limit went through: its arm (the plain label) was superseded
on the goal page by its re-score's arm, `guard_reasons` found no row for it and answered [] ("within every limit"). Here
`promote_baseline.guard_reasons` is asked about such a run with the goal page's reads stubbed: the re-score's row is read
in its place, and an arm the page has no row for is refused, naming why.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from evaluation_harness import axes, catalog_adapter, promote_baseline  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import goal_views  # noqa: E402

DS, MEASURED, RESCORED = "d1", "runs/d1/stub_v1", "rescored-5f2c057c/d1/stub_v1"
OUT = ["false_alarm 1.0000 worse than the baseline (p 0.00145)"]
RUN = {"run_id": "stub_v1_20261031T072417Z", "dataset_id": DS, "system_id": "stub_v1"}
GOAL = {
    "goal_id": "g",
    "success_criteria": {"axes": {"false_alarm": {"measure": "false_alarm", "limit": "baseline"}}},
}


def stub(rows: list[str], superseded: dict[str, str]) -> None:
    """The goal page as `guard_reasons` reads it: these rows in the dataset's group, out on OUT; these arms superseded."""
    arms = [{"arm": a, **({"superseded_by": s} if s else {})} for a, s in superseded.items()]
    goal_views.by_dataset = lambda _A, _ds: {DS: {"arms": arms}}  # type: ignore[assignment,misc]
    goal_views.dataset_groups = lambda _A, _by, _ds, _g: [  # type: ignore[assignment,misc]
        {"rows": [{"arm": r} for r in rows], "dec": {"guards": dict.fromkeys(rows, OUT)}}
    ]


def reasons() -> Any:
    return promote_baseline.guard_reasons(RUN, "g", GOAL, None)


axes.limited = lambda _g: True  # type: ignore[assignment]
catalog_adapter.load_catalog_adapter = lambda _p: None  # type: ignore[assignment,misc]
promote_baseline._baselines.score_of = lambda _run, _ref: {"label": ""}  # type: ignore[assignment,misc]
promote_baseline.model_runs.arm_of = lambda _score, _m: MEASURED  # type: ignore[assignment,misc]

stub([MEASURED], {MEASURED: ""})
check("an arm the page reads as it is: its limits", reasons() == OUT, reasons())

stub([RESCORED], {MEASURED: RESCORED, RESCORED: ""})
got = reasons()
check(
    "an arm the page reads through its re-score: the re-score's limits, not [] (the beta's bypass)",
    got == OUT,
    got,
)

stub(["runs/d1/other_v1"], {MEASURED: ""})
got = reasons()
check(
    "an arm the page has no row for: a reason that its limits could not be read, never [] (within every limit)",
    len(got) == 1 and "could not be read" in got[0] and MEASURED in got[0],
    got,
)

promote_baseline._baselines.score_of = lambda _run, _ref: None  # type: ignore[assignment,misc]
got = reasons()
check(
    "a run with no score to read: refused the same way", len(got) == 1 and "could not be read" in got[0], got
)

sys.exit(summary())
