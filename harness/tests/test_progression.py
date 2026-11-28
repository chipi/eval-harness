#!/usr/bin/env python3
"""The progression chart (RFC-042 part C): a goal's rounds drawn in order, each arm's measure against the round's baseline.

  EVAL_STORE=files python tests/test_progression.py        (and EVAL_STORE=sqlite)

The robotics shape: a rules baseline (arm_s0, no sentences), three learned arms in a chain (arm_y, arm_x, arm_z: one, two
and three sentences), a primary dataset, a selection-only dataset and a guard axis (`length`, a limit on output_words).
Four rounds: r1 closed with nothing promoted (today `evh chart trend` draws no point for it), r2 promoting a run, r3 with
a retired arm and a carried one, r4 on the primary one against the rules, r5 on the selection-only dataset. Every mark is read from `round-evidence` and no
test is run for the chart:

- `evh chart progression` draws a point for every round, the unpromoted one too, while `chart trend` still skips it;
- each point's mark equals the round-evidence verdict of the leader against the baseline the round started from, and
  no other arm is marked (round-evidence tests no other arm against the baseline);
- the guard panel marks the arms `round-evidence` says are out, and draws the limit;
- a round on another dataset breaks the series (no segment joins r4 and r5) and names the dataset; the selection-only
  round is headed "selection only: not evidence";
- a carried arm repeats its point, a retired one is drawn with its round; `--json` is the table the drawing holds;
- the goal page shows the progression where the goal has rounds and the trend where it has none.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
proj = Path(tempfile.mkdtemp(prefix="evh-progression-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF"):
    os.environ.pop(k, None)
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _foreign  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:fixture", EVAL_BUILD_REF="test-progression")
b = _foreign.Build(proj, env)

NOTE = "selection only: not evidence"
EV, DEV = "queue_v1", "queue_dev_v1"
GOAL, PLAIN = "g_prog", "g_plain"
LIMIT = 20
SYSTEMS = {"arm_s0_v1": 0, "arm_y_v1": 1, "arm_x_v1": 2, "arm_z_v1": 3}
RUN = {}  # (dataset, system) -> run id
VS_BASE = "the baseline it started from"
#: the system each round started from: the rules, then (r2 promoted arm_y) arm_y; the selection dataset has none promoted
BASE = {"r1": "arm_s0_v1", "r2": "arm_s0_v1", "r3": "arm_y_v1", "r4": "arm_s0_v1", "r5": None}


def evh(*args):
    return b.evh(*args)


def result(r):
    try:
        return json.loads(r.stdout)["result"]
    except ValueError as exc:
        raise AssertionError(f"exit {r.returncode}: {said(r)[-400:]}") from exc


def said(r):
    return r.stdout + r.stderr


def goal_text(gid, datasets, axes=""):
    ds = "".join(f"  - {{dataset_id: {d}, role: {role}}}\n" for d, role in datasets)
    return (
        f'goal_id: {gid}\nschema_version: "0.1"\ntitle: {gid}\nstatement: An invented goal for a fixture.\n'
        "decision: An invented decision.\nstatus: active\nsuccess_criteria:\n  primary:\n    measure: overlap_f1\n"
        f"    direction: higher\n  axes:\n{axes}datasets:\n{ds}"
    )


def part(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        check(f"{fn.__name__}: ran to its end", False, f"{type(exc).__name__}: {str(exc)[:300]}")
    return fn


def chart(*args):
    return result(evh("chart", "progression", "--goal", GOAL, *args, "--json"))


def arm_rows(c, panel="quality"):
    return [r for r in c["rows"] if r["panel"] == panel and r["kind"] == "arm"]


def points(svg):
    """(panel, round, arm, value) of every point the drawing holds."""
    return sorted(
        (m["panel"], m["round"], m["arm"], float(m["v"]))
        for m in (
            dict(re.findall(r'data-(\w+)="([^"]*)"', tag))
            for tag in re.findall(r"<circle [^>]*data-point[^>]*>", svg)
        )
    )


try:
    b.init()
    for git in (
        ["init", "-q"],
        ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "--allow-empty", "-m", "start"],
    ):  # fmt: skip
        subprocess.run(["git", *git], cwd=proj, check=True, capture_output=True, stdin=subprocess.DEVNULL)  # nosec B603 B607
    shutil.copytree(_foreign.KIT / "tickets", proj / "tickets")
    for ds, extra in ((EV, ()), (DEV, ("--use", "selection"))):
        b.must("dataset-create", "--dataset-id", ds, "--source-dir", "tickets", *extra)
        b.must("dataset-materialize", "--dataset-id", ds)
        b.must(
            "label-import",
            "--sheet",
            str(_foreign.KIT / "gold"),
            "--dataset-id",
            ds,
            "--set",
            "g",
            "--by",
            "ana",
        )
        b.must(
            "reference-promote", "--dataset-id", ds, "--labels", "g", "--tier", "gold",
            "--reason", "The hand-written summaries decide this queue.", "--by", "ana",
        )  # fmt: skip
    b.put(
        f"goals/{GOAL}.yaml",
        goal_text(
            GOAL,
            ((EV, "primary"), (DEV, "dev")),
            f"    length: {{measure: output_words, direction: lower, limit: {LIMIT}}}\n",
        ),
    )
    b.put(f"goals/{PLAIN}.yaml", goal_text(PLAIN, ((EV, "primary"),)))
    for name, n in SYSTEMS.items():
        b.put(f"systems/{name}.yaml", f"system_id: {name}\nparams:\n  provider: echo\n  sentences: {n}\n")
        for day, ds in enumerate((EV, DEV)):
            RUN[(ds, name)] = f"{name}_2026111{day}T100000Z"
            b.must("run", "--system", name, "--dataset", ds, "--goal", GOAL, "--run-id", RUN[(ds, name)])

    def promote(goal, system, why):
        b.must(
            "run-promote",
            "--run",
            RUN[(EV, system)],
            "--goal",
            goal,
            "--reason",
            why,
            "--allow-dirty",
            "--by",
            "ana",
        )

    promote(GOAL, "arm_s0_v1", "The rules are the baseline of this fixture.")
    promote(PLAIN, "arm_s0_v1", "The rules are the baseline of this fixture.")

    def close(rnd, text, *extra):
        b.must("round-close", "--goal", GOAL, "--round", rnd, "--conclusion", text, *extra)

    b.must(
        "round-open",
        "--goal",
        GOAL,
        "--dataset",
        EV,
        "--hypothesis",
        "one sentence beats none",
        "--keep",
        "arm_s0_v1,arm_y_v1",
    )
    close("r1", "Closed with nothing promoted")
    b.must(
        "round-open", "--goal", GOAL, "--dataset", EV, "--from", "r1", "--hypothesis", "two sentences beat one",
        "--keep", "arm_s0_v1,arm_y_v1,arm_x_v1",
    )  # fmt: skip
    close("r2", "The first learned arm is the baseline now", "--promote", RUN[(EV, "arm_y_v1")])
    b.must(
        "round-open", "--goal", GOAL, "--dataset", EV, "--from", "r2", "--hypothesis", "three sentences",
        "--keep", "arm_s0_v1,arm_y_v1,arm_z_v1", "--retire", "arm_x_v1", "--reason", "Two sentences are out on the length limit.",
    )  # fmt: skip
    close("r3", "Closed with nothing promoted, one arm retired")
    b.must(
        "round-open", "--goal", GOAL, "--dataset", EV, "--from", "r3", "--hypothesis", "three sentences against the rules",
        "--keep", "arm_s0_v1,arm_z_v1", "--baseline", "arm_s0_v1",
    )  # fmt: skip
    close("r4", "Closed with nothing promoted, measured against the rules")
    b.must(
        "round-open",
        "--goal",
        GOAL,
        "--dataset",
        DEV,
        "--hypothesis",
        "the same on the selection set",
        "--keep",
        "arm_s0_v1,arm_y_v1,arm_x_v1",
    )
    close("r5", "The selection set agrees")
    ROUNDS = ["r1", "r2", "r3", "r4", "r5"]

    # -- today: a round closed with nothing promoted adds no point to the trend ---------------------------------------
    @part
    def trend_skips_unpromoted():
        t = result(evh("chart", "trend", "--goal", GOAL, "--json"))
        got = {str(r["version"]) for r in t["rows"]}
        p = chart()
        check(
            "today: `chart trend` has no point for r1 (nothing promoted); `chart progression` has one for every round",
            "r1" not in got and "r2" in got and {r["round"] for r in arm_rows(p)} == set(ROUNDS),
            {"trend": sorted(got), "progression": sorted({r["round"] for r in arm_rows(p)})},
        )

    # -- the marks are round-evidence's -------------------------------------------------------------------------------
    @part
    def marks_are_round_evidence():
        c = chart()
        check(
            "progression --json: the chart's kind and a drawing",
            c["kind"] == "progression" and "<svg" in c["svg"],
            c["kind"],
        )
        seen_marks = set()
        for rnd in ROUNDS:
            ev = result(evh("round-evidence", GOAL, rnd, "--json"))
            row = next((x for x in ev["against"] if x["label"] == VS_BASE), None)
            want = {a: (row["verdict"] if row and a == ev["leader"] else None) for a in ev["arms"]}
            got = {r["arm"]: r["mark"] for r in arm_rows(c) if r["round"] == rnd and not r["retired"]}
            if row:
                seen_marks.add(row["verdict"])
            check(
                f"{rnd}: every arm in play is drawn, with the mark round-evidence gives (the leader's verdict against its baseline, none for the rest)",
                got == want,
                {"chart": got, "evidence": want},
            )
            base = [
                r["arm"].rsplit("/", 1)[-1]
                for r in c["rows"]
                if r["panel"] == "quality" and r["kind"] == "baseline" and r["round"] == rnd
            ]
            check(
                f"{rnd}: the round's baseline is its own line: {BASE[rnd] or 'none (the dataset has no promoted baseline)'}",
                base == ([BASE[rnd]] if BASE[rnd] else []),
                base,
            )
        check(
            "(control) one round's leader is significantly better than its baseline: drawn with a triangle, as round-evidence says",
            "significant: better" in seen_marks and "▲" in c["svg"],
            seen_marks,
        )

    @part
    def unpromoted_carried_retired():
        c = chart()
        r1 = {r["arm"].rsplit("/", 1)[-1]: r for r in arm_rows(c) if r["round"] == "r1"}
        r2 = {r["arm"].rsplit("/", 1)[-1]: r for r in arm_rows(c) if r["round"] == "r2"}
        check(
            "an unpromoted round's arms are drawn (r1: the rules and arm_y)",
            sorted(r1) == ["arm_s0_v1", "arm_y_v1"],
            sorted(r1),
        )
        check(
            "a carried arm repeats its point (arm_y: r1's value is r2's, marked carried)",
            r1["arm_y_v1"]["value"] == r2["arm_y_v1"]["value"] and r2["arm_y_v1"]["carried"],
            (r1["arm_y_v1"], r2["arm_y_v1"]),
        )
        r3 = {r["arm"].rsplit("/", 1)[-1]: r for r in arm_rows(c) if r["round"] == "r3"}
        check(
            "a retired arm is drawn in the round that retired it, marked retired, with no mark; arm_z is new there",
            r3["arm_x_v1"]["retired"]
            and r3["arm_x_v1"]["value"] is not None
            and r3["arm_x_v1"]["mark"] is None
            and "arm_z_v1" in r3,
            sorted(r3),
        )

    # -- the guard -----------------------------------------------------------------------------------------------------
    @part
    def guard_panel():
        c = chart()
        panels = {r["panel"] for r in c["rows"]}
        check("the guard axis is its own panel below the primary", panels == {"quality", "length"}, panels)
        for rnd in ROUNDS:
            ev = result(evh("round-evidence", GOAL, rnd, "--json"))
            marked = {r["arm"] for r in arm_rows(c, "length") if r["round"] == rnd and r["out"]}
            check(
                f"{rnd}: the guard panel's marked arms are round-evidence's `out`",
                marked == set(ev["out"]),
                {"chart": sorted(marked), "out": sorted(ev["out"])},
            )
            limit = [
                r for r in c["rows"] if r["panel"] == "length" and r["kind"] == "limit" and r["round"] == rnd
            ]
            check(
                f"{rnd}: the limit is a line at {LIMIT}",
                len(limit) == 1 and limit[0]["value"] == LIMIT,
                limit,
            )
        check(
            "(control) an arm is out on the limit in some round",
            any(r["out"] for r in arm_rows(c, "length")),
            "",
        )

    # -- another dataset breaks the series -----------------------------------------------------------------------------
    @part
    def gap_and_selection():
        c = chart()
        check(
            "r5 is on the other dataset, named in the table; its rows are selection only",
            {r["dataset"] for r in arm_rows(c) if r["round"] == "r5"} == {DEV}
            and all(r["selection_only"] for r in arm_rows(c) if r["round"] == "r5")
            and not any(r["selection_only"] for r in arm_rows(c) if r["round"] != "r5"),
            "",
        )
        joins = set(re.findall(r'data-join="([^"]+)"', c["svg"]))
        check(
            "no segment joins r4 and r5 (a gap), and the series join inside the first dataset",
            not any(j.endswith(":r4-r5") for j in joins)
            and any(j.endswith(":r2-r3") for j in joins)
            and "data-gap" in c["svg"]
            and DEV in c["svg"],
            sorted(joins),
        )
        text = evh("chart", "progression", "--goal", GOAL).stdout
        check(
            f"the text and the drawing are headed `{NOTE}` for the selection-only round",
            text.count(NOTE) >= 1 and NOTE in c["svg"] and NOTE in c["caption"],
            text[:400],
        )
        only = result(evh("chart", "progression", "--goal", GOAL, "--dataset", DEV, "--json"))
        check(
            "--dataset on the selection-only dataset: only r5, headed as selection only",
            {r["round"] for r in only["rows"]} == {"r5"}
            and NOTE in evh("chart", "progression", "--goal", GOAL, "--dataset", DEV).stdout.splitlines()[0],
            evh("chart", "progression", "--goal", GOAL, "--dataset", DEV).stdout[:200],
        )
        main = result(evh("chart", "progression", "--goal", GOAL, "--dataset", EV, "--json"))
        check(
            "--dataset on the primary one: r1 to r4, no gap",
            {r["round"] for r in main["rows"]} == {"r1", "r2", "r3", "r4"} and "data-gap" not in main["svg"],
            "",
        )

    # -- --json is the drawing -----------------------------------------------------------------------------------------
    @part
    def json_is_the_drawing():
        c = chart()
        drawn = points(c["svg"])
        table = sorted(
            (r["panel"], r["round"], r["arm"], float(r["value"]))
            for r in c["rows"]
            if r["kind"] == "arm" and r["value"] is not None
        )
        check(
            "--json: the table holds the points the drawing draws, no more, no fewer",
            drawn == table and len(table) > 0,
            {"drawn": drawn[:3], "table": table[:3]},
        )
        arms = chart("--arms", "arm_y_v1")
        check(
            "--arms: only that system's arms (and each round's baseline)",
            {r["arm"].rsplit("/", 1)[-1] for r in arms["rows"] if r["kind"] == "arm"} == {"arm_y_v1"}
            and any(r["kind"] == "baseline" for r in arms["rows"]),
            "",
        )
        other = chart("--measure", "output_words")
        check(
            "--measure other than the goal's primary: drawn, with no mark (round-evidence reads the primary only)",
            {r["mark"] for r in arm_rows(other)} == {None}
            and arm_rows(other)[0]["measure"] == "output_words",
            "",
        )

    @part
    def significant_marks_are_drawn():
        from evaluation_harness import catalog_charts as cc  # noqa: PLC0415

        def pt(rnd, mark):
            return {
                "round": rnd,
                "y": 0.5,
                "lo": 0.4,
                "hi": 0.6,
                "mark": mark,
                "arm": f"runs/d/a_{rnd}",
                "retired": False,
                "out": None,
            }

        svg = cc.progression(
            [{"id": f"r{i}", "dataset": "d", "selection": False} for i in (1, 2, 3)],
            [{"panel": "quality", "kind": "primary", "title": "m", "baseline": [], "limit": [],
              "series": {"a": [pt("r1", "significant: better"), pt("r2", "significant: worse"), pt("r3", "not significant")]}}],
            "x",
        )  # fmt: skip
        check(
            "the drawing marks a significant verdict with a triangle and an insignificant one with none",
            svg.count("▲") == 1 and svg.count("▼") == 1 and svg.count("data-mark=") == 3,
            [svg.count("▲"), svg.count("▼")],
        )

    # -- the goal page -------------------------------------------------------------------------------------------------
    @part
    def goal_page():
        out = proj / "catalog-export"
        b.must("catalog", "--out", str(out))
        with_rounds = (out / "g" / f"{GOAL}.html").read_text(encoding="utf-8")
        plain = (out / "g" / f"{PLAIN}.html").read_text(encoding="utf-8")
        check(
            "the goal page of a goal with rounds shows the progression, with its command, and no trend",
            f"chart-progression-{GOAL}" in with_rounds
            and f"evh chart progression --goal {GOAL}" in with_rounds
            and "chart-trend-" not in with_rounds
            and NOTE in with_rounds,
            re.sub(r"<[^>]+>", " ", with_rounds)[:300],
        )
        check(
            "the goal page of a goal with no rounds still shows the trend",
            f"chart-trend-{PLAIN}" in plain and "chart-progression-" not in plain,
            re.sub(r"<[^>]+>", " ", plain)[:300],
        )

    @part
    def workbench_goal_screen():
        js = (HARNESS / "workbench" / "live.js").read_text(encoding="utf-8")
        check(
            "the Workbench's goal screen draws the progression for a goal with rounds, with its command, and keeps the trend otherwise",
            'chartBox("progression"' in js
            and 'evh chart ${armed ? "progression" : "trend"} --goal ${id}' in js
            and 'chartBox("trend"' in js,
            "",
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
