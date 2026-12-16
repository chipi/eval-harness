#!/usr/bin/env python3
"""An imported run scored again against another reference (a dataset relabelled), and a baseline per reference.

    python tests/test_import_onto.py

In a throwaway project on the tutorial's six tickets ($0, offline, nothing called): two systems imported with no
reference (the project's first labels), then each run given a second score against silver/tickets_v1 with `import-run
--onto`. The run stays one run (validate V8), the goal page keeps the two references apart, and the refusals are in
words. A baseline promoted from each reference's score is that reference's: `limit: baseline` in each group reads its
own, and promoting one never replaces the other's.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _cli

proj = Path(tempfile.mkdtemp(prefix="evh-import-onto-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_BUILD_REF"):
    os.environ.pop(k, None)
env = {**os.environ, "EVH_ACTOR": "person:tester"}

import _cli  # noqa: E402
from evaluation_harness import _format, _store  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as _R  # noqa: E402

KIT = HARNESS / "tutorial"
GOAL = """goal_id: g
schema_version: "0.1"
title: Ticket summaries, relabelled
statement: Which summariser, on the first labels and on the relabelled ones.
status: active
decision: Which summariser to use.
output_contract:
  - {id: line, format: paragraph}
success_criteria:
  primary: {measure: f1, direction: higher}
  min_items: 6
  axes:
    miss: {direction: lower, limit: baseline, compare: mean}
datasets:
  - {dataset_id: tickets_v1, role: validation}
"""


def evh(*args):
    return _cli.run(proj, env, *args)


def out(r):
    return (r.stdout + r.stderr)[-700:]


def scores_file(name, rows):
    f = side / f"{name}.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return f


def imported(system, rows, *extra):
    return evh(
        "import-run", "--dataset-id", "tickets_v1", "--system-id", system, "--scores", scores_file(system, rows),
        "--primary-metric", "f1", "--build-ref", "pipeline-1", "--source", "their pipeline", "--scorer-id", "labels-v1",
        *extra,
    )  # fmt: skip


def board():
    r = evh("goal-leaderboard", "g", "--json")
    return r, (json.loads(r.stdout)["result"] if r.returncode == 0 else {})


side = Path(tempfile.mkdtemp(prefix="evh-import-onto-scores-"))
try:
    data = proj / "data"
    # Through the store: on the sqlite store a setting is a row, not a file beside the database.
    _store.write_text(data / _format.NAME, f"format: {_format.FORMAT}\n")
    _store.write_text(data / "goals" / "g.yaml", GOAL)
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    r = evh("dataset-create", "--dataset-id", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset-materialize", "--dataset-id", "tickets_v1")
    check("setup: the tutorial's six tickets, frozen", r.returncode == 0, out(r))
    items = [
        it["item_id"] for it in json.loads(_store.read_text(data / "datasets" / "tickets_v1.json"))["items"]
    ]
    for s in ("sys_a", "sys_b"):
        _store.write_text(data / "systems" / f"{s}.yaml", f"system_id: {s}\nparams: {{}}\n")

    # On the first labels a is better; on the relabelled ones b is, and a misses more.
    v1 = {
        "sys_a": [{"item_id": i, "f1": 0.9 - 0.01 * k, "miss": 0.1} for k, i in enumerate(items)],
        "sys_b": [{"item_id": i, "f1": 0.5 - 0.01 * k, "miss": 0.3} for k, i in enumerate(items)],
    }
    v2 = {
        "sys_a": [{"item_id": i, "f1": 0.4 - 0.01 * k, "miss": 0.2} for k, i in enumerate(items)],
        "sys_b": [{"item_id": i, "f1": 0.8 - 0.01 * k, "miss": 0.15} for k, i in enumerate(items)],
    }
    for s in ("sys_a", "sys_b"):
        r = imported(s, v1[s], "--run-id", f"{s}_r1", "--goal", "g")
        check(f"setup: {s} imported on the first labels (no reference)", r.returncode == 0, out(r))

    # ── part 1: a second score on the run, against another reference ──────────────────────────────────────────
    def onto(s, *extra):
        return imported(s, v2[s], "--onto", f"{s}_r1", "--reference-id", "silver/tickets_v1", *extra)

    r = onto("sys_a")
    keys = sorted(sd.name for sd in _R.scores_of("sys_a_r1"))
    check(
        "import-run --onto: the run holds a second score, against the new reference; still one run",
        r.returncode == 0
        and len(keys) == 2
        and any(k.endswith("silver~tickets_v1") or "silver" in k for k in keys)
        and len([d for d in _R.run_ids() if d.startswith("sys_a")]) == 1,
        (keys, out(r)),
    )
    fs = _R.first_score("sys_a_r1")
    first = (_R.record(fs) if fs else None) or {}
    check(
        "import-run --onto: the run's first score is as it was",
        first.get("scores", {}).get("f1") == round(sum(x["f1"] for x in v1["sys_a"]) / 6, 6),
        first.get("scores"),
    )
    r = onto("sys_a")
    check(
        "import-run --onto: a reference the run is already scored against is refused, nothing written",
        r.returncode != 0
        and "already scored against silver/tickets_v1" in r.stderr
        and len(_R.scores_of("sys_a_r1")) == 2,
        out(r),
    )
    r = imported("sys_a", v2["sys_a"], "--onto", "sys_a_r1")
    check(
        "import-run --onto without --reference-id: refused",
        r.returncode != 0 and "--reference-id" in r.stderr,
        out(r),
    )
    r = imported("sys_a", v2["sys_a"], "--onto", "sys_b_r1", "--reference-id", "silver/tickets_v1")
    check(
        "import-run --onto another system's run: refused",
        r.returncode != 0 and "not sys_a" in r.stderr,
        out(r),
    )
    r = imported("sys_a", v2["sys_a"], "--onto", "nope", "--reference-id", "silver/tickets_v1")
    check(
        "import-run --onto a run that is not there: refused",
        r.returncode != 0 and "no such run" in r.stderr,
        out(r),
    )
    r = onto("sys_b")
    check("setup: sys_b scored again too", r.returncode == 0, out(r))

    v = evh("validate")
    check(
        "validate: V8 holds (one run per system), and the project passes",
        "FAIL V8" not in v.stdout and "VALIDATION PASSED" in v.stdout,
        v.stdout[-900:],
    )
    r, res = board()
    groups = {g["scored_against"]: g for d in res.get("datasets", []) for g in d.get("groups", [])}
    check(
        "goal-leaderboard: the two references are two groups, each with both systems",
        set(groups) == {"no reference", "silver/tickets_v1"}
        and all(len(g.get("rows") or g.get("arms") or []) == 2 for g in groups.values()),
        (sorted(groups), out(r)),
    )
    # ── part 2: a baseline per reference ───────────────────────────────────────────────────────────────────────
    from evaluation_harness import _baselines

    def promote(*extra):
        return evh(
            "run-promote", "--run", "sys_a_r1", "--goal", "g", "--reason", "the system production runs today",
            "--allow-dirty", *extra,
        )  # fmt: skip

    r = promote()
    check("setup: sys_a's first score promoted, the goal's baseline", r.returncode == 0, out(r))
    r, res = board()
    groups = {g["scored_against"]: g for d in res.get("datasets", []) for g in d.get("groups", [])}
    silver, plain = groups.get("silver/tickets_v1") or {}, groups.get("no reference") or {}
    check(
        "goal-leaderboard: the baseline promoted on the first labels is that group's, and the relabelled group has none",
        plain.get("baseline") == "runs/tickets_v1/sys_a" and not silver.get("baseline"),
        (plain.get("baseline"), silver.get("baseline")),
    )
    check(
        "a group the baseline is not in: `limit: baseline` applies no limit, and says so",
        any("this group has none promoted" in w for w in silver.get("why") or []),
        silver.get("why"),
    )

    r = promote("--reference", "silver/tickets_v2")
    check(
        "run-promote --reference the run is not scored against: refused, naming the ones it is",
        r.returncode != 0
        and "no score against silver/tickets_v2" in r.stderr
        and "silver/tickets_v1" in r.stderr,
        out(r),
    )
    r = promote("--reference", "silver/tickets_v1")
    vs = _baselines.versions("g", "tickets_v1")
    check(
        "run-promote --reference: a version against the new reference, replacing none (the other reference's stays)",
        r.returncode == 0
        and [(v["version"], v.get("reference"), v.get("replaces")) for v in vs]
        == [(1, "", None), (2, "silver/tickets_v1", None)]
        and len(_baselines.current_per_reference("g", "tickets_v1")) == 2,
        ([(v["version"], v.get("reference"), v.get("replaces")) for v in vs], out(r)),
    )
    r, res = board()
    groups = {g["scored_against"]: g for d in res.get("datasets", []) for g in d.get("groups", [])}
    silver, plain = groups.get("silver/tickets_v1") or {}, groups.get("no reference") or {}
    check(
        "goal-leaderboard: each group's baseline is its own reference's",
        plain.get("baseline") == "runs/tickets_v1/sys_a"
        and silver.get("baseline") == "silver-tickets-v1/tickets_v1/sys_a",
        (plain.get("baseline"), silver.get("baseline")),
    )
    check(
        "`limit: baseline` reads each group's own: sys_b is within it on the relabelled data (0.15 against the v2 "
        "baseline's 0.2), and out on the first (0.3 against 0.1)",
        not any("sys_b" in w and "miss" in w for w in silver.get("why") or [])
        and any("sys_b" in w and "miss" in w for w in plain.get("why") or []),
        (silver.get("why"), plain.get("why")),
    )
    r = promote()
    vs = _baselines.versions("g", "tickets_v1")
    check(
        "promoting on the first labels again replaces that reference's version (1), not the relabelled one's (2)",
        r.returncode == 0 and (vs[-1].get("reference"), vs[-1].get("replaces")) == ("", 1),
        ([(v["version"], v.get("reference"), v.get("replaces")) for v in vs], out(r)),
    )
    v = evh("validate")
    check(
        "validate: the baselines pass their schema (V1) and V6",
        "VALIDATION PASSED" in v.stdout,
        v.stdout[-900:],
    )

    # ── part 3: a round on the relabelled reference ────────────────────────────────────────────────────────────
    # The two references' baselines are different runs: sys_b on the relabelled data, sys_a on the first labels (latest).
    r = evh("run-promote", "--run", "sys_b_r1", "--goal", "g", "--reason", "the better one on the relabelled data",
            "--allow-dirty", "--reference", "silver/tickets_v1")  # fmt: skip
    r = r if r.returncode else promote()
    check(
        "setup: sys_b the relabelled data's baseline, sys_a the first labels' (latest)",
        r.returncode == 0,
        out(r),
    )

    def evidence(rid):
        e = evh("round-evidence", "g", rid, "--json")
        return json.loads(e.stdout)["result"] if e.returncode == 0 else {"error": out(e)}

    r = evh("round-open", "--goal", "g", "--dataset", "tickets_v1", "--hypothesis", "the relabelled data changes the pick",
            "--keep", "sys_a,sys_b", "--reference", "silver/tickets_v2")  # fmt: skip
    check(
        "round-open --reference the goal has no baseline against: refused, naming the ones it has",
        r.returncode != 0
        and "no baseline on tickets_v1 against it" in r.stderr
        and "silver/tickets_v1" in r.stderr,
        out(r),
    )
    r = evh("round-open", "--goal", "g", "--dataset", "tickets_v1", "--hypothesis", "the relabelled data changes the pick",
            "--keep", "sys_a", "--reference", "silver/tickets_v1")  # fmt: skip
    rid = "r1"
    c = evh("round-carry", "--goal", "g", "--round", rid, "--arm", "sys_b")
    check("round-carry into a round that reads a reference: carried", c.returncode == 0, out(c))
    ev = evidence(rid)
    check(
        "round-open --reference: the round starts from that reference's baseline; its kept arm, and the one carried in "
        "after, read against it",
        r.returncode == 0
        and ev.get("baseline_arm") == "silver-tickets-v1/tickets_v1/sys_b"
        and sorted(ev.get("arms") or [])
        == ["silver-tickets-v1/tickets_v1/sys_a", "silver-tickets-v1/tickets_v1/sys_b"],
        (ev.get("baseline_arm"), ev.get("arms"), out(r)),
    )
    r = evh("round-close", "--goal", "g", "--round", rid, "--conclusion", "sys_b stays the relabelled data's pick",
            "--promote", "sys_b_r1")  # fmt: skip
    vs = _baselines.versions("g", "tickets_v1")
    check(
        "round-close --promote: the run's score against the round's reference is promoted, as that reference's",
        r.returncode == 0
        and (vs[-1].get("promoted_from"), vs[-1].get("reference")) == ("sys_b_r1", "silver/tickets_v1"),
        ([(v["version"], v.get("promoted_from"), v.get("reference")) for v in vs], out(r)),
    )
    r = evh("round-open", "--goal", "g", "--dataset", "tickets_v1", "--hypothesis", "the first labels again, unchanged",
            "--keep", "sys_a,sys_b")  # fmt: skip
    rid2 = "r2"
    ev = evidence(rid2)
    check(
        "round-open with no --reference: the latest promoted (sys_b), read on the round's own reference (the plain "
        "scores), and a note naming both references",
        r.returncode == 0
        and "against each of" in r.stdout
        and ev.get("baseline_arm") == "runs/tickets_v1/sys_b",
        (ev.get("baseline_arm"), out(r)),
    )

    # Versions written before they recorded a reference read as they always did, whatever their runs' first scores
    # were against: each replaces the one before it, and the latest is the line's only one.
    r = imported("sys_c", v2["sys_b"], "--run-id", "sys_c_r1", "--reference-id", "silver/tickets_v1")
    check("setup: a run whose first score is against silver/tickets_v1", r.returncode == 0, out(r))
    old = [
        {"version": 1, "promoted_from": "sys_a_r1"},
        {"version": 2, "promoted_from": "sys_c_r1", "replaces": 1},
    ]
    walked, latest = _baselines.walk(old)
    check(
        "walk: two versions that record no reference, their runs on two references, are one line as before",
        [(v["version"], ref, want) for v, ref, want in walked] == [(1, "", None), (2, "silver/tickets_v1", 1)]
        and list(latest) == ["silver/tickets_v1"],
        (walked, latest),
    )

    # ── part 4: pair-test reads both arms against one reference (eval, 2026-12-16) ──────────────────────────────
    # sys_c's plain run is against silver/tickets_v1; sys_b's plain score is against none, its silver one (--onto)
    # against silver/tickets_v1, with the same rows as sys_c's: read against one reference, they do not differ.
    r = evh("pair-test", "tickets_v1", "--a", "sys_c", "--b", "sys_b", "--metric", "f1")
    check(
        "pair-test: two arms read against different references are refused, naming what each is scored against",
        r.returncode != 0
        and "not one reference" in r.stderr
        and "sys_b no reference, silver/tickets_v1" in r.stderr
        and "--reference" in r.stderr,
        out(r),
    )
    r = evh("pair-test", "tickets_v1", "--a", "sys_c", "--b", "sys_b", "--metric", "f1",
            "--reference", "silver/tickets_v1", "--json")  # fmt: skip
    res = json.loads(r.stdout)["result"] if r.returncode == 0 else {}
    blob = json.dumps(res)
    check(
        "pair-test --reference: both arms read against it, whatever label holds the score; the same rows, no difference",
        r.returncode == 0 and '"delta": 0.0' in blob.replace("-0.0", "0.0"),
        (blob[:900], out(r)),
    )
    r = evh("pair-test", "tickets_v1", "--a", "sys_a", "--b", "sys_b", "--metric", "f1")
    check("pair-test: two arms on one reference read as before", r.returncode == 0, out(r))
    r = evh("family-test", "tickets_v1", "--a", "sys_c", "--against", "sys_a,sys_b", "--metric", "f1")
    check(
        "family-test: a family read against different references is refused, naming which arm is on which",
        r.returncode != 0 and "different references" in r.stderr and "silver/tickets_v1: sys_c" in r.stderr,
        out(r),
    )
    r = evh("family-test", "tickets_v1", "--a", "sys_c", "--against", "sys_a,sys_b", "--metric", "f1",
            "--reference", "silver/tickets_v1")  # fmt: skip
    check(
        "family-test --reference: every arm read through its scores against it (sys_a and sys_b's --onto scores)",
        r.returncode == 0 and "sys_a" in r.stdout and "sys_b" in r.stdout,
        out(r),
    )

    # ── part 5: two --onto scores of one run against two silver references (eval, 2026-12-16) ───────────────────
    # Each is its own arm, under its reference's id, so each reference keeps its baseline and its limits; before, both
    # were read under `silver`, one arm, and the newer baseline shadowed the older.
    v3 = [{"item_id": i, "f1": 0.6 - 0.01 * k, "miss": 0.05} for k, i in enumerate(items)]
    for s in ("sys_a", "sys_b"):
        r = imported(s, v3, "--onto", f"{s}_r1", "--reference-id", "silver/tickets_v2")
        check(
            f"setup: {s} scored against a second silver reference, silver/tickets_v2",
            r.returncode == 0,
            out(r),
        )
    # sys_b_r1 is silver/tickets_v1's baseline (the round promoted it); the same run is promoted on silver/tickets_v2.
    r = evh("run-promote", "--run", "sys_b_r1", "--goal", "g", "--reason", "the pick on the second relabelling too",
            "--allow-dirty", "--reference", "silver/tickets_v2")  # fmt: skip
    check(
        "setup: the run that is silver/tickets_v1's baseline promoted on silver/tickets_v2",
        r.returncode == 0,
        out(r),
    )

    def baselines_by_group() -> dict:
        _r, res = board()
        return {
            g["scored_against"]: g.get("baseline")
            for d in res.get("datasets", [])
            for g in d.get("groups", [])
            if g["scored_against"].startswith("silver/")
        }

    want = {
        "silver/tickets_v1": "silver-tickets-v1/tickets_v1/sys_b",
        "silver/tickets_v2": "silver-tickets-v2/tickets_v1/sys_b",
    }
    got = baselines_by_group()
    check(
        "two silver references on one run: two groups, each with its own baseline (the later promotion shadows none)",
        got == want,
        got,
    )
    # Scores written before a --onto score was read under its reference carry the label `silver`: read the same way.
    for sd in _R.scores_of("sys_a_r1") + _R.scores_of("sys_b_r1"):
        m = _R.meta(sd)
        if not m.get("first"):
            _store.write_text(sd / _R.SCORE, json.dumps({**m, "label": "silver"}, indent=2) + "\n")
    got = baselines_by_group()
    check(
        "scores --onto wrote as `silver` before: read under their references, each its baseline",
        got == want,
        got,
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
    shutil.rmtree(side, ignore_errors=True)

sys.exit(summary())
