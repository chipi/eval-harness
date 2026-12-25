#!/usr/bin/env python3
"""A study's tests count related items once, as its goal's `cluster:` says (RUNBOOK "The goal file", ADR-0002).

    python tests/test_study_clusters.py

A goal's `cluster:` was read by every other test of the goal, and by no study: a trial and its confirmation were tested
item by item, so two messages of one thread counted as two pieces of evidence and the confirming p was too small (found
2026-12-25). 24 items in pairs, one thread a pair: a trial's test and the confirmation's have half as many units as
items, and a test set whose threads are too few for a look is refused although its items would be enough. The goal names
the cluster on the validation set only: its other side, split from the same items, is read by the same field.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _cli, _runstore
import _cli
import _runstore
from evaluation_harness import _format
from evaluation_harness._check import check, summary

proj = Path(tempfile.mkdtemp(prefix="evh-study-clusters-"))
env = dict(
    os.environ,
    EVH_ACTOR="person:test",
    EVAL_HOME=str(proj),
    EVAL_BUILD_REF="test-study-clusters",
    EVAL_STORE=os.environ.get("EVAL_STORE", "files"),
)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVH_FOR"):
    env.pop(k, None)


def evh(*args):
    return _cli.run(proj, env, *args)


def need(*args):
    r = evh(*args)
    if r.returncode:
        raise SystemExit(f"setup: evh {' '.join(args)}: {(r.stdout + r.stderr)[-600:]}")
    return r


def result(r):
    try:
        return json.loads(r.stdout).get("result") or {}
    except ValueError:
        return {}


try:
    (proj / "data" / "systems").mkdir(parents=True)
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    _runstore.write_text(
        proj, "fields/msg.yaml", "fieldset_id: msg\nfields:\n  - {name: thread, type: text}\n"
    )
    for ds, first, n in (("m_val", 0, 24), ("m_test", 100, 24), ("m_small", 200, 12)):
        src, gold = proj / f"src_{ds}", proj / f"gold_{ds}"
        src.mkdir()
        gold.mkdir()
        rows = ["item_id,thread"]
        for i in range(first, first + n):
            s = [f"Word{i}x{j} " + " ".join(f"w{i}{j}{w}" for w in range(4)) + "." for j in range(4)]
            (src / f"m{i}.txt").write_text(" ".join(s) + "\n", encoding="utf-8")
            (gold / f"m{i}.txt").write_text(" ".join(s[:2]) + "\n", encoding="utf-8")
            rows.append(f"m{i},t{i // 2}")
        (proj / f"{ds}.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
        need(
            "dataset", "create", ds, "--source-dir", f"src_{ds}", "--fieldset", "msg", "--fields", f"{ds}.csv"
        )
        need("dataset", "materialize", ds)
        need("label", "import", ds, "g", "--sheet", f"gold_{ds}", "--by", "t")
        need(
            "reference",
            "promote",
            ds,
            "--labels",
            "g",
            "--tier",
            "gold",
            "--reason",
            "the first two sentences",
            "--by",
            "t",
        )
    _runstore.write_text(
        proj,
        "goals/g.yaml",
        "goal_id: g\ntitle: t\nstatement: s\ndecision: d\n"
        "success_criteria: {primary: {measure: overlap_f1, direction: higher}}\n"
        "datasets:\n  - {dataset_id: m_val, role: validation, cluster: thread}\n"
        "  - {dataset_id: m_test, role: test}\n  - {dataset_id: m_small, role: test}\n",
    )
    _runstore.write_text(
        proj, "systems/one_v1.yaml", "system_id: one_v1\nparams: {provider: echo, sentences: 1}\n"
    )
    need("run", "create", "--system", "one_v1", "--dataset", "m_val", "--goal", "g")
    (proj / "s.yaml").write_text(
        "dataset: m_val\nbaseline: {system: one_v1}\nmeasure: overlap_f1\nsampler: grid\n"
        "accept: {point: {min_gain: 0}}\nstop: {trials: 1}\n"
        "space:\n  groups:\n    - {name: length, reason: r, params: {sentences: [2]}}\n",
        encoding="utf-8",
    )
    need("study", "run", "g/s1", "--spec", "s.yaml")
    trial = (result(evh("study", "show", "g", "s1", "--json")).get("trials") or [{}])[0]
    pair = result(
        evh("stats", "pair", "m_val", "--a", str(trial.get("system_id")), "--b", "one_v1", "--metric", "overlap_f1",
            "--desc", "--cluster", "thread", "--json")
    )  # fmt: skip
    check(
        "a trial's p is the clustered test's: 12 threads, not 24 items",
        pair.get("clusters") == 12 and (trial.get("vs_baseline") or {}).get("p") == pair.get("p"),
        (trial.get("vs_baseline"), pair.get("p"), pair.get("clusters")),
    )
    small = evh(
        "study", "confirm", "g/s1", "--test", "m_small", "--rule", "superiority", "--dry-run", "--json"
    )
    check(
        "a test set of 12 items in 6 threads cannot show it at the first look (1/64 > 1.52%), though 12 items could",
        (result(small).get("dry_run") or {}).get("can_reach") is False,
        (small.stdout + small.stderr)[-500:],
    )
    said = small.stdout + small.stderr
    check("... and it says the threads it counts", "6 clusters of thread" in said, said[-600:])
    conf = evh("study", "confirm", "g/s1", "--test", "m_test", "--rule", "superiority", "--json")
    line = result(conf).get("confirm") or {}
    check(
        "the confirmation's one-sided p is over 12 threads: 1/2^12, where 24 items gave 1/2^24",
        line.get("outcome") == "better" and abs(float(line.get("p_one_sided") or 0) - 1 / 2**12) < 1e-9,
        (line, conf.stderr[-300:]),
    )
    # What a look can show is what its test will count: unequal clusters need 250 effective ones, single items are items.
    os.environ["EVAL_HOME"] = str(proj)
    from evaluation_harness import _study, _study_cmd

    _study.right_or_wrong = lambda *a, **k: True

    def can(sizes):
        return _study_cmd._reach(
            {"dataset": "m_val"}, ("a", "b"), "ok", "noninferiority", 0.3, [], sizes=sizes, unit="clusters of thread",
            level=0.0152,
        )  # fmt: skip

    unequal, equal, single = can([1, 2, 3] * 40), can([2] * 120), can([1] * 60)
    check(
        "120 clusters of unequal size cannot pass the test, and are refused before the look; 120 equal ones can",
        unequal[0] is False and "250" in unequal[2] and equal[0] is True,
        (unequal, equal),
    )
    check(
        "60 items each its own cluster are 60 items: a 0/1 measure can be shown no worse on them",
        single[0] is True,
        single,
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
