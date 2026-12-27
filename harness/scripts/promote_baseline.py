"""Promote a run to a baseline.

A baseline belongs to a goal on a dataset (or, for a run with no goal, to the dataset alone), in
versions written once (RFC-027): promoting writes the next version beside the current one, with
the comparison that justified it (the paired test against the version it replaces) frozen in.
It is the number future work is judged against, so promoting one is a decision, not a copy.

Three things are refused, because each produces a baseline nobody can act on:

  * a run whose build is unknown or dirty — you cannot later say WHICH code
    earned the number
  * a promotion with no reason — six months on, "why is this the baseline?"
    has no answer, and the number gets cargo-culted
  * a run on a selection-only dataset (RFC-042 A): its runs choose, they never decide

    evh run promote <run_id> --reason "beat prev by 4% on n=40"
    evh run promote <run_id> --reason "..." --goal G      # another of the dataset's goals
    evh run promote <run_id> --reason "..." --no-goal     # the dataset's own baselines
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from evaluation_harness import _baselines, _common, _events, _reads, _store
from evaluation_harness._common import (
    BOOKKEEPING_PREFIXES,
    RUNS,
    die,
    how,
    load_goals,
    now,
)
from evaluation_harness.model import datasets as model_datasets
from evaluation_harness.model import runs as model_runs


def run_record(run_id: str, reference: str | None = None) -> dict | None:
    """The record of a run's measurement a baseline is promoted from: its score against `reference` ("" for none), or
    with none named its first score's. None when the run is not there or has no such score."""
    if not _store.is_file(RUNS / run_id / model_runs.RUN):
        return None
    sd = _baselines.score_of(run_id, reference)
    return model_runs.record(sd) if sd else None


def _repeats(m: dict) -> dict | None:
    """The repeat set of the promoted run's arm (`model.runs.set_of`: the runs `--repeat` made and the repeats joined to
    the run they repeat): their run ids and the mean of each score over them; None for a run that is not in one."""
    import statistics  # noqa: PLC0415

    d = RUNS / m["run_id"]
    mine = model_runs.first_score(d) or next(iter(model_runs.scores_of(d)), None)
    if mine is None:
        return None
    arm = model_runs.arm_of(mine, m)
    members = model_runs.set_of(
        [
            (sd, rec)
            for sd, rec in model_runs.scored(m["dataset_id"], system_id=m["system_id"], label_is=None)
            if model_runs.arm_of(sd, rec) == arm
        ]
    )
    if m["run_id"] not in {rec["run_id"] for _sd, rec in members}:
        return None
    sibs = []
    for run_id in sorted({rec["run_id"] for _sd, rec in members}):
        mm = run_record(run_id) or {}
        if mm.get("system_id") == m["system_id"]:
            sibs.append(mm)
    if len(sibs) < 2:
        return None
    keys = set.intersection(*(set(x.get("scores") or {}) for x in sibs))
    return {
        "runs": [x["run_id"] for x in sibs],
        "mean_scores": {k: statistics.fmean(x["scores"][k] for x in sibs) for k in sorted(keys)},
    }


def carried(m: dict) -> dict:
    """What a baseline keeps of its run beyond the scores: the reference tier, the adapter
    that scored it, its fingerprint's hash, and the goal and format it answers. V6 checks
    they still match the run."""
    tier = m.get("reference_tier") or ((m.get("derived") or {}).get("with") or {}).get(
        "source_reference_tier"
    )
    out = {
        "reference_tier": tier,
        "adapter": m.get("adapter"),
        "fingerprint_hash": (m.get("fingerprint") or {}).get("hash"),
        "goal": m.get("goal"),
        "format": m.get("format"),
    }
    return {k: v for k, v in out.items() if v}


def _config_of(run_id: str) -> str | None:
    return (run_record(run_id) or {}).get("system_id")


def _goal_pair_inputs(
    inputs: dict[str, Any], m: dict, goal: dict | None, prim: Any, round_id: str | None
) -> None:
    """Add the goal's demands — cluster, reducer, direction, round — to `inputs`, in place."""
    if goal:
        cl = _common.goal_cluster(goal, m["dataset_id"])
        if cl:
            inputs["cluster"] = cl
        if isinstance(prim, dict) and prim.get("reduce"):
            inputs["reduce"] = str(prim["reduce"])
        if prim.get("direction") in ("lower", "higher"):
            inputs["asc" if prim["direction"] == "lower" else "desc"] = True
        if round_id:
            inputs |= {"round": round_id, "goal": goal["goal_id"]}


def evidence(
    m: dict, cur: dict | None, goal: dict | None, round_id: str | None, look: dict | None = None
) -> dict[str, Any]:
    """The comparison that justifies the promotion (RFC-027 D3), as `pair-test` answers it: the promoted run's arm
    against the current version's, on the goal's primary measure (else the run's), with the goal's cluster and
    reducer, pooled as pair-test pools them; with a round, as `pair-test --round` reads it. Frozen: never recomputed."""
    if cur is None:
        return {"compared_to": None}
    out: dict[str, Any] = {"compared_to": cur["version"]}
    if round_id:
        out["round"] = round_id
    a, b = m["system_id"], _config_of(cur["promoted_from"])
    prim = ((goal or {}).get("success_criteria") or {}).get("primary") or {}
    measure = prim.get("measure") or m.get("primary_metric")
    out["measure"] = measure
    if b is None:
        out |= {"verdict": None, "not_comparable": ["the current version's run is gone"]}
        return out
    if a == b:
        out |= {"verdict": None, "not_comparable": ["the same arm (another run of it)"]}
        return out
    inputs: dict[str, Any] = {"a": a, "b": b}
    if measure:
        inputs["metric"] = measure
    _goal_pair_inputs(inputs, m, goal, prim, round_id)
    if not inputs.get("round"):
        # Against the reference the promoted score is against (ADR-0031): the two arms read through their scores
        # against it, whatever label holds them.
        inputs["reference"] = str(((m.get("fingerprint") or {}).get("data") or {}).get("reference_id") or "")
    if look is not None:  # a look at a test set (RFC-029): one-sided at its level
        inputs["look_level"] = float(look["level"])
    from evaluation_harness import ops  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    try:
        v = ops.OPS["stats-pair"].call(dataset=m["dataset_id"], **inputs)
    except Problem as exc:
        why = (f"ERROR ({exc.kind}): {exc}".splitlines() or ["evh stats pair refused"])[-1]
        out |= {"verdict": None, "not_comparable": [why]}
        return out
    if look is not None:
        lv = v.get("look") or {}
        if not lv.get("can_reach") and not look.get("override"):
            die(
                f"{m['dataset_id']} is a test set: this promotion is look {look['number']}, tested one-sided at "
                f"{look['level']:.4%}, and these {v.get('n')} items reach p {lv.get('attainable_p')} at best: it could "
                "never be shown. Fresh items are the way out; --override-no-evidence (the person) promotes it labelled "
                "inconclusive",
                "not-enough",
            )
        out["look"] = {k: x for k, x in look.items() if k not in ("reused", "override")}
        out["look"]["verdict"] = lv.get("verdict") if lv.get("can_reach") else "INCONCLUSIVE"
        out["look"]["p_one_sided"] = lv.get("p_one_sided")
        out["look"]["attainable_p"] = lv.get("attainable_p")
    out |= {
        "n": v.get("n"),
        "items_sha256": v.get("items_sha256"),
        "verdict": {
            "outcome": v.get("verdict"),
            "delta": v.get("delta"),
            "p": v.get("p"),
            "method": v.get("method"),
            "direction": v.get("direction"),
        },
        "computed_with": {
            "harness": _version(),
            "runs_a": v.get("run_ids_a"),
            "runs_b": v.get("run_ids_b"),
            "reduce": v.get("reduce"),
            "cluster": v.get("cluster"),
            "permutations": v.get("permutations"),
            "seed": v.get("seed"),
        },
    }
    return out


def _version() -> str:
    from evaluation_harness._version import __version__  # noqa: PLC0415

    return __version__


#: How a reason that a limit could not be read begins: refused as an arm out on one is (never read as within).
UNREAD = "its limits could not be read: "


def guard_reasons(
    m: dict, goal_id: str, goal_doc: dict, round_id: str | None, reference: str | None = None
) -> list[str]:
    """Why the goal's axis limits rule the run's arm out, [] when it is within every one: `axes.decide`'s `guards`, as the
    goal's decision makes it. Inside a round it is the round's evidence (`limit: baseline` is the round's baseline);
    outside, the goal page's group the arm is in (the promoted baseline)."""
    from evaluation_harness import axes  # noqa: PLC0415

    if not axes.limited(goal_doc):
        return []
    if round_id:
        from evaluation_harness import _rounds  # noqa: PLC0415
        from evaluation_harness.model import rounds as model_rounds  # noqa: PLC0415

        rnd = _rounds.find(goal_id, round_id)
        held = next((a for a in model_rounds.arms(rnd or {}) if m["run_id"] in (a.get("runs") or [])), None)
        if rnd is None or held is None:
            return []
        return (model_rounds.evidence(goal_id, rnd).get("out") or {}).get(model_rounds.arm_id(rnd, held), [])
    from evaluation_harness.catalog_adapter import load_catalog_adapter  # noqa: PLC0415
    from evaluation_harness.model import goal_views  # noqa: PLC0415

    # Not found is never "within every limit": a guard that cannot be read refuses, as one that is out does (a beta's
    # run out on false_alarm was promoted because the page read its arm through a re-score, 0.9.0).
    mine = _baselines.score_of(m["run_id"], reference)
    if mine is None:
        return [f"{UNREAD}{m['run_id']} has no score on {m['dataset_id']}"]
    arm, ds = model_runs.arm_of(mine, m), m["dataset_id"]
    A = load_catalog_adapter(None)
    by_ds = goal_views.by_dataset(A, {ds})
    # The page reads an arm every run of which was re-scored through its re-score (goal_views._mark_superseded).
    read = (
        next((a.get("superseded_by") for a in (by_ds.get(ds) or {}).get("arms", []) if a["arm"] == arm), None)
        or arm
    )
    for grp in goal_views.dataset_groups(A, by_ds, ds, goal_doc):
        if any(r["arm"] == read for r in grp["rows"]):
            return grp["dec"]["guards"].get(read, [])
    return [f"{UNREAD}goal {goal_id}'s page has no row for {read} on {ds}"]


def _checked_build(m: dict, run: str, allow_unknown_build: bool, allow_dirty: bool) -> dict[str, Any]:
    """The run's build once it is attributable; refuse an unknown ref, an unreadable tree, a dirty one."""
    build = m.get("build") or {}
    if build.get("ref", "unknown") == "unknown" and not allow_unknown_build:
        die(
            "REFUSED — this run does not identify its build.\n"
            "  A baseline whose build is unknown cannot be attributed to any code.\n"
            "  Declare it and re-run:  EVAL_BUILD_REF=<version|digest|sha> "
            + how("evh run create ...", "make run-create ...")
            + "\n"
            "  (--allow-unknown-build overrides, but then the baseline names no system.)",
            "not-configured",
        )
    # No ref at all (not a git project) was refused above, and --allow-unknown-build already says so: one flag, not two.
    if _common.tree_state(build) is None and build.get("ref", "unknown") != "unknown" and not allow_dirty:
        die(
            f"REFUSED — git could not say whether the tree run {run} came from was clean.\n"
            f"  build.ref={build.get('ref', '?')[:12]} is not proven to describe what actually ran.\n"
            "  Re-run where git works and promote that — or --allow-dirty and say why in --reason.",
            "not-allowed",
        )
    if build.get("dirty") and not allow_dirty:
        # RFC-044 H, ADR-0038: only a changed file the run READ makes its ref untrue. A run that records nothing of what
        # it read (one made before 0.9.0, or one the audit hook could not observe) is refused as every dirty run was.
        if not _reads.allows(build):
            die(
                f"REFUSED — run {run} was produced by a DIRTY tree ({_reads.says(build)}).\n"
                f"  build.ref={build.get('ref', '?')[:12]} does not describe what actually ran.\n"
                "  Commit, re-run, and promote that — or --allow-dirty and say why in --reason.",
                "not-allowed",
            )
        _events.say(f"  run {run}: {_reads.says(build)}; promoted without --allow-dirty")
    return build


def _checked_reason(reason: str) -> None:
    """Refuse a --reason that is not a sentence."""
    if len(reason.split()) < 3:
        die(
            "REFUSED — --reason must be a sentence, not a word. It is the answer to "
            '"why is this the baseline?" in six months.',
            "bad-argument",
        )


def _checked_run(run: str, reference: str | None) -> dict:
    """The run's score against the reference; refuse a run that has none."""
    m = run_record(run, reference)
    if m is None and reference is not None and run_record(run) is not None:
        scored = sorted(
            model_runs.meta(sd).get("reference") or "(none)" for sd in model_runs.scores_of(RUNS / run)
        )
        die(
            f"{run} has no score against {reference or '(no reference)'}: it is scored against "
            f"{', '.join(scored)}",
            "not-found",
        )
    if m is None:
        die(f"no scored run {run!r} (looked for {RUNS / run})", "not-found")
    return m


def _goal_of(m: dict, goal: str | None, no_goal: bool) -> tuple[str | None, dict | None]:
    """The goal the baseline is for and its record, (None, None) without one; warn when its measure is not scored."""
    if goal and no_goal:
        die("--goal and --no-goal: one or the other", "bad-argument")
    goal_id = None if no_goal else (goal or m.get("goal"))
    goal_doc = None
    if goal_id:
        goal_doc = load_goals().get(goal_id)
        if goal_doc is None:
            die(f"no goal {goal_id!r} (data/goals/)", "not-found")
        if m["dataset_id"] not in {d.get("dataset_id") for d in goal_doc.get("datasets") or []}:
            die(
                f"goal {goal_id} does not name dataset {m['dataset_id']}: --goal another, or --no-goal",
                "mismatch",
            )

    if goal_doc is not None:
        measure = ((goal_doc.get("success_criteria") or {}).get("primary") or {}).get("measure")
        if measure and measure not in m["scores"]:
            _events.say(
                f"  WARNING: goal {goal_id}'s primary measure {measure!r} is none of the scores of {m['run_id']} "
                f"({', '.join(k for k in m['scores'] if not k.startswith(BOOKKEEPING_PREFIXES))}): this baseline "
                "answers nothing on it"
            )
    return goal_id, goal_doc


def _round_arm(m: dict, goal_id: str | None, round_: str | None) -> dict:
    """What the baseline records of the round: it, and the arm that holds the run; {} outside one."""
    in_round: dict = {}
    if round_ and goal_id:
        from evaluation_harness import _rounds  # noqa: PLC0415
        from evaluation_harness.model import rounds as model_rounds  # noqa: PLC0415

        rnd = _rounds.find(goal_id, round_)
        held = next((a for a in model_rounds.arms(rnd or {}) if m["run_id"] in (a.get("runs") or [])), None)
        in_round = {"round": round_, **({"arm": held["system"]} if held else {})}
    return in_round


def _checked_limits(
    m: dict,
    goal_id: str | None,
    goal_doc: dict | None,
    *,
    round_: str | None,
    in_round: dict,
    reference: str | None,
    override_guard: bool,
) -> list[str]:
    """The limits the arm is out on, refused unless --override-guard."""
    # The goal's axis limits, as the goal's decision reads them (RFC-042 B1): an arm out on one is not promoted unless
    # the person says so, and the baseline then records what was overridden beside the promotion's own reason. A run that
    # is none of the round's arms has no round evidence: it is read as the goal page reads it, never let through unread.
    read_in = round_ if in_round.get("arm") else None
    if round_ and goal_doc is not None and not read_in:
        _events.say(
            f"  {m['run_id']} is none of round {round_}'s arms: its limits are read as the goal page reads them"
        )
    out_on = guard_reasons(m, str(goal_id), goal_doc, read_in, reference) if goal_doc is not None else []
    if out_on and not override_guard:
        unread = all(r.startswith(UNREAD) for r in out_on)
        die(
            f"REFUSED — {m['system_id']}: "
            + ("goal {g}'s limits could not be read" if unread else "it is out on goal {g}'s limits").format(
                g=goal_id
            )
            + (f" in round {read_in}" if read_in else "")
            + (f" ({m['run_id']} is none of round {round_}'s arms)" if round_ and not read_in else "")
            + f": {'; '.join(r.removeprefix(UNREAD) for r in out_on)}.\n"
            + (
                "  A limit that cannot be read is not passed; --override-guard promotes it anyway, and the baseline "
                "records that."
                if unread
                else "  The goal's decision rules it out; --override-guard promotes it anyway, and the baseline records that."
            ),
            "not-allowed",
        )
    if out_on:
        _events.say(
            f"  --override-guard: {m['system_id']} is out on the goal's limits ({'; '.join(out_on)}); recorded"
        )
    return out_on


def _write_version(
    goal_id: str | None,
    goal_doc: dict | None,
    m: dict,
    *,
    promoted_ref: str,
    make: Callable[[dict | None, int], dict],
    look_ctx: dict,
    confirm_extra_look: bool,
    override_no_evidence: bool,
) -> dict:
    """Write the next baseline version, as a numbered look when it is one at a test set."""
    # A promotion on a test set compared with its current version is a look (RFC-029): numbered under the set's
    # lock while the version is written, tested one-sided at the look's level; one question is one look.
    from evaluation_harness import _looks  # noqa: PLC0415

    cur = _baselines.current_for(goal_id, m["dataset_id"], promoted_ref)
    b_cfg = _config_of(cur["promoted_from"]) if cur else None
    if cur and b_cfg and b_cfg != m["system_id"] and _looks.is_test_set(m["dataset_id"]):
        prim = ((goal_doc or {}).get("success_criteria") or {}).get("primary") or {}
        measure = prim.get("measure") or m.get("primary_metric")
        k = _looks.key(m["dataset_id"], m["system_id"], b_cfg, measure, "superiority")
        with _looks.taking(m["dataset_id"], k, consent=confirm_extra_look) as look:
            look_ctx["look"] = {**look, "override": override_no_evidence}
            _events.say(
                f"  look {look['number']} at test set {m['dataset_id']}, one-sided at {look['level']:.4%}"
                + (" (the same question as before: its look reused)" if look["reused"] else "")
            )
            doc = _baselines.write_next(goal_id, m["dataset_id"], make)
    else:
        doc = _baselines.write_next(goal_id, m["dataset_id"], make)
    return doc


def body(
    *,
    run: str,
    reason: str,
    goal: str | None,
    no_goal: bool,
    round_: str | None,
    allow_dirty: bool,
    confirm_extra_look: bool,
    override_no_evidence: bool,
    allow_unknown_build: bool,
    unfaithful: bool,
    override_guard: bool,
    reference: str | None,
) -> dict[str, Any]:
    """Promote a run to baseline status: the written version and its evidence as a typed result. A refusal is `die`."""
    if not reason.strip():
        die('a reason is required: --reason "..."', "bad-argument")
    from evaluation_harness._actor import persons_own, require_named  # noqa: PLC0415

    who = require_named("evh run promote")
    if override_no_evidence:
        persons_own("--override-no-evidence")

    m = _checked_run(run, reference)
    # The reference the promoted score is against: a line holds one baseline per reference (ADR-0031).
    promoted = _baselines.score_of(run, reference)
    promoted_ref = str((model_runs.meta(promoted) if promoted else {}).get("reference") or "")
    if model_datasets.selection_only(m["dataset_id"]):
        die(
            f"REFUSED — {m['dataset_id']} is for selection only: a run on it chooses a checkpoint, a prompt or a "
            "setting and is never a baseline.\n"
            f"  Promote a run on the evidence dataset it was chosen for, or take the mark off: evh dataset set "
            f"{m['dataset_id']} --use evidence (not for the validation side of a split).",
            "not-allowed",
        )
    from evaluation_harness import _faith  # noqa: PLC0415

    faith = _faith.allow_scoring(m, "promoting", unfaithful)

    build = _checked_build(m, run, allow_unknown_build, allow_dirty)
    _checked_reason(reason)

    # AN ARM RUN WITH --repeat: the catalog, the inspector and every test read the mean of its
    # repeats, while a baseline is promoted from one run. Record which runs the arm has and their
    # mean beside the run's own scores (V6 keeps comparing `scores` with the run), and say so.
    repeats = _repeats(m)
    goal_id, goal_doc = _goal_of(m, goal, no_goal)
    look_ctx: dict = {}
    in_round = _round_arm(m, goal_id, round_)

    out_on = _checked_limits(
        m,
        goal_id,
        goal_doc,
        round_=round_,
        in_round=in_round,
        reference=reference,
        override_guard=override_guard,
    )

    def make(_line: dict | None, _n: int) -> dict:
        # Against the current baseline on the same reference: another reference's is another line of evidence.
        cur = _baselines.current_for(goal_id, m["dataset_id"], promoted_ref)
        ev = evidence(m, cur, goal_doc, round_, look_ctx.get("look"))
        doc = {
            "dataset_id": m["dataset_id"],
            "goal": goal_id,
            "promoted_from": m["run_id"],
            "reference": promoted_ref,
            **in_round,
            "promoted_at": now(),
            "actor": who,
            "reason": reason,
            "replaces": cur["version"] if cur else None,
            "evidence": ev,
            "scores": m["scores"],
            "build": build,
            # Carried from the run: what the number means. A baseline is compared against, and
            # a silver baseline beside a gold run, or one scored by another adapter, is not the
            # same number.
            **{k: v for k, v in carried(m).items() if k != "goal"},
            **({"repeats": repeats} if repeats else {}),
            **({"faithfulness": faith} if faith is not None else {}),
            **({"guard_override": {"out": out_on}} if out_on else {}),
        }
        return doc

    doc = _write_version(
        goal_id,
        goal_doc,
        m,
        promoted_ref=promoted_ref,
        make=make,
        look_ctx=look_ctx,
        confirm_extra_look=confirm_extra_look,
        override_no_evidence=override_no_evidence,
    )
    line = f"{goal_id or 'the dataset'}'s baseline on {m['dataset_id']}" + (
        f", against {promoted_ref}" if promoted_ref else ""
    )
    out = _baselines.folder(goal_id, m["dataset_id"]) / f"{doc['version']}.json"
    # The scores it reads by, not the bookkeeping (`resumed`, `self_family_*`): the baseline file
    # keeps every key, as its run has them (V6 compares the two).
    shown = {k: v for k, v in m["scores"].items() if not k.startswith(BOOKKEEPING_PREFIXES)}
    return {
        "goal": goal_id,
        "dataset_id": m["dataset_id"],
        "version": doc["version"],
        "path": str(out),
        "evidence": doc["evidence"],
        "line": line,
        "shown": shown,
        "repeats": repeats,
        "system_id": m["system_id"],
    }


def repeats_lines(shown: dict[str, Any], repeats: dict[str, Any]) -> list[str]:
    """A score a line: this run's, then the mean of its repeats, both as `evh baseline list` prints a score."""
    from evaluation_harness.ops.records import _num  # noqa: PLC0415

    w0 = max([len(k) for k in shown] + [6])
    return [
        f"    {k:{w0}} {_num(shown[k])}   (mean of {len(repeats['runs'])}: {_num(repeats['mean_scores'][k])})"
        for k in sorted(shown)
        if k in repeats["mean_scores"]
    ]


def say_promote(result: dict[str, Any]) -> str:
    """The promotion said as the command line says it: the version written, its comparison, then the scores it reads by."""
    lines = [f"{result['path']}  version {result['version']} of {result['line']}"]
    ev = result["evidence"]
    if ev.get("compared_to") is not None:
        vd = ev.get("verdict")
        lines.append(
            f"  against version {ev['compared_to']}: "
            + (
                f"{vd['outcome']}, delta {vd['delta']:+.4f}, p {vd['p']:.4g} on {ev.get('measure')} (n={ev.get('n')})"
                if vd
                else "no test (" + "; ".join(ev.get("not_comparable") or []) + ")"
            )
        )
    shown, repeats = result["shown"], result["repeats"]
    if repeats:
        lines.append(
            f"  NOTE: {result['system_id']} has {len(repeats['runs'])} repeats; the catalog, the inspector and the tests"
            f" read their mean.\n        The baseline records this run's own scores and, under `repeats`, the mean:"
        )
        lines.append("\n".join(repeats_lines(shown, repeats)))
    else:
        from evaluation_harness.ops.records import _num  # noqa: PLC0415

        w = max([len(k) for k in shown] + [6])
        lines.extend(f"    {k:{w}} {_num(v)}" for k, v in sorted(shown.items()))
    return "\n".join(lines)
