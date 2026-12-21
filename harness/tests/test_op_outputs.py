#!/usr/bin/env python3
"""Every operation that declares a result schema answers with what it declares (the plan's step 5, D2).

    python tests/test_op_outputs.py

In a throwaway project built here ($0, offline, the echo provider): a validation and a test dataset with gold, a goal,
three arms run, a grid study that opened and closed round r1, a plain round r2 with two arms in play, and two versions of
a prompt. Each operation that declares an `output` is called as the API calls it (`Op.call`, so with its notes) and its
answer, through JSON, is checked against the result schema the OpenAPI description gives it (the declared schema with the
notes every answer has). The gate refuses an answer that does not match: shown on a schema that asks for a number where
the answer has a string. An operation that declares a schema and has neither a case here nor a reason it cannot be
exercised on this project fails; the operations that declare none are counted, so what is left to type is visible.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

proj = Path(tempfile.mkdtemp(prefix="evh-opoutputs-"))
os.environ.update(EVAL_HOME=str(proj), EVAL_BUILD_REF="test-op-outputs", EVH_ACTOR="person:test")
os.environ.setdefault("EVAL_STORE", "files")
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVH_FOR", "EVH_PUBLIC"):
    os.environ.pop(k, None)

import _cli  # noqa: E402
import _runstore  # noqa: E402
import jsonschema  # noqa: E402
from evaluation_harness import _events, _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import datasets as _datasets  # noqa: E402
from evaluation_harness.ops import OPS, openapi  # noqa: E402

PREFIX = "/api/v1"
WORDS = [
    "alpha",
    "beta",
    "gamma",
    "delta",
    "epsilon",
    "zeta",
    "eta",
    "theta",
    "iota",
    "kappa",
    "lambda",
    "mu",
    "nu",
    "xi",
    "omicron",
    "pi",
    "rho",
    "sigma",
    "tau",
]
#: What an operation that declares a schema cannot be exercised on this project with, and why.
NOT_EXERCISED = {
    "heldout-counts": "needs a dataset with a held-out seal and a capture past its boundary",
    "period-list": "needs a model record with versions (a replay's history)",
    "period-compare": "needs a model record with periods and a captured production",
    "faithfulness-show": "needs a model record and the faithfulness record of a replay",
    "label-mutants": "needs a capture and a label map",
}


def evh(*args: str) -> Any:
    """`evh <args>` in the project; a failure is a failed check, with what it said."""
    r = _cli.run(proj, dict(os.environ), *args)
    check(f"setup: evh {' '.join(args[:3])}", r.returncode == 0, (r.stdout + r.stderr)[-300:])
    return r


def build() -> dict[str, str]:
    """The project; the run ids its cases name."""
    for side, rng in (("val", range(12)), ("test", range(12, 24))):
        src, gold = proj / f"src_{side}", proj / f"gold_{side}"
        src.mkdir(parents=True)
        gold.mkdir()
        for i in rng:
            s = [
                f"Ticket{i} " + " ".join(WORDS[(i + j * 3 + w) % len(WORDS)] for w in range(5)) + "."
                for j in range(4)
            ]
            (src / f"t{i:02d}.txt").write_text(" ".join(s) + "\n", encoding="utf-8")
            (gold / f"t{i:02d}.txt").write_text(" ".join(s[:2]) + "\n", encoding="utf-8")
    (proj / "data" / "systems").mkdir(parents=True)
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    for ds, side in (("tk_val", "val"), ("tk_test", "test")):
        evh("dataset", "create", ds, "--source-dir", f"src_{side}")
        evh("dataset", "materialize", ds)
        evh("label", "import", ds, "g", "--sheet", f"gold_{side}", "--by", "t")
        evh(
            "reference", "promote", ds, "--labels", "g", "--tier", "gold",
            "--reason", "the first two sentences", "--by", "t",
        )  # fmt: skip
    _runstore.write_text(
        proj,
        "goals/g.yaml",
        "goal_id: g\ntitle: t\nstatement: s\ndecision: d\n"
        "success_criteria: {primary: {measure: overlap_f1, direction: higher}}\n"
        "datasets:\n  - {dataset_id: tk_val, role: validation}\n  - {dataset_id: tk_test, role: test}\n",
    )  # fmt: skip
    for name, sentences in (("one_v1", 1), ("two_v1", 2)):
        _runstore.write_text(
            proj,
            f"systems/{name}.yaml",
            f"system_id: {name}\nparams:\n  provider: echo\n  sentences: {sentences}\n",
        )
    evh("run", "create", "--system", "one_v1", "--dataset", "tk_val", "--goal", "g")
    (proj / "grid.yaml").write_text(
        "dataset: tk_val\nbaseline: {system: one_v1}\nmeasure: overlap_f1\nsampler: grid\n"
        "accept: {point: {min_gain: 0}}\nstop: {trials: 5}\n"
        "space:\n  groups:\n    - {name: length, reason: how much to keep, params: {sentences: [2, 3, 4]}}\n",
        encoding="utf-8",
    )
    evh("study", "run", "g/s1", "--spec", "grid.yaml")
    evh(
        "round",
        "open",
        "g",
        "--dataset",
        "tk_val",
        "--hypothesis",
        "a plain round beside the study",
        "--keep",
        "one_v1",
    )
    evh("run", "create", "--system", "two_v1", "--dataset", "tk_val", "--goal", "g", "--round", "r2")
    # Two versions of one prompt: a run records each, the edit between them makes the second.
    (proj / "prompts").mkdir()
    (proj / "prompts" / "user.txt").write_text("Summarise in one line.\n", encoding="utf-8")
    _runstore.write_text(
        proj,
        "systems/p1_v1.yaml",
        "system_id: p1_v1\nprompts:\n  summary/user: {file: prompts/user.txt}\nparams:\n  provider: echo\n  sentences: 2\n",
    )
    evh("run", "create", "--system", "p1_v1", "--dataset", "tk_val")
    (proj / "prompts" / "user.txt").write_text("Summarise in one short line.\n", encoding="utf-8")
    evh("run", "create", "--system", "p1_v1", "--dataset", "tk_val")
    runs = sorted(_runstore.listdir(proj, "runs"))
    return {p: next(r for r in runs if r.startswith(p + "_")) for p in ("one_v1", "two_v1")}


def result_schema(doc: dict[str, Any], op: Any) -> dict[str, Any]:
    """The schema of the answer's `result` as the OpenAPI description gives it: the one the API's callers read. A
    converted job answers 202 with the job itself, so its result schema is read from the same composition the
    document builds a read's answer from (`openapi.result_schema`)."""
    if op.is_job():
        return openapi.result_schema(op)
    got = doc["paths"][f"{PREFIX}{op.route}"][op.method.lower()]
    return got["responses"]["200"]["content"]["application/json"]["schema"]["properties"]["result"]


def problems(schema: dict[str, Any], answer: Any) -> list[str]:
    """What is wrong with an answer (through JSON, as it is served) against the schema: its path and the message."""
    served = json.loads(json.dumps(answer, default=str))
    return [
        f"{'/'.join(map(str, e.path)) or '(the answer)'}: {e.message[:160]}"
        for e in jsonschema.Draft202012Validator(schema).iter_errors(served)
    ]


def filled(answer: dict[str, Any], *fields: str) -> bool:
    """Whether each field, a dotted path, holds something (a list with an item, an object with a key, a text)."""
    for f in fields:
        v: Any = answer
        for part in f.split("."):
            v = v.get(part) if isinstance(v, dict) else None
        if not v:
            return False
    return True


try:
    runs = build()
    cases: dict[str, tuple[dict[str, Any], tuple[str, ...]]] = {
        # (the inputs, the fields of the answer that must hold something: a gate over an empty answer proves little)
        "round-list": ({"goal": "g"}, ("rounds",)),
        "round-show": ({"goal": "g", "round": "r1"}, ("round.arms", "round.conclusion", "round.harness")),
        "round-evidence": ({"goal": "g", "round": "r2"}, ("arms", "rows", "leader", "suggest", "cost_per_item")),
        "prompt-list": ({}, ("prompts",)),
        "prompt-show": ({"name": "summary/user", "text": True}, ("versions",)),
        "prompt-diff": ({"a": "", "b": ""}, ("diff", "runs")),  # the ids are read from prompt-show below
        "study-list": ({"goal": "g"}, ("studies",)),
        "study-show": ({"goal": "g", "study": "s1"}, ("rows", "trials", "spec", "best", "end", "trial_systems")),
        "comparison-crosstab": ({"runs": "runs/tk_val/one_v1,runs/tk_val/two_v1", "crosstab": "failed"}, ("blocks",)),
        "comparison-items": ({"runs": "runs/tk_val/one_v1,runs/tk_val/two_v1"}, ("blocks",)),
        "sheet-show": ({"dataset": "tk_val", "runs": "runs/tk_val/one_v1,runs/tk_val/two_v1"}, ("blocks",)),
        "dataset-leaderboard": ({"dataset": "tk_val"}, ("blocks",)),
        "stats-pair": ({"dataset": "tk_val", "a": "one_v1", "b": "two_v1"}, ("blocks",)),
        "stats-family": ({"dataset": "tk_val", "a": "two_v1", "against": "one_v1"}, ("blocks",)),
        "stats-rank-stability": ({"dataset": "tk_val"}, ("rows",)),
        "check": ({}, ("blocks",)),
        "run-compare": ({"baseline": runs["one_v1"], "candidate": runs["two_v1"]}, ("metrics", "fingerprint")),
        # A converted job (B4/M8): its answer is what the job's worker writes to `result.json`, so it is checked
        # against the same schema a read's answer is, not printed and scraped. Dry run: it deletes nothing.
        "data-delete": ({"path": f"runs/{runs['one_v1']}", "dry_run": True}, ("path", "kind", "dry_run")),
        # A smoke spends, so it is one item, records nothing, and names no round (it would reserve on one).
        "arm-smoke": ({"system": "p1_v1", "dataset": "tk_val", "items": 1, "no_record": True}, ("status", "calls")),
        # A re-score spends nothing: the run is already scored by this tree's scorer, so it reads the score held.
        "run-rescore": ({"dataset_id": "tk_val", "match": "one_v1"}, ("rescored", "closing")),
        # The echo arms record $0 and carry no provider bill, so they read in no_bill, not in the billed rows.
        "run-cost": ({"dataset_id": "tk_val"}, ("no_bill",)),
        # The built-in folder source over the materialized dataset: a preview reads and writes nothing.
        "dataset-preview": ({"source": "folder", "query": json.dumps({"path": str(_datasets.materialized_dir("tk_val"))}), "rows": 3}, ("source", "described", "items")),
        # Already materialized by build(): the no-op answer, rebuilt false.
        "dataset-materialize": ({"dataset_id": "tk_val"}, ("dataset_id", "path", "n_items")),
        # Drop two_v1 from the open round, then carry it back through its plain runs; close r2 and open r3 on the
        # baseline the promotion just wrote.
        "round-retire": ({"goal": "g", "round": "r2", "arm": "two_v1", "reason": "the second arm adds nothing here"}, ("arm", "round_id", "reason", "gone")),
        "round-carry": ({"goal": "g", "round": "r2", "arm": "two_v1"}, ("arm", "round_id", "how", "runs")),
        "run-promote": ({"run": runs["one_v1"], "reason": "the kept arm is the one to hold", "allow_dirty": True}, ("goal", "dataset_id", "version", "path", "line", "shown", "system_id")),
        "round-close": ({"goal": "g", "round": "r2", "conclusion": "the round showed the kept arm holds"}, ("goal", "round_id")),
        "round-open": ({"goal": "g", "dataset": "tk_val", "hypothesis": "a third round after the close", "keep": "one_v1"}, ("round_id", "goal", "dataset_id", "path", "starts_from", "carried")),
    }  # fmt: skip
    ids = [v["id"] for v in OPS["prompt-show"].call(name="summary/user")["versions"]]
    check("setup: two versions of the prompt", len(ids) == 2, ids)
    cases["prompt-diff"] = ({"a": ids[0], "b": ids[1]}, cases["prompt-diff"][1])

    doc = openapi.document()
    declared = sorted(op.name for op in OPS.values() if op.output)
    unknown = [n for n in declared if n not in cases and n not in NOT_EXERCISED]
    check(
        "every operation that declares a result schema has a case here, or a reason it cannot be exercised",
        not unknown,
        f"no case for: {unknown}",
    )
    stale = [n for n in (*cases, *NOT_EXERCISED) if n not in declared]
    check("every case here is an operation that declares a result schema", not stale, stale)

    for name, (kwargs, fields) in cases.items():
        op = OPS[name]
        # A converted job's answer is its core run's dict with its notes, as the job's worker writes it to
        # `result.json`; its events go to the job's log, so here they go to a sink. A read answers through `call`.
        if op.is_job():
            with _events.to(io.StringIO()):
                answer = op.run_job(dict(kwargs))
        else:
            answer = op.call(**kwargs)
        bad = problems(result_schema(doc, op), answer)
        check(f"{name}: its answer is what its schema declares", not bad, bad[:5])
        check(
            f"{name}: its answer is not empty on this project ({', '.join(fields)})",
            filled(answer, *fields),
            json.dumps(answer, default=str)[:300],
        )

    # The gate fails on an answer that is not the schema's: one asking for a number where the answer has a string.
    op = OPS["round-list"]
    wrong = {**op.output, "properties": {**op.output["properties"], "goal": {"type": "number"}}}
    OPS_real = openapi.OPS
    try:
        openapi.OPS = {**OPS_real, op.name: replace(op, output=wrong)}
        refusing = problems(result_schema(openapi.document(), op), op.call(goal="g"))
    finally:
        openapi.OPS = OPS_real
    check(
        "the gate refuses an answer that does not match its schema (a string where a number is declared)",
        any(x.startswith("goal: ") for x in refusing),
        refusing,
    )

    # The same gate over a converted job: a schema that asks for a number where its answer has a string.
    op = OPS["data-delete"]
    wrong = {**op.output, "properties": {**op.output["properties"], "path": {"type": "number"}}}
    with _events.to(io.StringIO()):
        answer = op.run_job({"path": f"runs/{runs['one_v1']}", "dry_run": True})
    refusing = problems(result_schema(doc, replace(op, output=wrong)), answer)
    check(
        "the gate refuses a converted job's answer that does not match its schema",
        any(x.startswith("path: ") for x in refusing),
        refusing,
    )

    typed = len([op for op in OPS.values() if op.output])
    untyped = sorted(op.name for op in OPS.values() if not op.output)
    print(
        f"\n{len(untyped)} of {len(untyped) + typed} operations declare no result schema yet "
        f"(not yet typed, not checked here); {len(NOT_EXERCISED)} that do cannot be exercised on this project: "
        + ", ".join(sorted(NOT_EXERCISED))
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
