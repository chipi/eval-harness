#!/usr/bin/env python3
"""A guard on another dataset, and a round that stays frozen (RFC-042 part B, item 4).

  EVAL_STORE=files python tests/test_guard_dataset.py        (and EVAL_STORE=sqlite)

Robotics' shape: a primary dataset and a guard dataset, a guard axis `detail` (a per-item measure, `limit: baseline`,
`compare: mean`, `dataset: <the guard dataset>`), a rules baseline and learned arms in a chain. The echo provider answers
`sentences` sentences of a ticket: 1, 16 and 28.5 words on average for 0, 1 and 2, and the overlap with the gold summaries
is best at 2. The guard is words written, `direction: higher` (the echo provider has no measure the rules arm is worst on
that a lower-is-better guard could read): no fewer than the baseline's. Two arms are not run on the guard dataset when the
round reads it.

- today an axis cannot name a dataset (the goal schema refuses it); `goal-set` takes it, and refuses a dataset that does not
  exist or the goal's own primary one;
- the guard reads the same system's arm on the guard dataset: an arm with no run there is "not measured on the guard", out of
  the goal page, `round-evidence` and the progression chart's panel, and refused by `evh round close --promote` and `run-promote`
  unless `--override-guard`;
- `round-evidence` says "beats the baseline on the primary and passes every guard" when the leader does, or names the guard;
- an open round reads the live arm on the guard and says so: a run made there changes it;
- `round-close` records the runs each guard read (`guards: [{axis, dataset, runs}]`); a closed round reads those and never the
  live arm: a run made on the guard dataset after it closed changes nothing its evidence, its promotion refusal and its
  progression say (byte-equal), while the goal page, which reads live, does change;
- the progression chart's guard panel for a guard on another dataset is headed with that dataset's name.
"""

import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
proj = Path(tempfile.mkdtemp(prefix="evh-guard-ds-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF"):
    os.environ.pop(k, None)
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _foreign  # noqa: E402
import _runstore  # noqa: E402
import yaml  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:fixture", EVAL_BUILD_REF="test-guard-dataset")
b = _foreign.Build(proj, env)

EV, GD = "queue_v1", "queue_guard_v1"
GOAL = "g_gd"
SYSTEMS = {"arm_s0_v1": 0, "arm_y_v1": 1, "arm_x_v1": 2, "arm_n_v1": 1, "arm_m_v1": 1}
ON_GUARD = ("arm_s0_v1", "arm_y_v1", "arm_x_v1")  # the arms run on the guard dataset before the round closes
RUN = {}  # (dataset, system) -> run id


def evh(*args):
    return b.evh(*args)


def result(r):
    try:
        return json.loads(r.stdout)["result"]
    except ValueError as exc:
        raise AssertionError(f"exit {r.returncode}: {said(r)[-400:]}") from exc


def said(r):
    return r.stdout + r.stderr


def goal_text(axes):
    return (
        f'goal_id: {GOAL}\nschema_version: "0.1"\ntitle: {GOAL}\nstatement: An invented goal for a fixture.\n'
        "decision: An invented decision.\nstatus: active\nsuccess_criteria:\n  primary:\n    measure: overlap_f1\n"
        f"    direction: higher\n  axes:\n{axes}datasets:\n  - {{dataset_id: {EV}, role: primary}}\n"
        f"  - {{dataset_id: {GD}, role: guard}}\n"
    )


COLLISIONS = "    detail: {measure: output_words, direction: higher, limit: baseline, compare: mean%s}\n"


def part(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        check(f"{fn.__name__}: ran to its end", False, f"{type(exc).__name__}: {str(exc)[:300]}")
    return fn


def evidence(rnd="r1"):
    return result(evh("round", "evidence", GOAL, rnd, "--json"))


def round_doc(rnd="r1"):
    return yaml.safe_load(_runstore.read_text(proj, f"rounds/{GOAL}/{rnd}.yaml"))


def out_of(ev):
    return sorted(a.rsplit("/", 1)[-1] for a in ev.get("out", {}))


def run_on_guard(system):
    RUN[(GD, system)] = f"{system}_20261112T100000Z"
    b.must(
        "run", "create", "--system", system, "--dataset", GD, "--goal", GOAL, "--run-id", RUN[(GD, system)]
    )


def changed(was, now):
    """The first lines that differ, for a failure's detail."""
    if isinstance(was, str) and isinstance(now, str):
        return list(difflib.unified_diff(was.splitlines(), now.splitlines(), lineterm="", n=0))[:8]
    return {"was": was, "now": now}


def goal_page():
    r = result(evh("goal", "leaderboard", GOAL, "--json"))
    return " ".join(w for d in r["datasets"] for g in d["groups"] for w in g["why"])


try:
    b.init()
    for git in (
        ["init", "-q"],
        ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "--allow-empty", "-m", "start"],
    ):  # fmt: skip
        subprocess.run(["git", *git], cwd=proj, check=True, capture_output=True, stdin=subprocess.DEVNULL)  # nosec B603 B607
    shutil.copytree(_foreign.KIT / "tickets", proj / "tickets")
    for ds in (EV, GD):
        b.must("dataset", "create", "--dataset-id", ds, "--source-dir", "tickets")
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
    b.put(f"goals/{GOAL}.yaml", goal_text(COLLISIONS % ""))

    # -- today: an axis cannot name a dataset ---------------------------------------------------------------------------
    @part
    def goal_set_takes_a_dataset():
        r = evh("goal", "set", GOAL, "--by", "ana", "--set", f"success_criteria.axes.detail.dataset={GD}")
        check(
            "goal-set: an axis names the dataset its guard reads (today the goal schema refuses `dataset`)",
            r.returncode == 0,
            said(r)[-400:],
        )
        doc = yaml.safe_load(_runstore.read_text(proj, f"goals/{GOAL}.yaml"))
        check(
            "...and the goal keeps it",
            doc["success_criteria"]["axes"]["detail"].get("dataset") == GD,
            doc["success_criteria"]["axes"]["detail"],
        )
        r = evh(
            "goal", "set", GOAL, "--by", "ana", "--set", "success_criteria.axes.detail.dataset=no_such_ds_v9"
        )
        check(
            "goal-set refuses a dataset that does not exist, naming it",
            r.returncode != 0 and "no_such_ds_v9" in said(r),
            said(r)[-300:],
        )
        r = evh("goal", "set", GOAL, "--by", "ana", "--set", f"success_criteria.axes.detail.dataset={EV}")
        check(
            "goal-set refuses the goal's own primary dataset: a guard on it is the axis's own",
            r.returncode != 0 and "primary" in said(r),
            said(r)[-300:],
        )
        doc = yaml.safe_load(_runstore.read_text(proj, f"goals/{GOAL}.yaml"))
        check(
            "...and the refused edits changed nothing",
            doc["success_criteria"]["axes"]["detail"].get("dataset") == GD,
            doc["success_criteria"]["axes"]["detail"],
        )
        v = evh("check")
        check(
            "validate (V14): the goal with a guard dataset is fine",
            "V14" in v.stdout and "problem" not in "".join(x for x in v.stdout.splitlines() if "V14" in x),
            [x for x in v.stdout.splitlines() if "V14" in x],
        )
        bad = _runstore.read_text(proj, f"goals/{GOAL}.yaml").replace(f"dataset: {GD}", f"dataset: {EV}")
        b.put(f"goals/{GOAL}.yaml", bad)
        v = evh("check")
        lines = [x for x in (v.stdout + v.stderr).splitlines() if "V14" in x or "primary" in x]
        check(
            "validate (V14): an axis naming the goal's primary dataset is a problem",
            v.returncode != 0 and any("detail" in x and EV in x for x in (v.stdout + v.stderr).splitlines()),
            lines,
        )
        b.put(f"goals/{GOAL}.yaml", bad.replace(f"dataset: {EV}", f"dataset: {GD}"))

    for name, n in SYSTEMS.items():
        b.put(f"systems/{name}.yaml", f"system_id: {name}\nparams:\n  provider: echo\n  sentences: {n}\n")
        RUN[(EV, name)] = f"{name}_20261111T100000Z"
        b.must(
            "run", "create", "--system", name, "--dataset", EV, "--goal", GOAL, "--run-id", RUN[(EV, name)]
        )
    for name in ON_GUARD:
        run_on_guard(name)
    b.must(
        "round", "open", "--goal", GOAL, "--dataset", EV, "--hypothesis", "two sentences beat three on overlap",
        "--keep", "arm_s0_v1,arm_y_v1,arm_x_v1,arm_n_v1,arm_m_v1", "--baseline", RUN[(EV, "arm_s0_v1")],
    )  # fmt: skip

    # -- an arm with no run on the guard dataset is not measured on the guard ---------------------------------------------
    @part
    def not_measured_is_out():
        ev = evidence()
        text = " ".join(ev["notes"])
        check(
            "round-evidence: the arms with no run on the guard dataset are out, as `not measured on the guard`, naming it",
            out_of(ev) == ["arm_m_v1", "arm_n_v1"] and f"detail not measured on the guard {GD}" in text,
            {"out": out_of(ev), "notes": ev["notes"]},
        )
        check(
            "...and the arms that ran there are read against the round's baseline arm on it (arm_s0 writes the fewest words): within",
            "arm_x_v1" not in out_of(ev) and "the round's baseline arm_s0_v1" in text,
            ev["notes"],
        )
        page = goal_page()
        check(
            "the goal page says the same of the same arm (one decision)",
            f"arm_n_v1 is out: detail not measured on the guard {GD}" in page,
            page[:600],
        )
        sheet = evh("sheet", "show", EV, "--runs", f"runs/{EV}/arm_n_v1,runs/{EV}/arm_x_v1", "--json")
        check(
            "the sheet's footer reads the guard on the other dataset as the goal page does: arm_n is out on it",
            sheet.returncode == 0 and f"out: detail not measured on the guard {GD}" in sheet.stdout,
            said(sheet)[-600:],
        )
        csv_path = proj / "guard_sheet.csv"
        export = evh(
            "sheet", "export", "--dataset-id", EV, "--runs", "arm_n_v1,arm_x_v1", "--csv", str(csv_path)
        )
        verdict = (
            next(
                (
                    ln
                    for ln in csv_path.read_text(encoding="utf-8-sig").splitlines()
                    if ln.startswith("#verdict")
                ),
                "",
            )
            if csv_path.is_file()
            else ""
        )
        check(
            "the exported sheet's verdict line says the same: arm_n is out on the guard",
            export.returncode == 0 and f"not measured on the guard {GD}" in verdict,
            verdict or said(export)[-400:],
        )

    @part
    def open_round_reads_the_live_arm():
        ev = evidence()
        check(
            "an open round says its guard is read live",
            any("detail" in n and GD in n and "live" in n and "r1 is open" in n for n in ev["notes"]),
            ev["notes"],
        )
        run_on_guard("arm_n_v1")
        ev = evidence()
        check(
            "...and reads the run made after: arm_n is no longer out, arm_m still is",
            out_of(ev) == ["arm_m_v1"],
            {"out": out_of(ev)},
        )

    @part
    def open_round_says_what_the_guard_read():
        ev = evidence()
        check(
            "round-evidence says what the guard read, in `guards`: the axis, its dataset and the runs (live, not yet recorded)",
            [(g["axis"], g["dataset"]) for g in ev.get("guards", [])] == [("detail", GD)]
            and RUN[(GD, "arm_x_v1")] in ev["guards"][0]["runs"]
            and RUN[(GD, "arm_n_v1")] in ev["guards"][0]["runs"]
            and "guards" not in round_doc(),
            ev.get("guards"),
        )

    @part
    def promotion_of_an_unmeasured_arm_is_refused():
        r = evh(
            "round", "close", "--goal", GOAL, "--round", "r1", "--conclusion", "Arm m leads on nothing measured",
            "--promote", RUN[(EV, "arm_m_v1")],
        )  # fmt: skip
        out = said(r)
        check(
            "round-close --promote of an arm with no run on the guard dataset: refused `not-allowed`, naming the guard; the round stays open",
            r.returncode != 0
            and "not-allowed" in out
            and f"not measured on the guard {GD}" in out
            and "--override-guard" in out
            and round_doc()["status"] == "open",
            out[-500:],
        )
        r = evh(
            "run", "promote", "--run", RUN[(EV, "arm_m_v1")], "--goal", GOAL, "--round", "r1", "--reason",
            "Arm m is the baseline of this fixture, so it says.", "--allow-dirty", "--by", "ana",
        )  # fmt: skip
        check(
            "run-promote --round of the same run: refused the same way",
            r.returncode != 0 and "not-allowed" in said(r) and f"not measured on the guard {GD}" in said(r),
            said(r)[-400:],
        )
        r = evh(
            "run", "promote", "--run", RUN[(EV, "arm_m_v1")], "--goal", GOAL, "--reason",
            "Arm m is the baseline of this fixture, so it says.", "--allow-dirty", "--by", "ana",
        )  # fmt: skip
        check(
            "run-promote outside a round: refused by the goal page's reading",
            r.returncode != 0 and "not-allowed" in said(r) and f"not measured on the guard {GD}" in said(r),
            said(r)[-400:],
        )

    # -- a round closed freezes what its guards read ----------------------------------------------------------------------
    @part
    def close_records_the_guard_runs():
        before = evidence()
        r = evh(
            "round", "close", "--goal", GOAL, "--round", "r1", "--conclusion", "Two sentences beat the baseline",
            "--promote", RUN[(EV, "arm_x_v1")],
        )  # fmt: skip
        check(
            "round-close --promote of the leader that passes every guard: closes",
            r.returncode == 0,
            said(r)[-400:],
        )
        doc = round_doc()
        guards = doc.get("guards") or []
        check(
            "the round records `guards: [{axis, dataset, runs}]`: the runs each guard read, arm_m (no run there) none",
            len(guards) == 1
            and guards[0]["axis"] == "detail"
            and guards[0]["dataset"] == GD
            and sorted(guards[0]["runs"]) == sorted(RUN[(GD, s)] for s in (*ON_GUARD, "arm_n_v1")),
            guards,
        )
        check(
            "(control) the closed round's evidence is what the open one's was (same arms out, same guard runs)",
            out_of(evidence()) == out_of(before)
            and sorted(evidence()["guards"][0]["runs"]) == sorted(guards[0]["runs"]),
            {"out": out_of(evidence()), "was": out_of(before)},
        )
        text = " ".join(evidence()["notes"])
        check(
            "a closed round says its guard reads the runs it recorded",
            "r1 recorded when it closed" in text,
            evidence()["notes"],
        )

    def snapshot():
        refusal = evh(
            "run", "promote", "--run", RUN[(EV, "arm_m_v1")], "--goal", GOAL, "--round", "r1", "--reason",
            "Arm m is the baseline of this fixture, so it says.", "--allow-dirty", "--by", "ana",
        )  # fmt: skip
        baselines = sorted(_runstore.listdir(proj, f"baselines/{GOAL}/{EV}"))
        return {
            "evidence": evh("round", "evidence", GOAL, "r1", "--json").stdout,
            "evidence text": evh("round", "evidence", GOAL, "r1").stdout,
            "round": _runstore.read_text(proj, f"rounds/{GOAL}/r1.yaml"),
            "progression": evh("view", "chart", "progression", "--goal", GOAL, "--json").stdout,
            "promotion refusal": said(refusal),
            "baselines": baselines,
        }

    @part
    def a_run_after_the_close_changes_nothing():
        before = snapshot()
        page_before = goal_page()
        run_on_guard("arm_m_v1")
        # and a later run of an arm that has one recorded, writing fewer words: the live arm now averages the two
        b.put("systems/arm_y_v1.yaml", "system_id: arm_y_v1\nparams:\n  provider: echo\n  sentences: 0\n")
        late = "arm_y_v1_20261113T100000Z"
        b.must("run", "create", "--system", "arm_y_v1", "--dataset", GD, "--goal", GOAL, "--run-id", late)
        after = snapshot()
        page_after = goal_page()
        for k in before:
            check(
                f"a run on the guard dataset after r1 closed: r1's {k} is byte-equal",
                before[k] == after[k],
                changed(before[k], after[k]),
            )
        check(
            "(control) the run is real: arm_m has a run on the guard dataset now and the goal page, which reads live, no longer says it is not measured",
            f"arm_m_v1 is out: detail not measured on the guard {GD}" in page_before
            and f"arm_m_v1 is out: detail not measured on the guard {GD}" not in page_after,
            {"before": page_before[:300], "after": page_after[:300]},
        )
        check(
            "(control) the later run of arm_y moves the goal page's reading (16 words, then the mean of 16 and 1), not r1's",
            "detail below the baseline arm_x_v1 (mean 16.00" in page_before
            and "detail below the baseline arm_x_v1 (mean 8.50" in page_after
            and late not in json.dumps(round_doc()["guards"]),
            {"before": page_before[:500], "after": page_after[:500]},
        )
        check(
            "...while the closed round still says arm_m was out, and the run is not among the runs it recorded",
            "arm_m_v1" in out_of(json.loads(after["evidence"])["result"])
            and RUN[(GD, "arm_m_v1")] not in round_doc()["guards"][0]["runs"],
            out_of(json.loads(after["evidence"])["result"]),
        )

    @part
    def override_guard_promotes_a_closed_rounds_unmeasured_arm():
        had = _runstore.listdir(proj, f"baselines/{GOAL}/{EV}")
        r = evh(
            "run", "promote", "--run", RUN[(EV, "arm_m_v1")], "--goal", GOAL, "--round", "r1", "--reason",
            "Arm m is the baseline of this fixture, so it says.", "--allow-dirty", "--by", "ana", "--override-guard",
        )  # fmt: skip
        new = sorted(set(_runstore.listdir(proj, f"baselines/{GOAL}/{EV}")) - set(had))
        doc = _runstore.read_json(proj, f"baselines/{GOAL}/{EV}/{new[0]}") if new else {}
        check(
            "run-promote --override-guard: promotes it, and the baseline records the guard it overrode",
            r.returncode == 0 and f"not measured on the guard {GD}" in json.dumps(doc.get("guard_override")),
            said(r)[-400:],
        )

    # -- the leader beats the baseline on the primary and passes every guard: or the guard that fails is named --------------
    @part
    def evidence_says_it_passes():
        b.must(
            "round", "open", "--goal", GOAL, "--dataset", EV, "--hypothesis", "two sentences beat the rules",
            "--keep", "arm_x_v1", "--baseline", RUN[(EV, "arm_s0_v1")], "--from", "r1",
        )  # fmt: skip
        ev = evidence("r2")
        cmd = next((s for s in ev["suggest"] if "round close" in (s["command"] or "")), {})
        check(
            "round-evidence: the leader's close is said to beat the baseline on the primary and pass every guard, with --promote",
            ev["leader"].endswith("arm_x_v1")
            and "beats the baseline on the primary and passes every guard" in cmd.get("what", "")
            and "--promote" in (cmd.get("command") or ""),
            [(s["what"], s["command"]) for s in ev["suggest"]],
        )
        check(
            "...and its `guards` are the runs of the arms it reads, the baseline's included",
            [(g["axis"], g["dataset"]) for g in ev.get("guards", [])] == [("detail", GD)]
            and sorted(ev["guards"][0]["runs"]) == sorted(RUN[(GD, s)] for s in ("arm_s0_v1", "arm_x_v1"))
            and "guards" not in round_doc("r2"),
            ev.get("guards"),
        )
        b.must(
            "round",
            "close",
            "--goal",
            GOAL,
            "--round",
            "r2",
            "--conclusion",
            "Nothing promoted, two sentences lead",
        )
        check(
            "a round closed with nothing promoted records its guards too",
            [(g["axis"], g["dataset"]) for g in round_doc("r2").get("guards", [])] == [("detail", GD)],
            round_doc("r2").get("guards"),
        )

    @part
    def evidence_names_the_guard_that_fails():
        # arm_x (28.5 words) is the baseline: arm_y (16 words) leads the round and writes fewer words than it
        b.must(
            "round", "open", "--goal", GOAL, "--dataset", EV, "--hypothesis", "one sentence against two",
            "--keep", "arm_y_v1", "--baseline", RUN[(EV, "arm_x_v1")], "--from", "r2",
        )  # fmt: skip
        ev = evidence("r3")
        cmd = next((s for s in ev["suggest"] if "round close" in (s["command"] or "")), {})
        check(
            "round-evidence: a leader out on the guard is not promoted, and the close names the guard that fails",
            ev["leader"].endswith("arm_y_v1")
            and out_of(ev) == ["arm_y_v1"]
            and "detail below the baseline arm_x_v1" in cmd.get("what", "")
            and "passes every guard" not in cmd.get("what", "")
            and "--promote" not in (cmd.get("command") or ""),
            [(s["what"], s["command"]) for s in ev["suggest"]],
        )

    # -- the progression chart's guard panel names the dataset -------------------------------------------------------------
    @part
    def progression_panel_is_headed_with_the_dataset():
        c = result(evh("view", "chart", "progression", "--goal", GOAL, "--json"))
        check(
            "the guard panel is headed with the guard dataset's name",
            f"detail on {GD}" in c["svg"],
            c["svg"][:200],
        )
        for rnd in ("r1", "r2", "r3"):
            marked = sorted(
                r["arm"].rsplit("/", 1)[-1]
                for r in c["rows"]
                if r["panel"] == "detail" and r["kind"] == "arm" and r["round"] == rnd and r["out"]
            )
            check(
                f"{rnd}: the panel marks the arms round-evidence says are out",
                marked == out_of(evidence(rnd)),
                {"panel": marked, "evidence": out_of(evidence(rnd))},
            )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
