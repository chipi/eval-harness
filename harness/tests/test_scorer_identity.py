#!/usr/bin/env python3
"""A scorer is its code, not its label (RFC-042 H; robotics-evals, 2026-11-28).

    EVAL_STORE=files python tests/test_scorer_identity.py        (and EVAL_STORE=sqlite)

Robotics' shape: four imports of one scorer file, byte-identical at four commits, named by four ids that carry the
repo's HEAD (`batch_scores@<commit>`). Told apart by the id they read "scored by different scorers" and held a
promotion. When both runs record a scorer sha (`--scorer-file`) and the shas are equal, a different id is no different
scorer: the comparison, the round's promotion hold and `same_measurement` read them as one (model.runs.same_scorer), and
the Conditions still show each arm's id. Another script is another scorer. With no sha on either side the id decides, as
before; with one side lacking it the warning names that side and says to pass `--scorer-file`.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
proj = Path(tempfile.mkdtemp(prefix="evh-scorer-identity-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVH_FOR"):
    os.environ.pop(k, None)
os.environ.setdefault("EVAL_STORE", "files")
import _cli  # noqa: E402
from evaluation_harness import _store  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as R  # noqa: E402

env = dict(os.environ, EVAL_BUILD_REF="test-scorer-identity", EVH_ACTOR="person:tester")

SCORER = "def score(output, reference):\n    return {'score': float(output == reference)}\n"
OTHER = "def score(output, reference):\n    return {'score': 0.5 * float(output == reference)}\n"
HEAD = [f"c{n}" * 4 for n in range(1, 5)]


def evh(*args: str):
    _store.close()
    return _cli.run(proj, env, *args)


def out(r) -> str:
    return r.stdout + r.stderr


def values(r) -> dict:
    try:
        return json.loads(r.stdout).get("result") or {}
    except ValueError:
        return {}


def scorer_warnings(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if "different scorers" in ln]


try:
    r = evh("init", "--store", env["EVAL_STORE"])
    check("setup: a project", r.returncode == 0, out(r)[-300:])
    src = proj / "sources" / "d"
    src.mkdir(parents=True)
    for i in range(1, 9):
        (src / f"i{i}.txt").write_text(f"item {i}\n", encoding="utf-8")
    evh("dataset", "create", "--dataset-id", "d_v1", "--source-dir", str(src))
    evh("dataset", "materialize", "--dataset-id", "d_v1")
    r = evh(
        "goal", "create", "g", "--set", "title=G", "--set", "statement=s", "--set", "decision=d",
        "--set", "success_criteria.primary.measure=score", "--set", "success_criteria.primary.direction=higher",
        "--set", "datasets.0.dataset_id=d_v1",
    )  # fmt: skip
    check("setup: a goal", r.returncode == 0, out(r)[-300:])
    (proj / "scorer.py").write_text(SCORER, encoding="utf-8")
    (proj / "scorer_other.py").write_text(OTHER, encoding="utf-8")

    def imp(arm: str, scorer_id: str, file: str | None, bump: float = 0.0) -> None:
        f = proj / f"{arm}.jsonl"
        f.write_text(
            "".join(f'{{"item_id": "i{i}", "score": {(i % 4) / 10 + bump:.2f}}}\n' for i in range(1, 9)),
            encoding="utf-8",
        )
        r = evh(
            "run", "import", "--dataset-id", "d_v1", "--system-id", arm, "--scores", str(f),
            "--primary-metric", "score", "--build-ref", "r1", "--source", "elsewhere",
            "--scorer-id", scorer_id, "--goal", "g", "--run-id", f"{arm}_20261101T000000Z",
            *(["--scorer-file", str(proj / file)] if file else []),
        )  # fmt: skip
        check(f"setup: {arm} imported as {scorer_id}", r.returncode == 0, out(r)[-300:])

    for n, head in enumerate(HEAD, 1):
        imp(f"same_{n}", f"batch_scores@{head}", "scorer.py", 0.01 * n)
    imp("other_script", "batch_scores@e5e5e5", "scorer_other.py", 0.05)
    imp("no_file_a", "batch_scores@f6f6f6", None, 0.02)
    imp("no_file_b", "batch_scores@f7f7f7", None, 0.03)
    imp("no_file_same_id", "batch_scores@f6f6f6", None, 0.04)

    runs = {
        a: f"{a}_20261101T000000Z"
        for a in ("same_1", "same_2", "same_3", "same_4", "other_script", "no_file_a")
    }
    runs |= {a: f"{a}_20261101T000000Z" for a in ("no_file_b", "no_file_same_id")}

    def compare(*arms: str):
        """(the words comparison-show prints, its JSON result)"""
        res = values(evh("comparison", "show", "--runs", ",".join(arms), "--json"))
        return out(evh("comparison", "show", "--runs", ",".join(arms))), res

    # -- one script at four commits is one scorer --------------------------------------------------------------------
    text, res = compare("same_1", "same_2", "same_3", "same_4")
    cond = res.get("conditions") or {}
    named = {d["name"]: d for d in cond.get("differ") or []}
    ids = set((named.get("scorer.id") or {}).get("values", {}).values())
    check(
        "four imports of one scorer file under four ids: the comparison does not say 'different scorers'",
        scorer_warnings(text) == [] and not any("scorer" in w for w in cond.get("warnings") or []),
        (scorer_warnings(text), cond.get("warnings")),
    )
    check(
        "...and the Conditions still show each arm's own id, with the scorer's sha as one value",
        ids == {f"imported:batch_scores@{h}" for h in HEAD} and "scorer.sha256" not in named,
        (sorted(ids), sorted(named)),
    )

    # -- another script is another scorer ----------------------------------------------------------------------------
    text, res = compare("same_1", "other_script")
    check(
        "one file against another script: 'different scorers', whatever the ids",
        len(scorer_warnings(text)) >= 1,
        text[-500:],
    )

    # -- no sha on either side: the id decides, as before ------------------------------------------------------------
    text, res = compare("no_file_a", "no_file_b")
    check(
        "no scorer file on either side, two ids: 'different scorers' (the id decides)",
        scorer_warnings(text) != [],
        text[-400:],
    )
    text, res = compare("no_file_a", "no_file_same_id")
    check(
        "no scorer file on either side, one id: no warning (the id decides)",
        scorer_warnings(text) == [],
        scorer_warnings(text),
    )

    # -- one side without a sha: named ------------------------------------------------------------------------------
    text, res = compare("same_1", "no_file_a")
    line = " ".join(scorer_warnings(text))
    check(
        "a scorer file on one side only: 'different scorers', and the warning names the side with none",
        "no_file_a records no scorer file" in line
        and "same_1" not in line.split("records no scorer file")[0],
        line or text[-500:],
    )
    check(
        "...and its remedy says to pass --scorer-file and to name the scorer by the commit that last changed it",
        "--scorer-file" in line and "commit that last changed" in line,
        line,
    )

    # -- the round's promotion hold reads the same ---------------------------------------------------------------------
    r = evh(
        "round", "open", "--goal", "g", "--dataset", "d_v1", "--keep", "same_1,same_2,same_3,same_4", "--hypothesis", "h"
    )  # fmt: skip
    check("setup: a round of the four arms of one scorer", r.returncode == 0, out(r)[-300:])
    r = evh("round", "evidence", "g", "r1")
    check(
        "round-evidence: arms of one scorer file under four ids are not held for 'different scorers'",
        r.returncode == 0 and "different scorers" not in out(r),
        out(r)[-600:],
    )
    r = evh(
        "round",
        "close",
        "--goal",
        "g",
        "--round",
        "r1",
        "--conclusion",
        "Nothing promoted: the arms share one scorer file.",
    )
    check("setup: the first round closed", r.returncode == 0, out(r)[-300:])
    r = evh(
        "round",
        "open",
        "--goal",
        "g",
        "--dataset",
        "d_v1",
        "--from",
        "r1",
        "--keep",
        "same_1,other_script",
        "--hypothesis",
        "h2",
    )
    check("setup: a round of an arm on each script", r.returncode == 0, out(r)[-300:])
    r = evh("round", "evidence", "g", "r2")
    check(
        "round-evidence: one arm on another script is held, as before",
        "measured by different scorers" in out(r),
        out(r)[-600:],
    )

    # -- same_measurement reads the same function -------------------------------------------------------------------
    def rec(arm: str) -> dict:
        _store.close()
        return dict(R.run(runs[arm]) or {})

    def same(a: str, b: str) -> tuple[bool, list[str]]:
        return R.same_measurement(rec(a), {**rec(b), "system_id": rec(a)["system_id"]})

    check(
        "same_measurement: two runs of one scorer file under two ids are the same measurement",
        same("same_1", "same_2") == (True, []),
        same("same_1", "same_2"),
    )
    check(
        "same_measurement: another script is named 'adapter'; no sha on a side stays 'adapter (not recorded)'",
        same("same_1", "other_script") == (False, ["adapter"])
        and same("no_file_a", "no_file_same_id")[1] == ["adapter (not recorded)"]
        and same("same_1", "no_file_a")[1] == ["adapter (not recorded)"],
        (same("same_1", "other_script"), same("no_file_a", "no_file_same_id"), same("same_1", "no_file_a")),
    )

    def ident(arm: str) -> dict:
        adapter = rec(arm)["fingerprint"]["instrument"]["adapter"] or {}
        return {"id": f"imported:{arm}", "sha256": adapter.get("sha256")}

    check(
        "model.runs.same_scorer: both shas decide; neither sha, the id; one sha, never the same",
        R.same_scorer(ident("same_1"), {**ident("same_2")}) is True
        and R.same_scorer(ident("same_1"), ident("other_script")) is False
        and R.same_scorer({"id": "x", "sha256": None}, {"id": "x", "sha256": None}) is True
        and R.same_scorer({"id": "x", "sha256": None}, {"id": "y", "sha256": None}) is False
        and R.same_scorer({"id": "x", "sha256": None}, {"id": "x", "sha256": "ab" * 32}) is False,
    )
finally:
    _store.close()
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
