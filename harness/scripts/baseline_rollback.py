"""Roll a baseline back to an earlier version, as a new version (RFC-027 D2).

    evh baseline rollback --goal triage_orrery --dataset orrery_v1 --to 2 --reason "v3's arm leaks the gold" --by ana

Writes the next version restoring version N: its run and what it carried, `restores: N`, and its own evidence (N's arm
against what is current now). Nothing is deleted or edited: the version rolled back from stays in the history. A
decision, so it needs a named actor.
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _baselines
from evaluation_harness._common import die, load_goals, now


def body(
    *,
    goal: str | None,
    no_goal: bool,
    dataset: str,
    to: int,
    reason: str,
) -> dict[str, Any]:
    """Roll a baseline back."""
    from evaluation_harness._actor import require_named  # noqa: PLC0415

    if bool(goal) == bool(no_goal):
        die("name the baseline: --goal G, or --no-goal for the dataset's own", "bad-argument")
    if len(reason.split()) < 3:
        die("--reason must be a sentence: why roll back?", "bad-argument")
    who = require_named("evh baseline rollback")
    goal_id = None if no_goal else goal
    vs = _baselines.versions(goal_id, dataset)
    line = f"{goal_id or 'the dataset'}'s baseline on {dataset}"
    if not vs:
        die(f"{line}: no versions", "not-found")
    target = next((v for v in vs if v["version"] == to), None)
    if target is None:
        die(
            f"{line}: no version {to} (it has {', '.join(str(v['version']) for v in vs)})",
            "not-found",
        )
    # A line holds one baseline per reference (ADR-0031): the version is restored against its own.
    reference = _baselines.reference_of(target)
    if target["version"] == (_baselines.current_for(goal_id, dataset, reference) or {}).get("version"):
        die(f"{line}: version {to} is the current one", "not-allowed")
    from evaluation_harness.promote_baseline import evidence, run_record  # noqa: PLC0415

    m = run_record(str(target.get("promoted_from")), target.get("reference"))
    if m is None:
        die(
            f"version {to}'s run {target.get('promoted_from')} is gone: nothing to restore",
            "not-found",
        )
    goal_cfg = load_goals().get(goal_id) if goal_id else None

    def make(_line: dict | None, _n: int) -> dict:
        cur = _baselines.current_for(goal_id, dataset, reference)
        keep = {
            k: target[k]
            for k in target
            if k
            not in (
                "version",
                "promoted_at",
                "actor",
                "reason",
                "replaces",
                "restores",
                "evidence",
            )
        }
        return keep | {
            "reference": reference,
            "promoted_at": now(),
            "actor": who,
            "reason": reason,
            "replaces": cur["version"] if cur else None,
            "restores": to,
            "evidence": evidence(m, cur, goal_cfg, None),
        }

    doc = _baselines.write_next(goal_id, dataset, make)
    return {
        "goal": goal_id,
        "dataset": dataset,
        "version": doc["version"],
        "restores": to,
        "reference": reference,
        "path": str(_baselines.folder(goal_id, dataset) / f"{doc['version']}.json"),
        "line": line,
    }


def say_rollback(result: dict[str, Any]) -> str:
    """The version written, and the version it restores."""
    return f"{result['path']}  version {result['version']} of {result['line']}: restores version {result['restores']}"
