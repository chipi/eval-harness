#!/usr/bin/env python3
"""What a goal compares its arms against, and the arms that are controls (robotics-evals, 2026-12-01).

  EVAL_STORE=files python tests/test_compare_to.py        (and EVAL_STORE=sqlite)

A goal that picks the best of many (a prompt, a model) reads every arm against the leader: the default, unchanged. A
goal that tests changes against something fixed (a training step against its policy, a policy against the zero arm) says
`compare_to: baseline`: the goal page, goal-leaderboard, the intervals chart and round-evidence read each arm against the
baseline first (paired, Holm across the arms), the leader second; a round reads the goal's setting and cannot change it.
`controls` names arms that are meant to be worse (a zero arm, a brake-only policy): never suggested for retirement.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
proj = Path(tempfile.mkdtemp(prefix="evh-compare-to-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF"):
    os.environ.pop(k, None)
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _foreign  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:fixture")
b = _foreign.Build(proj, env)
DS = "scenes_v1"
N = 30
RUN: dict[str, str] = {}


def evh(*args):
    return b.evh(*args)


def result(r):
    try:
        return json.loads(r.stdout)["result"]
    except (ValueError, KeyError):
        raise AssertionError((r.stdout + r.stderr)[-600:]) from None


def goal(gid: str, extra: str) -> str:
    return (
        f'goal_id: {gid}\nschema_version: "0.1"\ntitle: {gid}\nstatement: An invented goal for a fixture.\n'
        "decision: An invented decision.\nstatus: active\nsuccess_criteria:\n  primary:\n    measure: reached\n"
        f"    direction: higher\n{extra}datasets:\n  - {{dataset_id: {DS}, role: primary}}\n"
    )


def part(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        check(f"{fn.__name__}: ran to its end", False, f"{type(exc).__name__}: {str(exc)[:400]}")
    return fn


def arm_of(rows, system):
    return next((a for a in rows if a["arm"].endswith(f"/{system}")), {})


try:
    b.init()
    for git in (
        ["init", "-q"],
        ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "--allow-empty", "-m", "start"],
    ):  # fmt: skip
        subprocess.run(["git", *git], cwd=proj, check=True, capture_output=True, stdin=subprocess.DEVNULL)  # nosec B603 B607
    items = [f"scene_{i:02d}" for i in range(N)]
    b.source(DS, {i: f"Invented scene {i}: a corridor, two obstacles." for i in items})
    # The baseline; one arm clearly better; one the same as the baseline (worse than the leader, not than the
    # baseline); a zero arm, meant to be worse: a control.
    level = {
        "base_v1": lambda k: 0.5 + (k * 7 % 5) / 100,
        "better_v1": lambda k: 0.7 + (k * 7 % 5) / 100,
        "same_v1": lambda k: 0.5 + (k * 7 % 5) / 100 + ((k % 3) - 1) / 1000,
        "zero_v1": lambda k: 0.1 + (k * 7 % 5) / 100,
    }
    (proj / "scores").mkdir()
    for n, (system, f) in enumerate(level.items()):
        path = proj / "scores" / f"{system}.jsonl"
        path.write_text(
            "".join(
                json.dumps({"item_id": it, "reached": round(f(k), 4)}) + "\n" for k, it in enumerate(items)
            ),
            encoding="utf-8",
        )
        rid = f"{system}_20261201T10{n:02d}00Z"
        b.must(
            "run", "import", "--dataset-id", DS, "--system-id", system, "--scores", path, "--primary-metric", "reached",
            "--scorer-id", "fixture", "--run-id", rid, "--build-ref", "fixture build", "--source", f"scores/{system}",
        )  # fmt: skip
        RUN[system] = rid
    b.put("goals/g_base.yaml", goal("g_base", "  compare_to: baseline\n  controls: [zero_v1]\n"))
    b.put("goals/g_lead.yaml", goal("g_lead", "  controls: [zero_v1]\n"))
    for g in ("g_base", "g_lead"):
        b.must(
            "run", "promote", "--run", RUN["base_v1"], "--goal", g, "--reason",
            "The policy in use is the baseline of this fixture.", "--allow-dirty", "--by", "ana",
        )  # fmt: skip

    @part
    def validate_reads_the_keys():
        ok = evh("check")
        check(
            "validate: compare_to and controls are goal keys",
            ok.returncode == 0,
            (ok.stdout + ok.stderr)[-500:],
        )
        b.put("goals/g_bad.yaml", goal("g_bad", "  compare_to: parent\n"))
        bad = evh("check")
        b.put("goals/g_bad.yaml", goal("g_bad", ""))
        (proj / "data" / "goals" / "g_bad.yaml").unlink(missing_ok=True)
        said = bad.stdout + bad.stderr
        check(
            "validate: compare_to other than leader or baseline fails, naming the allowed words",
            bad.returncode != 0 and "g_bad.yaml: 'parent' is not one of ['leader', 'baseline']" in said,
            (bad.returncode, [x for x in said.splitlines() if "g_bad" in x or "compare_to" in x][:6]),
        )

    @part
    def goal_leaderboard_baseline():
        r = result(evh("goal", "leaderboard", "g_base", "--json"))
        grp = r["datasets"][0]["groups"][0]
        rows = grp["arms"]
        vs = {
            s: (arm_of(rows, s).get("vs_baseline") or {}).get("verdict")
            for s in ("better_v1", "same_v1", "zero_v1")
        }
        check(
            "goal-leaderboard, compare_to baseline: each arm is read against the baseline (paired, Holm)",
            grp.get("compared_to") == "baseline"
            and vs
            == {
                "better_v1": "significant: better",
                "same_v1": "not significant",
                "zero_v1": "significant: worse",
            },
            {"compared_to": grp.get("compared_to"), "vs": vs},
        )
        check(
            "goal-leaderboard, compare_to baseline: the leader is still read, second",
            grp["leader"].endswith("/better_v1")
            and (arm_of(rows, "same_v1").get("vs_leader") or {}).get("verdict") == "significant: worse",
            arm_of(rows, "same_v1"),
        )
        check(
            "goal-leaderboard: a control is marked",
            arm_of(rows, "zero_v1").get("control") is True and not arm_of(rows, "same_v1").get("control"),
            [(a["arm"], a.get("control")) for a in rows],
        )
        text = evh("goal", "leaderboard", "g_base").stdout
        check(
            "goal-leaderboard (text): the column says what it is against, the baseline",
            "vs baseline (paired test)" in text and "vs leader (paired test)" in text and "[control]" in text,
            text[:1500],
        )

    @part
    def goal_leaderboard_default():
        r = result(evh("goal", "leaderboard", "g_lead", "--json"))
        grp = r["datasets"][0]["groups"][0]
        check(
            "goal-leaderboard, the default: against the leader, as before; no baseline column",
            grp.get("compared_to") == "leader" and not any(a.get("vs_baseline") for a in grp["arms"]),
            {"compared_to": grp.get("compared_to")},
        )
        text = evh("goal", "leaderboard", "g_lead").stdout
        check(
            "goal-leaderboard (text), the default: no baseline column", "vs baseline" not in text, text[:1200]
        )

    @part
    def intervals_chart():
        c = result(evh("view", "chart", "intervals", "--goal", "g_base", "--json"))
        rows = {r["arm"]: r for r in (c.get("rows") or [])}
        base = next((r for k, r in rows.items() if k.startswith("base_v1")), {})
        check(
            "chart intervals, compare_to baseline: each arm's difference from the baseline; the baseline at 0",
            c.get("compared_to") == "baseline"
            and base.get("difference") == 0.0
            and base.get("verdict") == "the baseline",
            {"compared_to": c.get("compared_to"), "rows": list(rows.values())[:4]},
        )
        d = result(evh("view", "chart", "intervals", "--goal", "g_lead", "--json"))
        check(
            "chart intervals, the default: against the leader",
            d.get("compared_to") == "leader",
            d.get("compared_to"),
        )

    @part
    def catalog_goal_page():
        out = proj / "catalog"
        built = evh("catalog", "build", "--out", out)
        check("setup: the catalog builds", built.returncode == 0, (built.stdout + built.stderr)[-400:])
        base = (out / "g" / "g_base.html").read_text(encoding="utf-8")
        lead = (out / "g" / "g_lead.html").read_text(encoding="utf-8")
        check(
            "the goal page, compare_to baseline: each arm's test is against the baseline; the control is tagged",
            "test vs baseline" in base and "test vs leader" not in base and 'class="control"' in base,
            [x for x in ("test vs baseline", "test vs leader", 'class="control"') if x in base],
        )
        check(
            "the goal page, the default: against the leader, as before",
            "test vs leader" in lead and "test vs baseline" not in lead,
            [x for x in ("test vs baseline", "test vs leader") if x in lead],
        )

    @part
    def rounds():
        for g in ("g_base", "g_lead"):
            b.must(
                "round", "open", "--goal", g, "--dataset", DS, "--hypothesis", "a fixture's round",
                "--keep", "base_v1,better_v1,same_v1,zero_v1",
            )  # fmt: skip
        ev = result(evh("round", "evidence", "g_base", "r1", "--json"))
        retire = [s["what"] for s in ev["suggest"] if s["what"].startswith("retire")]
        verdict = {r["arm"].rsplit("/", 1)[-1]: r["verdict"] for r in ev["rows"]}
        check(
            "round-evidence, compare_to baseline: the rows are each arm against the round's baseline",
            ev.get("compared_to") == "baseline"
            and verdict.get("better_v1") == "significant: better"
            and verdict.get("same_v1") == "not significant",
            {"compared_to": ev.get("compared_to"), "rows": verdict},
        )
        check(
            "round-evidence, compare_to baseline: no arm no worse than the baseline is suggested for retirement, nor a control",
            retire == [],
            retire,
        )
        text = evh("round", "evidence", "g_base", "r1").stdout
        check(
            "round-evidence (text): says what the rows are against",
            "against the baseline base_v1" in text,
            text[:800],
        )
        lv = result(evh("round", "evidence", "g_lead", "r1", "--json"))
        retire = [s["what"] for s in lv["suggest"] if s["what"].startswith("retire")]
        check(
            "round-evidence, the default: against the leader; the arm worse than it is suggested for retirement, the control is not",
            lv.get("compared_to") == "leader"
            and "retire same_v1" in retire
            and not any("zero_v1" in x for x in retire),
            retire,
        )
        bad = evh(
            "round", "open", "--goal", "g_base", "--dataset", DS, "--from", "r1", "--compare-to", "leader"
        )
        check(
            "a round follows the goal: round-open has no option to compare otherwise",
            bad.returncode != 0 and "--compare-to" in (bad.stdout + bad.stderr),
            (bad.stdout + bad.stderr)[-300:],
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary("test_compare_to"))
