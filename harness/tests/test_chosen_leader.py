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
from evaluation_harness import _format, _goal_view, _sheet, stats  # noqa: E402
from evaluation_harness import catalog_build as cb  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:test", EVAL_BUILD_REF="test-chosen", EVH_P_CACHE="")
ITEMS = [f"i{k:03d}" for k in range(120)]
WRONG = {
    "lead_v1": set(),
    **{f"near{k}_v1": set(range(8 * k, 8 * k + 8)) for k in range(1, 5)},
    "far_v1": set(range(60)),
}
NEAR = {f"near{k}_v1" for k in range(1, 5)}
# Twelve arms: a leader, ten each wrong on eight items (p 0.0078 against a level near 0.001 over 66 pairs), one wrong on sixty.
MANY = {
    "mlead_v1": set(),
    **{f"mnear{k}_v1": set(range(8 * k, 8 * k + 8)) for k in range(1, 11)},
    "mfar_v1": set(range(60)),
}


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
    for ds in ("d_v1", "d2_v1"):
        put(f"datasets/{ds}.json", {"dataset_id": ds, "created_at": "2026-12-01T00:00:00Z", "items": [{"item_id": i} for i in ITEMS]})  # fmt: skip
    crit = {"primary": {"measure": "correct", "direction": "higher"}}
    for gid, more in (("g", {}), ("fixed", {"compare_to": "baseline"}), ("many", {})):
        arms_of, ds = (MANY, "d2_v1") if gid == "many" else (WRONG, "d_v1")
        put(
            f"goals/{gid}.yaml",
            {"goal_id": gid, "title": gid, "statement": "s", "decision": "d", "datasets": [{"dataset_id": ds}],
             "success_criteria": {**crit, **more}},
        )  # fmt: skip
        put(
            f"rounds/{gid}/r1.yaml",
            {"round_id": "r1", "goal": gid, "dataset_id": ds, "status": "open", "from": None, "changes": [], "hypothesis": "h",
             "baseline": "lead_v1_r" if gid == "fixed" else None, "opened_at": "2026-12-01T00:00:00Z",
             "arms": [{"system": s, "runs": [f"{s}_r"], "entered": {"how": "ran", "at": "2026-12-01T00:00:00Z"}} for s in arms_of]},
        )  # fmt: skip
    for ds, arms_of in (("d_v1", WRONG), ("d2_v1", MANY)):
        for s, wrong in arms_of.items():
            rows = [
                {"item_id": i, "correct": int(n not in wrong), "_meta": {"predicted": "x"}}
                for n, i in enumerate(ITEMS)
            ]
            _runfix.put_run(
                proj / "data",
                {"run_id": f"{s}_r", "system_id": s, "dataset_id": ds, "goal": "g", "created_at": "2026-12-01T00:00:00Z",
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
        and all(v.get("family") == 15 and v.get("family_of") == "pairs" for v in tested.values())
        and all(
            isinstance(v.get("threshold"), float)
            and (v["p"] <= v["threshold"]) == v["verdict"].startswith("significant")
            for v in tested.values()
        ),
        tested,
    )
    check(
        "each tested arm carries ci_held: the interval at the level its verdict was held to, beside the 95% ci",
        all(
            isinstance(v.get("ci_held"), list)
            and len(v["ci_held"]) == 2
            and v["ci_held"][0] <= v["ci_held"][1]
            for v in tested.values()
        )
        and all(v["ci_held"][0] <= v["ci"][0] and v["ci"][1] <= v["ci_held"][1] for v in tested.values()),
        tested,
    )
    far = vs["far_v1"]
    check(
        "a clearly significant arm: its held interval excludes 0",
        far["ci_held"][1] < 0 or far["ci_held"][0] > 0,
        far,
    )
    many = rows_with(result("goal", "leaderboard", "many"), "vs_leader")
    near_many = {a: v for a, v in many.items() if a.startswith("mnear")}
    check(
        "twelve arms: a moderate gap is not significant, its 95% ci excludes 0 and its held interval includes 0",
        len(near_many) == 10
        and all(v["verdict"] == "not significant" and v["family"] == 66 for v in near_many.values())
        and all(v["ci"][0] > 0 or v["ci"][1] < 0 for v in near_many.values())
        and all(v["ci_held"][0] < 0 < v["ci_held"][1] for v in near_many.values())
        and worse(many) == {"mfar_v1"}
        and (many["mfar_v1"]["ci_held"][1] < 0 or many["mfar_v1"]["ci_held"][0] > 0),
        many,
    )
    plain = _cli.run(proj, env, "goal", "leaderboard", "g").stdout
    check(
        "... and the text line says what the family is ('Holm, family 15: every pair of 6 arms') with the level, keeping its verdict words",
        "Holm, family 15: every pair of 6 arms, level " in plain
        and "not significant (Holm, family 15: every pair of 6 arms" in plain,
        plain[-1500:],
    )
    cell = {"n": 120, "value": 0.9, "vs_leader": vs["far_v1"]}
    tip = cb.axis_cell({"name": "quality", "measure": "correct", "stat": "mean"}, cell)
    check(
        "the catalog's per-axis cell tooltip names the family and level beside the verdict, as the text does",
        f"vs the quality leader: significant: worse{_goal_view.holm_text(vs['far_v1'])}" in tip
        and "Holm, family 15: every pair of 6 arms, level " in tip,
        tip,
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
    text = _cli.run(proj, env, "round", "evidence", "g", "r1").stdout
    check(
        "... and names its family: every pair of the round's arms, the leader chosen from them (ADR-0036)",
        (ev.get("family"), ev.get("family_of")) == (15, "pairs")
        and "(paired, Holm, family 15: every pair of 6 arms):" in text,
        ({"family": ev.get("family"), "family_of": ev.get("family_of")}, text[-600:]),
    )
    fixed = result("round", "evidence", "fixed", "r1")
    check(
        "... a baseline named in advance: its family is the arms tested against it",
        (fixed.get("family"), fixed.get("family_of")) == (5, "arms"),
        {"family": fixed.get("family"), "family_of": fixed.get("family_of")},
    )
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
    goal_doc = {"goal_id": "g", "title": "g", "statement": "s", "decision": "d", "datasets": [{"dataset_id": "d_v1"}], "success_criteria": crit}  # fmt: skip
    on_goal, _how = _sheet._verdicts(
        {
            "metric": "correct",
            "lower": False,
            "_goal": goal_doc,
            "goal": "g",
            "dataset_id": "d_v1",
            "_runs": [],
            "_series": {t: {"correct": s} for t, s in sub.items()},
        },
        sub,
    )
    check(
        "a sheet read through a goal names the family and level beside a verdict against the leader",
        "significant: worse" in on_goal["far_v1"]
        and "Holm, family 15: every pair of 6 arms, level " in on_goal["far_v1"],
        on_goal,
    )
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

    check(
        "the wording by family: pairs on quality, arms on another axis, tests where the answer does not say",
        _goal_view.holm_text({"family": 15, "threshold": 0.0033, "family_of": "pairs"})
        == " (Holm, family 15: every pair of 6 arms, level 0.0033)"
        and _goal_view.holm_text({"family": 5, "threshold": 0.01, "family_of": "arms"})
        == " (Holm over 5 arms, level 0.01)"
        and _goal_view.holm_text({"family": 3, "threshold": 0.01}) == " (Holm over 3 tests, level 0.01)"
        and _goal_view.holm_text({"family": 15, "threshold": 0.0033, "family_of": "pairs"}, level=False)
        == " (Holm, family 15: every pair of 6 arms)"
        and _goal_view.holm_text({"family": None, "threshold": None}) == "",
    )
    # ci_held is the family's Bonferroni interval, the same level for each arm; none where too few units reach it.
    five = {
        a: {i: float(n % 3 == 0) + 0.1 * (a == "x") for n, i in enumerate(ITEMS[:40])}
        for a in ("lead", "x", "y")
    }
    held_rows = {r["arm"]: r for r in stats.compare(five, "lead", family=15, held_ci=True)["rows"]}
    ten = {a: {i: float(n % 2) * (a == "lead") for n, i in enumerate(ITEMS[:10])} for a in ("lead", "x")}
    few = stats.compare(ten, "lead", family=1326, held_ci=True)["rows"][0]
    check(
        "stats.compare held_ci: cluster_ci at 0.05 over the family, equal for every row; null on 10 units over 1326",
        all(
            r["ci_held"]
            == stats.cluster_ci(
                [five[r["arm"]][i] - five["lead"][i] for i in ITEMS[:40]], [1] * 40, 0.05 / 15
            )
            for r in held_rows.values()
        )
        and few["ci_held"] is None
        and "ci_held" not in stats.compare(five, "lead", family=15)["rows"][0],
        (held_rows, few),
    )
    # The interval at a Holm level: the inverted test up to 30 units, the t beyond, none where no p can reach the level.
    held = {}
    for g in (15, 20, 40):
        rng_g = random.Random(g)
        d = [rng_g.gauss(1.0, 1) for _ in range(g)]
        held[g] = (stats.cluster_ci(d, [1] * g, 3.8e-5), stats.cluster_ci(d, [1] * g))
    check(
        "cluster_ci at alpha 3.8e-5: none on 15 units (smallest p 6e-5), and on 20 and 40 wider than the 95% one, around it",
        held[15][0] is None and all(h[0] < c[0] < c[1] < h[1] for h, c in (held[20], held[40])),
        held,
    )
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
