#!/usr/bin/env python3
"""An arm tested against a leader chosen from the same scores is corrected for the choice (ADR-0036).

    python tests/test_chosen_leader.py

The best mean of k arms is ahead partly by luck, and any of the k(k-1)/2 pairs could have been the one read, so Holm counts
them all. Six arms on runs written by hand: a leader right everywhere, four arms wrong on eight items each (p 0.0078: under
0.05/5, over 0.05/15) and one wrong on sixty. The goal, the round, its suggestions, `evh stats family --round`, `evh
comparison show --round` and the sheet all separate the last one only; an arm named in advance is still held to k-1.
"""

from __future__ import annotations

import json
import math
import os
import random
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _cli, _runfix, _runstore
proj = Path(tempfile.mkdtemp(prefix="evh-chosen-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR"):
    os.environ.pop(k, None)
os.environ.setdefault("EVAL_STORE", "files")
import _cli  # noqa: E402
import _runfix  # noqa: E402
import _runstore  # noqa: E402
import yaml  # noqa: E402
from evaluation_harness import _format, _sheet, stats  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:test", EVAL_BUILD_REF="test-chosen", EVH_P_CACHE="")
ITEMS = [f"i{k:03d}" for k in range(120)]
WRONG = {
    "lead_v1": set(),
    **{f"near{k}_v1": set(range(8 * k, 8 * k + 8)) for k in range(1, 5)},
    "far_v1": set(range(60)),
}
NEAR = {f"near{k}_v1" for k in range(1, 5)}


def put(rel, doc):
    _runstore.write_text(proj, rel, json.dumps(doc) if rel.endswith(".json") else yaml.safe_dump(doc))


def result(*args) -> dict:
    r = _cli.run(proj, env, *args, "--json")
    try:
        return json.loads(r.stdout)["result"]
    except (ValueError, KeyError):
        return {"refused": (r.stdout + r.stderr)[-500:]}


def rows_with(doc, key) -> dict:
    """{system: the value under `key`} for every row of an answer that names an arm."""
    if isinstance(doc, list):
        return {k: v for x in doc for k, v in rows_with(x, key).items()}
    if not isinstance(doc, dict):
        return {}
    own = {str(doc["arm"]).rsplit("/", 1)[-1]: doc[key]} if "arm" in doc and doc.get(key) else {}
    return {**{k: v for x in doc.values() for k, v in rows_with(x, key).items()}, **own}


def worse(verdicts: dict) -> set:
    return {
        a for a, v in verdicts.items() if (v if isinstance(v, str) else v["verdict"]) == "significant: worse"
    }


try:
    (proj / "data" / "systems").mkdir(parents=True)
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    put("datasets/d_v1.json", {"dataset_id": "d_v1", "created_at": "2026-12-01T00:00:00Z", "items": [{"item_id": i} for i in ITEMS]})  # fmt: skip
    crit = {"primary": {"measure": "correct", "direction": "higher"}}
    for gid, more in (("g", {}), ("fixed", {"compare_to": "baseline"})):
        put(
            f"goals/{gid}.yaml",
            {"goal_id": gid, "title": gid, "statement": "s", "decision": "d", "datasets": [{"dataset_id": "d_v1"}],
             "success_criteria": {**crit, **more}},
        )  # fmt: skip
        put(
            f"rounds/{gid}/r1.yaml",
            {"round_id": "r1", "goal": gid, "dataset_id": "d_v1", "status": "open", "from": None, "changes": [], "hypothesis": "h",
             "baseline": "lead_v1_r" if gid == "fixed" else None, "opened_at": "2026-12-01T00:00:00Z",
             "arms": [{"system": s, "runs": [f"{s}_r"], "entered": {"how": "ran", "at": "2026-12-01T00:00:00Z"}} for s in WRONG]},
        )  # fmt: skip
    for s, wrong in WRONG.items():
        rows = [
            {"item_id": i, "correct": int(n not in wrong), "_meta": {"predicted": "x"}}
            for n, i in enumerate(ITEMS)
        ]
        _runfix.put_run(
            proj / "data",
            {"run_id": f"{s}_r", "system_id": s, "dataset_id": "d_v1", "goal": "g", "created_at": "2026-12-01T00:00:00Z",
             "primary_metric": "correct", "scores": {"correct": 1 - len(wrong) / 120}},
            rows,
        )  # fmt: skip

    page = result("goal", "leaderboard", "g")
    vs = rows_with(page, "vs_leader")
    check(
        "the goal separates its leader from the far arm only: 0.0078 is not under 0.05 over 15 pairs",
        worse(vs) == {"far_v1"} and set(vs) >= NEAR and all(abs(vs[a]["p"] - 2 / 2**8) < 1e-3 for a in NEAR),
        vs or page,
    )
    tested = {a: v for a, v in vs.items() if v and v.get("p") is not None and v.get("verdict") != "identical"}
    check(
        "each verdict against the leader names its Holm family (15 pairs among 6 arms) and its level",
        tested
        and all(v.get("family") == 15 for v in tested.values())
        and all(
            isinstance(v.get("threshold"), float)
            and (v["p"] <= v["threshold"]) == v["verdict"].startswith("significant")
            for v in tested.values()
        ),
        tested,
    )
    plain = _cli.run(proj, env, "goal", "leaderboard", "g").stdout
    check(
        "... and the text line says 'Holm over 15 pairs' with the level, keeping its verdict words",
        "Holm over 15 pairs, level " in plain and "not significant (Holm over 15 pairs" in plain,
        plain[-1500:],
    )
    ev = result("round", "evidence", "g", "r1")
    said = json.dumps(ev.get("suggest"))
    check(
        "... the round's rows are the goal's", worse(rows_with(ev.get("rows"), "verdict")) == {"far_v1"}, ev
    )
    check(
        "... and it suggests retiring the far arm alone, and promoting nobody",
        "--arm far_v1" in said and not any(f"--arm {a}" in said for a in NEAR) and "--promote" not in said,
        said,
    )
    fixed = result("round", "evidence", "fixed", "r1")
    check(
        "a baseline named in advance is still held to its five tests, though it leads",
        worse(rows_with(fixed.get("rows"), "verdict")) == NEAR | {"far_v1"},
        fixed,
    )

    family = result("stats", "family", "d_v1", "--round", "r1", "--goal", "g")
    named = result("stats", "family", "d_v1", "--round", "r1", "--goal", "g", "--a", "lead_v1")
    check(
        "stats family --round: its leader is corrected for 15 pairs, and says so",
        (family.get("a"), family.get("family_size"), family.get("corrected_for"), family.get("significant"))
        == ("lead_v1", 5, 15, 1),
        family,
    )
    check(
        "... the same arm named with --a for its five",
        (named.get("corrected_for"), named.get("significant")) == (5, 5),
        named,
    )
    said_so = result("stats", "family", "d_v1", "--a", "lead_v1", "--against", "near1_v1,near2_v1,near3_v1,near4_v1,far_v1", "--chosen")  # fmt: skip
    check(
        "... and --chosen asks for it with no round",
        (said_so.get("corrected_for"), said_so.get("significant")) == (15, 1),
        said_so,
    )
    shown = result("comparison", "show", "--round", "r1", "--goal", "g")
    asked = result("comparison", "show", "--round", "r1", "--goal", "g", "--baseline", "lead_v1")
    check(
        "comparison show --round: the round's leader for 15 pairs, a baseline asked for by name for five",
        (shown.get("family_size"), asked.get("family_size")) == (15, 5)
        and worse(rows_with(shown.get("rows"), "verdict")) == {"far_v1"}
        and len(worse(rows_with(asked.get("rows"), "verdict"))) == 5,
        (shown, asked),
    )
    sub = {s: {i: float(n not in w) for n, i in enumerate(ITEMS)} for s, w in WRONG.items()}
    marks, _how = _sheet._verdicts({"metric": "correct", "lower": False, "_goal": None}, sub)
    check(
        "a sheet with no goal reads its best arm the same way",
        {a for a, v in marks.items() if v.startswith("significant")} == {"far_v1"},
        marks,
    )

    # A level finer than the draws can tell: a pair near it is worked out again, whatever the seed's luck.
    units = [1.0] * 14 + [0.0] * 200
    fine = stats.refined({"x": 0.0003, "far": 0.4}, {"x": units, "far": units}, 0.05 / 378)
    check(
        "near a level the draws cannot resolve, the p is exact where 30 items or fewer differ; the rest are left",
        fine == {"x": 2 / 2**14, "far": 0.4}
        and stats.refined({"x": 0.0003}, {"x": units}, 0.01) == {"x": 0.0003},
        fine,
    )
    wide = [random.Random(k).gauss(0.27, 1) for k in range(200)]
    drawn = stats.fine_p(wide)
    limit = math.erfc(abs(sum(wide)) / math.sqrt(sum(d * d for d in wide)) / math.sqrt(2))
    check("... and drawn finer above that", 0.5 < drawn / limit < 2 and abs(drawn * 400_001 - round(drawn * 400_001)) < 1e-6, (drawn, limit))  # fmt: skip

    # Eight equal arms, three hundred trials: how often the best of them is "significantly" ahead of another.
    rng, false = random.Random(7), {"pairs": 0, "arms": 0}
    for _ in range(300):
        hard = [rng.gauss(0, 1) for _ in range(20)]
        arms = {a: {i: h + rng.gauss(0, 1) for i, h in enumerate(hard)} for a in range(8)}
        best = max(arms, key=lambda a: sum(arms[a].values()))
        ps = {
            a: stats.exact_p([arms[best][i] - v for i, v in s.items()]) for a, s in arms.items() if a != best
        }
        false["pairs"] += any(ok for _t, ok in stats.holm(ps, family=stats.pairs_among(8)).values())
        false["arms"] += any(ok for _t, ok in stats.holm(ps).values())
    check(
        "equal arms: over every pair the leader is falsely ahead at most 5% of the time, over k-1 more than that",
        false["pairs"] / 300 <= 0.05 < false["arms"] / 300,
        false,
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
