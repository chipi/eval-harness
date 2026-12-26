"""Rounds (RFC-032 step 5): a round's arms as it stores them, and its evidence, computed once.

A round (data/rounds/<goal>/<r>.yaml) keeps its arms: each a system read under one label (the arm's id is
`<label prefix>/<dataset>/<system>`, model/runs.arm_of), the runs it is read through, how and when it entered, and its
retirement. `evidence(goal, round)` is what every view of a round reads: `evh round list`, the goal page, the inspector's
`--round`, pair-test's and family-test's `--round` and the API (owner, 2026-11-13). Its leader is read as a goal
decides: among the gold-scored arms where there are any, never a judged arm, never the arm that wrote the reference it
is scored against."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _ids, _rounds, axes
from evaluation_harness._common import load_goals, read_json
from evaluation_harness.model import compare as model_compare
from evaluation_harness.model import datasets as model_datasets
from evaluation_harness.model import goal_views
from evaluation_harness.model import goals as model_goals
from evaluation_harness.model import guards as model_guards
from evaluation_harness.model import runs as model_runs
from evaluation_harness.model.entity import Entity, Problem
from evaluation_harness.stats import fmt_p

#: A round: data/rounds/<goal>/<round>.yaml, written by the round commands (`_rounds.save`), read through its goal.
ROUND = Entity(
    name="round",
    plural="rounds",
    folder="rounds",
    id_field="round_id",
    parent_field="goal",
    schema="round.schema.json",
    id_pattern=_ids.NAME,
    editable=False,
)

# -- the stored arms -------------------------------------------------------------------------------------------------


def arms(rnd: dict[str, Any]) -> list[dict[str, Any]]:
    """A round's arms as it stores them."""
    return [a for a in rnd.get("arms") or [] if isinstance(a, dict) and a.get("system")]


def in_play(rnd: dict[str, Any]) -> list[dict[str, Any]]:
    """The round's arms not retired."""
    return [a for a in arms(rnd) if not a.get("retired")]


def arm_id(rnd: dict[str, Any], arm: dict[str, Any]) -> str:
    """The arm's id as the catalog and the inspector name it: `<label prefix>/<dataset>/<system>`."""
    return f"{model_runs.arm_prefix(str(arm.get('label') or ''))}/{rnd['dataset_id']}/{arm['system']}"


def arm_ids(rnd: dict[str, Any]) -> list[str]:
    """The ids of the round's arms in play."""
    return [arm_id(rnd, a) for a in sorted(in_play(rnd), key=lambda a: a["system"])]


def round_view(A: Any, rnd: dict[str, Any]) -> Any:
    """The adapter as the round reads it: each of its arms through the runs it recorded, so a run of one of its systems
    made later (another round's, a repeat) never moves what the round shows or decided. An adapter that cannot be
    scoped (a project's own) is read as it is; an arm that records no runs is read through all of its runs."""
    only = getattr(A, "only_runs", None)
    keep = {arm_id(rnd, a): set(a["runs"]) for a in arms(rnd) if a.get("runs")}
    return only(keep) if callable(only) and keep else A


def retired_ids(rnd: dict[str, Any]) -> list[str]:
    """The ids of the round's retired arms."""
    return [arm_id(rnd, a) for a in arms(rnd) if a.get("retired")]


def find_arm(rnd: dict[str, Any], system: str) -> dict[str, Any] | None:
    """The round's arm of a system, in play first."""
    found = [a for a in arms(rnd) if a["system"] == system]
    return next((a for a in found if not a.get("retired")), found[0] if found else None)


def retired_arms(rnd: dict[str, Any], arm_runs: Mapping[str, Sequence[str]]) -> list[str]:
    """The ids of the arms the round retired, and every other arm a retired arm's runs are scored in (a re-score of a
    retired run is retired with it); `arm_runs`: {arm id: the ids of the runs behind it}, as the catalog indexes them."""
    ds = rnd.get("dataset_id", "")
    gone = {a["system"]: set(a.get("runs") or []) for a in arms(rnd) if a.get("retired")}
    return sorted(
        set(retired_ids(rnd))
        | {
            arm
            for arm, runs in arm_runs.items()
            if arm.split("/")[-2:-1] == [ds]
            and gone.get(arm.rsplit("/", 1)[-1])
            and any(r in gone[arm.rsplit("/", 1)[-1]] for r in runs)
        }
    )


def listing(
    data: Path | None = None, arm_runs: Mapping[str, Sequence[str]] | None = None
) -> list[dict[str, Any]]:
    """Every round of a data directory (the project's, or a deployment's copy of it) as the catalog reads it: its
    record, plus "arms" (the ids of its arms in play that `arm_runs` has), "arm_records" (the arms as stored) and
    "retired_arms" (`retired_arms`). `arm_runs` is {arm id: run ids}; without it a round has no arms in play."""
    index = arm_runs or {}
    out = []
    for doc in _rounds.load_rounds(data=data):
        if not doc.get("round_id"):
            continue
        out.append(
            dict(
                doc,
                arms=[a for a in arm_ids(doc) if a in index],
                retired_arms=retired_arms(doc, index),
                arm_records=arms(doc),
            )
        )
    return out


def entered(how: str, who: dict[str, Any] | None = None, frm: str | None = None) -> dict[str, Any]:
    """How an arm entered a round, now."""
    e: dict[str, Any] = {"how": how, "at": _common.now()}
    if frm:
        e["from"] = frm
    if who:
        e["actor"] = who
    return e


def add_run(
    rnd: dict[str, Any],
    system: str,
    run_id: str,
    who: dict[str, Any] | None = None,
    label: str = "",
    joined: bool = False,
) -> dict[str, Any] | None:
    """A run made in the round joins its system's arm read under `label`, the label of the run's own score (a
    re-timing on another machine is read as "linux", not as the plain runs; a repeat of the same measurement as the
    arm of the run it repeats: `model.runs.label`), or adds that arm; returns the arm. A retired arm the run joins is
    back in play: a run made after the retirement brings the system back. Not a repeat that `joined` its original's
    arm: a repeat of a retired arm's run is refused (`retired_arm`), never a way to revive it. None, and nothing
    changed, when the round reads the system under a re-score and the run is not one yet: it is read in the round once
    the round's runs are re-scored (`evh run rescore --goal G --round R`)."""
    same = [a for a in arms(rnd) if a["system"] == system and str(a.get("label") or "") == label]
    rescored = [
        a for a in in_play(rnd) if a["system"] == system and str(a.get("label") or "").startswith("rescored ")
    ]
    if not same and rescored and not label:
        return None
    arm = next((a for a in same if not a.get("retired")), same[0] if same else None)
    if joined and retired_arm(rnd, system, label) is not None:
        raise Problem(
            f"{system}'s arm in round {rnd.get('round_id')} is retired: a repeat of its run does not bring it back",
            "bad-argument",
        )
    if arm is None:
        arm = {
            "system": system,
            **({"label": label} if label else {}),
            "runs": [],
            "entered": entered("ran", who),
        }
        rnd.setdefault("arms", []).append(arm)
    if run_id not in arm.setdefault("runs", []):
        arm["runs"].append(run_id)
    arm.pop("retired", None)
    return arm


def retired_arm(rnd: dict[str, Any], system: str, label: str) -> dict[str, Any] | None:
    """The round's arm of `system` read under `label` when it is retired and has no arm in play, else None."""
    same = [a for a in arms(rnd) if a["system"] == system and str(a.get("label") or "") == label]
    return same[0] if same and all(a.get("retired") for a in same) else None


def carry(
    rnd: dict[str, Any], system: str, label: str, runs: list[str], frm: str | None, who: dict[str, Any] | None
) -> dict[str, Any]:
    """An arm carried (or adopted) into the round unchanged: read under `label` through `runs`."""
    arm: dict[str, Any] = {"system": system, **({"label": label} if label else {}), "runs": sorted(runs)}
    arm["entered"] = entered("carried", who, frm)
    rnd.setdefault("arms", []).append(arm)
    return arm


def retire(
    rnd: dict[str, Any], system: str, reason: str, who: dict[str, Any] | None, label: str | None = None
) -> dict[str, Any] | None:
    """Retire the system's arm in play (the one read under `label`, when given); the arm, or None when it has none in
    play."""
    arm = next(
        (
            a
            for a in in_play(rnd)
            if a["system"] == system and (label is None or str(a.get("label") or "") == label)
        ),
        None,
    )
    if arm is not None:
        arm["retired"] = {"at": _common.now(), "reason": reason, **({"actor": who} if who else {})}
    return arm


# -- the evidence ----------------------------------------------------------------------------------------------------


def comparable(A, arms_: list[str], goal: dict | None = None) -> list[str]:
    """The arms a leader is read from, as the goal decides (model/goal_views.comparable): the round's arms are its own,
    in play, so none is retired."""
    return goal_views.comparable(A, goal, arms_)


def _best(A, arms: list[str], metric: str, lower: bool, goal: dict | None = None) -> str | None:
    """The leader: the best mean on the metric among the arms a leader is read from (`comparable`)."""
    return goal_views.leader(A, goal, arms, metric, lower)


def _held_back(A, arms: list[str], metric: str, goal: dict, round_id: str) -> str:
    """Why a round has no leader although its arms record the measure: each is held back from leading by what the
    goal holds against it (`goal_views.flags_of`: too few items, a format, having written its reference). "" when no
    arm records the measure at all (then the round has nothing to read yet)."""
    held = []
    for a in arms:
        vals = (A.scores(a).get(metric) or {}).get("values") or {}
        if not vals:
            continue
        d = A.describe(a)
        flags = goal_views.flags_of(goal, len(vals), d.get("format", ""), bool(d.get("wrote_reference")))
        held.append(f"{a.rsplit('/', 1)[-1]} ({', '.join(flags) or 'not read as a leader'})")
    if not held:
        return ""
    return f"no arm of {round_id} can lead, though they record {metric}: every one is held back: {'; '.join(held)}"


def _arm(A, dataset: str, system_id: str) -> str:
    """The adapter's arm id for a system (arm_of), else the harness's layout."""
    fn = getattr(A, "arm_of", None)
    return fn(dataset, system_id) if callable(fn) else f"runs/{dataset}/{system_id}"


def _dirs(A, arm: str) -> list:
    """The run directories behind an arm, where the adapter can say (HarnessAdapter)."""
    fn = getattr(A, "_dirs", None)
    return list(fn(arm)) if callable(fn) else []


def _cost_per_item(A, arm: str) -> float | None:
    vals = (A.scores(arm).get("cost_usd") or {}).get("values") or {}
    return statistics.fmean(vals.values()) if vals else None


def _silver_authors(A, ds: str) -> list[tuple[str, str]]:
    """(reference id, arm) for each silver reference of this dataset whose author is a run here:
    the frontier arm whose outputs became the reference, read from its manifest (in the adapter's data directory)."""
    out = []
    known = set(A.arms())
    data = getattr(A, "data_dir", None)
    for rid in model_datasets.REFERENCE.under(data).ids(check_format=False):
        if not rid.startswith("silver/"):
            continue
        m = read_json(model_datasets.reference_dir(rid, data) / "manifest.json")
        cid = (m.get("from_run") or {}).get("system_id") or m.get("authored_by")
        if m.get("dataset_id") == ds and cid and _arm(A, ds, cid) in known:
            out.append((rid, _arm(A, ds, cid)))
    return out


def _against(label: str, other: str, leader: str, metric: str) -> dict | None:
    d = model_compare.compare({"runs": [f"{other},{leader}"], "baseline": [other], "metric": [metric]})
    row = next(iter(d.get("rows") or []), None)
    if not row:
        return None
    return {"label": label, "other": other, "verdict": row["verdict"], "p": row["p"], "delta": row["delta"]}


def _against_family(label: str, other: str, leader: str, arms: list[str], metric: str) -> dict | None:
    """The leader against `other`, corrected for having been chosen from the round's arms. The leader
    is the best mean of the round, so testing it alone, uncorrected, would count the luck of the choice
    as evidence (a selection effect). Bonferroni over the round's arms (every one could have been the
    leader): significant only when p x K <= 0.05. Conservative, and it needs no more than the one
    paired test, read as the inspector reads it (re-scored where the arms are)."""
    row = _against(label, other, leader, metric)
    if not row:
        return None
    return goal_views.corrected(row, len([a for a in arms if a != other]))


def _limits(
    A, g: dict, ds: str, arms: list[str], barm: str | None, known: set[str], reads: Any = None
) -> dict:
    """The goal's decision over the round's arms where it limits any axis (axes.decide, as `_group_decision` makes it for
    the goal page), `limit: baseline` read against the round's baseline arm `barm` (kept in the group when no arm of the
    round, so it can be read), a guard on another dataset read by `reads` (model/guards): {"guards": {arm: [reason]},
    "limit_notes": [which baseline each limit read], "panels": the axes with a limit as the progression chart draws them
    (`_panels`)}."""
    if not axes.limited(g) or not arms:
        return {"guards": {}, "limit_notes": [], "panels": []}
    group = [*arms, *([barm] if barm and barm in known and barm not in arms else [])]
    clusters, cluster_by = goal_views.goal_clusters(A, g, ds)
    dec = axes.decide(
        g,
        {a: {"label": a.rsplit("/", 1)[-1], "flags": [], "scores": A.scores(a)} for a in group},
        lambda m: "lower" if goal_views.lower_on(A, g, m, ds) else None,
        baseline=barm,
        clusters=clusters,
        cluster_by=cluster_by,
        baseline_kind="round",
        guard_reads=reads,
        added=model_guards.added_in(A, group),
    )
    return {
        "guards": dec["guards"],
        "limit_notes": dec["limit_notes"],
        "panels": _panels(dec, arms, barm),
    }


def _panels(dec: dict, arms: list[str], barm: str | None) -> list[dict]:
    """Each axis with a limit, as `axes.decide` read it: [{"axis", "measure", "direction", "limit" (the number, or the
    baseline's value for `limit: baseline`; None when no baseline was read), "values": {arm: value}, "out": {arm:
    [reasons on this axis]}}] over the round's arms and its baseline. The progression chart draws these and no other."""
    panels = []
    for ax in dec["axes"]:
        if ax.get("limit") is None or ax["role"] == "ignore":
            continue
        cells = {a: dec["rows"][a][ax["name"]] for a in [*arms, *([barm] if barm in dec["rows"] else [])]}
        limit = ax["limit"]
        if limit == axes.BASELINE_LIMIT:
            limit = cells[barm]["value"] if barm in cells else None
        panels.append(
            {
                "axis": ax["name"],
                "measure": ax["measure"],
                "dataset": ax.get("dataset"),
                "direction": ax["direction"],
                "limit": None if limit is None else float(limit),
                "values": {a: c["value"] for a, c in cells.items()},
                "out": {
                    a: [w for w in dec["guards"].get(a, []) if w.startswith(f"{ax['name']} ")] for a in arms
                },
            }
        )
    return panels


def _guard_note(rnd: dict, read: dict) -> str:
    """Which runs a guard on another dataset reads, said once for each: the live arm while the round is open, the runs the
    round recorded when it closed after."""
    where = f"guard {read['axis']} on {read['dataset']}"
    if rnd.get("status") == "closed":
        return f"{where} reads the {len(read['runs'])} run(s) {rnd['round_id']} recorded when it closed, not the live arm"
    return (
        f"{where} reads the live arm: {rnd['round_id']} is open, so a run made there moves it; the runs it read are "
        "recorded when the round closes"
    )


def _promote_hold(
    against: list[dict],
    prev_id: str | None,
    tied: Sequence[str] = (),
    scorers_differ: bool = False,
    untested: str = "",
) -> str:
    """Why a round's leader is not to be promoted, from its `against` rows, or "" to promote it: it
    must be significantly better than the baseline the round started from (corrected for the round's
    arms, as it was chosen from them), not significantly worse than the previous round's best, and
    separated from the other arms of the round. A mean that leads by chance is no reason to promote,
    and neither is a test the round's own notes say not to read."""
    row_of = {r["label"]: r for r in against}
    vs_base = row_of.get("the baseline it started from")
    vs_prev = next((r for k, r in row_of.items() if k.endswith("'s best")), None)

    def said(r: dict) -> str:
        fam = (
            f", Bonferroni over {r['family']} arms: {fmt_p(r['p_adjusted'])}"
            if r.get("family", 1) > 1 and r.get("p_adjusted") is not None
            else ""
        )
        # No p when the paired differences do not vary (every item scored as the baseline's): nothing to test.
        p = f"p {fmt_p(r['p'])}" if r.get("p") is not None else "no p: the paired differences do not vary"
        return f"{r['verdict']}, Δ {r['delta']:+.4f}, {p}{fam}"

    if scorers_differ:
        return "measured by different scorers: put the arms on one scorer before reading the test (the note above says how)"
    if vs_base is None and untested:
        return f"not tested against the baseline it started from: {untested}"
    if vs_base is not None and vs_base["verdict"] != "significant: better":
        return f"not ahead of the baseline it started from ({said(vs_base)})"
    if prev_id and vs_prev is not None and vs_prev["verdict"] == "significant: worse":
        return f"behind {prev_id}'s best ({said(vs_prev)})"
    if tied:
        shown = ", ".join(tied[:5]) + (f" and {len(tied) - 5} more" if len(tied) > 5 else "")
        return (
            f"not separated from {shown} (not significantly different after Holm): the goal's tie-break picks among "
            "them, and `evh goal leaderboard` names the arm it recommends"
        )
    return ""


def evidence(goal: str, rnd: dict, A: Any = None, data: Path | None = None) -> dict:
    """What the evidence says about a round, read as the inspector reads it: its arms against its
    leader; its leader against the previous round's best, the baseline it started from and the arm
    that wrote a silver reference of the dataset (`against`); spend and cost per item; and the
    decisions that follow, each with its command. Read from `data` (another data directory than the project's, a
    deployment's copy of it), else the adapter's."""
    # The project's own catalog adapter (--adapter, else config.yaml), as the pages read it.
    if A is None:
        from evaluation_harness.catalog_adapter import load_catalog_adapter  # noqa: PLC0415

        A = load_catalog_adapter(None)
    if data is None:
        data = getattr(A, "data_dir", None)
    g = load_goals(model_goals.GOAL.under(data).base()).get(goal) or {}
    prim = (g.get("success_criteria") or {}).get("primary") or {}
    metric = prim.get("measure", "")
    lower = A.lower_is_better(metric, rnd.get("dataset_id"))
    # The comparisons read the round's own runs (round_view); the adapter the caller set is set back afterwards, so a
    # page built after this reads every run again.
    before = model_compare.A
    view = goal_views.GoalView(round_view(A, rnd), {**g, "goal_id": goal})
    # A guard on another dataset reads the whole adapter: the live arm of an open round, the runs a closed one recorded.
    reads = (
        model_guards.Reads(
            A, rnd.get("guards") or [] if rnd.get("status") == "closed" else None, rnd["round_id"], own=view
        )
        if model_guards.dataset_axes(g)
        else None
    )
    model_compare.set_adapter(view)
    try:
        out = _evidence(goal, rnd, model_compare.A, data, g, metric, lower, reads)
    finally:
        model_compare.set_adapter(before if before is not None else A)
    out["notes"] += since_then(A, rnd)
    return out


def since_then(A: Any, rnd: dict[str, Any]) -> list[str]:
    """The runs of the round's arms it does not read (made after it recorded its own): named, never read into it."""
    notes = []
    for a in in_play(rnd):
        mine = set(a.get("runs") or [])
        if not mine:
            continue
        later = sorted({model_runs.run_of(d).name for d in _dirs(A, arm_id(rnd, a))} - mine)
        if later:
            notes.append(
                f"{a['system']}: {len(later)} run(s) since then not read here ({', '.join(later)}); the round reads "
                f"the {len(mine)} it recorded"
            )
    return notes


def _spend_note(rnd: dict, data: Path | None, out: dict[str, Any]) -> None:
    """What the round's budget says, added to its notes: what it spent, what running or stopped commands still
    hold against it, and what `--allow-unpriced` leaves out of the count."""
    spent, unpriced = _rounds.spend_of(rnd, data)
    out["spent"] = spent
    if rnd.get("budget_usd") is not None:
        line = f"spent {'unknown' if spent is None else f'${spent:.4f}'} of ${rnd['budget_usd']:.2f}"
        if unpriced:
            line += f" ({_rounds.no_cost_words(unpriced)})"
        spent = spent or 0.0
        if rnd.get("status") != "closed":
            # What a spending command would be given now (RFC-026 step 5): running commands' reservations and a
            # stopped run's paid items counted, as the commands count them.
            from evaluation_harness import _spend  # noqa: PLC0415

            left = _spend.round_left(rnd, data)
            out["left"] = None if left is None else round(left, 8)
            if left is not None and abs(rnd["budget_usd"] - spent - left) > 1e-9:
                line += f"; ${max(left, 0):.4f} left, counting what running or stopped commands hold"
        out["notes"].append(line + (" — over budget" if spent > rnd["budget_usd"] else ""))
        if rnd.get("unpriced_allowed"):
            out["notes"].append(
                "the budget leaves out "
                + ", ".join(f"{e['system']} (model {e['model']})" for e in rnd["unpriced_allowed"])
                + ": started with --allow-unpriced, no price declared, so what it costs is not counted against it"
            )


def _harness_note(rnd: dict, data: Path | None, out: dict[str, Any]) -> None:
    """Names, in the round's notes, the runs that ran on other harness code than the round opened on."""
    # ONE INSTRUMENT PER ROUND (the fleet's feedback 17): harness code taken mid-round measures some arms with
    # other code than the rest. Named, never refused: the change may not touch what was measured.
    split = _rounds.off_harness(rnd, data=data)
    if split:
        had = (rnd.get("harness") or {}).get("version")
        out["notes"].append(
            f"{len(split)} run(s) ran on other harness code than the round opened on ({had}, code "
            f"{str(rnd['harness']['code_sha256'])[:12]}): "
            + ", ".join(
                f"{rid} ({h.get('version')}, code {str(h.get('code_sha256'))[:12]})" for rid, h in split
            )
            + f"; to compare like with like, {_rounds.how_to_run_on(rnd)}"
        )


def _one_reference(A: Any, arms: list[str], out: dict[str, Any]) -> tuple[list[str], str]:
    """(the arms scored against the round's one reference, that reference); an arm on another is named in the notes."""
    # ONE REFERENCE PER ROUND: a silver mean beside a gold mean is not a comparison. The round is
    # read against the reference most of its arms are scored against (gold before silver on a
    # tie); an arm on another one is named and left out, never silently.
    ref_of = {a: A.describe(a).get("reference") or "" for a in arms}
    if len(set(ref_of.values())) > 1:
        from collections import Counter  # noqa: PLC0415

        count = Counter(ref_of.values())
        rank = {"gold": 0, "silver": 1}
        ref = min(count, key=lambda r: (-count[r], rank.get(r.split("/")[0], 2), r))
        off = [a for a in arms if ref_of[a] != ref]
        out["notes"].append(
            f"read against {ref or 'no reference'}; not compared: "
            + ", ".join(f"{a.rsplit('/', 1)[-1]} (scored against {ref_of[a] or 'no reference'})" for a in off)
            + " — run them again to score them against it"
        )
        arms = [a for a in arms if ref_of[a] == ref]
        out["arms"] = arms
        out["reference"] = ref
    round_ref = out.get("reference") or next(iter(set(ref_of.values())), "")
    return arms, round_ref


def _baseline_arm(A: Any, rnd: dict, ds: str, known: set[str], round_ref: str) -> str | None:
    """The arm of the baseline run the round started from, read as the round reads its arms, else None."""
    # The arm the round started from: the goal's promoted baseline, never suggested for retirement.
    base_run = rnd.get("baseline")
    # The baseline run's arms: one per score of it (its first, a re-score, a score imported --onto). The round reads
    # the one scored against its own reference (ADR-0031), else the run's first score's.
    holding = (
        sorted(
            a
            for a in known
            if f"/{ds}/" in a and any(model_runs.run_of(d).name == base_run for d in _dirs(A, a))
        )
        if base_run
        else []
    )
    barm = next(
        (a for a in holding if (A.describe(a).get("reference") or "") == round_ref),
        next((a for a in holding if a.startswith(_arm(A, ds, ""))), None),
    )
    # Read the baseline as the round reads its arms: its latest re-score where it has one. Its original
    # arm is scored differently from the re-scored arms beside it, so the paired test had no rows and the
    # rule "a leader must beat the baseline" never ran. Never an arm against another reference than the round's.
    if barm:
        held = find_arm(rnd, barm.rsplit("/", 1)[-1])
        mine = arm_id(rnd, held) if held is not None else None
        if mine and (mine not in known or (A.describe(mine).get("reference") or "") == round_ref):
            barm = mine
    return barm


def _apply_limits(
    A: Any,
    rnd: dict,
    g: dict,
    ds: str,
    arms: list[str],
    barm: str | None,
    known: set[str],
    reads: Any,
    out: dict[str, Any],
) -> None:
    """Puts what the goal's limits decide on the arms (panels, the arms out, the guards read) into `out`."""
    # The goal's limits on every axis, decided as the goal page decides (axes.decide), but reading `limit: baseline`
    # against the round's own baseline (RFC-042 B1, B2): what a promotion out of this round is held to.
    guards = _limits(A, g, ds, arms, barm, known, reads)
    out["panels"] = guards["panels"]
    out["out"] = {a: why for a, why in guards["guards"].items() if a in arms}
    out["notes"] += [
        f"{a.rsplit('/', 1)[-1]} is out on the goal's limits: {'; '.join(why)}"
        for a, why in out["out"].items()
    ]
    out["notes"] += guards["limit_notes"]
    if reads is not None and (read := reads.record()):
        out["guards"] = read
        out["notes"] += [_guard_note(rnd, x) for x in read]


def _every_against(
    A: Any, ds: str, arms: list[str], zero: str, metric: str, lower: bool, chosen: bool = False
) -> dict:
    """Every arm against `zero`, paired, Holm across them; over every pair of the arms when `zero` was `chosen` as
    their best (ADR-0036)."""
    from evaluation_harness import stats  # noqa: PLC0415

    read = [*arms, *([zero] if zero not in arms else [])]
    scored = sum(1 for a in arms if (A.scores(a).get(metric) or {}).get("values"))
    family = stats.pairs_among(scored) if chosen else None
    if len(read) <= model_compare.LIMITS["max_arms"]:
        return model_compare.compare(
            {"runs": [",".join(read)], "baseline": [zero], "metric": [metric]}
            | ({"family": [str(family)]} if family else {})
        )
    # More arms than the inspector compares in one request: the same paired test, Holm across them,
    # read from the scores directly. The request's refusal used to leave the rows empty, without a word.
    series = {a: (A.scores(a).get(metric) or {}).get("values") or {} for a in read}
    return stats.compare(
        series,
        zero,
        higher_is_better=not lower,
        family=family,
        clusters=model_compare.goal_clusters_on(ds)[0],
    )


def _rows_suggest(
    goal: str,
    rnd: dict,
    A: Any,
    g: dict,
    ds: str,
    metric: str,
    round_ref: str,
    barm: str | None,
    zero: str,
    first: str,
    out: dict[str, Any],
) -> None:
    """What the paired rows suggest: the arms to retire, and more items where arms are not told apart."""
    # Scored against its own silver, the arm that wrote it is the yardstick, not a contender:
    # losing to the leader there is the finding, not a reason to drop it. Against gold it is an
    # arm like any other. The baseline the round started from is the goal's, not the round's to
    # retire: promoting the leader on close replaces it. A control (the goal's `controls`) is meant to be worse.
    authors = {a for rid, a in _silver_authors(A, ds) if rid == round_ref}
    for r in out["rows"]:
        cid = r["arm"].rsplit("/", 1)[-1]
        if (
            r["verdict"] == "significant: worse"
            and r["arm"] not in authors
            and r["arm"] != barm
            and not axes.is_control(g, r["arm"])
        ):
            reason = f"significantly worse than {zero.rsplit('/', 1)[-1]} on {metric} after Holm (p {fmt_p(r['p'])})"
            out["suggest"].append(
                (
                    f"retire {cid}",
                    f'evh round retire {goal} {rnd["round_id"]} --arm {cid} --reason "{reason}"',
                )
            )
    near = [r["arm"].rsplit("/", 1)[-1] for r in out["rows"] if r["verdict"] == "not significant"]
    if near:
        out["suggest"].append(
            (
                f"{len(near)} arm(s) not significantly different from the {first} ({', '.join(near)}): more items may tell them apart",
                f"evh stats rank-stability {ds}",
            )
        )


def _against_the_field(
    goal: str,
    rnd: dict,
    A: Any,
    g: dict,
    ds: str,
    arms: list[str],
    metric: str,
    lower: bool,
    barm: str | None,
    leader: str,
    first: str,
    round_ref: str,
    out: dict[str, Any],
) -> list[str]:
    """Puts the paired rows and what they suggest into `out`; gives the arms the leader is not separated from."""
    zero = barm if first == "baseline" and barm else leader
    d = _every_against(A, ds, arms, zero, metric, lower, chosen=first == "leader")
    if d.get("error"):
        out["notes"].append(f"no comparison: {d['error']}")
    out["rows"] = d.get("rows") or []
    # The family the rows were corrected over, named as the goal page names its own (ADR-0036): a round's leader is
    # chosen from the round's arms, so its family is theirs, not the dataset group's the page reads.
    out["family"] = d.get("family_size") if out["rows"] else None
    out["family_of"] = "pairs" if first == "leader" else "arms"
    out["notes"] += [
        w
        for w in [*(d.get("warnings") or []), *((d.get("conditions") or {}).get("warnings") or [])]
        if w not in out["notes"]
    ]
    _rows_suggest(goal, rnd, A, g, ds, metric, round_ref, barm, zero, first, out)
    # Whether the leader is separated from the rest decides a promotion, whatever the rows are read against.
    lead_rows = (
        out["rows"]
        if first == "leader"
        else (_every_against(A, ds, arms, leader, metric, lower, chosen=True).get("rows") or [])
    )
    level = [r["arm"].rsplit("/", 1)[-1] for r in lead_rows if r["verdict"] == "not significant"]
    return level


def _against_previous(
    goal: str,
    rnd: dict,
    A: Any,
    data: Path | None,
    g: dict,
    ds: str,
    metric: str,
    lower: bool,
    known: set[str],
    leader: str,
    out: dict[str, Any],
) -> dict | None:
    """The round this one follows, or None; the leader is read against that round's best into `out`."""
    prev = _rounds.find(goal, rnd["from"], data) if rnd.get("from") else None
    if prev:
        pbest = _best(A, [a for a in arm_ids(prev) if a in known], metric, lower, {**g, "goal_id": goal})
        if pbest and pbest != leader and prev["dataset_id"] == ds:
            row = _against(f"{prev['round_id']}'s best", pbest, leader, metric)
            if row:
                out["against"].append(row)
                if row["verdict"] != "significant: better":
                    how = (
                        "is significantly worse than"
                        if row["verdict"] == "significant: worse"
                        else "is not significantly different from"
                    )
                    out["suggest"].append(
                        (
                            f"{rnd['round_id']}'s best {how} {prev['round_id']}'s ({pbest.rsplit('/', 1)[-1]}): change course, or close",
                            "",
                        )
                    )
    return prev


def _cost_note(A: Any, leader: str, out: dict[str, Any]) -> None:
    """The cost per item of the leader and of the arms it is read against."""
    costs = {a: _cost_per_item(A, a) for a in [leader, *(r["other"] for r in out["against"])]}
    priced = {a: c for a, c in costs.items() if c is not None}
    if priced:
        out["cost_per_item"] = priced
        out["notes"].append(
            # The leader's and those it is read against (above), retired here or not: a newcomer read r1's best,
            # retired in r2, as a retired arm left in by mistake.
            "cost per item, the leader's and of the arms it is read against above: "
            + ", ".join(f"{a.rsplit('/', 1)[-1]} ${c:.6f}" for a, c in priced.items())
        )


def _close_suggestion(
    goal: str,
    rnd: dict,
    A: Any,
    g: dict,
    leader: str,
    prev: dict | None,
    level: list[str],
    out: dict[str, Any],
) -> None:
    """Suggests closing the round, with a promotion only of a leader the evidence puts ahead."""
    lead_run = (
        sorted(model_runs.run_of(d).name for d in _dirs(A, leader))[0] if _dirs(A, leader) else "<run_id>"
    )
    # Promote only what is not already the baseline: the leader may be the run the round began from.
    already = lead_run == rnd.get("baseline") or any(
        model_runs.run_of(d).name == rnd.get("baseline") for d in _dirs(A, leader)
    )
    # And only a leader the evidence puts ahead: significantly better than the baseline it started from,
    # and not behind the previous round's best. A mean that leads by chance is no reason to promote.
    scorers_differ = any("different scorers" in n for n in out["notes"])
    hold = (
        f"out on the goal's limits ({'; '.join(out['out'][leader])})"
        if leader in out["out"]
        else _promote_hold(
            out["against"],
            prev["round_id"] if prev else None,
            level,
            scorers_differ,
            f"{rnd['baseline']} has no {out['metric']} score to pair with" if rnd.get("baseline") else "",
        )
    )
    promote = not already and not hold and not out.get("selection_only")
    guarded = [a["name"] for a in axes.axes_of(g) if a["limit"] is not None and a["role"] != "ignore"]
    beats = any(r["label"] == "the baseline it started from" for r in out["against"])
    out["suggest"].append(
        (
            "close the round with what it showed"
            + (f" ({leader.rsplit('/', 1)[-1]} is already the baseline)" if already else "")
            + (f", promoting nothing: {leader.rsplit('/', 1)[-1]} is {hold}" if hold and not already else "")
            + (
                f": {leader.rsplit('/', 1)[-1]} {'beats the baseline on the primary and ' if beats else ''}"
                f"passes every guard ({', '.join(guarded)})"
                if promote and guarded
                else ""
            ),
            f'evh round close {goal} {rnd["round_id"]} --conclusion "..."'
            + (f" --promote {lead_run}" if promote else ""),
        )
    )


def _evidence(
    goal: str, rnd: dict, A: Any, data: Path | None, g: dict, metric: str, lower: bool, reads: Any = None
) -> dict:
    ds = rnd["dataset_id"]
    stored = arm_ids(rnd)
    rescored = [a for a in stored if a.startswith("rescored-")]
    moved = sorted({a.split("/")[0].removeprefix("rescored-") for a in rescored})
    known = set(A.arms())
    arms = [a for a in stored if a in known]
    out: dict[str, Any] = {
        "metric": metric,
        "arms": arms,
        "rows": [],
        "against": [],
        "suggest": [],
        "notes": (
            [f"{len(rescored)} arm(s) read from their re-score by {', '.join(moved)}"] if moved else []
        ),
        **({"selection_only": True} if model_datasets.selection_only(ds, data) else {}),
    }
    _harness_note(rnd, data, out)
    arms, round_ref = _one_reference(A, arms, out)
    _spend_note(rnd, data, out)
    barm = _baseline_arm(A, rnd, ds, known, round_ref)
    out["baseline_arm"] = barm
    _apply_limits(A, rnd, g, ds, arms, barm, known, reads, out)
    leader = _best(A, arms, metric, lower, {**g, "goal_id": goal})
    out["leader"] = leader
    # What each arm is read against first is the goal's (`compare_to`), never the round's: the leader, or the baseline
    # the round started from (robotics-evals, 2026-12-01).
    first = "baseline" if axes.compare_to_of(g) == "baseline" and barm else "leader"
    out["compared_to"] = first
    if not leader:
        out["notes"].append(
            _held_back(A, arms, metric, {**g, "goal_id": goal}, rnd["round_id"])
            or f"no arm in {rnd['round_id']} records {metric} yet: run them (evh run create --system <id> --dataset <id> --goal {rnd['goal']} --round {rnd['round_id']})"
        )
        return out
    level: list[str] = []  # the arms the leader is not separated from, after Holm
    if len(arms) > 1:
        level = _against_the_field(
            goal, rnd, A, g, ds, arms, metric, lower, barm, leader, first, round_ref, out
        )
    prev = _against_previous(goal, rnd, A, data, g, ds, metric, lower, known, leader, out)
    if barm and barm != leader:
        row = _against_family("the baseline it started from", barm, leader, arms, metric)
        if row:
            out["against"].append(row)
    # The frontier arm whose outputs became a silver reference: how close the leader comes to it,
    # scored on the same references as the round, and at what cost per item.
    for ref_id, author in _silver_authors(A, ds):
        if author != leader:
            # An arm that is not of this round (it ran after the round closed, or was never brought in) is named as
            # that: the line stands beside the round's own numbers and is no part of them.
            outside = "" if author in stored else ", not an arm of this round"
            row = _against(f"the arm that wrote {ref_id}{outside}", author, leader, metric)
            if row:
                out["against"].append(row)
    _cost_note(A, leader, out)
    _close_suggestion(goal, rnd, A, g, leader, prev, level, out)
    return out
