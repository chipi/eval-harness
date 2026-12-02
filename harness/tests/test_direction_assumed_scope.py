#!/usr/bin/env python3
"""The "read as higher-is-better" note says what it covers (PLAN_0.9.0 P3).

  EVAL_STORE=files python tests/test_direction_assumed_scope.py        (and EVAL_STORE=sqlite)

A goal's direction applies to the datasets it lists. A measure the goal declares on `tickets_v1` and runs record on
`briefs_v2` with no goal is still nobody's to say: the note appears, and it must name `briefs_v2`, once per view, so a
reader does not take it for a contradiction of the goal.
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _cli  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-assumed-scope-"))
env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-assumed-scope", EVAL_MAX_RETRIES="0")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD"):
    env.pop(k, None)

ADAPTER = """
from types import SimpleNamespace

def call_system(text, params):
    v = float(params["v"])
    return SimpleNamespace(output=f"{v}|x", tokens_in=10, tokens_out=5, cost_usd=v / 100, latency_ms=None, extra={}, meta={})

def score(output, reference):
    return {"weird_score": float(output.split("|")[0])}

PRIMARY_METRIC = "weird_score"
"""


def evh(*args):
    return _cli.run(proj, env, *args)


def said(r) -> str:
    return r.stdout + r.stderr


def notes(r) -> list[str]:
    lines = said(r).splitlines()
    return [x + " " + lines[i + 1].strip() for i, x in enumerate(lines[:-1]) if "which way is better" in x]


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
        (proj / "data" / "models").mkdir()
    shutil.copytree(HARNESS / "tutorial" / "tickets", proj / "tutorial" / "tickets")
    (proj / "weird_adapter.py").write_text(ADAPTER, encoding="utf-8")
    for ds in ("tickets_v1", "briefs_v2"):
        r = evh("dataset", "create", "--dataset-id", ds, "--source-dir", "tutorial/tickets")
        r = r if r.returncode else evh("dataset", "materialize", "--dataset-id", ds)
        check(f"setup: the dataset {ds}", r.returncode == 0, r.stderr[-300:])
    for name, v in (("good", 0.1), ("bad", 0.4)):
        _runstore.write_text(
            proj,
            f"systems/{name}_v1.yaml",
            f"system_id: {name}_v1\nadapter: weird_adapter.py\nparams:\n  v: {v}\n",
        )
        r = evh("run", "create", "--system", f"{name}_v1", "--dataset", "briefs_v2", "--run-id", name)
        check(f"setup: the run {name} on briefs_v2", r.returncode == 0, r.stderr[-300:])
    _runstore.write_text(
        proj,
        "goals/g_weird.yaml",
        'goal_id: g_weird\nschema_version: "0.1"\ntitle: g_weird\nstatement: g_weird\ndecision: g_weird\n'
        "status: active\ndatasets:\n  - dataset_id: tickets_v1\n"
        "success_criteria:\n  primary: {measure: weird_score, direction: higher}\n",
    )

    r = evh("dataset", "leaderboard", "briefs_v2", "--sort", "weird_score")
    got = notes(r)
    check(
        "leaderboard: the note on a dataset the goal does not list names the dataset, once",
        len(got) == 1 and "briefs_v2" in got[0],
        got,
    )
    r = evh("run", "compare", "--baseline", "good", "--candidate", "bad")
    got = notes(r)
    check(
        "run-compare: the note names the dataset the runs are on, once",
        len(got) == 1 and "briefs_v2" in got[0],
        got,
    )
    r = evh("check")
    got = [x for x in r.stdout.splitlines() if "which way is better" in x]
    check(
        "validate: one V14 line for the measure, naming the dataset it covers",
        len(got) == 1 and "briefs_v2" in got[0] and "tickets_v1" not in got[0],
        r.stdout[-800:],
    )
    r = evh("goal", "leaderboard", "g_weird")
    check(
        "goal-leaderboard: the goal declared it, so no note",
        r.returncode == 0 and not notes(r),
        said(r)[-400:],
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
