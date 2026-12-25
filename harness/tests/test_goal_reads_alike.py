#!/usr/bin/env python3
"""A goal, its rounds and its statistics read one arm alike (review of 2026-12-25).

    python tests/test_goal_reads_alike.py

A goal says how an arm's repeats make one score an item (`primary.reduce`) and which items are related (`cluster:`). Its
own page read both; its rounds read neither where two goals named different clusters, and never the reducer, so a round
could say to retire the arm its goal recommended, or to promote one the goal could not tell apart. Here, on runs written
by hand: under `reduce: majority` the round's leader, its tests and its suggestion are the goal's, and `evh stats pair
--round`'s p; with a second goal that clusters the dataset by another field, the round still tests by its own goal's.
`evh stats bootstrap` reads every repeat of an arm, not its last, and leaves the exposed items out.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _cli, _runfix, _runstore
proj = Path(tempfile.mkdtemp(prefix="evh-goal-alike-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR"):
    os.environ.pop(k, None)
os.environ.setdefault("EVAL_STORE", "files")
import _cli  # noqa: E402
import _runfix  # noqa: E402
import _runstore  # noqa: E402
import yaml  # noqa: E402
from evaluation_harness import _common, _format, _looks, period_compare, sealed_counts  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:test", EVAL_BUILD_REF="test-goal-alike", EVH_P_CACHE="")
ITEMS = [f"i{k:03d}" for k in range(120)]


def put(rel, doc):
    _runstore.write_text(proj, rel, json.dumps(doc) if rel.endswith(".json") else yaml.safe_dump(doc))


def result(*args) -> dict:
    r = _cli.run(proj, env, *args, "--json")
    try:
        return json.loads(r.stdout)["result"]
    except (ValueError, KeyError):
        return {"refused": (r.stdout + r.stderr)[-500:]}


def found_rows(doc) -> list[list[dict]]:
    """Every list of arm rows (dicts with an arm and a mean) in an answer."""
    if isinstance(doc, list):
        if doc and all(isinstance(x, dict) and "arm" in x and "mean" in x for x in doc):
            return [doc]
        return [y for x in doc for y in found_rows(x)]
    return [y for v in doc.values() for y in found_rows(v)] if isinstance(doc, dict) else []


def recommended(doc):
    """What an answer recommends, as text."""
    if isinstance(doc, list):
        return " ".join(recommended(x) for x in doc)
    if not isinstance(doc, dict):
        return ""
    return " ".join([str(doc.get("recommended") or ""), *(recommended(v) for v in doc.values())])


def goal(gid, ds, cluster=None, **primary):
    put(
        f"goals/{gid}.yaml",
        {"goal_id": gid, "title": gid, "statement": "s", "decision": "d",
         "datasets": [{"dataset_id": ds, **({"cluster": cluster} if cluster else {})}],
         "success_criteria": {"primary": {"measure": "correct", "direction": "higher", **primary}}},
    )  # fmt: skip


def runs(ds, gid, system, *values):
    """One run per function of (item number): a repeat set of the system."""
    out = []
    for k, right in enumerate(values):
        rid = f"{system}_{ds}_r{k}"
        rows = [
            {"item_id": i, "correct": int(right(n)), "_meta": {"predicted": "yes" if right(n) else "no"}}
            for n, i in enumerate(ITEMS)
        ]
        _runfix.put_run(
            proj / "data",
            {"run_id": rid, "system_id": system, "dataset_id": ds, "goal": gid, "created_at": f"2026-12-0{k + 1}T00:00:00Z",
             "primary_metric": "correct", "scores": {"correct": sum(r["correct"] for r in rows) / 120},
             **({"repeat_index": k + 1} if len(values) > 1 else {})},
            rows,
        )  # fmt: skip
        out.append(rid)
    return out


def round_of(gid, ds, arms):
    put(
        f"rounds/{gid}/r1.yaml",
        {"round_id": "r1", "goal": gid, "dataset_id": ds, "status": "open", "from": None, "changes": [], "hypothesis": "h",
         "baseline": arms["base_v1"][0], "opened_at": "2026-12-01T00:00:00Z",
         "arms": [{"system": s, "runs": r, "entered": {"how": "ran", "at": "2026-12-01T00:00:00Z"}} for s, r in arms.items()]},
    )  # fmt: skip


try:
    (proj / "data" / "systems").mkdir(parents=True)
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    put(
        "fields/f.yaml",
        {"fieldset_id": "f", "fields": [{"name": "doc", "type": "text"}, {"name": "area", "type": "text"}]},
    )
    for ds in ("maj_v1", "clu_v1", "cls_v1", "bar_v1"):
        put(
            f"datasets/{ds}.json",
            {"dataset_id": ds, "created_at": "2026-12-01T00:00:00Z", "fieldset": "f",
             "items": [{"item_id": i, "fields": {"doc": f"d{n // 20}", "area": f"a{n}"}} for n, i in enumerate(ITEMS)]},
        )  # fmt: skip

    # ── majority of three: the candidate is right on 100 items in two repeats of three, the base on 80 in all ─────
    goal("maj", "maj_v1", reduce="majority")
    arms = {
        "base_v1": runs("maj_v1", "maj", "base_v1", *[lambda n: n < 80] * 3),
        "cand_v1": runs("maj_v1", "maj", "cand_v1", lambda n: n < 100, lambda n: n < 100, lambda n: False),
    }
    round_of("maj", "maj_v1", arms)
    page = json.dumps(result("goal", "leaderboard", "maj"))
    ev_page = found_rows(json.loads(page))
    ev = result("round", "evidence", "maj", "r1")
    pair = result(
        "stats", "pair", "maj_v1", "--round", "r1", "--goal", "maj", "--a", "cand_v1", "--b", "base_v1"
    )
    row: dict = next(iter(ev.get("rows") or []), {})
    suggested = json.dumps(ev.get("suggest"))
    check(
        "a round's leader is the goal's under its reducer, and nothing says to retire it",
        str(ev.get("leader", "")).endswith("cand_v1") and "cand_v1" in recommended(json.loads(page))
        and "--arm cand_v1" not in suggested,
        (ev.get("leader"), suggested, ev.get("refused")),
    )  # fmt: skip
    check(
        "... and its test is `evh stats pair --round`'s",
        row.get("p") is not None
        and row.get("p") == pair.get("p")
        and abs(abs(row["delta"]) - abs(pair["delta"])) < 1e-12,
        (row, pair.get("p"), pair.get("delta")),
    )
    table = [r for g in ev_page for r in g if str(r.get("arm", "")).endswith("cand_v1")]
    check(
        "the goal's table shows the mean it ranks by: 100 of 120",
        len(table) == 1 and abs(float(table[0].get("mean") or 0) - 100 / 120) < 1e-5,
        table or page[:600],
    )

    # ── two goals, two clusters ───────────────────────────────────────────────────────────────────────────────────
    goal("bydoc", "clu_v1", cluster="doc")
    goal("byarea", "clu_v1", cluster="area")
    arms = {
        "base_v1": runs("clu_v1", "bydoc", "base_v1", lambda n: n >= 40),
        "cand_v1": runs("clu_v1", "bydoc", "cand_v1", lambda n: True),
    }
    round_of("bydoc", "clu_v1", arms)
    ev = result("round", "evidence", "bydoc", "r1")
    pair = result(
        "stats", "pair", "clu_v1", "--round", "r1", "--goal", "bydoc", "--a", "cand_v1", "--b", "base_v1"
    )
    row = next(iter(ev.get("rows") or []), {})
    check(
        "a round tests by its own goal's cluster though another goal names another: six documents, p 0.5",
        row.get("verdict") == "not significant" and row.get("p") == pair.get("p") == 0.5
        and "--promote" not in json.dumps(ev.get("suggest")),
        (row, pair.get("p"), ev.get("suggest"), ev.get("refused")),
    )  # fmt: skip

    # ── a baseline with no score on the measure; a family declared with a typo; what its cache is of ────────────────
    goal("bare", "bar_v1")
    arms = {
        "base_v1": runs("bar_v1", "bare", "base_v1", lambda n: n < 60),
        "cand_v1": runs("bar_v1", "bare", "cand_v1", lambda n: True),
    }
    round_of("bare", "bar_v1", arms)
    promote = json.dumps(result("round", "evidence", "bare", "r1").get("suggest"))
    check(
        "(control) a leader that beats its baseline is suggested for promotion",
        "--promote cand_v1" in promote,
        promote,
    )
    rnd = yaml.safe_load(_runstore.read_text(proj, "rounds/bare/r1.yaml"))
    put("rounds/bare/r1.yaml", {**rnd, "baseline": "gone_v1_r0"})
    promote = json.dumps(result("round", "evidence", "bare", "r1").get("suggest"))
    check(
        "a leader never tested against the baseline it started from is not suggested, and why is said",
        "--promote" not in promote and "gone_v1_r0" in promote,
        promote,
    )
    family = (
        "stats",
        "family",
        "clu_v1",
        "--a",
        "cand_v1",
        "--metric",
        "correct",
        "--desc",
        "--cluster",
        "doc",
    )
    typo = result(*family, "--against", "base_v1,base_v2")
    check(
        "a family naming an arm that is not here is refused, not made smaller",
        "base_v2" in str(typo.get("refused")),
        typo,
    )
    first = result(*family, "--against", "base_v1")
    was = json.loads(_runstore.read_text(proj, "datasets/clu_v1.json"))
    items = [{**it, "fields": {**it["fields"], "doc": f"d{n // 2}"}} for n, it in enumerate(was["items"])]
    put("datasets/clu_v1.json", {**was, "items": items})
    second = result(*family, "--against", "base_v1")
    check(
        "a family's kept answer is not given for other clusters",
        "refused" not in first and first != second,
        (first, second),
    )
    put("datasets/clu_v1.json", was)

    # ── a period's candidate is tested by the goals' cluster ──────────────────────────────────────────────────────
    goal("byarea", "clu_v1")  # one goal names a cluster now
    keys, field = period_compare._clusters(_common.load_dataset("clu_v1"))
    check(
        "a period is compared by the cluster its dataset's goals name",
        field == "doc" and len(set(keys.values())) == 6,
        (field, len(keys)),
    )

    # ── a confirmation asked again with another margin is another look ────────────────────────────────────────────
    ask = ("clu_v1", "cand_v1", "base_v1", "correct", "noninferiority")
    k = _looks.key(*ask)
    check(
        "the first margin asked takes the question's own key, as an unseal's does",
        _looks.question(*ask, 0.02) == k,
    )
    line = {"event": "confirm", "phase": "named", "trial": 1, "test": "clu_v1", "margin": 0.02,
            "look": {"key": k, "number": 1, "set": _looks.digest("clu_v1")}}  # fmt: skip
    put("studies/bydoc/s1.yaml", {"dataset": "clu_v1", "measure": "correct"})
    _runstore.write_text(proj, "studies/bydoc/s1.events.jsonl", json.dumps(line) + "\n")
    check(
        "the same margin again is the same look; a looser one is a look of its own",
        _looks.question(*ask, 0.02) == k and _looks.question(*ask, 0.10) != k,
    )

    # ── what a held-out side may be counted by ────────────────────────────────────────────────────────────────────
    def names(values):
        return sealed_counts.names_items([{"fields": {"x": v}} for v in values], "x")

    check(
        "ids are refused though one repeats, or they read as a time; categories and dates are not",
        names([f"T-{n}" for n in range(20)] + ["T-3"])
        and names([str(20261201 + n) for n in range(20)])
        and not names([f"2026-12-{n + 1:02d}" for n in range(20)])
        and not names(["a", "b", "c", "a", "b", "c", "a"]),
    )

    # ── the bootstrap over repeats, and exposed items ─────────────────────────────────────────────────────────────
    runs("cls_v1", "", "base_v1", *[lambda n: n < 60] * 3)
    runs("cls_v1", "", "cand_v1", lambda n: True, lambda n: True, lambda n: False)
    for i in ITEMS:
        _runstore.write_text(proj, f"references/gold/cls_v1/{i}.txt", "yes\n")
    args = (
        "stats",
        "bootstrap",
        "cls_v1",
        "--a",
        "cand_v1",
        "--against",
        "base_v1",
        "--metric",
        "accuracy",
        "--draws",
        "400",
    )
    got = (result(*args).get("rows") or [{}])[0]
    check(
        "stats bootstrap reads every repeat: +0.1667, the pooled difference, not the last repeat's -0.5",
        abs(float(got.get("delta") or 0) - (2 / 3 - 0.5)) < 1e-9,
        got or result(*args),
    )
    from evaluation_harness import _exposure

    doc = json.loads(_runstore.read_text(proj, "datasets/cls_v1.json"))
    put("datasets/cls_v1.json", {**doc, "sealed": {"at": "2026-12-01T00:00:00Z"}})
    os.environ.update(EVH_ACTOR="person:test")
    _exposure.record("cls_v1", ITEMS[:20], "read in a test", source="hand")
    got = (result(*args).get("rows") or [{}])[0]
    check(
        "... and leaves out the items read on a held-out side, as the paired tests do",
        got.get("n") == 100,
        got or result(*args),
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
