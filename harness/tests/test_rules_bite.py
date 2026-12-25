#!/usr/bin/env python3
"""Rules no test noticed when they were broken (review of 2026-12-25): each held here by a case that only the rule decides.

    python tests/test_rules_bite.py

Holm's step-down stops at the first p over its threshold; a run from a dirty tree is not promoted; a bootstrap-t is held
to half the level; a promotion's evidence is tested by its goal's cluster; and CI skips a workflow on main only for one
merge of a pull request whose head it passed on (.github/actions/already-tested), whichever way it was merged.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from evaluation_harness import promote_baseline, stats  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

# ── Holm ────────────────────────────────────────────────────────────────────────────────────────────────────────────
got = stats.holm({"a": 0.030, "b": 0.040, "c": 0.045}, 0.05)
check(
    "Holm stops at the first p over its threshold: 0.045 is under its own 0.05, and is not significant",
    got["c"][0] == 0.05 and not any(ok for _thr, ok in got.values()),
    got,
)
got = stats.holm({"a": 0.010, "b": 0.040, "c": 0.045}, 0.05)
check("... and what came before the stop stands", got["a"][1] and not got["b"][1] and not got["c"][1], got)

# ── the bootstrap-t's half level ────────────────────────────────────────────────────────────────────────────────────
base = {f"i{k:03d}": 0.5 for k in range(120)}
arm = {i: 0.5 + ((k * 37) % 120 - 59.5) / 400 for k, i in enumerate(base)}
between = None
for step in range(1, 80):
    r = stats.noninferior(arm, base, step / 2000)
    if r["p"] is not None and r["level"] < r["p"] <= stats.NONINF_LEVEL:
        between = r
        break
check(
    "a bootstrap-t between half the level and the level does not show it",
    between is not None and between["method"] == "bootstrap-t" and between["verdict"] == "not shown"
    and between["level"] == stats.NONINF_LEVEL / 2,
    between,
)  # fmt: skip


# ── a promotion ─────────────────────────────────────────────────────────────────────────────────────────────────────
def refused(build: dict, **allow: bool) -> str:
    given = {"allow_unknown_build": False, "allow_dirty": False, **allow}
    try:
        promote_baseline._checked_build({"build": build}, "r1", **given)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - the refusal's words are the answer
        return str(exc)
    return ""


dirty = {"ref": "a" * 40, "dirty": True}
check("a run from a dirty tree is not promoted", "DIRTY" in refused(dirty), refused(dirty))
check(
    "... unless the person says so; a clean one is",
    refused(dirty, allow_dirty=True) == "" == refused({**dirty, "dirty": False}),
)

goal = {"goal_id": "g", "datasets": [{"dataset_id": "d", "cluster": "thread"}, {"dataset_id": "other"}]}
prim = {"measure": "ok", "reduce": "majority", "direction": "higher"}
inputs: dict = {}
promote_baseline._goal_pair_inputs(inputs, {"dataset_id": "d"}, goal, prim, None)
plain: dict = {}
promote_baseline._goal_pair_inputs(plain, {"dataset_id": "other"}, goal, prim, None)
check(
    "a promotion's evidence is tested by the goal's cluster on its dataset, its reducer and its direction",
    inputs == {"cluster": "thread", "reduce": "majority", "desc": True} and "cluster" not in plain,
    (inputs, plain),
)

# ── CI's skip after a merge ─────────────────────────────────────────────────────────────────────────────────────────
ACTION = HARNESS.parent / ".github" / "actions" / "already-tested" / "action.yml"
if ACTION.is_file() and shutil.which("bash"):  # a checkout: the package has no workflows
    script = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["runs"]["steps"][0]["run"]
    box = Path(tempfile.mkdtemp(prefix="evh-skip-"))
    fake = """#!/bin/bash
case "$*" in
  *"/pulls "*) echo "7 HEAD" ;;
  *"commits/HEAD "*) echo TREE ;;
  *"commits/MERGE "*parents*) echo "$PARENTS" ;;
  *"commits/MERGE "*) echo "${MERGE_TREE:-TREE}" ;;
  *compare*) echo "${COMPARED:-ahead}" ;;
  "run list"*) echo "completed ${PR_RUN:-success} https://x" ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
"""
    try:
        (box / "gh").write_text(fake, encoding="utf-8")
        (box / "gh").chmod(0o755)

        def skips(parents: str, **more: str) -> bool:
            out = box / "out"
            out.write_text("", encoding="utf-8")
            env = {"PATH": f"{box}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(out), "GITHUB_REPOSITORY": "o/r",
                   "GITHUB_SHA": "MERGE", "EVENT": "push", "REF": "refs/heads/main", "BEFORE": "TIP", "WF": "quality",
                   "PARENTS": parents, **more}  # fmt: skip
            subprocess.run(
                ["bash", "-e", "-o", "pipefail", "-c", script], env=env, capture_output=True, check=True
            )
            return out.read_text(encoding="utf-8").split() == ["skip=true"]

        check(
            "CI skips what passed on the pull request, squashed or merged", skips("TIP") and skips("TIP HEAD")
        )
        check(
            "... and runs for anything else: another parent, another merge, another tree, a head behind main, a red run",
            not any(
                [
                    skips("OLDER"),
                    skips("OLDER HEAD"),
                    skips("TIP OTHER"),
                    skips("TIP HEAD", MERGE_TREE="CHANGED"),
                    skips("TIP HEAD", COMPARED="diverged"),
                    skips("TIP HEAD", PR_RUN="failure"),
                    skips("TIP HEAD", REF="refs/heads/other"),
                ]
            ),
        )
    finally:
        shutil.rmtree(box, ignore_errors=True)
sys.exit(summary())
