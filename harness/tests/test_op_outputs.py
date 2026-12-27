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

import hashlib
import io
import json
import os
import re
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
from evaluation_harness.dataset_profile import reference_shape  # noqa: E402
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


def uncalled(operations: Any, texts: list[str]) -> list[str]:
    """Those of `operations` that no text checks an answer of, with `answer_problems("<name>", ...)`."""
    return sorted(
        n for n in operations if not any(re.search(rf"""answer_problems\(\s*["']{n}["']""", t) for t in texts)
    )


#: What an operation that declares a schema cannot be exercised on this project with, and why.
NOT_EXERCISED = {
    "heldout-counts": "needs a dataset with a held-out seal and a capture past its boundary",
    "period-list": "needs a model record with versions (a replay's history)",
    "period-compare": "needs a model record with periods and a captured production",
    "faithfulness-show": "needs a model record and the faithfulness record of a replay",
    "label-mutants": "needs a capture and a label map",
    # Its `to` names a source with a `publish()`, and the only one the harness ships is the Hub's, which needs the
    # network and a Hub login; `tests/test_publish.py` covers it offline against a fake Hub instead.
    "dataset-publish": "needs a source that can publish (the Hub's, online); tests/test_publish.py has the fake",
    "capture-show": "needs a capture (an importer's records)",
    "label-coverage": "needs a capture and a label map",
    "scorer-verdicts": "needs a judge scorer that has judged (evh scorer judge calls its judges)",
    "faithfulness-name": "needs a code record and the faithfulness record of a replay with a disagreement",
    "stats-bootstrap": "needs a classification dataset (its gold a few labels): this project's is summaries",
    "model-onboard": "needs a model server that answers, or an arm that runs a code model; tests/test_model_onboard.py fakes one",
    "study-ask": "needs a running agent study; tests/test_study.py runs one",
    "study-tell": "needs a running agent study and its open ask; tests/test_study.py runs one",
    "study-stop": "needs a study that has not ended; this project's s1 has (tests/test_study.py stops one)",
    "faithfulness-measure": "needs a replay system with code records and production's recorded run; tests/test_replay.py replays one",
    "scorer-judge": "needs a judge scorer and its judges' providers; tests/test_judge_score.py judges with fakes",
    "scorer-validate": "needs a rated dataset and a judge scorer; tests/test_judge_validate.py validates with fakes",
    "study-confirm": "needs a study with a kept trial and a test set; tests/test_study.py confirms one",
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
    # The test side carries a date field, so a sealed side's counts have a field to be allowed (allow-counts).
    _runstore.write_text(proj, "fields/t.yaml", "fieldset_id: t\nfields:\n  - name: opened\n    type: date\n")
    (proj / "opened.csv").write_text(
        "item_id,opened\n" + "".join(f"t{i:02d},2026-11-{i - 11:02d}\n" for i in range(12, 24)),
        encoding="utf-8",
    )
    for ds, side in (("tk_val", "val"), ("tk_test", "test")):
        extra = ("--fieldset", "t", "--fields", "opened.csv") if ds == "tk_test" else ()
        evh("dataset", "create", ds, "--source-dir", f"src_{side}", *extra)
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
    run_ids = {p: next(r for r in runs if r.startswith(p + "_")) for p in ("one_v1", "two_v1")}
    _reads_fixture(run_ids["one_v1"])
    _seal_side()
    return run_ids


def _reads_fixture(run_id: str) -> None:
    """What the typed reads need beyond the runs: tk_val's profile (dataset-items), the judge prompt scorer-create names,
    and a tag set on one of the run's items, named from the failure modes the cases make (fm1)."""
    evh("dataset", "profile", "tk_val")
    (proj / "judge.txt").write_text("Rate the summary from 1 to 5.\n", encoding="utf-8")
    # The records capture-check-importer reads, and the filled sheet label-import reads (batch D3).
    (proj / "recs.jsonl").write_text(
        "".join(
            json.dumps(
                {
                    "id": f"r{i}",
                    "created_at": f"2026-11-0{i}T00:00:00Z",
                    "body": f"record {i}",
                    "outcome": {"verdict": "good" if i % 2 else "bad"},
                }
            )
            + "\n"
            for i in range(1, 4)
        ),
        encoding="utf-8",
    )
    # a past loop's results, as study-import reads them (batch D9a)
    (proj / "results.tsv").write_text(
        "commit\tval_bpb\tmemory_gb\tstatus\tdescription\nabc1234\t0.997\t44.0\tkeep\tbaseline\n"
        "def5678\t0.993\t44.2\tkeep\tbigger lr\n",
        encoding="utf-8",
    )
    # the rules label-from-capture maps the records' outcomes with (batch D6)
    (proj / "map.yaml").write_text(
        "- when: {verdict: good}\n  label: fine\n- when: {verdict: bad}\n  label: broken\n", encoding="utf-8"
    )
    (proj / "scores.jsonl").write_text(
        "".join(json.dumps({"item_id": f"t{i:02d}", "length": i + 1}) + "\n" for i in range(12)),
        encoding="utf-8",
    )  # run-add-metrics (batch D4)
    (proj / "sheet.csv").write_text(
        "item_id,label,note\nt00,first answer,\nt01,second answer,a note\n", encoding="utf-8"
    )
    _runstore.write_text(
        proj,
        "tags/tk_val/x/tags.json",
        json.dumps(
            {
                "kind": "tag-set",
                "dataset_id": "tk_val",
                "set": "x",
                "failure_modes": "fm1",
                "created_at": "2026-12-23T00:00:00Z",
                "runs": {run_id: {"t00": {"modes": ["invented-fact"]}}},
            }
        ),
    )


#: The four notes a field set is proposed from: `fieldset-propose` reads a croissant description of them.
NOTES_CSV = (
    "id,text,label,words\nn1,first note,a,2\nn2,second note,b,2\nn3,third note,a,2\nn4,fourth note,b,2\n"
)


def _column(name: str) -> dict[str, Any]:
    """One croissant field's source: a column of the one file the notes are in."""
    return {"fileObject": {"@id": "notes.csv"}, "extract": {"column": name}}


def _propose_and_expose_fixture() -> None:
    """A croissant description of four notes beside the project, and the `exposure.public_repos` naming the
    project's own checkout: what fieldset-propose reads and what heldout-check searches. Both are on disk at the
    project's root, outside data/, so either store sees the same thing."""
    (proj / "config.yaml").write_text('exposure:\n  public_repos: ["."]\n', encoding="utf-8")
    (proj / "notes.csv").write_text(NOTES_CSV, encoding="utf-8")
    desc = {
        "@type": "sc:Dataset",
        "name": "notes",
        "distribution": [
            {"@type": "cr:FileObject", "@id": "notes.csv", "contentUrl": "notes.csv", "encodingFormat": "text/csv",
             "sha256": hashlib.sha256(NOTES_CSV.encode()).hexdigest()}
        ],
        "recordSet": [
            {"@type": "cr:RecordSet", "name": "default", "field": [
                {"name": "default/id", "dataType": "sc:Text", "source": _column("id")},
                {"name": "default/text", "dataType": "sc:Text", "source": _column("text")},
                {"name": "default/label", "dataType": "sc:Text", "source": _column("label")},
                {"name": "default/words", "dataType": "sc:Integer", "source": _column("words")},
            ]}
        ],
    }  # fmt: skip
    (proj / "croissant.json").write_text(json.dumps(desc), encoding="utf-8")


def _seal_side() -> None:
    """A sealed test side of tk_test with a date field (so its counts may be allowed), a committed hypothesis
    naming it, so allow-counts and unseal have something to act on, and a committed pick waiting on the parent,
    so dataset-extend has one to choose. Everything is committed: an unseal refuses a hypothesis that is not in
    git, and reads the dirt of the whole tree to decide."""
    import subprocess  # noqa: PLC0415

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=proj,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    (proj / ".gitignore").write_text(".build/\n.cache/\n", encoding="utf-8")
    evh("dataset", "split", "tk_test", "--split-by", "hash", "--test", "0.5", "--seal")
    _runstore.write_text(
        proj,
        "systems/seal_cand_v1.yaml",
        "system_id: seal_cand_v1\nparams:\n  provider: echo\n  sentences: 2\n"
        "hypothesis:\n  against: two_v1\n  measure: overlap_f1\n  direction: better\n"
        '  statement: "two sentences summarise a ticket better than one"\n',
    )
    # A pick waiting on the sealed side's parent, which dataset-extend below turns into a next version. It has
    # to come from another dataset: an item already in the one being extended is kept once, and adds nothing.
    with _events.to(io.StringIO()):
        OPS["dataset-pick"].run_job({"dataset_id": "tk_test", "item": ["t12"]})
    _propose_and_expose_fixture()
    git("add", "-A")
    git("commit", "-q", "-m", "fixture")


def result_schema(doc: dict[str, Any], op: Any) -> dict[str, Any]:
    """The schema of the answer's `result` as the OpenAPI description gives it: the one the API's callers read. A
    converted job answers 202 with the job itself, so its result schema is read from the same composition the
    document builds a read's answer from (`openapi.result_schema`)."""
    if op.is_job():
        return openapi.result_schema(op)
    got = doc["paths"][f"{PREFIX}{op.route}"][op.method.lower()]
    return openapi.envelope_of(got["responses"]["200"]["content"]["application/json"]["schema"])[
        "properties"
    ]["result"]


def problems(schema: dict[str, Any], answer: Any) -> list[str]:
    """What is wrong with an answer (through JSON, as it is served) against the schema: its path and the message."""
    served = json.loads(
        json.dumps(answer)
    )  # an answer is JSON as it is (notes.plain): no default to hide what is not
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
        "comparison-crosstab": ({"runs": "runs/tk_val/one_v1,runs/tk_val/two_v1", "crosstab": "failed"}, ("crosstab",)),
        "comparison-items": ({"runs": "runs/tk_val/one_v1,runs/tk_val/two_v1"}, ("items_out",)),
        "sheet-show": ({"dataset": "tk_val", "runs": "runs/tk_val/one_v1,runs/tk_val/two_v1"}, ("rows", "table")),
        "dataset-leaderboard": ({"dataset": "tk_val"}, ("dataset_id", "groups")),
        "stats-pair": ({"dataset": "tk_val", "a": "one_v1", "b": "two_v1"}, ("n", "delta", "verdict")),
        "stats-family": ({"dataset": "tk_val", "a": "two_v1", "against": "one_v1"}, ("family_size", "opponents")),
        "stats-rank-stability": ({"dataset": "tk_val"}, ("rows",)),
        "check": ({}, ("checks",)),
        # The unseal spends look 1 on a committed hypothesis, and refuses a dirty tree: it runs before the jobs
        # below write (a promotion's baseline, a re-score's closing), which dirty it.
        "heldout-unseal": ({"dataset_id": "tk_test_test", "system": "seal_cand_v1", "reason": "the candidate is ready to be tested against its baseline"}, ("look_number", "opened")),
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
        # The built-in folder source over the fixture's ticket folder (on disk in every store; a materialized
        # dir is a database path under sqlite): a preview reads and writes nothing.
        "dataset-preview": ({"source": "folder", "query": json.dumps({"path": str(proj / "src_val")}), "rows": 3}, ("source", "described", "items")),
        # Already materialized by build(): the no-op answer, rebuilt false.
        "dataset-materialize": ({"dataset_id": "tk_val"}, ("dataset_id", "path", "n_items")),
        # Drop two_v1 from the open round, then carry it back through its plain runs; close r2 and open r3 on the
        # baseline the promotion just wrote.
        "round-retire": ({"goal": "g", "round": "r2", "arm": "two_v1", "reason": "the second arm adds nothing here"}, ("arm", "round_id", "reason", "gone")),
        "round-carry": ({"goal": "g", "round": "r2", "arm": "two_v1"}, ("arm", "round_id", "how", "runs")),
        "run-promote": ({"run": runs["one_v1"], "reason": "the kept arm is the one to hold", "allow_dirty": True}, ("goal", "dataset_id", "version", "path", "line", "shown", "system_id")),
        "round-close": ({"goal": "g", "round": "r2", "conclusion": "the round showed the kept arm holds"}, ("goal", "round_id")),
        "round-open": ({"goal": "g", "dataset": "tk_val", "hypothesis": "a third round after the close", "keep": "one_v1"}, ("round_id", "goal", "dataset_id", "path", "starts_from", "carried")),
        # Batch 2a's other converted jobs: a description edit, a waiting pick, and a field the sealed side's
        # counts may group by.
        "dataset-set": ({"dataset_id": "tk_val", "description": "tickets for the output gate"}, ("said",)),
        "dataset-pick": ({"dataset_id": "tk_val", "item": ["t00"]}, ("items",)),
        "heldout-allow-counts": ({"dataset_id": "tk_test_test", "add": "opened", "reason": "group by the opening date"}, ("allowed",)),
        # This batch: a next version built from a waiting pick, a field set proposed from a croissant description,
        # and the held-out side's register written and then searched.
        "dataset-extend": ({"dataset": "tk_val", "dataset_id": "tk_val_v2", "pick": ["tk_test:t12"]}, ("dataset_id", "path", "n_items", "added", "lineage")),
        "fieldset-propose": ({"source": "croissant", "query": json.dumps({"path": str(proj / "croissant.json"), "text": "text", "id": "id"}), "fieldset_id": "notes"}, ("fieldset", "n_fields", "text")),
        "heldout-add": ({"dataset_id": "tk_test_test", "item": [], "what": "read while writing this gate"}, ("added", "exposed")),
        "heldout-check": ({"dataset_id": "tk_test_test"}, ("items", "repos", "named")),
        # Batch 3a, the reads. They come after every job above: the creates and sets among them write records, which
        # dirties the tree the unseal needs clean. A record is made before it is shown, set, listed and its history
        # read, so a list is not checked empty.
        "model-create": ({"model": "m1", "set": {"kind": "llm", "name": "a test model", "aliases": ["m1-echo"]}, "by": "person:test"}, ("id", "record")),
        "model-show": ({"model": "m1"}, ("model", "record", "state")),
        "model-set": ({"model": "m1", "set": {"name": "the test model"}, "by": "person:test"}, ("id", "changed")),
        "deployment-create": ({"model": "m1", "deployment": "local", "set": {"where": "mac"}, "by": "person:test"}, ("id", "record")),
        "deployment-show": ({"model": "m1", "deployment": "local"}, ("model", "deployment", "record", "state")),
        "deployment-set": ({"model": "m1", "deployment": "local", "set": {"backend": "echo"}, "by": "person:test"}, ("id", "changed")),
        "deployment-accept": ({"model": "m1", "deployment": "local", "flag": "no-digest", "why": "a test deployment", "by": "person:test"}, ("id", "changed")),
        "model-list": ({}, ("models",)),
        "failure-modes-create": ({"failure_modes": "fm1", "set": {"modes": [{"id": "invented-fact"}]}, "by": "person:test"}, ("id", "record")),
        "failure-modes-show": ({"failure_modes": "fm1"}, ("failure_modes", "record", "tag_sets")),
        "failure-modes-set": ({"failure_modes": "fm1", "set": {"description": "the gate's modes"}, "by": "person:test"}, ("id", "changed")),
        "failure-modes-list": ({}, ("failure_modes",)),
        "fieldset-create": ({"fieldset": "f2", "set": {"fields": [{"name": "team", "type": "text"}]}, "by": "person:test"}, ("id", "record")),
        "fieldset-show": ({"fieldset": "t"}, ("fieldset", "record", "datasets")),
        "fieldset-set": ({"fieldset": "f2", "set": {"description": "a second set"}, "by": "person:test"}, ("id", "changed")),
        "fieldset-list": ({}, ("fieldsets",)),
        "goal-create": ({"goal": "g2", "set": {"title": "t2", "statement": "s", "decision": "d", "success_criteria": {"primary": {"measure": "overlap_f1", "direction": "higher"}}, "datasets": [{"dataset_id": "tk_val", "role": "validation"}]}, "by": "person:test"}, ("id", "record")),
        "goal-set": ({"goal": "g2", "set": {"title": "t2b"}, "by": "person:test"}, ("id", "changed")),
        "goal-show": ({"goal": "g"}, ("goal", "record")),
        "goal-status": ({"goal": "g"}, ("datasets", "rounds", "next")),
        "goal-leaderboard": ({"goal": "g"}, ("studies", "rounds", "answer", "datasets")),
        "goal-list": ({}, ("goals",)),
        "scorer-create": ({"scorer": "j1", "set": {"kind": "judge", "dataset_id": "tk_val", "judges": [{"id": "e", "system": "one_v1"}], "prompt": {"file": "judge.txt"}, "protocol": {"outputs_per_call": 1, "position_check_fraction": 0.1, "noise_check_fraction": 0.1}}, "by": "person:test"}, ("id", "record")),
        "scorer-show": ({"scorer": "j1"}, ("scorer", "record", "judges", "validation")),
        "scorer-set": ({"scorer": "j1", "set": {"why": "a judge for the gate"}, "by": "person:test"}, ("id", "changed")),
        "scorer-list": ({}, ("scorers",)),
        "system-create": ({"system": "new_v1", "set": {"params": {"provider": "echo", "sentences": 1}}, "by": "person:test"}, ("id", "record")),
        "system-set": ({"system": "new_v1", "set": {"params": {"provider": "echo", "sentences": 2}}, "by": "person:test"}, ("id", "changed")),
        "system-show": ({"system": "one_v1"}, ("system", "record", "file")),
        "system-list": ({}, ("systems",)),
        "system-lineage": ({"dataset": "tk_val"}, ("dataset",)),
        "system-deploy-sheet": ({"system": "one_v1"}, ("system_id", "run_id", "sent")),
        "history": ({"kind": "system", "id": "new_v1"}, ("saves",)),
        "dataset-list": ({}, ("datasets",)),
        "dataset-show": ({"dataset": "tk_val"}, ("record", "parts", "label_sets", "references")),
        "dataset-card": ({"dataset": "tk_val"}, ("card",)),
        "dataset-items": ({"dataset": "tk_val"}, ("rows", "references")),
        "dataset-licences": ({}, ("licences",)),
        "dataset-picks": ({}, ("picks",)),
        "label-list": ({"dataset": "tk_val"}, ("label_sets", "coverage")),
        "label-show": ({"dataset": "tk_val", "set": "g"}, ("record", "references")),
        "tag-list": ({"dataset": "tk_val"}, ("tag_sets",)),
        "tag-show": ({"dataset": "tk_val", "set": "x"}, ("runs", "modes", "record")),
        "reference-list": ({}, ("references",)),
        "reference-show": ({"tier": "gold", "name": "tk_val"}, ("record", "scored_against")),
        "capture-list": ({}, ()),  # this project has no capture: the answer's shape is checked, not its rows
        "heldout-list": ({}, ("sides",)),
        "heldout-looks": ({}, ("sets",)),
        "baseline-list": ({}, ("baselines",)),  # run-promote above made one
        "run-list": ({}, ("runs",)),
        "run-show": ({"run": runs["one_v1"]}, ("run_id", "state")),
        "data-list": ({}, ("overview",)),
        "data-show": ({"path": f"runs/{runs['one_v1']}/run.json"}, ("file",)),
        "search": ({"text": "one_v1"}, ("hits",)),
        "arm-list": ({}, ("arms",)),
        "arm-show": ({"prefix": "runs", "dataset": "tk_val", "system": "one_v1"}, ("arm", "runs", "headline")),
        "comparison-show": ({"runs": "runs/tk_val/one_v1,runs/tk_val/two_v1"}, ("arms", "metrics", "rows")),
        "metric-list": ({}, ("metrics",)),
        "metric-show": ({"metric": "overlap_f1"}, ("metric", "datasets")),
        "view-activity": ({}, ("by_dataset", "by_arm")),
        "view-overview": ({}, ("tiles", "goals")),
        "view-chart": ({"kind": "rank-stability", "dataset": "tk_val"}, ("columns", "rows")),
        # Batch D3, converted jobs: an importer checked, a filled sheet imported, a manifest written over the gold
        # promoted in build(), and the baseline rolled back to the version run-promote wrote above.
        "capture-check-importer": ({"importer": "jsonl", "query": json.dumps({"path": str(proj / "recs.jsonl")})}, ("checks", "records")),
        "label-import": ({"sheet": str(proj / "sheet.csv"), "dataset_id": "tk_val", "set": "owner_x"}, ("set", "n_items")),
        "reference-manifest": ({"reference_id": "gold/tk_val", "source": "s.py", "labelled_by": "the authors", "reason": "these are the yardstick labels"}, ("path", "n_items")),
        "baseline-rollback": ({"goal": "g", "dataset": "tk_val", "to": 1, "reason": "the gate restores the first version"}, ("version", "path")),
        # Batch D4: a prompt version recorded and written out, a setting checked, descriptive metrics added to a run, a
        # capture kept, a label sheet and a blind judging sheet written.
        "prompt-create": ({"name": "summary/user", "text": "Summarise it in a word.", "note": "a third version"}, ("version", "new")),
        "prompt-export": ({"id": "summary/user/" + hashlib.sha256(b"Summarise it in a word.").hexdigest()[:16], "to": str(proj / "out.txt")}, ("id", "bytes")),
        "data-set": ({"path": "systems/one_v1.yaml", "set": {"params.sentences": 3}, "check": True}, ("path", "form")),
        "run-add-metrics": ({"run": runs["one_v1"], "scores": str(proj / "scores.jsonl"), "why": "how long each item is"}, ("metrics", "scores")),
        "capture-create": ({"capture": "c1", "importer": "jsonl", "query": json.dumps({"path": str(proj / "recs.jsonl")})}, ("path", "records")),
        "label-sheet": ({"dataset_id": "tk_val", "out": str(proj / "ls.csv"), "items": "all"}, ("path", "rows")),
        "sheet-export": ({"dataset_id": "tk_val", "runs": "runs/tk_val/one_v1,runs/tk_val/two_v1", "csv": str(proj / "sh.csv"), "fill": "scores"}, ("path", "rows", "key")),
        # Batch D5: a score preview over the goal, the capture above restored, a run's outputs as a label set, the
        # sheet's labels (label-import above) promoted to a silver reference after tk_val is split (the carrying of a reference onto a side is the
        # split-carry capture: gold/tk_val here was rewritten by reference-manifest above, and promotes from no set).
        "goal-score-preview": ({"goal": "g"}, ("datasets", "scorer")),
        "capture-restore": ({"capture": "c1"}, ("records", "path")),
        "label-from-run": ({"run": runs["one_v1"], "set": "model_x", "allow_dirty": True}, ("set", "n_items")),
        "dataset-split": ({"dataset_id": "tk_val", "split_by": "hash", "test": 0.5}, ("sides",)),
        "reference-promote": ({"dataset_id": "tk_val", "labels": "owner_x", "tier": "silver", "reason": "the owner's answers are the yardstick"}, ("reference", "items")),
        # Batch D6: tk_val profiled again, a dataset made from the capture above and its records' outcomes as a rule
        # label set, and a move into the store the project already is in, counted only.
        "dataset-profile": ({"dataset_id": "tk_val"}, ("path", "profile")),
        "dataset-from-capture": ({"capture": "c1", "dataset_id": "cap_ds"}, ("path", "n_items")),
        "label-from-capture": ({"dataset_id": "cap_ds", "capture": "c1", "map": str(proj / "map.yaml"), "set": "rules_x"}, ("set", "labelled")),
        # Batch D13: the capture's records as production's recorded arm on cap_ds, run (fetched just before it).
        "arm-from-capture": ({"dataset_id": "cap_ds", "capture": "c1", "as": "prod_v1", "field": "body"}, ("system", "runs")),
        "data-move": ({"to": os.environ["EVAL_STORE"], "dry_run": True}, ("to",)),
        # Batch D8: the arms' outputs as silver references, calibrated against tk_val's gold (before run-import below:
        # calibrate loads every run's adapter, and an imported run's names none).
        "reference-calibrate": ({"dataset_id": "tk_val"}, ("rows", "reference")),
        # Batch D8b: the format checked (this project is at the release's).
        "migrate": ({"check": True}, ("format", "release_format")),
        # Batch D9a: a past loop's results imported as a closed study.
        "study-import": ({"goal": "g", "study": "s9", "file": str(proj / "results.tsv")}, ("study", "trials")),
        # Batch D11a: a dataset made from the fixture's ticket folder, with its lineage from tk_val.
        "dataset-create": ({"dataset_id": "ds_new", "source_dir": str(proj / "src_val"), "from": "tk_val"}, ("path", "items", "lineage")),
        # catalog-build: the catalog's static pages over this project.
        "catalog-build": ({"out": str(proj / "cat_out")}, ("out", "counts")),
        # run-create: one arm run on tk_val again (the echo provider, $0), and its dry run.
        "run-create": ({"system": "one_v1", "dataset": "tk_val"}, ("runs",)),
        "run-sweep": ({"systems": ["one_v1"], "dataset": "tk_val"}, ("arms", "ranked")),
        "study-run": ({"study": "g/s1", "dry_run": True}, ("study", "sampler", "status")),
        "stats-holdout": ({"dataset_id": "tk_val"}, ("metric", "arms", "significance")),
        # Batch D7: the filled label sheet read back through sheet-import (as a second set), and the scores file as an
        # imported run of an outside system.
        "sheet-import": ({"sheet": str(proj / "sheet.csv"), "dataset_id": "tk_val", "set": "sheet_y"}, ("labels",)),
        "run-import": ({"dataset_id": "tk_val", "system_id": "ext_v1", "scores": str(proj / "scores.jsonl"), "primary_metric": "length", "build_ref": "abc123", "source": "an outside tool", "scorer_id": "outside scorer v1"}, ("run_id", "scores")),
    }  # fmt: skip
    ids = [v["id"] for v in OPS["prompt-show"].call(name="summary/user")["versions"]]
    check("setup: two versions of the prompt", len(ids) == 2, ids)
    cases["prompt-diff"] = ({"a": ids[0], "b": ids[1]}, cases["prompt-diff"][1])
    side = _runstore.read_json(proj, "datasets/tk_test_test.json")
    sealed = sorted(str(it["item_id"]) for it in side["items"])
    check("setup: the sealed side has items to expose", bool(sealed), side.get("dataset_id"))
    cases["heldout-add"] = ({**cases["heldout-add"][0], "item": [sealed[0]]}, cases["heldout-add"][1])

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
    others = [
        p.read_text(encoding="utf-8")
        for p in (HARNESS / "tests").glob("test_*.py")
        if p != Path(__file__).resolve()
    ]
    unchecked = uncalled(NOT_EXERCISED, others)
    check(
        "every operation not exercised here has its answer checked by another test",
        not unchecked,
        f"no answer_problems call for: {unchecked}",
    )
    check(
        "the gate names an operation whose answer no test checks",
        uncalled(["checked", "planted"], ['answer_problems(\n    "checked", answer)']) == ["planted"],
    )

    # What a case needs done just before it, that no earlier case does: a second baseline version to roll back from,
    # the dataset made from the capture fetched.
    before = {
        "arm-from-capture": lambda: OPS["dataset-materialize"].run_job({"dataset_id": "cap_ds"}),
        "baseline-rollback": lambda: OPS["run-promote"].run_job(
            {
                "run": runs["two_v1"],
                "goal": "g",
                "reason": "a second version to roll back from",
                "allow_dirty": True,
            }
        ),
    }
    for name, (kwargs, fields) in cases.items():
        op = OPS[name]
        if name in before:
            with _events.to(io.StringIO()):
                before[name]()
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

    # A field added below the root, which the operation's own schema does not declare.
    planted = op.call(goal="g")
    planted["rounds"][0]["planted"] = 1
    refusing = problems(result_schema(doc, op), planted)
    check(
        "the gate refuses a field the schema does not declare one level down",
        any(x.startswith("rounds/0: ") and "'planted'" in x for x in refusing),
        refusing,
    )

    # A profile's reference has other fields by its shape; this project's gold is text only.
    op = OPS["dataset-items"]
    shaped = op.call(dataset="tk_val")
    for texts in ({"a": "[1]"}, {"a": '{"k": 1}'}, dict.fromkeys("abcd", "yes"), {"a": "a long answer " * 9}):
        shaped["references"] = [{"id": "gold/x", "items": len(texts), **reference_shape(texts)[0]}]
        shaped["references"].append({"id": "gold/y", "shape": "absent", "note": "its texts were not here"})
        refusing = problems(result_schema(doc, op), shaped)
        check(
            f"dataset-items: a {shaped['references'][0]['shape']} reference and an absent one are declared",
            not refusing,
            refusing[:5],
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
