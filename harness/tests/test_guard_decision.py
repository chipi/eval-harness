#!/usr/bin/env python3
"""One decision (RFC-042 part B, items 1 and 2): a goal's axis limits rule a promotion as they rule the goal page.

  EVAL_STORE=files python tests/test_guard_decision.py        (and EVAL_STORE=sqlite)

`axes.decide` is the one place that says an arm is out on a goal's axis limit. Here, in a project whose goal limits
`output_words` (a per-item metric beside the primary `overlap_f1`), the goal page, `round-evidence`, `round-close
--promote` and `run-promote` are asked about the same arms:

- an arm out on a limit is said to be out in round-evidence (its notes, its `out`), is not suggested for promotion, and
  `evh round close --promote` / `run-promote` refuse it with `not-allowed`, naming the axis and its limit; `--override-guard`
  promotes it and the baseline records what was overridden, with the promotion's own reason;
- `limit: baseline` inside a round reads the round's baseline (`evh round open --baseline`), on the goal page the goal's
  promoted baseline; each says which one it read.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
proj = Path(tempfile.mkdtemp(prefix="evh-guard-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_BUILD_REF"):
    os.environ.pop(k, None)
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _foreign  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:fixture", EVAL_BUILD_REF="test-guard")
b = _foreign.Build(proj, env)

EV = "queue_v1"
# The echo provider answers `sentences` sentences of the ticket: 1 word (0), 16 (1), 28.5 (2) and 35 (3) on average;
# the overlap with the gold summaries is best at 2. Its mean words are what the goals below limit.
LIMIT = 20
RUN = {}  # system -> run id


def evh(*args):
    return b.evh(*args)


def result(r):
    return json.loads(r.stdout)["result"]


def said(r):
    return r.stdout + r.stderr


def goal_text(gid, axes):
    return (
        f'goal_id: {gid}\nschema_version: "0.1"\ntitle: {gid}\nstatement: An invented goal for a fixture.\n'
        "decision: An invented decision.\nstatus: active\nsuccess_criteria:\n  primary:\n    measure: overlap_f1\n"
        f"    direction: higher\n  axes:\n{axes}datasets:\n  - {{dataset_id: {EV}, role: primary}}\n"
    )


def baseline_doc(goal, version):
    return _runstore.read_json(proj, f"baselines/{goal}/{EV}/{version}.json")


def promote(goal, system, *extra):
    return evh(
        "run", "promote", "--run", RUN[system], "--goal", goal, "--reason",
        f"{system} is the baseline of {goal} for this fixture.", "--allow-dirty", "--by", "ana", *extra,
    )  # fmt: skip


def board(goal):
    """The goal page's group decision: (its `why` lines, the whole text)."""
    r = result(evh("goal", "leaderboard", goal, "--json"))
    return r["datasets"][0]["groups"][0]["why"], evh("goal", "leaderboard", goal).stdout


def part(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        check(f"{fn.__name__}: ran to its end", False, f"{type(exc).__name__}: {str(exc)[:300]}")
    return fn


try:
    b.init()
    for git in (
        ["init", "-q"],
        ["-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "--allow-empty", "-m", "start"],
    ):  # fmt: skip
        subprocess.run(["git", *git], cwd=proj, check=True, capture_output=True, stdin=subprocess.DEVNULL)  # nosec B603 B607
    shutil.copytree(_foreign.KIT / "tickets", proj / "tickets")
    b.must("dataset", "create", "--dataset-id", EV, "--source-dir", "tickets")
    b.must("dataset", "materialize", "--dataset-id", EV)
    b.must(
        "label",
        "import",
        "--sheet",
        str(_foreign.KIT / "gold"),
        "--dataset-id",
        EV,
        "--set",
        "g",
        "--by",
        "ana",
    )
    b.must(
        "reference", "promote", "--dataset-id", EV, "--labels", "g", "--tier", "gold",
        "--reason", "The hand-written summaries decide this queue.", "--by", "ana",
    )  # fmt: skip
    b.put(
        "goals/g_guard.yaml",
        goal_text("g_guard", f"    length: {{measure: output_words, direction: lower, limit: {LIMIT}}}\n"),
    )
    # `limit: baseline`, in two goals that promote different baselines of the same runs
    for gid in ("g_a", "g_b"):
        b.put(
            f"goals/{gid}.yaml",
            goal_text(gid, "    length: {measure: output_words, direction: lower, limit: baseline}\n"),
        )
    for name, n in (("arm_s0", 0), ("arm_y", 1), ("arm_x", 2), ("arm_z", 3)):
        b.put(
            f"systems/{name}_v1.yaml", f"system_id: {name}_v1\nparams:\n  provider: echo\n  sentences: {n}\n"
        )
        RUN[f"{name}_v1"] = f"{name}_v1_20261110T100000Z"
        b.must(
            "run",
            "create",
            "--system",
            f"{name}_v1",
            "--dataset",
            EV,
            "--goal",
            "g_guard",
            "--run-id",
            RUN[f"{name}_v1"],
        )

    # -- B1: a numeric limit ---------------------------------------------------------------------------------------------
    @part
    def goal_page_and_baseline():
        why, text = board("g_guard")
        check(
            "setup: the goal page rules arm_x (28.5 words) and arm_z out on the limit, not arm_y or arm_s0",
            f"is out: length 28.50 > limit {LIMIT}.00" in text
            and "arm_z_v1 is out" in text
            and not any(f"{s}_v1 is out" in " ".join(why) for s in ("arm_y", "arm_s0")),
            text[:900],
        )
        r = promote("g_guard", "arm_s0_v1")
        check("setup: a run within the limit promotes", r.returncode == 0, said(r)[-300:])

    @part
    def round_evidence_says_out():
        b.must(
            "round",
            "open",
            "--goal",
            "g_guard",
            "--dataset",
            EV,
            "--hypothesis",
            "two sentences beat none",
            "--keep",
            "arm_s0_v1,arm_x_v1",
        )
        ev = result(evh("round", "evidence", "g_guard", "r1", "--json"))
        text = evh("round", "evidence", "g_guard", "r1").stdout
        cmds = [s["command"] or "" for s in ev["suggest"]]
        check(
            "round-evidence: the leader out on the goal's limit is said to be out, with the guard's reason (text, notes, `out`)",
            ev["leader"].endswith("arm_x_v1")
            and f"length 28.50 > limit {LIMIT}.00" in " ".join(ev["notes"])
            and f"length 28.50 > limit {LIMIT}.00" in " ".join(ev.get("out", {}).get(ev["leader"], []))
            and "arm_x_v1 is out" in text,
            {"notes": ev["notes"], "out": ev.get("out")},
        )
        check(
            "round-evidence: an arm out on a limit is not suggested for promotion; the close says why",
            any("round close" in c for c in cmds)
            and not any("--promote" in c for c in cmds)
            and any("out" in s["what"] and "length" in s["what"] for s in ev["suggest"]),
            [(s["what"], s["command"]) for s in ev["suggest"]],
        )

    @part
    def round_close_refuses():
        r = evh(
            "round", "close", "--goal", "g_guard", "--round", "r1", "--conclusion", "Two sentences lead on overlap",
            "--promote", RUN["arm_x_v1"],
        )  # fmt: skip
        out = said(r)
        rounds = result(evh("round", "list", "g_guard", "--json"))["rounds"]
        check(
            "round-close --promote of an arm out on a limit: refused `not-allowed`, naming the axis and its limit; the round stays open",
            r.returncode != 0
            and "not-allowed" in out
            and "length" in out
            and f"limit {LIMIT}.00" in out
            and "--override-guard" in out
            and rounds[0]["status"] == "open",
            out[-500:],
        )
        check(
            "...and no baseline was written",
            not _runstore.exists(proj, f"baselines/g_guard/{EV}/2.json"),
        )
        r = evh(
            "round", "close", "--goal", "g_guard", "--round", "r1", "--conclusion", "Two sentences lead on overlap",
            "--promote", RUN["arm_x_v1"], "--override-guard",
        )  # fmt: skip
        check(
            "round-close --promote --override-guard: promotes it, the round closes",
            r.returncode == 0,
            said(r)[-400:],
        )
        doc = baseline_doc("g_guard", 2) if _runstore.exists(proj, f"baselines/g_guard/{EV}/2.json") else {}
        over = doc.get("guard_override") or {}
        check(
            "the baseline records the override beside the promotion's own reason: the arm, the axis and what it read",
            doc.get("promoted_from") == RUN["arm_x_v1"]
            and doc.get("reason") == "Two sentences lead on overlap"
            and "length" in json.dumps(over)
            and f"limit {LIMIT}.00" in json.dumps(over),
            doc.get("guard_override"),
        )

    @part
    def run_promote():
        r = promote("g_guard", "arm_z_v1", "--round", "r1")
        out = said(r)
        check(
            "run-promote --round r1 of an arm out on a limit that is none of r1's arms: still refused, on the goal's limits",
            r.returncode != 0
            and "not-allowed" in out
            and f"limit {LIMIT}.00" in out
            and "none of round r1's arms" in out,
            out[-500:],
        )
        r = promote("g_guard", "arm_z_v1")
        out = said(r)
        check(
            "run-promote of an arm out on a limit: refused `not-allowed`, naming the axis and its limit",
            r.returncode != 0
            and "not-allowed" in out
            and "length" in out
            and f"limit {LIMIT}.00" in out
            and "--override-guard" in out,
            out[-500:],
        )
        r = promote("g_guard", "arm_z_v1", "--override-guard")
        doc = baseline_doc("g_guard", 3) if _runstore.exists(proj, f"baselines/g_guard/{EV}/3.json") else {}
        check(
            "run-promote --override-guard: promoted, the baseline records the override",
            r.returncode == 0
            and doc.get("promoted_from") == RUN["arm_z_v1"]
            and "length" in json.dumps(doc.get("guard_override")),
            said(r)[-300:],
        )
        r = promote("g_guard", "arm_y_v1")
        doc = baseline_doc("g_guard", 4) if _runstore.exists(proj, f"baselines/g_guard/{EV}/4.json") else {}
        check(
            "(control) run-promote of an arm within the limit needs no flag and records no override",
            r.returncode == 0 and doc and "guard_override" not in doc,
            said(r)[-300:],
        )
        r = promote("g_guard", "arm_x_v1", "--override-guard")
        doc = baseline_doc("g_guard", 5) if _runstore.exists(proj, f"baselines/g_guard/{EV}/5.json") else {}
        check(
            "run-promote --override-guard on an arm that is out: promoted, recorded",
            r.returncode == 0 and "guard_override" in doc,
            said(r)[-300:],
        )
        r = promote("g_guard", "arm_s0_v1", "--override-guard")
        doc = baseline_doc("g_guard", 6) if _runstore.exists(proj, f"baselines/g_guard/{EV}/6.json") else {}
        check(
            "--override-guard on an arm that is within every limit records nothing",
            r.returncode == 0 and doc and "guard_override" not in doc,
            said(r)[-300:],
        )

    # -- B2: `limit: baseline` is the round's baseline inside a round ----------------------------------------------------
    @part
    def goal_a_round_reads_its_baseline():
        # g_a promotes arm_s0 (1 word): on the goal page arm_x (28.5 words) is worse than it, out. A round that opened
        # from arm_z (35 words) reads arm_x against that one: better, within.
        r = promote("g_a", "arm_s0_v1")
        check("setup: g_a's baseline is arm_s0", r.returncode == 0, said(r)[-300:])
        why, _ = board("g_a")
        check(
            "goal page: `limit: baseline` is the promoted baseline, and the page says so",
            "arm_x_v1 is out: length worse than the baseline arm_s0_v1" in " ".join(why)
            and "against the promoted baseline" in " ".join(why),
            why,
        )
        b.must(
            "round",
            "open",
            "--goal",
            "g_a",
            "--dataset",
            EV,
            "--hypothesis",
            "fewer words than the long arm",
            "--keep",
            "arm_x_v1",
            "--baseline",
            RUN["arm_z_v1"],
        )
        ev = result(evh("round", "evidence", "g_a", "r1", "--json"))
        notes = " ".join(ev["notes"])
        check(
            "round-evidence: `limit: baseline` reads the round's baseline (arm_z): arm_x is within, and the line says which baseline it read",
            "arm_x_v1" not in " ".join(ev.get("out", {}))
            and "the round's baseline arm_z_v1" in notes
            and "promoted baseline" not in notes,
            {"notes": ev["notes"], "out": ev.get("out")},
        )

    @part
    def goal_b_round_reads_its_baseline():
        # g_b promotes arm_z (35 words): arm_x is better than it, within on the goal page. A round that opened from
        # arm_s0 (1 word) reads arm_x worse, out.
        r = promote("g_b", "arm_z_v1")
        check("setup: g_b's baseline is arm_z", r.returncode == 0, said(r)[-300:])
        why, _text = board("g_b")
        check(
            "goal page (g_b): arm_x is within the promoted baseline's limit",
            "arm_x_v1 is out" not in " ".join(why) and "the promoted baseline arm_z_v1" in " ".join(why),
            why,
        )
        b.must(
            "round",
            "open",
            "--goal",
            "g_b",
            "--dataset",
            EV,
            "--hypothesis",
            "more words than the short arm",
            "--keep",
            "arm_x_v1",
            "--baseline",
            RUN["arm_s0_v1"],
        )
        ev = result(evh("round", "evidence", "g_b", "r1", "--json"))
        notes = " ".join(ev["notes"])
        check(
            "round-evidence: arm_x is out against the round's baseline (arm_s0), said so; the goal page reads another",
            any(x.endswith("arm_x_v1") for x in ev.get("out", {}))
            and "worse than the baseline arm_s0_v1" in notes
            and "against the round's baseline" in notes,
            {"notes": ev["notes"], "out": ev.get("out")},
        )
        r = evh(
            "round", "close", "--goal", "g_b", "--round", "r1", "--conclusion", "More words than the short arm",
            "--promote", RUN["arm_x_v1"],
        )  # fmt: skip
        out = said(r)
        check(
            "round-close --promote: refused on the round's reading (out against its baseline) naming the axis",
            r.returncode != 0 and "not-allowed" in out and "length" in out and "round's baseline" in out,
            out[-500:],
        )
        r = promote("g_b", "arm_x_v1")
        check(
            "run-promote of the same run outside the round: allowed (the goal's promoted baseline is read, as the goal page does)",
            r.returncode == 0,
            said(r)[-400:],
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
