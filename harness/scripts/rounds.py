"""Eval rounds (ADR-0004), optional: open, retire, close, and the status with suggestions.

    evh round open G --dataset D [--from rN] [--hypothesis "..."] [--change "..."]...
                     [--keep cfg,...] [--retire cfg,... --reason "..."] [--budget-usd N] [--baseline cfg|run]
    evh round carry G rN --arm cfg [--from rM]
    evh round retire G rN --arm cfg --reason "..."
    evh round close G rN --conclusion "..." [--promote <run_id>]   (an operation: ops/rounds.py)
    evh round show G rN

A round is a record beside the goal, data/rounds/<goal>/<round>.yaml: what it sets out to learn,
what changed, its arms, the baseline it starts from, its conclusion. It stores its arms: each a system, the label it is
read under, the runs it is read through, how it entered (ran in the round, with `--round rN` on `evh run create`; or carried
in unchanged: --keep, round-carry) and its retirement. `evh round list` reads the evidence the way the inspector does and
suggests the next decision, each as the command that makes it; the commands are the only writers. A project that
never opens a round loses nothing.
"""

from __future__ import annotations

import sys
from typing import Any

from evaluation_harness import _common, _events, _rounds, _store
from evaluation_harness._actor import actor, require_named
from evaluation_harness._common import die, load_goals, now
from evaluation_harness.model import guards as model_guards
from evaluation_harness.model import rounds as model_rounds
from evaluation_harness.model import runs as model_runs
from evaluation_harness.model.rounds import (  # noqa: F401  (rounds' evidence lives in the model)
    _against,
    _arm,
    _best,
    _dirs,
    _promote_hold,
    _silver_authors,
    evidence,
)


def _goal(goal: str) -> dict:
    goals = load_goals()
    if goal not in goals:
        die(
            f"no goal {goal!r}: one of {', '.join(sorted(goals)) or '(none: add data/goals/<id>.yaml)'}",
            "not-found",
        )
    return goals[goal]


def _round(goal: str, rid: str) -> dict:
    rnd = _rounds.find(goal, rid)
    if rnd is None:
        have = ", ".join(r["round_id"] for r in _rounds.load_rounds(goal)) or "none"
        die(f"no round {rid!r} for goal {goal!r} (it has: {have})", "not-found")
    return rnd


def _ids(spec: str | None) -> list[str]:
    return [t.strip() for t in (spec or "").split(",") if t.strip()]


def _carried_in(
    *, goal: str, dataset: str, from_: str | None, keep: str | None, adopt: bool, rs
) -> tuple[list[str], dict | None]:
    """The systems the new round carries in, and the round they come from: `--adopt` reads the goal's measured
    runs on the dataset, `--keep all` takes the arms of the round `--from` names, and any other list names them
    itself; a missing goal, dataset or round ends the command."""
    _goal(goal)
    if not _store.is_file(_common.DATASETS / f"{dataset}.json"):
        die(f"no dataset {dataset!r} (evh dataset create first)", "not-found")
    if from_:
        _round(goal, from_)
    carried = _ids(keep)
    from_rnd = _round(goal, from_) if from_ else None
    if adopt:
        if from_ or _rounds.load_rounds(goal):
            die(
                f"--adopt records a goal's first round; {goal} has rounds already (use --from)",
                "bad-argument",
            )
        carried = sorted({m["system_id"] for _d, m in rs.measured_runs(dataset) if m.get("goal") == goal})
        if not carried:
            die(f"--adopt: no run on {dataset} names goal {goal}", "not-found")
    elif carried == ["all"]:
        if from_rnd is None:
            die("--keep all needs --from: the round whose arms are carried", "bad-argument")
        carried = _rounds.arms_of(from_rnd)
    return carried, from_rnd


def open_body(
    *,
    goal: str,
    dataset: str,
    from_: str | None,
    hypothesis: str,
    change: list[Any],
    keep: str | None,
    adopt: bool,
    scoring: str,
    retire: str | None,
    reason: str,
    budget_usd: float | None,
    reference: str | None,
    baseline: str | None,
) -> dict[str, Any]:
    """evh round open: start a round of a goal, optionally continuing one; the opened round as a typed result."""
    from evaluation_harness import rescore as rs  # noqa: PLC0415

    carried, from_rnd = _carried_in(goal=goal, dataset=dataset, from_=from_, keep=keep, adopt=adopt, rs=rs)
    if scoring and len(scoring.split()) < 3:
        die("--scoring needs a sentence: what changed in the scoring, and why?", "bad-argument")
    # A study's round (RFC-029) opens and closes with its study: it holds no other round back.
    open_ones = [
        r["round_id"] for r in _rounds.load_rounds(goal) if r.get("status") == "open" and not r.get("study")
    ]
    if open_ones:
        die(
            f'round {open_ones[0]} of {goal} is still open: close it first (evh round close {goal} {open_ones[0]} --conclusion "...")',
            "not-allowed",
        )
    if retire and len(reason.split()) < 3:
        die("--retire needs --reason, a sentence: why are these arms dropped?", "bad-argument")
    from evaluation_harness import _baselines  # noqa: PLC0415

    # The goal's own baseline on the dataset (RFC-027): one per reference (ADR-0031), --reference names which.
    per_ref = _baselines.current_per_reference(goal, dataset)
    if reference is not None:
        cur = next((b for b in per_ref if b["reference"] == reference), None)
        if cur is None:
            die(
                f"--reference {reference or '(none)'}: {goal} has no baseline on {dataset} against it"
                + (
                    f" (it has one against {', '.join(b['reference'] or '(none)' for b in per_ref)})"
                    if per_ref
                    else ""
                ),
                "not-found",
            )
    else:
        cur = _baselines.current(goal, dataset)
        if cur is not None and len(per_ref) > 1 and not baseline:
            _events.say(
                f"  note: {goal} has a baseline on {dataset} against each of "
                f"{', '.join(b['reference'] or '(none)' for b in per_ref)}; the round starts from the latest promoted "
                f"({cur['promoted_from']}): --reference names another"
            )
    start = cur.get("promoted_from") if cur else None
    if baseline:
        # Fleet feedback 22: a round opened with --keep carried its baseline arm in but recorded no baseline, and
        # `pair-test --round` then refused ("records no other baseline run").
        runs = rs.measured_runs(dataset)
        named = [m["run_id"] for _d, m in runs if m["run_id"] == baseline] or sorted(
            m["run_id"] for _d, m in runs if m.get("system_id") == baseline
        )
        if not named:
            die(
                f"--baseline {baseline}: no measured run of that system or with that run id on {dataset}",
                "not-found",
            )
        start = named[-1]
    rid = _rounds.next_id(goal)
    doc: dict[str, Any] = {
        "round_id": rid,
        "goal": goal,
        "dataset_id": dataset,
        "from": from_,
        "hypothesis": hypothesis,
        "changes": change,
        "baseline": start,
        **({"reference": reference} if reference is not None else {}),
        "budget_usd": budget_usd,
        "harness": _rounds.harness_now(),
        "arms": [],
        "status": "open",
        "opened_at": now(),
        "actor": actor(),
    }
    dropped = _ids(retire)
    _carry_in(doc, list(dict.fromkeys([*carried, *dropped])), from_rnd, reference or None)
    for c in dropped:
        model_rounds.retire(doc, c, reason, actor())
    if scoring:
        _adopt_scoring(doc, scoring, rs)
    p = _rounds.save(doc)
    return {
        "round_id": rid,
        "goal": goal,
        "dataset_id": dataset,
        "path": str(p.relative_to(_common.ROOT) if p.is_relative_to(_common.ROOT) else p),
        "starts_from": start,
        "harness": doc["harness"],
        "carried": carried,
        "dropped": dropped,
        "reason": reason,
    }


def say_open(result: dict[str, Any]) -> str:
    """What `evh round open` prints: the round opened, what it starts from, and how a new system joins it."""
    rid, goal, dataset = result["round_id"], result["goal"], result["dataset_id"]
    start = result["starts_from"]
    lines = [f"{result['path']}: round {rid} of {goal}, open"]
    lines.append(
        f"  It starts from {start}."
        if start
        else "  It starts from no baseline run (none promoted; --baseline names one)."
    )
    h = result["harness"]
    lines.append(
        f"  On harness {h['version']}"
        + (f" at {h['commit']}" if h.get("commit") and not h.get("installed") else "")
        + f" (code {str(h['code_sha256'])[:12]}, a hash of the harness code that can change a measurement, not your"
        " project's commit): a run of the round on other harness code is named in evh round evidence."
    )
    if result["carried"]:
        lines.append(
            f"  Carried in as they are, their runs already count: {', '.join(result['carried'])} "
            "(they need not run again)."
        )
    if result["dropped"]:
        lines.append(f"  Dropped here: {', '.join(result['dropped'])} ({result['reason']})")
    lines.append(
        f"  A NEW system joins it by running in it: evh run create --system <id> --dataset {dataset} "
        f"--goal {goal} --round {rid}; then: evh round evidence {goal} {rid}"
    )
    lines.append("  Commit the round file before the runs: an uncommitted file makes them dirty.")
    return "\n".join(lines)


def _carry_in(doc: dict, systems: list[str], frm: dict | None, reference: str | None = None) -> None:
    """The systems carried into the round unchanged: an arm of the round they come from keeps its label and its runs
    there, when that round ran on the same dataset; any other system is read through its plain runs on the dataset
    (an earlier round's runs on another dataset are never read in this one), or with `reference` (round-open
    --reference) through its runs' scores against it, under the label those are read in (ADR-0031)."""
    from evaluation_harness._runs import runs_on  # noqa: PLC0415
    from evaluation_harness.model import runs as model_runs  # noqa: PLC0415

    same = frm is not None and frm.get("dataset_id") == doc["dataset_id"]
    for c in systems:
        src = model_rounds.find_arm(frm, c) if frm and same else None
        if frm is not None and src is not None:
            model_rounds.carry(
                doc, c, src.get("label") or "", list(src.get("runs") or []), frm["round_id"], actor()
            )
            continue
        if reference:
            by_label: dict[str, list[str]] = {}
            for d, m in runs_on(doc["dataset_id"], label=None, system_id=c):
                if (model_runs.meta(d).get("reference") or "") == reference:
                    by_label.setdefault(model_runs.label(d, m), []).append(m["run_id"])
            if not by_label:
                die(
                    f"{c!r}: no run of it on {doc['dataset_id']} scored against {reference} to carry in",
                    "not-found",
                )
            label = max(by_label, key=lambda k: (len(by_label[k]), k))
            model_rounds.carry(doc, c, label, sorted(set(by_label[label])), None, actor())
            continue
        runs = sorted(m["run_id"] for _d, m in runs_on(doc["dataset_id"], label="", system_id=c))
        if not runs:
            die(f"{c!r}: no run of it on {doc['dataset_id']} to carry in", "not-found")
        model_rounds.carry(doc, c, "", runs, None, actor())


def _adopt_scoring(doc: dict, why: str, rs) -> None:
    """The round is judged by the scorer in this tree (RFC-022): every carried arm whose runs another scorer judged
    is re-scored first ($0), so the round compares like with like; each one's deciding measure before and after is
    printed, and the round records the scorer and the change."""
    goal = _goal(doc["goal"])
    measure = ((goal.get("success_criteria") or {}).get("primary") or {}).get("measure", "")
    runs = rs.measured_runs(doc["dataset_id"], set(_rounds.arms_of(doc)))
    adapters: dict = {}
    todo: list = []
    now_by: dict[str, int] = {}
    for d, m in runs:
        cur = rs.current_scorer(m, adapters)
        was, read_from = rs.latest_scoring(d, m)
        now_by[cur] = now_by.get(cur, 0) + 1
        if cur and cur != was:
            todo.append((d, m, read_from))
    todo.sort(
        key=lambda t: (t[1]["run_id"], t[0].name)
    )  # rescore_runs returns in this order; zip below pairs them
    scorer = max(now_by, key=lambda k: now_by[k]) if now_by else ""
    doc["scorer"] = scorer
    doc["changes"] = [*doc.get("changes", []), f"scoring: {why}"]
    _events.say(
        f"  scoring: judged by {scorer or '(no adapter found)'}; {len(todo)} of {len(runs)} carried run(s) re-scored"
    )
    done = rs.rescore_runs([(d, m) for d, m, _r in todo], quiet=True)
    for (_d, m, read_from), (_new_dir, new) in zip(todo, done):
        old = (model_runs.record(read_from) if read_from else None) or m
        before = (old.get("scores") or {}).get(measure)
        after = (new.get("scores") or {}).get(measure)
        fmt = lambda v: "—" if v is None else f"{v:.4g}"  # noqa: E731
        _events.say(f"    {m['system_id']:52} {measure} {fmt(before)} -> {fmt(after)}  ({m['run_id']})")
    written = sorted({str(model_runs.meta(x).get("label") or "") for x, _ in done})
    _rounds.read_under_rescore(doc, done)
    doc["scoring"] = [{"at": now(), "scorer": scorer, "why": why, "written": written, "runs": len(done)}]


def carry_body(*, goal: str, round_: str, arm: str, from_: str | None) -> dict[str, Any]:
    """evh round carry: bring an arm of an earlier round (or a system already measured on the dataset) into the open
    round, unchanged; what was carried in as a typed result. Under the goal's lock, as a run joins the round: a run that
    finished between this command's read and its save was dropped from the round."""
    with _rounds.goal_lock(goal):
        return _carry(goal=goal, round_=round_, arm=arm, from_=from_)


def _carry(*, goal: str, round_: str, arm: str, from_: str | None) -> dict[str, Any]:
    """carry_body's work, the goal's lock held."""
    rnd = _round(goal, round_)
    if rnd.get("status") == "closed":
        die(f"round {round_} is closed", "not-allowed")
    who = require_named("evh round carry")
    if arm in {a["system"] for a in model_rounds.in_play(rnd)}:
        die(f"{arm!r} is in play in {round_} already", "not-allowed")
    earlier = [
        r for r in _rounds.load_rounds(goal) if _rounds._num(r["round_id"]) < _rounds._num(rnd["round_id"])
    ]
    if from_:
        src = _round(goal, from_)
        if src not in earlier:
            die(f"--from {from_}: not an earlier round than {round_}", "bad-argument")
        frm = [src]
    else:
        frm = sorted(earlier, key=lambda r: -_rounds._num(r["round_id"]))
    found = next(
        (
            (r, a)
            for r in frm
            if r["dataset_id"] == rnd["dataset_id"] and (a := model_rounds.find_arm(r, arm))
        ),
        None,
    )
    if found is not None:
        src, found_arm = found
        model_rounds.carry(
            rnd, arm, found_arm.get("label") or "", list(found_arm.get("runs") or []), src["round_id"], who
        )
        _rounds.save(rnd)
        return {
            "arm": arm,
            "round_id": round_,
            "how": "earlier-round",
            "from_round": src["round_id"],
            "runs": list(found_arm.get("runs") or []),
            "dataset_id": rnd["dataset_id"],
            "reference": rnd.get("reference"),
        }
    # A system measured outside the rounds on this dataset (or in a round on another one) is read through its plain
    # runs here, as round-open --keep reads it: the Workbench offers a measured system to carry in, never to run again.
    # A round that reads a reference (round-open --reference) reads it through its scores against that (ADR-0031).
    if rnd.get("reference"):
        _carry_in(rnd, [arm], None, rnd["reference"])
        _rounds.save(rnd)
        return {
            "arm": arm,
            "round_id": round_,
            "how": "reference",
            "from_round": None,
            "runs": [],
            "dataset_id": rnd["dataset_id"],
            "reference": rnd["reference"],
        }
    from evaluation_harness._runs import runs_on  # noqa: PLC0415

    ds = rnd["dataset_id"]
    runs = sorted(m["run_id"] for _d, m in runs_on(ds, label="", system_id=arm))
    if not runs:
        where = from_ or "an earlier round"
        have = ", ".join(sorted({a["system"] for r in frm for a in model_rounds.arms(r)})) or "no arms"
        die(
            f"{where} of {goal} has no arm {arm!r} on {ds} (it has: {have}), and {arm} has no run on "
            f"{ds} to carry in",
            "not-found",
        )
    model_rounds.carry(rnd, arm, "", runs, None, who)
    _rounds.save(rnd)
    return {
        "arm": arm,
        "round_id": round_,
        "how": "plain-runs",
        "from_round": None,
        "runs": runs,
        "dataset_id": ds,
        "reference": rnd.get("reference"),
    }


def say_carry(result: dict[str, Any]) -> str:
    """What `evh round carry` prints: the arm carried in, and how its runs are read."""
    arm, round_ = result["arm"], result["round_id"]
    if result["how"] == "earlier-round":
        return (
            f"{arm} carried from {result['from_round']} into {round_}: {len(result['runs'])} run(s), "
            "unchanged"
        )
    if result["how"] == "reference":
        return (
            f"{arm} carried into {round_}: its runs on {result['dataset_id']} against {result['reference']}"
        )
    return (
        f"{arm} carried into {round_}: its {len(result['runs'])} run(s) on {result['dataset_id']}, unchanged"
    )


def retire_body(
    *,
    goal: str,
    round_: str,
    arm: str,
    label: str | None,
    reason: str,
) -> dict[str, Any]:
    """evh round retire: drop an arm from a round, with the reason; what was dropped as a typed result."""
    rnd = _round(goal, round_)
    if rnd.get("status") == "closed":
        die(f"round {round_} is closed", "not-allowed")
    if len(reason.split()) < 3:
        die("--reason must be a sentence: what did the tests show?", "bad-argument")
    require_named("evh round retire")
    gone = 0
    with _rounds.goal_lock(goal):
        rnd = _round(goal, round_)  # as it is now: a run may have joined it since
        while model_rounds.retire(rnd, arm, reason, actor(), label) is not None:
            gone += 1  # every arm of the system in play (or the one under --label)
        if gone:
            _rounds.save(rnd)
    if not gone:
        die(
            f"{arm!r}{'' if label is None else f' read under {label!r}'} is not in play in "
            f"{round_}: {', '.join(_rounds.arms_of(rnd)) or '(no arms yet)'}",
            "not-found",
        )
    if _is_baseline(goal, rnd["dataset_id"], arm):
        _events.say(
            f"  NOTE: {arm} stays {goal}'s baseline on {rnd['dataset_id']} until a round promotes another: it is "
            "retired from this round, not from the goal."
        )
    return {"arm": arm, "round_id": round_, "reason": reason, "gone": gone}


def _is_baseline(goal: str, dataset: str, system_id: str) -> bool:
    """Whether a run of the system is a current baseline of the goal on the dataset, against any reference."""
    from evaluation_harness import _baselines  # noqa: PLC0415
    from evaluation_harness.model import runs as model_runs  # noqa: PLC0415

    return any(
        (model_runs.run(v["promoted_from"]) or {}).get("system_id") == system_id
        for v in _baselines.current_per_reference(goal, dataset)
    )


def say_retire(result: dict[str, Any]) -> str:
    """What `evh round retire` prints."""
    return f"{result['arm']} retired from {result['round_id']}: {result['reason']}"


def close_body(
    goal: str,
    round_: str,
    conclusion: str,
    promote: str | None = None,
    confirm_extra_look: bool = False,
    override_no_evidence: bool = False,
    override_guard: bool = False,
) -> dict[str, Any]:
    """evh round close: record the round's conclusion, and promote the run it chose; the closed round as a typed
    result. A refusal is `die`."""
    rnd = _round(goal, round_)
    if rnd.get("status") == "closed":
        die(f"round {round_} is already closed", "not-allowed")
    if rnd.get("study"):
        die(
            f"round {round_} is study {rnd['study']}'s: it closes when the study ends (evh study stop "
            f"{goal}/{rnd['study']})",
            "not-allowed",
        )
    if len(conclusion.split()) < 3:
        die("--conclusion must be a sentence: what did the round show?", "bad-argument")
    who = require_named("evh round close")
    # What a guard on another dataset reads, kept for good: the promotion below is held to it, and a closed round reads it
    # and never the live arm (RFC-042 B4).
    read = model_rounds.evidence(goal, rnd).get("guards") if model_guards.dataset_axes(_goal(goal)) else None
    if promote:
        from evaluation_harness.model.entity import Problem  # noqa: PLC0415
        from evaluation_harness.ops import OPS  # noqa: PLC0415

        try:
            promoted_doc = OPS["run-promote"].run_job(
                {
                    "run": promote,
                    "reason": conclusion,
                    "goal": goal,
                    "round": round_,
                    "confirm_extra_look": confirm_extra_look,
                    "override_no_evidence": override_no_evidence,
                    "override_guard": override_guard,
                    # The round's reference (round-open --reference): the run's score against it is what is promoted.
                    "reference": rnd.get("reference"),
                }
            )
        except Problem as exc:  # the promotion's own refusal, said as it said it
            print(f"ERROR ({exc.kind}): {exc}", file=sys.stderr)
            die("the round stays open: promotion was refused (above)", "not-allowed")
        # The promotion's own report, as the child CLI used to print it (it is a call now, not a process).
        _events.say(OPS["run-promote"].say(promoted_doc))
    with _rounds.goal_lock(goal):
        rnd = _round(goal, round_)  # as it is now: a run may have joined it while the promotion was decided
        rnd["status"] = "closed"
        rnd["closed_at"] = now()
        if read:
            rnd["guards"] = read
        rnd["conclusion"] = {"text": conclusion, "promoted_run": promote, "actor": who}
        _rounds.save(rnd)
    return {"goal": goal, "round_id": round_, "promoted": promote}


def say_close(result: dict[str, Any]) -> str:
    """What `evh round close` prints."""
    promoted = result["promoted"]
    return f"round {result['round_id']} of {result['goal']} closed" + (
        f"; {promoted} promoted" if promoted else ""
    )
