#!/usr/bin/env python3
"""The rules RFC-029 gives a study and a look, held by the code (each was written there and not kept, 2026-12-25).

    python tests/test_study_rules.py

A confirmation and the promotion of the run it suggests are one look. `--override-no-evidence` is a person's. A
confirmation tests the study's limits with its measure, one Holm family at the look's level: one not shown held caps
the outcome at inconclusive, and a limit the items could never show is refused before anything runs. A 0/1 measure's
non-inferiority is judged as Tango's test can show it, below 100 items too. `stop.usd` holds over every trial, in
whichever process runs it. A reference changed since the start stops the study, at the tell too. A trial no better is
kept on its tie-break only when it is better there. What a sampler was shown is recorded though it then stops. A
held-out side's counts never group by a field that names each item.
"""

from __future__ import annotations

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

proj = Path(tempfile.mkdtemp(prefix="evh-study-rules-"))
env = dict(
    os.environ,
    EVH_ACTOR="person:test",
    EVAL_HOME=str(proj),
    EVAL_BUILD_REF="test-study-rules",
    EVAL_STORE=os.environ.get("EVAL_STORE", "files"),
)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVH_FOR"):
    env.pop(k, None)
AGENT = {**env, "EVH_ACTOR": "agent:bot", "EVH_FOR": "person:test"}

ADAPTER = """
from evaluation_harness.adapter import Result

PRIMARY_METRIC = "ok"
METRIC_KINDS = {"ok": "quality", "lag": "quality"}
METRIC_DIRECTIONS = {"ok": "higher", "lag": "lower"}


def call_system(text, params):
    i = int(text.split()[0][1:])
    good = params["miss"] == 0 or i % params["miss"] != 0
    lag = params.get("lag", 1.0) + (i % 7) * 0.01 * params.get("wobble", 0)
    if i >= 1000:
        lag += params.get("late", 0.0)
    return Result(output=f"{int(good)} {lag}", cost_usd=params.get("cost", 0.0))


def score(output, reference):
    ok, lag = output.split()
    return {"ok": float(ok), "lag": float(lag)}
"""


def evh(*args, e=None):
    return _cli.run(proj, e or env, *args)


def need(*args):
    r = evh(*args)
    if r.returncode:
        raise SystemExit(f"setup: evh {' '.join(args)}: {(r.stdout + r.stderr)[-700:]}")
    return r


def result(r):
    try:
        return json.loads(r.stdout).get("result") or {}
    except ValueError:
        return {}


def said(r):
    return (r.stdout + r.stderr)[-700:]


def dataset(name, first, n, *more):
    src = proj / f"src_{name}"
    src.mkdir()
    for i in range(first, first + n):
        (src / f"i{i}.txt").write_text(f"i{i} an item\n", encoding="utf-8")
    need("dataset", "create", name, "--source-dir", f"src_{name}", *more)
    need("dataset", "materialize", name)


def study(name, text):
    (proj / f"{name}.yaml").write_text(
        "dataset: val\nbaseline: {system: base_v1}\nmeasure: ok\n" + text, encoding="utf-8"
    )
    return evh("study", "run", f"g/{name}", "--spec", f"{name}.yaml")


def grid(name, params, more="accept: {point: {min_gain: 0}}\n"):
    return study(
        name,
        f"sampler: grid\n{more}stop: {{trials: 1}}\n"
        f"space:\n  groups:\n    - {{name: a, reason: r, params: {params}}}\n",
    )


def looks(name):
    return (result(evh("heldout", "looks", "--dataset", name, "--json")).get("sets") or [{}])[0]


def tell(name, params):
    ask = result(evh("study", "ask", f"g/{name}", "--json")).get("ask_id")
    return evh(
        "study", "tell", f"g/{name}", "--ask", str(ask), "--proposal-json",
        json.dumps({"params": params, "hypothesis": "h"}), "--json",
    )  # fmt: skip


try:
    (proj / "data" / "systems").mkdir(parents=True)
    (proj / "ad.py").write_text(ADAPTER, encoding="utf-8")
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    _runstore.write_text(
        proj,
        "fields/f.yaml",
        "fieldset_id: f\nfields:\n  - {name: ref, type: text}\n  - {name: kind, type: text}\n",
    )
    dataset("val", 0, 40)
    for name, first, n in (("big", 1000, 160), ("late", 2000, 160), ("small", 3000, 40)):
        dataset(name, first, n)
    (proj / "gold").mkdir()
    for i in range(40):
        (proj / "gold" / f"i{i}.txt").write_text("yes\n", encoding="utf-8")
    need("label", "import", "val", "g", "--sheet", "gold", "--by", "t")
    need(
        "reference",
        "promote",
        "val",
        "--labels",
        "g",
        "--tier",
        "gold",
        "--reason",
        "all of them yes",
        "--by",
        "t",
    )
    _runstore.write_text(
        proj,
        "goals/g.yaml",
        "goal_id: g\ntitle: t\nstatement: s\ndecision: d\n"
        "success_criteria: {primary: {measure: ok, direction: higher}}\n"
        "datasets:\n  - {dataset_id: val, role: validation}\n  - {dataset_id: big, role: test}\n"
        "  - {dataset_id: late, role: test}\n  - {dataset_id: small, role: test}\n",
    )
    _runstore.write_text(
        proj,
        "systems/base_v1.yaml",
        "system_id: base_v1\nadapter: ad.py\nparams: {provider: x, miss: 2, wobble: 1}\n",
    )
    need("run", "create", "--system", "base_v1", "--dataset", "val", "--goal", "g")
    LIMIT = "accept: {point: {min_gain: 0}}\nlimits: [{metric: lag, direction: lower, limit: 0.5}]\n"

    # ── the limits, in the look's family ──────────────────────────────────────────────────────────────────────────
    r = grid("held", "{miss: [0]}", LIMIT)
    c = evh("study", "confirm", "g/held", "--test", "big", "--rule", "superiority", "--json")
    line = result(c).get("confirm") or {}
    lim = (line.get("limits") or [{}])[0]
    check(
        "a confirmation tests the study's limits too: held, and the measure better, is better",
        line.get("outcome") == "better" and lim.get("metric") == "lag" and lim.get("shown") is True,
        (said(r), line, said(c)),
    )

    # ── one look: the confirmation, and the promotion of the run it suggests ──────────────────────────────────────
    runs = line.get("runs") or {}
    first = evh(
        "run", "promote", str((runs.get("base_v1") or ["?"])[-1]), "--goal", "g", "--reason", "what runs now"
    )
    p = evh(
        "run",
        "promote",
        str((runs.get("held-t1") or ["?"])[-1]),
        "--goal",
        "g",
        "--reason",
        "confirmed by the study",
    )
    check(
        "a confirmation and its promotion are one look: the set's next is still the second",
        first.returncode == 0 and p.returncode == 0 and looks("big").get("next") == 2,
        (said(first), said(p), looks("big")),
    )

    grid("slips", "{miss: [0]}", LIMIT)
    c = evh("study", "confirm", "g/slips", "--test", "small", "--rule", "superiority", "--dry-run", "--json")
    d = result(c).get("dry_run") or {}
    check(
        "a limit 40 items could never show held is said before anything runs, and the look is not taken",
        d.get("can_reach") is False and "lag" in c.stderr and looks("small").get("next") == 1,
        (d, said(c)),
    )
    study(
        "breaks",
        "sampler: agent\n" + LIMIT + "stop: {trials: 3}\n",
    )
    t = tell("breaks", {"miss": 0, "late": 3.0})  # late items only: the validation set shows nothing of it
    evh("study", "stop", "g/breaks")
    c = evh("study", "confirm", "g/breaks", "--test", "late", "--rule", "superiority", "--json")
    line = result(c).get("confirm") or {}
    check(
        "a limit broken on the test set caps the outcome at inconclusive, whatever the measure shows",
        line.get("outcome") == "inconclusive" and (line.get("limits") or [{}])[0].get("shown") is False,
        (said(t), line, said(c)),
    )

    # ── a person's override; 0/1 non-inferiority below 100 items ──────────────────────────────────────────────────
    a = evh(
        "study",
        "confirm",
        "g/slips",
        "--test",
        "small",
        "--rule",
        "superiority",
        "--override-no-evidence",
        e=AGENT,
    )
    check(
        "--override-no-evidence from an agent is refused, and nothing was run or looked at",
        a.returncode != 0 and "ERROR (not-allowed)" in a.stderr and looks("small").get("next") == 1,
        said(a),
    )
    a = evh("run", "promote", str((runs.get("held-t1") or ["?"])[-1]), "--goal", "g", "--reason", "an agent says so",
            "--override-no-evidence", e=AGENT)  # fmt: skip
    check("... on a promotion too", a.returncode != 0 and "ERROR (not-allowed)" in a.stderr, said(a))
    grid("plain", "{miss: [0]}")
    c = evh("study", "confirm", "g/plain", "--test", "small", "--rule", "noninferiority", "--margin", "0.2",
            "--dry-run", "--json")  # fmt: skip
    check(
        "non-inferiority of a 0/1 measure on 40 items can be shown (Tango's test), and is not refused",
        (result(c).get("dry_run") or {}).get("can_reach") is True,
        said(c),
    )

    # ── dollars, over every trial and process ─────────────────────────────────────────────────────────────────────
    study("money", "sampler: agent\naccept: {point: {min_gain: 0}}\nstop: {usd: 0.5}\n")
    one = tell("money", {"cost": 0.01, "miss": 3})
    left = result(evh("study", "ask", "g/money", "--json")).get("state", {}).get("money_left")
    two = tell("money", {"cost": 0.01, "miss": 5})
    three = evh("study", "ask", "g/money")
    spent = result(evh("study", "show", "g", "money", "--json")).get("spent_usd")
    check(
        "stop.usd holds across an agent's calls: the second trial gets what is left, and the third ask ends the study",
        one.returncode == 0 and left is not None and abs(left - 0.1) < 1e-6
        and three.returncode != 0 and "dollar cap" in three.stderr,
        (said(one), left, said(two), spent, said(three)),
    )  # fmt: skip

    # ── the references, at the tell too ───────────────────────────────────────────────────────────────────────────
    study("refs", "sampler: agent\naccept: {point: {min_gain: 0}}\nstop: {trials: 5}\n")
    ask = result(evh("study", "ask", "g/refs", "--json")).get("ask_id")
    before = _runstore.read_text(proj, "references/gold/val/i3.txt")
    _runstore.write_text(proj, "references/gold/val/i3.txt", "no\n")
    r = evh(
        "study",
        "tell",
        "g/refs",
        "--ask",
        str(ask),
        "--proposal-json",
        '{"params": {"miss": 4}, "hypothesis": "h"}',
    )
    _runstore.write_text(proj, "references/gold/val/i3.txt", before)
    shown = result(evh("study", "show", "g", "refs", "--json"))
    check(
        "a reference changed between the ask and the tell stops the study: no trial is run",
        r.returncode != 0 and "reference" in r.stderr and not shown.get("trials"),
        (said(r), shown.get("trials")),
    )

    # ── the tie-break ─────────────────────────────────────────────────────────────────────────────────────────────
    tie = "accept: {point: {min_gain: 0.5}, margin: 0.2, tie_break: cost_usd}\n"
    _runstore.write_text(
        proj,
        "systems/paid_v1.yaml",
        "system_id: paid_v1\nadapter: ad.py\nparams: {provider: x, miss: 10, cost: 0.01}\n",
    )
    need("run", "create", "--system", "paid_v1", "--dataset", "val", "--goal", "g")
    # A limit whose direction the spec leaves out is read by the metric's own: a cost that fell broke its limit.
    (proj / "saves.yaml").write_text(
        "dataset: val\nbaseline: {system: paid_v1}\nmeasure: ok\nsampler: agent\naccept: {point: {min_gain: 0}}\n"
        "limits: [{metric: cost_usd, limit: 0.001}]\nstop: {trials: 2}\n",
        encoding="utf-8",
    )
    evh("study", "run", "g/saves", "--spec", "saves.yaml")
    tell("saves", {"miss": 0, "cost": 0.001})
    tr = (result(evh("study", "show", "g", "saves", "--json")).get("trials") or [{}])[0]
    check(
        "a limit on a cost with no direction: a cheaper trial is within it",
        tr.get("outcome") == "kept",
        tr.get("reason"),
    )
    outs = {}
    for name, change in (
        ("dearer", {"miss": 9, "cost": 0.02}),
        ("cheaper", {"miss": 9, "cost": 0.001}),
        ("same", {"cost": 0.001}),  # the same answers for less: a change, not "no effect"
    ):
        (proj / f"{name}.yaml").write_text(
            f"dataset: val\nbaseline: {{system: paid_v1}}\nmeasure: ok\nsampler: agent\n{tie}stop: {{trials: 2}}\n",
            encoding="utf-8",
        )
        evh("study", "run", f"g/{name}", "--spec", f"{name}.yaml")
        tell(name, change)
        tr = (result(evh("study", "show", "g", name, "--json")).get("trials") or [{}])[0]
        outs[name] = (tr.get("outcome"), tr.get("reason"))
    check(
        "a trial no better is kept on its tie-break only when it is cheaper",
        outs["dearer"][0] == "dropped"
        and outs["cheaper"][0] == "kept"
        and "cost_usd" in str(outs["cheaper"][1])
        and outs["same"][0] == "kept",
        outs,
    )

    # ── what a sampler was shown ──────────────────────────────────────────────────────────────────────────────────
    (proj / "stops.py").write_text(
        "import sys, json\nfor line in sys.stdin:\n    print(json.dumps({'stop': 'seen enough'}), flush=True)\n",
        encoding="utf-8",
    )
    study(
        "seen",
        f"sampler: {{command: '{sys.executable} stops.py'}}\naccept: {{point: {{min_gain: 0}}}}\nstop: {{trials: 2}}\n",
    )
    log = _runstore.read_text(proj, "studies/g/seen.events.jsonl")
    counted = [len(json.loads(x).get("shown") or []) for x in log.splitlines()]
    check(
        "the items a command sampler was shown are recorded though it stopped", max(counted) == 5, log[-600:]
    )
    v = evh("check")
    check("... and evh check knows the log's lines (V27)", "ok   V27" in v.stdout, v.stdout[-900:])

    # ── counts that would name items ──────────────────────────────────────────────────────────────────────────────
    rows = "item_id,ref,kind\n" + "".join(f"i{i},REF-{i},{'ab'[i % 2]}\n" for i in range(5000, 5020))
    (proj / "f.csv").write_text(rows, encoding="utf-8")
    dataset("ids", 5000, 20, "--fieldset", "f", "--fields", "f.csv")
    r = evh("dataset", "split", "ids", "--test", "0.5", "--seal", "--count-by", "kind,ref")
    check(
        "a held-out side is not sealed to be counted by a field that names each item",
        r.returncode != 0 and "ref" in r.stderr and "ERROR (not-allowed)" in r.stderr,
        said(r),
    )
    need("dataset", "split", "ids", "--test", "0.5", "--seal", "--count-by", "kind")
    r = evh("heldout", "allow-counts", "ids_test", "--add", "ref", "--reason", "count them by reference")
    check("... nor is it added later", r.returncode != 0 and "ERROR (not-allowed)" in r.stderr, said(r))
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
