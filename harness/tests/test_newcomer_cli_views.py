#!/usr/bin/env python3
"""The CLI views a newcomer's first pass found wanting (0.7.1). $0, offline.

    python tests/test_newcomer_cli_views.py

rescore says what the goals read after it; silver-calibrate says what --ref-match and --arm-match take;
family-test --round takes the leader and the arms in play from the round; score-preview with no measured run says
so; the leaderboard fits a terminal and a tie is not "worse"; the conditions table shows a model name whole; the
goal table has no empty column; cost-report names each repeat; overview counts what arm-smoke spent.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"
KIT = HERE.parent / "tutorial"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation_harness import _format, _outputs, _store  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _model_records  # noqa: E402
import _runfix  # noqa: E402
import _runstore  # noqa: E402

PY = sys.executable
KEEP = {
    k: v for k, v in os.environ.items() if (not k.startswith("EVAL_") or k == "EVAL_STORE") and k != "COLUMNS"
}


import _cli  # noqa: E402


def evh(proj: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    e = {**KEEP, "EVAL_HOME": str(proj), "EVAL_NO_CACHE": "1", "EVAL_BUILD_REF": "test-views", **env}
    return _cli.run(proj, e, *args)


def out(r: subprocess.CompletedProcess) -> str:
    return r.stdout + r.stderr


def write_run(proj: Path, name: str, config: str, scores: dict, extra: dict | None = None) -> Path:
    m = {
        "run_id": name,
        "dataset_id": "dsv",
        "system_id": config,
        "scores": scores,
        "metric_kinds": {
            **dict.fromkeys(scores, "quality"),
            **{k: "cost" for k in scores if "cost" in k},
            **{k: "speed" for k in scores if k.startswith("latency")},
        },
        "primary_metric": "acc",
        "created_at": "2026-11-01T10:00:00Z",
        **(extra or {}),
    }
    return _runfix.put_run(
        proj / "data",
        m,
        "".join(
            json.dumps({"item_id": f"i{i}", "acc": scores["acc"], "cost_usd": 0.001}) + "\n" for i in range(4)
        ),
    )


# ---- synthetic project: cost-report, leaderboard ----
syn = Path(tempfile.mkdtemp(prefix="evh-views-syn-"))
tutorial_proj = Path(tempfile.mkdtemp(prefix="evh-views-tut-"))
try:
    # three repeats of one arm (what `--repeat 3` records: a repeat_index each, the names say nothing), one run of
    # another, each with a provider bill
    for name, cfg, index in (
        ("rep_x_r1", "arm_rep_v1", 1),
        ("rep_x_r2", "arm_rep_v1", 2),
        ("rep_x_r3", "arm_rep_v1", 3),
        ("single", "arm_one_v1", None),
    ):
        sd = write_run(
            syn, name, cfg, {"acc": 0.5, "total_cost_usd": 0.004}, {"repeat_index": index} if index else None
        )
        with _runstore._InProject(syn):  # in the suite's store, as `evh` reads it
            _runstore.put_rows(
                sd,
                [
                    {"item_id": f"i{i}", "acc": 0.5, "cost_usd": 0.001, "_meta": {"usage": {"cost": 0.001}}}
                    for i in range(4)
                ],
            )
    r = evh(syn, "run", "cost", "--dataset", "dsv")
    rows = [ln.split()[0:2] for ln in r.stdout.splitlines() if ln.strip().startswith("arm_")]
    check(
        "cost-report: each repeat of an arm is named r1, r2, r3; a single run keeps its name",
        sorted(x[1] for x in rows if x[0] == "arm_rep_v1") == ["r1", "r2", "r3"]
        and [x[1] for x in rows if x[0] == "arm_one_v1"] == ["0.0040"],
        out(r),
    )

    # the same arm on two datasets is two runs, not two repeats (the newcomer's "r1/r2", 2026-12-25)
    two = Path(tempfile.mkdtemp(prefix="evh-views-two-"))
    for name, ds in (("on_a", "dsa"), ("on_b", "dsb")):
        write_run(two, name, "arm_two_v1", {"acc": 0.5, "total_cost_usd": 0.004}, {"dataset_id": ds})
    r = evh(two, "run", "cost")
    check(
        "cost-report with no bill: says there is none, prints no empty table, and names no repeat for two datasets",
        "No run here has a provider bill" in r.stdout
        and "TOTAL" not in r.stdout
        and "ratio" not in r.stdout
        and "arm_two_v1 r1" not in r.stdout
        and "not in the total above" not in r.stdout,
        out(r),
    )

    # a run that stopped before its first score: run list does not claim there are none
    stopped = Path(tempfile.mkdtemp(prefix="evh-views-stopped-"))
    (stopped / "data").mkdir()
    (stopped / "config.yaml").write_text(
        f"store: {os.environ.get('EVAL_STORE', 'files')}\n", encoding="utf-8"
    )
    from evaluation_harness.model import runs as _mruns

    _runstore.write_text(stopped, _format.NAME, f"format: {_format.FORMAT}\n")
    with _runstore._InProject(stopped):
        _mruns.write_run("halted_1", {"run_id": "halted_1", "system_id": "arm_h_v1", "dataset_id": "dsv"})
    r = evh(stopped, "run", "list")
    check(
        "run list with only a stopped run: says one stopped, how to resume it and what to delete, never 'no runs yet'",
        "no runs yet" not in r.stdout
        and "1 run stopped before finishing" in r.stdout
        and "--system arm_h_v1 --dataset dsv --resume halted_1" in r.stdout.replace("SYSTEM=", "--system ")
        and "or delete" in r.stdout,
        out(r),
    )
    js = evh(stopped, "run", "list", "--json")
    check(
        "run list --json: the stopped run is in `stopped`, not in `runs`",
        js.returncode == 0
        and [x["run_id"] for x in json.loads(js.stdout)["result"].get("stopped", [])] == ["halted_1"]
        and json.loads(js.stdout)["result"]["runs"] == [],
        out(js),
    )
    shutil.rmtree(two, ignore_errors=True)
    shutil.rmtree(stopped, ignore_errors=True)

    said = evh(syn, "comparison", "show", "--runs", "arm_one_v1", "--metric", "acc")
    check(
        "comparison show with one arm: says there is nothing to compare it with, no empty table, no 'Holm across 0'",
        "one arm has nothing to be compared with" in said.stdout
        and "Holm" not in said.stdout
        and "run vs baseline" not in said.stdout,
        out(said),
    )

    # leaderboard: arm_best, arm_tie (same acc, dearer and slower), arm_twin (identical to arm_best), many metrics
    extras = {f"extra_metric_number_{i}": 0.1 * i for i in range(8)}
    base = {"acc": 0.9, "total_cost_usd": 0.001, "latency_ms": 100.0, **extras}
    for name, cfg, over in (
        ("lb_best", "arm_best_v1", {}),
        ("lb_tie", "arm_tie_v1", {"total_cost_usd": 0.002, "latency_ms": 200.0}),
        ("lb_twin", "arm_twin_v1", {}),
        ("lb_worse", "arm_worse_v1", {"acc": 0.5, "total_cost_usd": 0.003, "latency_ms": 300.0}),
    ):
        write_run(syn, name, cfg, {**base, **over})
    lb = evh(syn, "dataset", "leaderboard", "dsv", "--match", "_v1")
    widest = max((len(ln) for ln in lb.stdout.splitlines()), default=0)
    check(
        "leaderboard: the default text fits a normal terminal (<= 100 characters a line)",
        widest <= 100,
        [ln for ln in lb.stdout.splitlines() if len(ln) > 100],
    )
    check(
        "leaderboard: the columns left out are named, with how to see them",
        "Not shown (" in lb.stdout
        and "--wide, or --json" in lb.stdout
        and "extra_metric_number_7" in lb.stdout,
        lb.stdout[:900],
    )
    check(
        "leaderboard: the ranking metric, cost and speed stay in the table, ahead of the other metrics",
        all(
            k in next(ln for ln in lb.stdout.splitlines() if re.match(r"\s+arm\s+runs\s", ln))
            for k in ("acc", "total_cost_usd", "latency_ms")
        ),
        lb.stdout[:600],
    )
    wide = evh(syn, "dataset", "leaderboard", "dsv", "--match", "_v1", "--wide")
    check(
        "leaderboard --wide: every column, nothing left out",
        "extra_metric_number_7" in wide.stdout.split("IS THE ORDERING")[0] and "Not shown" not in wide.stdout,
    )
    # a judged table: two judges and their mean, each name ending `_unvalidated`, at the 100 columns a terminal has
    for name, cfg, s in (("jd_a", "briefs_mistral_small_v1", 4.5), ("jd_b", "briefs_lead1_v1", 3.5)):
        write_run(
            syn,
            name,
            cfg,
            {
                "acc": 0.5,
                "judge_gemma_l_unvalidated": s,
                "judge_qwen_s_unvalidated": s - 0.2,
                "judge_score_unvalidated": s - 0.1,
                "total_cost_usd": 0.001,
                "latency_ms": 100.0,
            },
            {"dataset_id": "dsj", "primary_metric": "judge_score_unvalidated"},
        )
    jl = evh(syn, "dataset", "leaderboard", "dsj", "--sort", "judge_score_unvalidated")
    table = jl.stdout.split("IS THE ORDERING")[0]
    head = " ".join(table.split("Not shown")[0].split("  arm ", 1)[-1].split())
    check(
        "leaderboard: both judges' columns fit in 100 columns, each name whole across two header lines",
        max((len(ln) for ln in table.splitlines() if "NOTE:" not in ln), default=0)
        <= 100  # a NOTE is a sentence, not the table
        and all(f"judge_{j}" in head for j in ("gemma_l", "qwen_s", "score"))
        and head.count("_unvalidated") == 3
        and "judge_qwen_s_unvalidated" not in table.split("Not shown")[-1],
        table[:900],
    )
    narrow = evh(syn, "dataset", "leaderboard", "dsj", "--sort", "judge_score_unvalidated", COLUMNS="60")
    ntable = narrow.stdout.split("IS THE ORDERING")[0].split("Not shown")[0]
    check(
        "leaderboard: both judges' columns stay on a narrow terminal, whatever the cost and speed columns do",
        all(f"judge_{j}" in ntable for j in ("gemma_l", "qwen_s", "score")),
        ntable[:700],
    )
    from evaluation_harness import leaderboard as _lb

    note = " ".join((_lb.runs_note(["judged/j1", "judged/j1"]) or "").split())
    check(
        "leaderboard: a judged table says its `runs` is the latest run of an arm (judging does not average repeats)",
        "latest run" in note and "repeats" in note and _lb.runs_note(["silver", ""]) is None,
        note,
    )
    check(
        "leaderboard: a judged table's `runs` says the judged run of the arm's runs (1/3), not a bare 1",
        _lb.runs_cell(1, 3) == "1/3" and _lb.runs_cell(1, 1) == "1" and "1/3" in note,
        f"{_lb.runs_cell(1, 3)!r} {_lb.runs_cell(1, 1)!r} {note!r}",
    )
    js = evh(syn, "dataset", "leaderboard", "dsv", "--match", "_v1", "--json")
    g = json.loads(js.stdout)["result"]["groups"][0]
    check(
        "leaderboard --json: every metric of every arm, whatever the text shows",
        all(f"extra_metric_number_{i}" in g["arms"][0]["metrics"] for i in range(8))
        and "extra_metric_number_7" in g["metrics"],
        g["metrics"],
    )
    fr = g["frontier"]
    check(
        "frontier: an arm that ties on quality but costs more and is slower is dominated, by the arm that beats it",
        "arm_tie_v1" in fr["dominated"]
        and fr["dominated_by"]["arm_tie_v1"] in ("arm_best_v1", "arm_twin_v1"),
        fr,
    )
    check(
        "frontier: two arms equal on all three dominate neither",
        {"arm_best_v1", "arm_twin_v1"} <= set(fr["frontier"]) and "arm_worse_v1" in fr["dominated"],
        fr,
    )
    check(
        "frontier text: says what dominated means, not 'worse on all three'",
        "worse on all three" not in lb.stdout
        and "as good on all three and better on at least one" in lb.stdout
        and "arm_tie_v1 (by arm_" in " ".join(lb.stdout.split()),
        lb.stdout[-900:],
    )

    # evh baseline list: the mean over the baseline's repeats, as the other views show it
    _runstore.write_text(
        syn,
        "baselines/_dataset/dsv/1.json",
        json.dumps(
            {
                "version": 1,
                "goal": None,
                "dataset_id": "dsv",
                "promoted_from": "rep_x_r1",
                "build": {"ref": "abc123def456"},
                "reason": "test",
                "scores": {"acc": 0.5, "cost_usd": 0.001},
                "repeats": {
                    "runs": ["rep_x_r1", "rep_x_r2", "rep_x_r3"],
                    "mean_scores": {"acc": 0.6, "cost_usd": 0.002},
                },
            }
        ),
    )
    bl = evh(syn, "baseline", "list")
    check(
        "evh baseline list: the scores are the mean over the repeats, and the line says it is one",
        re.search(r"scores \(mean of 3 repeats\)\s+acc=0\.6000\s+cost_usd=0\.0020", bl.stdout) is not None,
        bl.stdout,
    )
    blj = json.loads(evh(syn, "baseline", "list", "--json").stdout)
    row = blj["result"]["baselines"][0]
    check(
        "evh baseline list --json: the same mean, and the number of repeats beside it",
        row.get("scores", {}).get("acc") == 0.6 and row.get("repeats") == 3,
        blj,
    )

    # rounds --goal: each round's conclusion in the list is whole, not cut at 70 characters
    import yaml

    # the repository's own rounds, copied into the synthetic project so the store under test is the one that reads them
    rounds_src = HERE.parent / "data" / "rounds" / "triage_orrery"
    for f in sorted(rounds_src.glob("*.yaml")):
        _runstore.write_text(syn, f"rounds/triage_orrery/{f.name}", f.read_text(encoding="utf-8"))
    goal_src = HERE.parent / "data" / "goals" / "triage_orrery.yaml"
    if goal_src.is_file():
        _runstore.write_text(syn, "goals/triage_orrery.yaml", goal_src.read_text(encoding="utf-8"))
    texts = [
        (yaml.safe_load(f.read_text(encoding="utf-8")).get("conclusion") or {}).get("text", "")
        for f in sorted(rounds_src.glob("r*.yaml"))
    ]
    rl = evh(syn, "round", "list", "triage_orrery")
    flat_rl = " ".join(rl.stdout.split())
    check(
        "round-list triage_orrery: every earlier round's conclusion is in the list whole",
        rl.returncode == 0 and len(texts) > 1 and all(" ".join(t.split()) in flat_rl for t in texts[:-1]),
        [t[:80] for t in texts if " ".join(t.split()) not in flat_rl],
    )

    # ---- units: silver-calibrate, rescore, inspect, overview ----
    from evaluation_harness import catalog_views as cv
    from evaluation_harness import rescore as rs
    from evaluation_harness import silver_calibrate as sc

    h = subprocess.run(
        [PY, str(HERE / "cli.py"), "reference", "calibrate", "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    flat = " ".join(h.split())
    check(
        "silver-calibrate --help: what --ref-match and --arm-match each match",
        "substring of the system id: the runs whose outputs are used AS the silver references" in flat
        and "substring of the system id: the runs scored against those references" in flat,
        h,
    )
    saved = sc.runs_on
    try:
        sc.runs_on = lambda ds, **kw: [
            (Path("d"), {"system_id": c}) for c in ("a_v1", "b_v1", "a_v2", "b_v2", "c_v1")
        ]
        msg = sc._sets_message("dsx")
        sc.runs_on = lambda ds, **kw: [(Path("d"), {"system_id": c}) for c in ("a_v1", "b_v1")]
        one = sc._sets_message("dsx")
        sc.runs_on = lambda ds, **kw: [(Path("d"), {"system_id": c}) for c in ("a", "b")]
        none = sc._sets_message("dsx")
    finally:
        sc.runs_on = saved
    check(
        "silver-calibrate: the message names the sets it found and builds an example from them",
        "--ref-match takes a substring of the system id" in msg
        and "--arm-match takes a substring of the system id" in msg
        and "_v1 (3 system(s)), _v2 (2 system(s))" in msg
        and "For example: --ref-match _v1 --arm-match _v2" in msg,
        msg,
    )
    check(
        "silver-calibrate: with one version only, says to run a second; with none, says to name the substrings",
        "only _v1 (2 system(s))" in one and "No system id on dsx ends in a version" in none,
        (one, none),
    )

    # rho on 3 arms (4 arms, one the author) is a coin's worth of evidence: it can only be -1, -0.5, +0.5 or +1 (0.8.1
    # scenario: -0.5 for three authors of four was a true value, not a sign or a pairing bug).
    from evaluation_harness.stats import spearman as _rho

    check(
        "silver-calibrate: rho on 3 arms is arithmetic, not a bug: reversed is -1, one swap is +/-0.5, never 0",
        {_rho([3, 2, 1], list(v), constant=0.0) for v in ([3, 2, 1], [3, 1, 2], [1, 3, 2], [1, 2, 3])}
        == {1.0, 0.5, -0.5, -1.0},
    )
    few = sc.sample_note([3, 3, 3, 3])
    check(
        "silver-calibrate: a rho over 3 arms says its sample size, what it can take, and that it is unreliable",
        "over 3 arms" in few
        and "-1, -0.5, +0.5 or +1" in few
        and "1 time in 6" in few
        and "unreliable" in few
        and "8 or more" in few,
        few,
    )
    check(
        "silver-calibrate: a sample of 4 arms says the chance of a perfect order; 8 or more arms need no warning",
        "1 time in 24" in sc.sample_note([4, 4]) and sc.sample_note([8, 9]) == "",
        (sc.sample_note([4, 4]), sc.sample_note([8, 9])),
    )

    line = " ".join((rs.closing_line([("gold/x", "gold/x")]) + "evh goal list").split())
    check(
        "rescore: the closing line is a whole sentence ending with the command, for a re-score on the run's reference",
        "in place of its runs when every run of the arm was re-scored against the reference it was measured on."
        in line
        and line.endswith("See it with: evh goal list")
        and "Not in place" not in line,
        line,
    )
    line = " ".join(
        (rs.closing_line([("gold/x", "silver/x"), ("gold/x", "silver/x")]) + "evh goal list").split()
    )
    check(
        "rescore: a re-score on another reference says it is a table of its own and the old table is unchanged",
        "Not in place: 2 run(s) against silver/x, measured against gold/x." in line
        and "the table scored against the old one stays as it was" in line
        and line.endswith("evh goal list"),
        line,
    )
    many: list[tuple[str | None, str]] = [
        (f"gold/set_{i}_with_a_long_name", f"silver/set_{i}_with_a_long_name") for i in range(4)
    ]
    widths = [len(x) for x in rs.closing_line(many).splitlines()]
    check(
        "rescore: the closing lines are wrapped to 100 columns, however many references they name",
        max(widths) <= 100 and len(widths) > 3,
        widths,
    )

    check(
        "inspect conditions: a model name is shown whole, a digest by its first 16 characters",
        cv._condition_value("eval-mistral-small") == "eval-mistral-small"
        and cv._condition_value("a" * 64) == "a" * 16
        and cv._condition_value(None) == "None",
    )
    check(
        "inspect conditions: an arm that calls no model says 'no model' as the inspector does, not 'None'",
        cv._condition_value(None, "deployment.model") == "no model"
        and cv._condition_value("m", "deployment.model") == "m"
        and cv._condition_value(None, "seed") == "None",
    )

    import yaml as _yaml
    from _model_records import write as _write_model
    from evaluation_harness.catalog_build import SPEND_KINDS
    from evaluation_harness.model import spend as _mspend

    # Every recorded smoke's spend counts, not only a system's latest (the catalog read the latest; `evh run cost`
    # read none: $0.0040 of a newcomer's $0.0519 was in no report, 2026-12-25).
    sdata = Path(tempfile.mkdtemp(prefix="evh-smoke-spend-")) / "data"
    smoke = {"at": "2026-11-03T10:00:00Z", "report": {"spent_usd": 0.5, "items": [{"cost_usd": 0.1}]}}
    free = {"at": "2026-11-04T10:00:00Z", "report": {"spent_usd": 0.0, "items": [{"cost_usd": 0.0}]}}
    _write_model(
        sdata,
        {
            "model_id": "m1",
            "kind": "llm",
            "deployments": [{"id": "here", "where": "here"}],
            "smokes": {"a": smoke, "b": free},
        },
    )
    dep_file = sdata / "deployments" / "m1" / "here.yaml"
    dep = _yaml.safe_load(dep_file.read_text(encoding="utf-8"))
    dep["checks"].insert(
        0, {"kind": "smoke", "system": "a", "at": "2026-11-02T09:00:00Z", "report": {"spent_usd": 0.25}}
    )
    dep_file.write_text(_yaml.safe_dump(dep, sort_keys=False), encoding="utf-8")
    got = sorted((x["at"], x["usd"], x["kind"], x["dataset"], x["what"]) for x in _mspend.smoke_spend(sdata))
    check(
        "spend: every recorded smoke's spend is its report's total, as its own kind (an earlier smoke of the same "
        "system too); a smoke that spent nothing is none",
        [(d, k, ds, w) for d, _, k, ds, w in got]
        == [("2026-11-02", "smoke", "", "a"), ("2026-11-03", "smoke", "", "a")]
        and abs(sum(g[1] for g in got) - 0.75) < 1e-12
        and ("smoke", "arm smokes") in SPEND_KINDS,
        got,
    )
    shutil.rmtree(sdata.parent, ignore_errors=True)

    # ---- a tutorial project: goals, family-test --round, score-preview, overview-show, comparison-show ----
    proj = tutorial_proj
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    _runstore.write_text(
        proj,
        "goals/tickets_summary.yaml",
        (KIT / "goals" / "tickets_summary.yaml").read_text(encoding="utf-8"),
    )
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    r = evh(proj, "dataset", "create", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh(proj, "dataset", "materialize", "tickets_v1")
    r = (
        r
        if r.returncode
        else evh(
            proj,
            "label",
            "import",
            "tickets_v1",
            "owner_gold",
            "--sheet",
            str(KIT / "gold"),
            "--by",
            "owner",
        )
    )
    r = (
        r
        if r.returncode
        else evh(
            proj,
            "reference",
            "promote",
            "tickets_v1",
            "--labels",
            "owner_gold",
            "--tier",
            "gold",
            "--reason",
            "The kit's hand-written summaries decide.",
            "--by",
            "owner",
        )
    )
    check("setup: the kit's dataset and gold", r.returncode == 0, out(r)[-300:])
    for cfg in ("lead1", "lead2", "lead2_noisy"):
        text = (KIT / "systems" / f"tickets_{cfg}_v1.yaml").read_text(encoding="utf-8")
        _runstore.write_text(proj, f"systems/tickets_{cfg}_v1.yaml", text)
        r = evh(
            proj,
            "run",
            "create",
            "--system",
            f"tickets_{cfg}_v1",
            "--dataset",
            "tickets_v1",
            "--goal",
            "tickets_summary",
        )
    check("setup: three arms run", r.returncode == 0, out(r)[-400:])
    r = evh(
        proj,
        "round",
        "open",
        "tickets_summary",
        "--dataset",
        "tickets_v1",
        "--adopt",
        "--hypothesis",
        "lead sentences",
    )
    check("setup: a round adopts the arms", r.returncode == 0, out(r)[-300:])

    # family-test --round
    bare = evh(proj, "stats", "family", "tickets_v1")
    check(
        "family-test: without --round, --a and --against are still required",
        bare.returncode != 0 and "a and against are required (or round, which defaults them)" in out(bare),
        out(bare),
    )
    ft = evh(proj, "stats", "family", "tickets_v1", "--round", "r1")
    check(
        "family-test --round: the leader is A and every other arm in play is the family, Holm-corrected",
        ft.returncode == 0
        and "round r1: tickets_" in ft.stdout
        and "(its leader) against every other arm in play (2)" in ft.stdout
        and "family size m=2" in ft.stdout
        and "Holm step-down" in ft.stdout,
        out(ft),
    )
    leader = m.group(1) if (m := re.search(r"round r1: (\S+) \(its leader\)", ft.stdout)) else ""
    others = [c for c in ("tickets_lead1_v1", "tickets_lead2_v1", "tickets_lead2_noisy_v1") if c != leader]
    check(
        "family-test --round: the opponents are the arms in play but the leader",
        leader != "" and all(o in ft.stdout for o in others),
        (leader, ft.stdout),
    )
    ex = evh(
        proj,
        "stats",
        "family",
        "tickets_v1",
        "--round",
        "r1",
        "--a",
        "tickets_lead1_v1",
        "--against",
        "tickets_lead2_v1",
    )
    check(
        "family-test --round: an explicit --a and --against are kept",
        ex.returncode == 0
        and "family size m=1" in ex.stdout
        and "tickets_lead2_noisy_v1" not in ex.stdout
        and "(its leader)" not in ex.stdout,
        out(ex),
    )
    exa = evh(
        proj,
        "stats",
        "family",
        "tickets_v1",
        "--a",
        "tickets_lead1_v1",
        "--against",
        "tickets_lead2",
    )
    check(
        "family-test: without --round, as before",
        exa.returncode == 0 and "family size m=2" in exa.stdout,
        out(exa),
    )

    # goals --goal: no empty column
    gl = evh(proj, "goal", "leaderboard", "tickets_summary")
    head = next(
        (ln for ln in gl.stdout.splitlines() if ln.strip().startswith("arm ") and "vs leader" in ln), ""
    )
    check(
        "goals --goal: no empty 'row' column over measured arms; the leader column is named",
        head != "" and " row " not in head + " " and head.rstrip().endswith("decision"),
        head,
    )

    # inspect conditions: the model name whole
    for cfg, model in (("tickets_lead1_v1", "eval-mistral-small"), ("tickets_lead2_v1", "eval-opus-5")):
        rj = f"runs/{next(n for n in _runstore.listdir(proj, 'runs') if n.startswith(cfg + '_'))}/run.json"
        m = _runstore.read_json(proj, rj)
        m.setdefault("fingerprint", {}).setdefault("deployment", {})["model"] = model
        _runstore.write_text(proj, rj, json.dumps(m))
    ins = evh(
        proj,
        "comparison",
        "show",
        "--runs",
        "runs/tickets_v1/tickets_lead1_v1,runs/tickets_v1/tickets_lead2_v1",
    )
    check(
        "comparison-show: the conditions table shows eval-mistral-small whole",
        "eval-mistral-small" in ins.stdout and "eval-mistral-sma " not in ins.stdout,
        out(ins)[-600:],
    )

    rins = evh(proj, "comparison", "show", "--round", "r1", "--goal", "tickets_summary")
    check(
        "comparison-show --round: the table's head names the baseline as the round's leader when no baseline was promoted",
        re.search(r"· baseline \S+ \(the round's leader\): mean", rins.stdout) is not None,
        out(rins)[:400],
    )
    pins = evh(
        proj,
        "comparison",
        "show",
        "--round",
        "r1",
        "--goal",
        "tickets_summary",
        "--baseline",
        "tickets_lead2_v1",
    )
    check(
        "comparison-show --round --baseline: a baseline given is not called the leader",
        "(the round's leader)" not in pins.stdout and "· baseline " in pins.stdout,
        out(pins)[:400],
    )

    # overview: arm-smoke spend beside the billed figure
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _model_records.put(
        proj,
        {
            "model_id": "smoked-model",
            "deployments": [{"id": "here", "where": "here"}],
            "smokes": {
                "smoked_arm_v1": {
                    "status": "pass",
                    "at": now,
                    "flags": [],
                    "report": {
                        "spent_usd": 0.75,
                        "items": [
                            {"item": "a", "cost_usd": 0.25, "scored": True},
                            {"item": "b", "cost_usd": 0.5, "scored": True},
                        ],
                    },
                }
            },
        },
    )
    ov = evh(proj, "view", "overview")
    billed = next((ln for ln in ov.stdout.splitlines() if ln.strip().startswith("billed")), "")
    check(
        "overview: the billed tile counts the arm smoke (the project's runs here bill nothing)",
        "$0.7500" in billed,
        billed or out(ov)[:800],
    )
    check(
        "overview: and in the USD spend of the period",
        re.search(r"^\s+arm smokes\s+\$0\.7500$", ov.stdout, re.M) is not None,
        ov.stdout[-1500:],
    )

    # rescore: outputs the stored runs ended at max_tokens are named, as evh run create names them
    clean = evh(proj, "run", "rescore", "--dataset", "tickets_v1")
    check(
        "rescore: no cut-off output, no cut-off warning",
        clean.returncode == 0 and "stopped at max_tokens" not in clean.stdout,
        out(clean)[-500:],
    )
    with _runstore._InProject(proj) as data:
        cut_run = next(_store.glob(data / "runs", "tickets_lead1_v1_*"))
        first = next(
            sd
            for sd in sorted(_store.iterdir(cut_run / "scores"))
            if json.loads(_store.read_text(sd / "score.json")).get("first")
        )
        preds = _runstore.rows(first)
        preds[0].setdefault("_meta", {})["finish_reason"] = "length"
        preds[1]["tokens_out"] = 99
        cm = json.loads(_store.read_text(cut_run / "run.json"))
        cm.setdefault("params", {})["max_tokens"] = 99
        _store.write_text(cut_run / "run.json", json.dumps(cm))
        # Measured by another scorer than the tree's now: a re-score is a new score, never one written over the first.
        older = first.with_name("0" * 12 + "@" + first.name.split("@", 1)[1])
        _store.copy_tree(first, older, files_only=True)  # its rows are put below
        _store.rmtree(first)
        _store.write_text(
            older / "score.json",
            json.dumps({**json.loads(_store.read_text(older / "score.json")), "scorer": "0" * 12}),
        )
        _runstore.put_rows(older, preds)
        # the second one spent its whole budget before answering: an empty reply
        cut_texts = _outputs.outputs(cut_run)
        cut_texts[preds[1]["item_id"]] = ""
        _outputs.write_all(cut_run, cut_texts, list(cut_texts))
    cutr = evh(proj, "run", "rescore", "--dataset", "tickets_v1")
    flat_cut = " ".join(cutr.stdout.split())
    check(
        "rescore: 2 of the stored outputs stopped at max_tokens: it says so, names them, and the closing line stays last",
        cutr.returncode == 0
        and f"WARNING: {cut_run.name}: 2 of 6 output(s) stopped at max_tokens=99" in flat_cut
        and f"({preds[0]['item_id']}, {preds[1]['item_id']})" in flat_cut
        and "A re-score reads them as they are and scores them as if complete. Raise max_tokens (a new system_id) and run again."
        in flat_cut
        and f"1 of them EMPTY ({preds[1]['item_id']}): the token budget was spent before any answer"
        in flat_cut
        and flat_cut.index("WARNING: tickets_lead1")
        < flat_cut.index("the goals, the rounds and the catalog"),
        out(cutr)[-900:],
    )

    # score-preview with only re-scores
    rsr = evh(proj, "run", "rescore", "--dataset", "tickets_v1")
    check(
        "rescore: ends with a whole sentence and the command, for the reference the runs were measured on",
        rsr.returncode == 0
        and "in place of its runs when every run of the arm was re-scored against the reference it was measured on."
        in " ".join(rsr.stdout.split())
        and rsr.stdout.rstrip().endswith(("See it with: evh goal list", "See it with: make catalog-build")),
        rsr.stdout[-500:],
    )
    sp = evh(proj, "goal", "score-preview", "tickets_summary")
    check(
        "score-preview: with measured runs, as before",
        sp.returncode == 0 and "nothing written" in sp.stdout and "no measured run" not in sp.stdout,
        out(sp)[-500:],
    )
    # only the re-scores are left: no run holds its measured score
    with _runstore._InProject(proj) as data:
        for sd in list(_store.glob(data / "runs", "*/scores/*")):
            if json.loads(_store.read_text(sd / "score.json")).get("first"):
                _store.rmtree(sd)
    sp = evh(proj, "goal", "score-preview", "tickets_summary")
    check(
        "score-preview: no measured run says so, and that the runs are re-scores",
        sp.returncode == 0
        and "no measured run to re-score" in sp.stdout
        and "are themselves re-scores" in sp.stdout,
        out(sp),
    )
    check(
        "score-preview: and prints no table of dashes, no 'by ?'",
        "—" not in sp.stdout
        and " by ?" not in sp.stdout
        and "->" not in sp.stdout
        and "after" not in sp.stdout,
        sp.stdout,
    )

    # judge-score through a pipe: its progress line reaches the reader while the run is still going
    jp = Path(tempfile.mkdtemp(prefix="evh-views-judge-"))
    try:
        (jp / "src").mkdir()
        for k, f in enumerate(sorted((KIT / "tickets").glob("*.txt")) * 2):
            shutil.copy(f, jp / "src" / f"{k:02d}_{f.name}")
        _runstore.write_text(jp, _format.NAME, f"format: {_format.FORMAT}\n")
        _runstore.write_text(
            jp,
            "scorers/tickets-judge-v1.yaml",
            (KIT / "scorers" / "tickets-judge-v1.yaml").read_text(encoding="utf-8"),
        )
        (jp / "tutorial").mkdir()
        shutil.copy(KIT / "judge_prompt.txt", jp / "tutorial")
        steps: list[tuple[str, ...]] = [("dataset", "create", "tickets_v1", "--source-dir", "src")]
        steps += [("dataset", "materialize", "tickets_v1")]
        for cfg in ("lead1", "lead2"):
            _runstore.write_text(
                jp,
                f"systems/tickets_{cfg}_v1.yaml",
                (KIT / "systems" / f"tickets_{cfg}_v1.yaml").read_text(encoding="utf-8"),
            )
            steps.append(("run", "create", "--system", f"tickets_{cfg}_v1", "--dataset", "tickets_v1"))
        bad = [out(r)[-300:] for r in (evh(jp, *a) for a in steps) if r.returncode]
        check("setup: a project with 12 items and two arms to judge", not bad, bad)
        # the 25th call prints "25 calls"; the three calls after it are slow, so the process outlives that line
        driver = jp / "slow_judge.py"
        driver.write_text(
            "import sys, time\n"
            f"sys.path.insert(0, {str(HERE.parent)!r})\n"
            "from evaluation_harness import judge_score as js\n"
            "from evaluation_harness.judging import call_judge\n"
            "n = [0]\n"
            "def slow(message, params):\n"
            "    n[0] += 1\n"
            "    time.sleep(0.7 if 25 < n[0] <= 28 else 0)\n"
            "    return call_judge(message, params)\n"
            "js.real_call = slow\n"
            "from evaluation_harness import ops\n"
            "from evaluation_harness.ops import cli\n"
            "sys.exit(cli.main(ops.OPS['scorer-judge'], ['--dataset', 'tickets_v1', 'tickets-judge-v1', '--unvalidated']))\n",
            encoding="utf-8",
        )
        started = time.perf_counter()
        pr = subprocess.Popen(
            [PY, str(driver)],
            cwd=jp,
            env={**KEEP, "EVAL_HOME": str(jp), "EVAL_NO_CACHE": "1", "EVAL_BUILD_REF": "test-views"},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )
        assert pr.stdout is not None
        seen = [(time.perf_counter() - started, ln.rstrip("\n")) for ln in pr.stdout]
        pr.wait()
        ended = time.perf_counter() - started
        prog = [t for t, ln in seen if re.match(r"\s+25 calls, \$", ln)]
        check(
            "judge-score through a pipe: the '25 calls' line arrives while the judging goes on, not when it ends",
            pr.returncode == 0 and bool(prog) and ended - prog[0] > 1.5,
            (pr.returncode, prog, ended, [ln for _, ln in seen][-6:]),
        )
    finally:
        shutil.rmtree(jp, ignore_errors=True)
    # a local arm that declares a price of 0 (what a budgeted round asks of it) still reads as local
    _runstore.write_text(
        proj,
        "systems/tickets_free_v1.yaml",
        "system_id: tickets_free_v1\nparams:\n  provider: echo\n  sentences: 1\n"
        "  usd_per_mtok_in: 0\n  usd_per_mtok_out: 0\n",
    )
    r = evh(proj, "run", "create", "--system", "tickets_free_v1", "--dataset", "tickets_v1")
    listed = json.loads(evh(proj, "arm", "list", "--where", "local", "--json").stdout or "{}")
    local = [a["arm"].rsplit("/", 1)[-1] for a in (listed.get("result") or {}).get("arms") or []]
    check(
        "arm list: a declared price of 0 does not make a local arm read as hosted",
        r.returncode == 0 and "tickets_free_v1" in local and "tickets_lead1_v1" in local,
        (out(r)[-300:], local),
    )
finally:
    shutil.rmtree(syn, ignore_errors=True)
    shutil.rmtree(tutorial_proj, ignore_errors=True)

# A judged table at 120 columns: each judge's own score stays beside the panel's, ahead of cost and speed (0.7.1
# printed the panel's score, latency and cost, and named the judges "Not shown").
from evaluation_harness import leaderboard as lbm  # noqa: E402

os.environ["COLUMNS"] = "120"
show = [
    "judge_judge_a_unvalidated",
    "judge_judge_b_unvalidated",
    "judge_score_unvalidated",
    "cost_usd",
    "latency_ms",
    "total_cost_usd",
]
kinds = {"cost_usd": "cost", "total_cost_usd": "cost", "latency_ms": "speed"}
judged_rows = [{"system_id": f"tickets_arm{i}_v1", **dict.fromkeys(show, 3.25)} for i in range(4)]
kept = lbm._fit_columns(show, judged_rows, kinds, "judge_score_unvalidated", False)
check(
    "leaderboard: a judged table keeps each judge's score beside the panel's, ahead of cost and speed",
    {"judge_judge_a_unvalidated", "judge_judge_b_unvalidated", "judge_score_unvalidated"} <= set(kept),
    kept,
)

sys.exit(summary())
