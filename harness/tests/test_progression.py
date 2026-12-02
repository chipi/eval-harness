#!/usr/bin/env python3
"""The progression chart (RFC-042 part C): a goal's rounds drawn in order, each arm's measure against the round's baseline.

  EVAL_STORE=files python tests/test_progression.py        (and EVAL_STORE=sqlite)

The robotics shape: a rules baseline (arm_s0, no sentences), three learned arms in a chain (arm_y, arm_x, arm_z: one, two
and three sentences), a primary dataset, a selection-only dataset and a guard axis (`length`, a limit on output_words).
Four rounds: r1 closed with nothing promoted (today `evh view chart trend` draws no point for it), r2 promoting a run, r3 with
a retired arm and a carried one, r4 on the primary one against the rules, r5 on the selection-only dataset. Every mark is read from `round-evidence` and no
test is run for the chart:

- `evh view chart progression` draws a point for every round, the unpromoted one too, while `chart trend` still skips it;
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
    return result(evh("view", "chart", "progression", "--goal", GOAL, *args, "--json"))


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
        b.must("dataset", "create", "--dataset-id", ds, "--source-dir", "tickets", *extra)
        b.must("dataset", "materialize", "--dataset-id", ds)
        b.must(
            "label",
            "import",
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
            "reference", "promote", "--dataset-id", ds, "--labels", "g", "--tier", "gold",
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
            b.must(
                "run",
                "create",
                "--system",
                name,
                "--dataset",
                ds,
                "--goal",
                GOAL,
                "--run-id",
                RUN[(ds, name)],
            )

    def promote(goal, system, why):
        b.must(
            "run",
            "promote",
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
        b.must("round", "close", "--goal", GOAL, "--round", rnd, "--conclusion", text, *extra)

    b.must(
        "round",
        "open",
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
        "round", "open", "--goal", GOAL, "--dataset", EV, "--from", "r1", "--hypothesis", "two sentences beat one",
        "--keep", "arm_s0_v1,arm_y_v1,arm_x_v1",
    )  # fmt: skip
    close("r2", "The first learned arm is the baseline now", "--promote", RUN[(EV, "arm_y_v1")])
    b.must(
        "round", "open", "--goal", GOAL, "--dataset", EV, "--from", "r2", "--hypothesis", "three sentences",
        "--keep", "arm_s0_v1,arm_y_v1,arm_z_v1", "--retire", "arm_x_v1", "--reason", "Two sentences are out on the length limit.",
    )  # fmt: skip
    close("r3", "Closed with nothing promoted, one arm retired")
    b.must(
        "round", "open", "--goal", GOAL, "--dataset", EV, "--from", "r3", "--hypothesis", "three sentences against the rules",
        "--keep", "arm_s0_v1,arm_z_v1", "--baseline", "arm_s0_v1",
    )  # fmt: skip
    close("r4", "Closed with nothing promoted, measured against the rules")
    b.must(
        "round",
        "open",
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
        t = result(evh("view", "chart", "trend", "--goal", GOAL, "--json"))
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
            ev = result(evh("round", "evidence", GOAL, rnd, "--json"))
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
            ev = result(evh("round", "evidence", GOAL, rnd, "--json"))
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
        text = evh("view", "chart", "progression", "--goal", GOAL).stdout
        check(
            f"the text and the drawing are headed `{NOTE}` for the selection-only round",
            text.count(NOTE) >= 1 and NOTE in c["svg"] and NOTE in c["caption"],
            text[:400],
        )
        only = result(evh("view", "chart", "progression", "--goal", GOAL, "--dataset", DEV, "--json"))
        check(
            "--dataset on the selection-only dataset: only r5, headed as selection only",
            {r["round"] for r in only["rows"]} == {"r5"}
            and NOTE
            in evh("view", "chart", "progression", "--goal", GOAL, "--dataset", DEV).stdout.splitlines()[0],
            evh("view", "chart", "progression", "--goal", GOAL, "--dataset", DEV).stdout[:200],
        )
        main = result(evh("view", "chart", "progression", "--goal", GOAL, "--dataset", EV, "--json"))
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

    @part
    def drawing_text_has_room():
        from evaluation_harness import catalog_charts as cc  # noqa: PLC0415

        def pt(rnd, y):
            return {"round": rnd, "y": y, "lo": y - 0.1, "hi": y + 0.1, "mark": None, "arm": f"runs/d/a_{rnd}",
                    "retired": False, "out": None}  # fmt: skip

        long = "orrery_triage_v1_labelled_with_a_long_name"
        rounds = [
            {"id": "r1", "dataset": long, "selection": False},
            {"id": "r2", "dataset": "other_set", "selection": False},
            {"id": "r3", "dataset": long, "selection": False},
        ]
        svg = cc.progression(
            rounds,
            [{"panel": "quality", "kind": "primary", "title": "f1 (higher is better)", "baseline": [], "limit": [],
              "series": {"a": [pt(r["id"], 0.3 + 0.1 * i) for i, r in enumerate(rounds)]}}],
            "x",
        )  # fmt: skip
        axis = min(float(m) for m in re.findall(r'<line x1="([\d.]+)" x2="\1"', svg))
        width = float(re.search(r'viewBox="0 0 ([\d.]+)', svg).group(1))
        cut = []
        label = (
            r'<text x="[\d.]+" y="[\d.]+" text-anchor="(\w+)" class="tick"><title>[^<]*</title>'
            r"((?:<tspan[^>]*>[^<]*</tspan>)+)</text>"
        )
        for m in re.finditer(label, svg):
            for tx, t in re.findall(r'<tspan x="([\d.]+)"[^>]*>([^<]*)</tspan>', m.group(2)):
                half, x = len(t) * cc.LABEL_W / 2, float(tx)
                left = {"middle": x - half, "start": x, "end": x - 2 * half}[m.group(1)]
                if left < axis or left + 2 * half > width:
                    cut.append((t, round(left), round(left + 2 * half), axis, width))
        check(
            "a round's label (a long dataset name under the first) stays between the y axis, whose ticks sit left of it, "
            "and the drawing's edge",
            not cut and "orrery_" in svg,
            cut[:3],
        )
        one = cc.progression(
            [{**r, "dataset": "d"} for r in rounds],
            [{"panel": "quality", "kind": "primary", "title": "f1 (higher is better)", "baseline": [], "limit": [],
              "series": {"a": [pt(r["id"], 0.3 + 0.1 * i) for i, r in enumerate(rounds)]}}],
            "x",
        )  # fmt: skip
        first = min(float(y) for y in re.findall(r'<text x="[\d.]+" y="([\d.]+)"', one))
        check(
            "the first text of a drawing with no note has room above it for its height (its baseline is no higher than 14)",
            first >= 14,
            first,
        )

    @part
    def limit_reasons_name_no_scorer():
        from evaluation_harness import charts  # noqa: PLC0415

        scorer = "5f2c057c"
        reason = f"false_alarm worse than the baseline base_v1 · rescored {scorer} (paired test, p 0.01)"

        def arm(name, **more):
            return {"arm": name, "label": name, "leader": False, "mean": 0.5, "vs_leader": {},
                    "flags": [], "axes": {}, **more}  # fmt: skip

        grp = {
            "dataset": "d", "measure": "m", "scored_against": "gold", "direction": "higher", "scorer": scorer,
            "arms": [
                arm("lead_v1", leader=True, mean=0.9),
                arm("out_v1", flags=[reason], axes={"false_alarm": {"within": False}}),
                arm("ok_v1", vs_leader={"delta": -0.1, "ci": [-0.2, 0.0], "p": 0.2, "verdict": "not significant"}),
            ],
        }  # fmt: skip
        was = charts._group
        charts._group = lambda goal, dataset: grp
        try:
            c = charts.intervals("g")
        finally:
            charts._group = was
        check(
            "chart intervals: an arm out on a limit is said as the page says arms, the scorer named once and never "
            "after the baseline",
            "false_alarm worse than the baseline base_v1" in c["caption"]
            and f"rescored {scorer}" not in c["caption"]
            and f"by scorer {scorer}" in c["caption"],
            c["caption"][-300:],
        )

    @part
    def points_stay_inside_their_slot():
        from evaluation_harness import catalog_charts as cc  # noqa: PLC0415

        rounds = [{"id": f"r{i}", "dataset": "d", "selection": False} for i in (1, 2, 3)]
        names = [f"s{k}" for k in range(30)]
        series = {
            s: [{"round": r["id"], "y": 0.4 + 0.01 * k, "lo": None, "hi": None, "mark": None, "arm": f"runs/d/{s}",
                 "retired": False, "out": "over" if k == 29 else None} for r in rounds]
            for k, s in enumerate(names)
        }  # fmt: skip
        svg = cc.progression(
            rounds, [{"panel": "quality", "kind": "primary", "title": "m", "baseline": [], "limit": [], "series": series}], "x"
        )  # fmt: skip
        axis = min(float(m) for m in re.findall(r'<line x1="([\d.]+)" x2="\1"', svg))
        edge = float(
            re.search(
                r'<line x1="[\d.]+" x2="([\d.]+)" y1="[\d.]+" y2="[\d.]+" stroke="var\(--muted\)"/>', svg
            ).group(1)
        )
        by_round: dict[str, list[float]] = {}
        for rid, cx in re.findall(r'data-round="(r\d)"[^>]* cx="([\d.]+)"', svg):
            by_round.setdefault(rid, []).append(float(cx))
        centre = {k: (max(v) + min(v)) / 2 for k, v in by_round.items()}
        spacing = centre["r2"] - centre["r1"]
        spread = max(max(v) - min(v) for v in by_round.values())
        allx = [x for v in by_round.values() for x in v]
        check(
            "30 systems in 3 rounds: each round's points spread at most 60% of the round spacing, all inside the plot",
            len(allx) == 90 and spread <= 0.6 * spacing + 1 and min(allx) > axis and max(allx) < edge,
            {"spread": spread, "spacing": spacing, "x": (min(allx), max(allx)), "plot": (axis, edge)},
        )

    @part
    def many_systems_draw_the_decisive_ones():
        many = "g_many"
        fillers = [f"fill_{k:02d}_v1" for k in range(10)]
        b.put(f"goals/{many}.yaml", goal_text(many, ((EV, "primary"),)))
        for name in fillers:
            b.put(
                f"systems/{name}.yaml",
                f"system_id: {name}\nparams:\n  provider: echo\n  sentences: {len(name) % 4}\n",
            )
        for name in (*fillers, "arm_s0_v1", "arm_y_v1"):
            b.must(
                "run",
                "create",
                "--system",
                name,
                "--dataset",
                EV,
                "--goal",
                many,
                "--run-id",
                f"{name}_many_20261130T100000Z",
            )
        b.must(
            "run", "promote", "--run", "arm_s0_v1_many_20261130T100000Z", "--goal", many, "--reason", "The rules are the baseline of this fixture.",
            "--allow-dirty", "--by", "ana",
        )  # fmt: skip
        b.must(
            "round", "open", "--goal", many, "--dataset", EV, "--hypothesis", "many systems",
            "--keep", ",".join((*fillers, "arm_s0_v1", "arm_y_v1")),
        )  # fmt: skip
        b.must(
            "round", "close", "--goal", many, "--round", "r1", "--conclusion", "Closed with nothing promoted"
        )
        ev = result(evh("round", "evidence", many, "r1", "--json"))

        def drawn(c):
            return {
                m.rsplit("/", 1)[-1] for m in re.findall(r'data-point="1"[^>]*data-arm="([^"]*)"', c["svg"])
            }

        c = result(evh("view", "chart", "progression", "--goal", many, "--json"))
        base = {r["arm"].rsplit("/", 1)[-1] for r in c["rows"] if r["kind"] == "baseline"}
        decisive = {ev["leader"].rsplit("/", 1)[-1]} | base
        every = result(evh("view", "chart", "progression", "--goal", many, "--arms", "all", "--json"))
        check(
            "more systems than the palette has colours: the drawing holds each round's leader and baseline only",
            drawn(c) == decisive and len(decisive) <= 2,
            {"drawn": sorted(drawn(c)), "decisive": sorted(decisive)},
        )
        check(
            "the caption counts the systems left out and names the command that draws them all",
            f"{12 - len(decisive)} other systems left out" in c["caption"]
            and f"evh view chart progression --goal {many} --arms all" in c["caption"],
            c["caption"][-260:],
        )
        arm_systems = {r["arm"].rsplit("/", 1)[-1] for r in c["rows"] if r["kind"] == "arm"}
        check(
            "the table keeps every system's row, drawn or not",
            len(arm_systems) == 12 and c["rows"] == every["rows"],
            len(arm_systems),
        )
        check(
            "--arms all draws all of them, and says nothing is left out",
            len(drawn(every)) == 12 and "left out of the drawing" not in every["caption"],
            len(drawn(every)),
        )
        picked = result(
            evh(
                "view",
                "chart",
                "progression",
                "--goal",
                many,
                "--arms",
                f"{fillers[0]},{fillers[1]}",
                "--json",
            )
        )
        check(
            "--arms names the systems to draw: all of them, and no cut",
            drawn(picked) == set(fillers[:2]) and "left out of the drawing" not in picked["caption"],
            sorted(drawn(picked)),
        )
        text = evh("view", "chart", "progression", "--goal", many).stdout
        check("the CLI's text keeps every row", all(f in text for f in fillers), text[:200])

    # -- the goal page -------------------------------------------------------------------------------------------------
    @part
    def goal_page():
        out = proj / "catalog-export"
        b.must("catalog", "build", "--out", str(out))
        with_rounds = (out / "g" / f"{GOAL}.html").read_text(encoding="utf-8")
        plain = (out / "g" / f"{PLAIN}.html").read_text(encoding="utf-8")
        check(
            "the goal page of a goal with rounds shows the progression, with its command, and no trend",
            f"chart-progression-{GOAL}" in with_rounds
            and f"evh view chart progression --goal {GOAL}" in with_rounds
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
            and 'evh view chart ${armed ? "progression" : "trend"} --goal ${id}' in js
            and 'chartBox("trend"' in js,
            "",
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
