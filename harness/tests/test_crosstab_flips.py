#!/usr/bin/env python3
"""Items that flipped between two arms (RFC-042 part F): `evh comparison crosstab --runs A,B --crosstab METRIC`.

  EVAL_STORE=files python tests/test_crosstab_flips.py        (and EVAL_STORE=sqlite)

robotics' shape (tests/_walls.py) with repeats: a parent `m2_v1` and a child `m2b_v1`, each three imported runs of the
same measurement (the second and third `--purpose repeat --of` the first), a 0/1 `collision` added to each run with
`metrics-add`, and some calls that failed (the run's own `failed` column, 1).

- before: `--crosstab` took two scores of ONE arm; given one metric and two arms it refused ("two per-item scores"), and
  a failed call's row counted like any other (the first failing output of this file shows the refusal);
- one metric and two arms crosses the parent's value (down) with the child's (across) per item, each side's value its
  repeats' MAJORITY (`stats.reduce_repeats`, the reduction a goal's `primary.reduce` names: more than half of the 0/1
  repeats), so an item whose k of n moved from 2 of 3 to 1 of 3 flipped, and one that went 1 of 3 to 0 of 3 did not;
- the rows of a failed call are left out and counted ("N left out: a failed call"), per side; an item whose every repeat
  failed has no value on that side and sits under `none`; the output says how many repeats each side has;
- the items off the diagonal are named with their k of n on each side;
- `--where metric.collision:0.5..` keeps the items an arm collided on in at least half its repeats (the arm's value is the
  mean over its repeats, as every other view reads it), `--where FIELD:VALUE` on an item field keeps working;
- the existing form is unchanged: two metrics of one arm, per arm;
- a non-0/1 metric over repeats is refused (the majority is for 0/1), one arm with one metric is refused;
- the inspector's comparison page links "only where they disagree" to the same crosstab for a 0/1 metric, and not for
  another (the link is the command's own arguments, so the page and the terminal say one thing).
"""

import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _walls  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

proj, env, b = _walls.start("evh-crosstab-flips-", "test-crosstab-flips")
DS = _walls.DATASET
ITEMS = _walls.ITEMS
PARENT, CHILD = "m2_v1", "m2b_v1"
WHY = "the controller's wall hits, from the simulator's own log"
#: per item, each run's collision (r1, r2, r3) and which runs' calls failed; "-" are items nothing happens on
P = {  # the parent
    "w01": (1, 1, 1), "w02": (0, 0, 0), "w03": (1, 1, 0), "w04": (1, 0, 0), "w05": (1, 1, 1),
    "w06": (0, 0, 0), "w07": (0, 0, 1), "w08": (0, 0, 0), "w09": (1, 1, 1), "w10": (0, 0, 0),
}  # fmt: skip
C = {  # the child
    "w01": (0, 0, 0), "w02": (1, 1, 1), "w03": (1, 0, 0), "w04": (0, 1, 0), "w05": (1, 1, 1),
    "w06": (0, 0, 0), "w07": (1, 1, 1), "w08": (1, 1, 1), "w09": (0, 0, 0), "w10": (0, 0, 0),
}  # fmt: skip
#: calls that failed, by run index (0, 1, 2): w07 of the parent in its first two runs (so its collision there is nothing
#: but the failure: left in, its majority would be 1 of 3 = 0, left out it is 1 of 1 = 1), w08 of the parent in all three,
#: w09 of the child in its second run
FAILED = {
    PARENT: {0: {"w07", "w08"}, 1: {"w07", "w08"}, 2: {"w08"}},
    CHILD: {1: {"w09"}},
}
RUNS = {s: [f"{s}_2026110{k + 1}T100000Z" for k in range(3)] for s in (PARENT, CHILD)}
SUCCESS = dict.fromkeys(ITEMS, 1.0)


def evh(*args):
    return b.evh(*args)


def said(r):
    return r.stdout + r.stderr


def result(r):
    try:
        return json.loads(r.stdout)["result"]
    except ValueError as exc:
        raise AssertionError(f"exit {r.returncode}: {said(r)[-400:]}") from exc


def part(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        check(f"{fn.__name__}: ran to its end", False, f"{type(exc).__name__}: {str(exc)[:300]}")
    return fn


def arm(system):
    return f"runs/{DS}/{system}"


def crosstab(*extra, runs=None):
    return evh("comparison", "crosstab", "--runs", runs or f"{arm(PARENT)},{arm(CHILD)}", *extra)


try:
    for system in (PARENT, CHILD):
        for k, run_id in enumerate(RUNS[system]):
            _walls.imported(
                b, system, run_id, SUCCESS, failed=FAILED[system].get(k, set()),
                repeat_of=RUNS[system][0] if k else None,
            )  # fmt: skip
    _walls.commit(proj, "parent and child, three runs each")

    @part
    def a_metric_nothing_recorded_is_refused_naming_what_is():
        r = crosstab("--crosstab", "collision")
        print("    collision before metrics-add:", said(r).strip().splitlines()[-1][:240])
        check(
            "before collision is added, one metric over two arms is refused naming what the arm records (not-enough)",
            r.returncode != 0 and "ERROR (not-enough)" in said(r) and "success" in said(r),
            said(r)[-300:],
        )

    @part
    def collision_is_added_to_every_run():
        for system, table in ((PARENT, P), (CHILD, C)):
            for k, run_id in enumerate(RUNS[system]):
                f = _walls.scores_file(
                    proj, f"collision_{run_id}", {i: table[i][k] for i in ITEMS}, "collision"
                )
                r = evh("run", "add-metrics", "--run", run_id, "--scores", f, "--why", WHY)
                check(f"metrics-add collision to {run_id}", r.returncode == 0, said(r)[-300:])

    # -- the flips -----------------------------------------------------------------------------------------------------
    @part
    def a_flip_is_the_majority_of_the_repeats_moving():
        r = crosstab("--crosstab", "collision", "--json")
        got = result(r)["values"]["crosstab"] if r.returncode == 0 else {}
        (g,) = got.get("groups") or [{}]
        cells = {(c["a"], c["b"]): c["item_ids"] for c in g.get("cells") or []}
        check(
            "the crosstab crosses the parent's majority (down) with the child's (across): the items that flipped, both ways, and the ones that did not",
            cells
            == {
                ("1", "0"): ["w01", "w03", "w09"],
                ("0", "1"): ["w02"],
                ("0", "0"): ["w04", "w06", "w10"],
                ("1", "1"): ["w05", "w07"],
                ("none", "1"): ["w08"],
            },
            cells or said(r)[-300:],
        )
        check(
            "w03 (2 of 3 collided, then 1 of 3) flipped and w04 (1 of 3 both times) did not: a majority, not a mean",
            "w03" in cells.get(("1", "0"), []) and "w04" in cells.get(("0", "0"), []),
            cells,
        )
        check(
            "w07: the failed calls' rows are left out, so its one scored repeat (1 of 1) is the parent's majority and it did not flip; left in it would read 0 and flip",
            "w07" in cells.get(("1", "1"), []),
            cells,
        )

    @part
    def the_output_says_the_repeats_and_what_was_left_out():
        r = crosstab("--crosstab", "collision", "--json")
        flips = result(r)["values"]["crosstab"].get("flips") or {}
        check(
            "the JSON says each side's repeats (3 and 3) and the rows left out, per side, as a failed call",
            flips.get("sides", [{}, {}])[0].get("repeats") == 3
            and flips["sides"][1].get("repeats") == 3
            and flips["sides"][0].get("left_out") == 5
            and flips["sides"][1].get("left_out") == 1
            and flips.get("left_out") == 6
            and flips.get("left_out_why") == "a failed call",
            flips,
        )
        text = said(crosstab("--crosstab", "collision"))
        check(
            "the text says 6 left out: a failed call, and how many repeats each side has",
            "6 left out: a failed call" in text and re.search(r"3 repeats", text) is not None,
            text[:700],
        )
        check(
            "the items off the diagonal are named with their k of n on each side",
            re.search(r"w03.*2 of 3.*1 of 3", text) is not None
            and re.search(r"w09.*3 of 3.*0 of 2", text) is not None,
            text[:900],
        )
        check(
            "w08 (every parent call failed) has no value on that side: counted under none, listed",
            re.search(r"none.*w08|w08.*none", text) is not None,
            text[:900],
        )

    @part
    def a_metric_nothing_moved_on_names_no_flip():
        r = crosstab("--crosstab", "success", "--json")
        got = result(r)["values"]["crosstab"] if r.returncode == 0 else {}
        cells = [c for g in got.get("groups", []) for c in g["cells"] if not c["diagonal"]]
        text = said(crosstab("--crosstab", "success"))
        check(
            "success (1 in every run of both arms) has no item off the diagonal, and the text says no item flipped",
            r.returncode == 0
            and not [c for c in cells if c["a"] != "none" and c["b"] != "none"]
            and "no item flipped" in text,
            text[:500],
        )

    # -- --where -------------------------------------------------------------------------------------------------------
    @part
    def where_metric_and_where_field_narrow_the_flips():
        r = crosstab("--crosstab", "collision", "--where", "metric.collision:0.5..", "--json")
        got = result(r)["values"]["crosstab"] if r.returncode == 0 else {}
        shown = sorted(i for g in got.get("groups", []) for c in g["cells"] for i in c["item_ids"])
        # an arm's value is the mean over its repeats (failed rows out): at least half of them collided on either side
        want = sorted(
            i
            for i in ITEMS
            if any(
                sum(t[i][k] for k in range(3) if i not in FAILED[s].get(k, set()))
                / max(1, sum(1 for k in range(3) if i not in FAILED[s].get(k, set())))
                >= 0.5
                for s, t in ((PARENT, P), (CHILD, C))
            )
        )
        check(
            "--where metric.collision:0.5.. keeps the items an arm collided on in at least half its repeats",
            shown == want,
            (shown, want, said(r)[-300:] if r.returncode else ""),
        )
        r = crosstab("--crosstab", "collision", "--where", "room:lab", "--json")
        got = result(r)["values"]["crosstab"] if r.returncode == 0 else {}
        shown = sorted(i for g in got.get("groups", []) for c in g["cells"] for i in c["item_ids"])
        check(
            "--where room:lab (an item field) still narrows it",
            shown == [f"w{n:02d}" for n in range(6, 11)],
            shown or said(r)[-300:],
        )

    # -- what stays as it was ----------------------------------------------------------------------------------------
    @part
    def the_two_metrics_of_one_arm_form_is_unchanged():
        r = evh("comparison", "crosstab", "--runs", arm(PARENT), "--crosstab", "success,collision", "--json")
        got = result(r)["values"]["crosstab"] if r.returncode == 0 else {}
        check(
            "success,collision of one arm: a table per arm, as before, with no flips block",
            r.returncode == 0
            and got.get("a") == "success"
            and got.get("b") == "collision"
            and "flips" not in got,
            said(r)[-300:],
        )

    @part
    def refusals():
        one = evh("comparison", "crosstab", "--runs", arm(PARENT), "--crosstab", "collision")
        check(
            "one metric with one arm is refused: two arms to compare, or two metrics of one",
            one.returncode != 0 and "ERROR (bad-argument)" in said(one),
            said(one)[-300:],
        )
        three = crosstab("--crosstab", "collision", runs=f"{arm(PARENT)},{arm(CHILD)},runs/{DS}/{PARENT}")
        check(
            "one metric with three arms is refused",
            three.returncode != 0 and "ERROR (bad-argument)" in said(three),
            said(three)[-300:],
        )
        for system in (PARENT, CHILD):
            for k, run_id in enumerate(RUNS[system]):
                f = _walls.scores_file(
                    proj, f"speed_{run_id}", {i: 0.5 + n / 10 + k / 100 for n, i in enumerate(ITEMS)}, "speed"
                )
                b.must("run", "add-metrics", "--run", run_id, "--scores", f, "--why", WHY)
        speed = crosstab("--crosstab", "speed")
        check(
            "a metric that is not 0/1, over repeats, is refused: the majority is for 0/1 scores",
            speed.returncode != 0 and "ERROR (bad-argument)" in said(speed) and "0/1" in said(speed),
            said(speed)[-300:],
        )

    # -- the inspector's comparison page -----------------------------------------------------------------------------
    @part
    def the_comparison_links_its_disagree_view_to_the_crosstab_for_a_01_metric():
        c = evh(
            "comparison", "show", "--runs", f"{arm(PARENT)},{arm(CHILD)}", "--metric", "collision", "--json"
        )
        got = result(c)
        link = got.get("flips") or {}
        check(
            "comparison-show on a 0/1 metric names the crosstab that lists its flips: the command's own arguments",
            link.get("command")
            == f"evh comparison crosstab --runs {arm(PARENT)},{arm(CHILD)} --crosstab collision",
            link,
        )
        other = result(
            evh("comparison", "show", "--runs", f"{arm(PARENT)},{arm(CHILD)}", "--metric", "speed", "--json")
        )
        check("and none for a metric that is not 0/1", not other.get("flips"), other.get("flips"))
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
