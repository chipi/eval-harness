#!/usr/bin/env python3
"""Descriptive per-item metrics added to a frozen run (RFC-042 part E): `evh run add-metrics`, `--where metric.NAME:...`.

  EVAL_STORE=files python tests/test_metrics_add.py        (and EVAL_STORE=sqlite)

robotics' shape (tests/_walls.py): runs imported from another tool, no adapter of the harness's, a rules baseline and two
learned arms on ten items, and a per-item 0/1 `collision` the scorer never wrote.

- today: `rescore` cannot add a metric to an imported run (it needs the adapter), and a second `import-run` of the system
  fails V8 once the first is committed: the two ways in that `metrics-add` replaces;
- `metrics-add --run R --scores F --reason TEXT` writes `runs/<R>/metrics-added.json`: the values, the scores file's sha256,
  who added it (`--by`, EVH_ACTOR) and when, and why;
- the run's declared results do not move: run.json (its fingerprint), the score's metrics.json and rows are byte-equal
  before and after, and a goal's leaderboard says what it said: an added metric decides nothing;
- it is a descriptive metric: `_runs.direction` says neutral (through that function), the arm page, the comparison's
  metric list and `evh comparison show --metric` show it, each marked "added";
- refused, each with its kind and nothing written: a name the run already scores or has added (`would-overwrite`), an item
  the run does not have (`not-found`), a run on a dataset whose text is hidden (`not-public`), a value that is not a
  number (`invalid-file`), no reason (`bad-argument`), a run that is not there (`not-found`);
- `--where metric.NAME:VALUE | LO..HI | LO..` in comparison-items, comparison-crosstab, sheet-show and the comparison
  (the inspector's chips): an item stays when ANY arm shown has a value that matches (an item field has one value for
  every arm; a metric has one per arm, and "either side" is the reading that keeps an item either arm collided on); a
  metric no arm shown records is refused, naming what they record;
- validate passes with the file there and fails a file whose item the run does not have;
- the operation: a work operation of its own, POST /runs/{run}/metrics, in the CLI and the API.
"""

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HERE))
import _runstore  # noqa: E402
import _walls  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

proj, env, b = _walls.start("evh-metrics-add-", "test-metrics-add")
DS = _walls.DATASET
ITEMS = _walls.ITEMS
RULES, M2, M2B = "rules_v1", "m2_v1", "m2b_v1"
RUN = {RULES: f"{RULES}_20261101T100000Z", M2: f"{M2}_20261102T100000Z", M2B: f"{M2B}_20261103T100000Z"}
HIDDEN_DS, HIDDEN_RUN = "walls_h_v1", "hid_v1_20261105T100000Z"
#: success per item: the rules solve the first four, m2 the first seven, m2b all but w03 and w09
SUCCESS = {
    RULES: {i: 1.0 if n <= 4 else 0.0 for n, i in enumerate(ITEMS, 1)},
    M2: {i: 1.0 if n <= 7 else 0.0 for n, i in enumerate(ITEMS, 1)},
    M2B: {i: 0.0 if i in ("w03", "w09") else 1.0 for i in ITEMS},
}
#: collision per item: m2 hit a wall on w02, w05 and w08; m2b on w05, w06 and w10 (so w05 is the item both hit)
COLLISION = {
    M2: {i: 1 if i in ("w02", "w05", "w08") else 0 for i in ITEMS},
    M2B: {i: 1 if i in ("w05", "w06", "w10") else 0 for i in ITEMS},
}
WHY = "the controller's wall hits, from the simulator's own log, which the scorer never wrote"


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


def snapshot(run_id):
    """Everything a run says of what it measured: its run.json, its score's metrics.json and score.json, its rows."""
    sd = _walls.first_score_dir(proj, run_id)
    return {
        "run.json": _runstore.read_text(proj, f"runs/{run_id}/run.json"),
        "metrics.json": _runstore.read_text(proj, f"{sd}/metrics.json"),
        "score.json": _runstore.read_text(proj, f"{sd}/score.json"),
        "rows": json.dumps(_runstore.rows(proj / "data" / sd), sort_keys=True),
    }


def added(run_id):
    return _runstore.read_json(proj, f"runs/{run_id}/metrics-added.json")


def arm(system):
    return f"runs/{DS}/{system}"


def ids(r):
    """The item ids a comparison-items answer lists, sorted; the refusal's words when it refused."""
    if r.returncode:
        return said(r)[-300:]
    return sorted(i["item_id"] for i in result(r)["values"]["items_out"]["items"])


try:
    for system in (RULES, M2, M2B):
        _walls.imported(b, system, RUN[system], SUCCESS[system])
    b.put(
        "goals/walls.yaml",
        'goal_id: walls\nschema_version: "0.1"\ntitle: walls\nstatement: An invented goal for a fixture.\n'
        "decision: An invented decision.\nstatus: active\nsuccess_criteria:\n  primary:\n    measure: success\n"
        f"    direction: higher\ndatasets:\n  - {{dataset_id: {DS}, role: validation}}\n",
    )
    b.source(HIDDEN_DS, {i: f"Invented hidden scene {i}." for i in ITEMS[:4]})
    ds_doc = _runstore.read_json(proj, f"datasets/{HIDDEN_DS}.json")
    _runstore.write_text(
        proj, f"datasets/{HIDDEN_DS}.json", json.dumps({**ds_doc, "text": "hidden"}, indent=2) + "\n"
    )
    _walls.imported(b, "hid_v1", HIDDEN_RUN, dict.fromkeys(ITEMS[:4], 1.0), dataset=HIDDEN_DS)
    _walls.commit(proj, "three arms and a hidden one, imported")

    # -- today's defects: the two ways onto an existing run, neither of which adds a metric --------------------------------
    @part
    def today_neither_rescore_nor_a_second_import_adds_a_metric():
        r = evh("run", "rescore", "--dataset", DS, "--match", M2)
        check(
            "today: rescore cannot add a metric to an imported run: it needs the harness's adapter (not-found)",
            r.returncode != 0 and "ERROR (not-found)" in said(r) and "adapter not found" in said(r),
            said(r)[-300:],
        )
        second = f"{M2}_20261104T100000Z"
        f = _walls.scores_file(
            proj, "second", SUCCESS[M2], "success", {i: {"collision": COLLISION[M2][i]} for i in ITEMS}
        )
        r = evh(
            "run", "import", second, "--dataset", DS, "--system", M2, "--scores", f, "--primary-metric", "success",
            "--build-ref", "c1", "--source", "robotics/m2", "--scored-by", "walls_scorer", "--scorer-file",
            proj / _walls.SCORER,
        )  # fmt: skip
        _walls.commit(proj, "a second import of m2")
        v = evh("check")
        check(
            "today: a second import-run of the system (with the new column) fails V8 once it is committed: two runs claim one arm",
            r.returncode == 0 and v.returncode != 0 and re.search(r"FAIL\s+V8", v.stdout) is not None,
            [ln for ln in said(v).splitlines() if "V8" in ln or "claim" in ln][:3],
        )
        _runstore.rmtree(proj, f"runs/{second}")
        _walls.commit(proj, "the second import withdrawn")
        check("setup: the second import is gone and validate passes again", evh("check").returncode == 0, "")

    # -- the command --------------------------------------------------------------------------------------------------------
    @part
    def metrics_add_writes_a_file_of_its_own_and_moves_nothing():
        before = snapshot(RUN[M2])
        board = evh("goal", "leaderboard", "walls", "--json").stdout
        f = _walls.scores_file(proj, "collision_m2", COLLISION[M2], "collision")
        r = evh(
            "run",
            "add-metrics",
            RUN[M2],
            "--scores",
            f,
            "--reason",
            WHY,
            "--by",
            "person:ana",
            "--json",
        )
        check("metrics-add --run --scores --reason exits 0", r.returncode == 0, said(r)[-400:])
        doc = added(RUN[M2])
        text = json.dumps(doc)
        check(
            "the run has metrics-added.json under it: the values per item, collision descriptive",
            doc["kinds"] == {"collision": "descriptive"} and doc["values"]["w02"] == {"collision": 1},
            text[:300],
        )
        (one,) = doc["additions"]
        check(
            "the file records the scores file's sha256, who added it, when and why",
            one["scores_sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
            and one["by"]["name"] == "ana"
            and one["by"]["type"] == "person"
            and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", one["at"]) is not None
            and one["why"] == WHY
            and one["metrics"] == ["collision"]
            and one["items"] == len(ITEMS),
            one,
        )
        after = snapshot(RUN[M2])
        check(
            "the run's declared results are byte-equal: run.json (its fingerprint), the score's metrics.json, score.json, the rows",
            after == before,
            [k for k in before if before[k] != after[k]],
        )
        check(
            "an added metric decides no goal: goal-leaderboard says what it said",
            evh("goal", "leaderboard", "walls", "--json").stdout == board,
            "",
        )
        env_ = result(r)  # run-add-metrics is a typed job: its answer is the result, no {values}
        check(
            "the command's answer names the run, the metric and its mean over the items",
            env_["run_id"] == RUN[M2] and env_["scores"] == {"collision": 0.3},
            env_,
        )

    @part
    def a_second_arm_is_added_with_the_actor_from_the_environment():
        f = _walls.scores_file(proj, "collision_m2b", COLLISION[M2B], "collision")
        r = evh("run", "add-metrics", RUN[M2B], "--scores", f, "--reason", WHY)
        (one,) = added(RUN[M2B])["additions"]
        check(
            "metrics-add with no --by records EVH_ACTOR's name",
            r.returncode == 0 and one["by"]["name"] == "fixture" and one["by"]["from"] == "environment",
            one["by"],
        )

    @part
    def an_axis_on_an_added_metric_decides_nothing():
        # RFC-042 B's own example on RFC-042 E's: a goal that limits the added `collision`. Both learned arms collided on
        # 3 of 10 items (0.3 > 0.25): read as a limit, they would be out and refused promotion.
        b.put(
            "goals/walls_limit.yaml",
            'goal_id: walls_limit\nschema_version: "0.1"\ntitle: walls_limit\nstatement: An invented goal for a fixture.\n'
            "decision: An invented decision.\nstatus: active\nsuccess_criteria:\n  primary:\n    measure: success\n"
            "    direction: higher\n  axes:\n    collision: {direction: lower, limit: 0.25}\n  tie_break: [collision]\n"
            f"datasets:\n  - {{dataset_id: {DS}, role: primary}}\n",
        )
        r = evh("goal", "leaderboard", "walls_limit", "--json")
        text = said(r)
        check(
            "a goal's limit on an added metric rules no arm out: no 'collision ... > limit' reason",
            r.returncode == 0 and "limit 0.25" not in text and "collision 0.3" not in text,
            [ln for ln in text.splitlines() if "collision" in ln][:5],
        )
        check(
            "the goal's decision says the axis is an added metric, shown and deciding nothing",
            "collision is an added metric" in text,
            [ln for ln in text.splitlines() if "collision" in ln][:5],
        )
        p = evh(
            "run", "promote", RUN[M2], "--goal", "walls_limit", "--reason",
            "m2 is the baseline of walls_limit for this fixture.", "--allow-dirty", "--by", "ana",
        )  # fmt: skip
        check(
            "run-promote does not refuse an arm on a limit of an added metric",
            p.returncode == 0,
            said(p)[-400:],
        )
        _runstore.rmtree(proj, "baselines/walls_limit")
        _runstore.unlink(proj, "goals/walls_limit.yaml")

    # -- the readers --------------------------------------------------------------------------------------------------------
    @part
    def readers_show_an_added_metric_as_descriptive_and_marked_added():
        from evaluation_harness import _runs  # noqa: PLC0415

        with _runstore._InProject(proj):
            runs = _runs.runs_on(DS)
            says = {m: _runs.direction(m, dataset=DS, runs=runs) for m in ("collision", "success")}
        check(
            "_runs.direction says neutral for collision (a descriptive kind) and higher for success",
            says == {"collision": "neutral", "success": "higher"},
            says,
        )
        r = evh("arm", "show", "runs", DS, M2, "--json")
        shown = {m["metric"]: m for m in result(r)["metrics"]}
        check(
            "arm-show lists collision with its mean, marked added, and success unmarked",
            shown.get("collision", {}).get("mean") == 0.3
            and shown["collision"].get("added") is True
            and not shown["success"].get("added"),
            {k: shown.get(k) for k in ("collision", "success")},
        )
        text = evh("arm", "show", "runs", DS, M2)
        line = next((ln for ln in text.stdout.splitlines() if "collision" in ln), "")
        check("the arm page's text marks the metric added", "added" in line, line)
        c = evh("comparison", "show", "--runs", f"{arm(M2)},{arm(M2B)}", "--metric", "collision", "--json")
        got = result(c)
        listed = {m["name"]: m for m in got["metrics"]}
        check(
            "comparison-show --metric collision compares it, neutral, and its metric list marks it added (success is not)",
            got["metric"] == "collision"
            and got["neutral"] is True
            and listed["collision"].get("added") is True
            and not listed["success"].get("added"),
            {k: v for k, v in got.items() if k in ("metric", "neutral")},
        )
        plain = evh("comparison", "show", "--runs", f"{arm(M2)},{arm(M2B)}", "--metric", "collision")
        check("comparison-show's text names the metric as added", "added" in plain.stdout, plain.stdout[:400])

    # -- --where metric.NAME ---------------------------------------------------------------------------------------------
    @part
    def where_metric_filters_items_by_either_arms_value():
        runs = f"{arm(M2)},{arm(M2B)}"
        r = evh("comparison", "items", "--runs", runs, "--where", "metric.collision:1", "--json")
        got = ids(r) if r.returncode == 0 else said(r)[-300:]
        want = sorted(i for i in ITEMS if COLLISION[M2][i] or COLLISION[M2B][i])
        check(
            "comparison-items --where metric.collision:1 keeps the items either arm collided on",
            got == want,
            (got, want),
        )
        both = evh(
            "comparison",
            "items",
            "--runs",
            runs,
            "--where",
            "metric.collision:1",
            "--where",
            "metric.success:0",
            "--json",
        )
        got = ids(both) if both.returncode == 0 else said(both)[-300:]
        want = sorted(
            i
            for i in ITEMS
            if (COLLISION[M2][i] or COLLISION[M2B][i]) and (SUCCESS[M2][i] == 0 or SUCCESS[M2B][i] == 0)
        )
        check("two metric filters are both held (an item needs every one)", got == want, (got, want))
        rng = evh("comparison", "items", "--runs", runs, "--where", "metric.collision:1..", "--json")
        got = ids(rng) if rng.returncode == 0 else said(rng)[-300:]
        check(
            "metric.NAME:LO.. is a range with no upper end",
            got == sorted(i for i in ITEMS if COLLISION[M2][i] or COLLISION[M2B][i]),
            got,
        )
        sheet = evh("sheet", "show", DS, "--runs", runs, "--where", "metric.collision:1", "--json")
        rows = (
            next((b["rows"] for b in result(sheet)["blocks"] if "rows" in b), [])
            if sheet.returncode == 0
            else []
        )
        check(
            "sheet-show --where metric.collision:1 keeps the same items",
            sorted(r_["item_id"] for r_ in rows)
            == sorted(i for i in ITEMS if COLLISION[M2][i] or COLLISION[M2B][i]),
            said(sheet)[-300:] if sheet.returncode else [r_["item_id"] for r_ in rows],
        )
        cmp_ = evh(
            "comparison",
            "show",
            "--runs",
            runs,
            "--metric",
            "success",
            "--where",
            "metric.collision:1",
            "--json",
        )
        got = result(cmp_) if cmp_.returncode == 0 else {}
        check(
            "comparison-show --where metric.collision:1 (the inspector's chip) compares over the items collided on",
            got.get("where") == ["metric.collision:1"]
            and sorted(got.get("items") or [])
            == sorted(i for i in ITEMS if COLLISION[M2][i] or COLLISION[M2B][i]),
            said(cmp_)[-300:] if cmp_.returncode else (got.get("where"), got.get("items")),
        )
        none = evh("comparison", "items", "--runs", runs, "--where", "metric.nothing_like_it:1")
        check(
            "a metric no arm shown records is refused (not-found), naming what they do",
            none.returncode != 0 and "ERROR (not-found)" in said(none) and "collision" in said(none),
            said(none)[-300:],
        )
        bad = evh("comparison", "items", "--runs", runs, "--where", "metric.collision:lots")
        check(
            "a value that is not a number is a bad argument",
            bad.returncode != 0 and "ERROR (bad-argument)" in said(bad),
            said(bad)[-300:],
        )

    # -- the refusals ----------------------------------------------------------------------------------------------------
    @part
    def refusals_name_their_kind_and_write_nothing():
        def refused(label, kind, args, run_id=RUN[M2], expect=""):
            before = snapshot(run_id) if _runstore.exists(proj, f"runs/{run_id}/run.json") else None
            file_before = (
                _runstore.read_text(proj, f"runs/{run_id}/metrics-added.json")
                if _runstore.is_file(proj, f"runs/{run_id}/metrics-added.json")
                else None
            )
            r = evh("run", "add-metrics", run_id, *args)
            file_after = (
                _runstore.read_text(proj, f"runs/{run_id}/metrics-added.json")
                if _runstore.is_file(proj, f"runs/{run_id}/metrics-added.json")
                else None
            )
            check(
                f"refused: {label} ({kind}), and nothing is written",
                r.returncode != 0
                and f"ERROR ({kind})" in said(r)
                and expect in said(r)
                and file_before == file_after
                and (before is None or snapshot(run_id) == before),
                said(r)[-300:],
            )

        def file(name, rows):
            f = proj / "scores" / f"{name}.jsonl"
            f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            return f

        every = lambda **kw: [{"item_id": i, **kw} for i in ITEMS]  # noqa: E731
        refused(
            "a name the run already scores",
            "would-overwrite",
            ["--scores", file("r1", every(success=0)), "--reason", WHY],
            expect="success",
        )
        refused(
            "a name the run has added already",
            "would-overwrite",
            ["--scores", file("r2", every(collision=0)), "--reason", WHY],
            expect="collision",
        )
        refused(
            "an item the run does not have",
            "not-found",
            ["--scores", file("r3", [*every(speed=1), {"item_id": "w99", "speed": 1}]), "--reason", WHY],
            expect="w99",
        )
        refused(
            "a value that is not a number",
            "invalid-file",
            ["--scores", file("r4", [{"item_id": "w01", "speed": "fast"}]), "--reason", WHY],
            expect="w01",
        )
        refused(
            "an item scored twice",
            "invalid-file",
            [
                "--scores",
                file("r5", [{"item_id": "w01", "speed": 1}, {"item_id": "w01", "speed": 2}]),
                "--reason",
                WHY,
            ],
            expect="w01",
        )
        refused(
            "a file that adds no metric",
            "bad-argument",
            ["--scores", file("r6", [{"item_id": "w01", "_note": 1}]), "--reason", WHY],
        )
        refused("no reason", "bad-argument", ["--scores", file("r7", every(speed=1)), "--reason", "  "])
        refused(
            "a run that is not there",
            "not-found",
            ["--scores", file("r8", every(speed=1)), "--reason", WHY],
            run_id="no_such_run",
        )
        refused(
            "a run on a dataset whose text is hidden",
            "not-public",
            ["--scores", file("r9", [{"item_id": i, "speed": 1} for i in ITEMS[:4]]), "--reason", WHY],
            run_id=HIDDEN_RUN,
            expect=HIDDEN_DS,
        )
        refused(
            "a metric name that cannot be filtered on",
            "bad-argument",
            ["--scores", file("r10", every(**{"a:b": 1})), "--reason", WHY],
            expect="a:b",
        )
        subset = evh(
            "run",
            "add-metrics",
            RUN[RULES],
            "--scores",
            file("r11", [{"item_id": i, "collision": 0} for i in ITEMS[:6]]),
            "--reason",
            WHY,
        )
        (one,) = added(RUN[RULES])["additions"] if subset.returncode == 0 else [{}]
        check(
            "a file for some of the run's items is accepted, and says how many (the mean is over those)",
            subset.returncode == 0 and one.get("items") == 6 and one.get("items_in_run") == len(ITEMS),
            said(subset)[-300:] if subset.returncode else one,
        )

    # -- validate ----------------------------------------------------------------------------------------------------------
    @part
    def validate_reads_the_file():
        ok = evh("check")
        check("validate passes with the files there", ok.returncode == 0, said(ok)[-400:])
        good = _runstore.read_text(proj, f"runs/{RUN[M2]}/metrics-added.json")
        doc = json.loads(good)
        doc["values"]["w99"] = {"collision": 1}
        _runstore.write_text(proj, f"runs/{RUN[M2]}/metrics-added.json", json.dumps(doc, indent=2) + "\n")
        bad = evh("check")
        check(
            "validate fails a metrics-added.json that holds an item the run does not have, naming the run and the item",
            bad.returncode != 0 and RUN[M2] in bad.stdout and "w99" in bad.stdout,
            [ln for ln in bad.stdout.splitlines() if "w99" in ln or "FAIL" in ln][:3],
        )
        _runstore.write_text(proj, f"runs/{RUN[M2]}/metrics-added.json", good)

    # -- the operation -----------------------------------------------------------------------------------------------------
    @part
    def the_operation_is_declared_once():
        from evaluation_harness.ops.registry import OPS  # noqa: PLC0415

        op = OPS.get("run-add-metrics")
        check(
            "metrics-add is a work operation of its own: POST /runs/{run}/metrics, a run, a scores upload and a reason required",
            op is not None
            and op.kind == "work"
            and op.route == "/runs/{run}/metrics"
            and {"run", "scores", "why"} <= set(op.required)
            and op.inputs["scores"].get("x-file") == "upload",
            op,
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
