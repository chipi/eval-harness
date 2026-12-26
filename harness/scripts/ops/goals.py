"""The goal's operations (RFC-032 step 1): list, show, status, history (reads); new, set (edits). Each is
`evh goal-<verb>` and a resource under /api/v1/goals."""

from __future__ import annotations

from typing import Any

from evaluation_harness.catalog_periods import PERIODS
from evaluation_harness.ops import shapes
from evaluation_harness.ops.registry import SAVED, Op

_GOAL = {"type": "string", "description": "the goal's id"}
_SET = {
    "type": "object",
    "description": "fields to set, by dotted key (success_criteria.primary.measure); the command takes KEY=VALUE",
    "additionalProperties": True,
}
_UNSET = {"type": "array", "items": {"type": "string"}, "description": "fields to remove, by dotted key"}
_PERIOD = {
    "type": "string",
    "enum": [k for k, *_ in PERIODS],
    "description": "add each goal's numbers in a period counted from today: "
    + ", ".join(f"{k} ({label})" for k, label, _ in PERIODS),
}
_STR = {"type": "string"}
_STR_OR_NULL = {"type": ["string", "null"]}
_MEASURE = shapes.record(
    "the goal's primary measure as its success criteria state it: its measure and direction",
    {"measure": _STR, "direction": _STR},
    null=True,
)
_ANSWER_BASELINE = {
    "type": ["object", "null"],
    "description": "the dataset's promoted baseline; null without one",
    "required": ["run", "promoted_at", "reason", "arm"],
    "properties": dict.fromkeys(("run", "promoted_at", "reason", "arm"), _STR_OR_NULL),
}
_DATASET_BASELINE = {
    "type": ["object", "null"],
    "description": "the promoted baseline the decision reads; null without one",
    "required": ["version", "run", "reason", "promoted_at", "tier", "reference", "arm"],
    "properties": {
        "version": {"type": ["integer", "null"]},
        **dict.fromkeys(("run", "reason", "promoted_at", "tier", "reference", "arm"), _STR_OR_NULL),
    },
}
_GOAL_LIST = {
    "type": "object",
    "required": ["goals"],
    "properties": {
        "goals": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "goal",
                    "title",
                    "status",
                    "measure",
                    "datasets",
                    "systems_filed",
                    "recommended",
                    "studies",
                ],
                "properties": {
                    "goal": _STR,
                    "title": _STR_OR_NULL,
                    "status": _STR_OR_NULL,
                    "measure": _MEASURE,
                    "datasets": {
                        "type": "array",
                        "items": _STR,
                        "description": "the datasets it is decided on",
                    },
                    "systems_filed": {"type": "integer", "description": "how many systems were filed for it"},
                    "recommended": {
                        "type": "array",
                        "description": "per dataset, the arm its decision recommends",
                        "items": {
                            "type": "object",
                            "required": ["dataset", "arm", "label", "vs_baseline"],
                            "properties": {
                                "dataset": _STR,
                                "arm": _STR,
                                "label": _STR_OR_NULL,
                                "vs_baseline": {"description": "its cost and speed against the baseline"},
                            },
                        },
                    },
                    "studies": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["trials", "confirms"],
                            "properties": {
                                "study": _STR_OR_NULL,
                                "status": _STR_OR_NULL,
                                "baseline": _STR_OR_NULL,
                                "spent_usd": {"type": ["number", "null"]},
                                "end": _STR_OR_NULL,
                                "trials": {"type": "integer"},
                                "confirms": {"type": "integer"},
                            },
                        },
                    },
                    "period": {
                        "description": "with a period: its runs and spend in it, against the one before"
                    },
                },
            },
        },
        "period": {
            "type": "object",
            "description": "with a period: its key, its line, and what happened in it, newest first",
            "required": ["key", "line", "happened"],
            "properties": {
                "key": _STR,
                "line": {},
                "happened": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["when", "goal", "what"],
                        "properties": {"when": _STR, "goal": _STR, "what": {}},
                    },
                },
            },
        },
    },
}
_GOAL_SHOW = {
    "type": "object",
    "required": ["goal", "record"],
    "properties": {"goal": _STR, "record": shapes.record("the goal as stored")},
}
_GOAL_STATUS = {
    "type": "object",
    "required": ["goal", "title", "measure", "datasets", "rounds", "running", "next"],
    "properties": {
        "goal": _STR,
        "title": _STR_OR_NULL,
        "measure": _MEASURE,
        "datasets": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "dataset",
                    "role",
                    "decides",
                    "made",
                    "materialized",
                    "references",
                    "runs",
                    "arms",
                    "baseline",
                ],
                "properties": {
                    "dataset": _STR_OR_NULL,
                    "role": _STR_OR_NULL,
                    "decides": {"type": "boolean", "description": "whether the goal is decided on it"},
                    "made": {"type": "boolean", "description": "its record exists"},
                    "materialized": {"type": "boolean", "description": "its items are fetched here"},
                    "references": {"type": "array", "items": _STR},
                    "runs": {"type": "integer"},
                    "arms": {"type": "integer"},
                    "baseline": {
                        "type": ["object", "null"],
                        "description": "the promoted baseline: its version and the run it came from",
                        "properties": {"version": {}, "run": _STR_OR_NULL},
                    },
                },
            },
        },
        "rounds": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["round", "status", "dataset", "question", "arms", "retired"],
                "properties": {
                    "round": _STR_OR_NULL,
                    "status": _STR_OR_NULL,
                    "dataset": _STR_OR_NULL,
                    "question": {"type": ["string", "null"], "description": "the round's hypothesis"},
                    "arms": {"type": "integer", "description": "the arms in play"},
                    "retired": {"type": "integer"},
                },
            },
        },
        "running": {
            "type": "array",
            "description": "the jobs running or queued on the goal or its datasets",
            "items": {
                "type": "object",
                "required": ["job", "operation", "state"],
                "properties": {"job": _STR_OR_NULL, "operation": _STR, "state": _STR_OR_NULL},
            },
        },
        "next": {
            "type": "object",
            "description": "the first step not taken, and the command that takes it",
            "required": ["what", "command"],
            "properties": {"what": _STR, "command": _STR},
        },
    },
}
_GOAL_LEADERBOARD = {
    "type": "object",
    "required": [
        "goal",
        "item_word",
        "title",
        "statement",
        "decision",
        "guardrails",
        "links",
        "studies",
        "rounds",
        "answer",
        "measure",
        "direction",
        "direction_on",
        "strategy",
        "strategy_about",
        "tie_break",
        "datasets",
    ],
    "properties": {
        "goal": _STR,
        "item_word": {"type": "string", "description": "what an item is called in this project"},
        "title": _STR,
        "statement": _STR,
        "decision": _STR,
        "guardrails": {"type": "array", "description": "the success criteria's guardrails"},
        "links": {
            "type": "array",
            "items": shapes.record("a link of the goal's record", {"url": _STR, "note": _STR}),
        },
        "studies": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["study", "status"],
                "properties": {
                    "study": {"type": "string"},
                    "status": {"type": "string"},
                    "round": {"type": ["string", "null"]},
                    "baseline": {"type": ["string", "null"]},
                    "rows": {"type": "array"},
                    "spent_usd": {"type": ["number", "null"]},
                    "confirms": {"type": "array"},
                    "end": {"type": ["string", "null"], "description": "why it ended"},
                    "text_hidden": {"type": "boolean", "description": "its trials' text is not shown here"},
                },
            },
            "description": "the goal's studies, as the catalog reads them",
        },
        "rounds": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["round", "status", "arms", "retired", "conclusion"],
                "properties": {
                    "round": _STR,
                    "status": _STR,
                    "arms": {"type": "integer"},
                    "retired": {"type": "integer"},
                    "conclusion": _STR,
                },
            },
        },
        "answer": {
            "type": "array",
            "description": "per dataset, its promoted baseline",
            "items": {
                "type": "object",
                "required": ["dataset", "baseline"],
                "properties": {
                    "dataset": _STR,
                    "baseline": _ANSWER_BASELINE,
                    "selection": {"type": "boolean", "description": "true on a selection-only dataset"},
                },
            },
        },
        "measure": _STR,
        "direction": {"type": "string", "description": "higher or lower, as the datasets combine"},
        "direction_on": {
            "type": "object",
            "additionalProperties": _STR,
            "description": "per dataset, higher or lower",
        },
        "strategy": _STR,
        "strategy_about": _STR,
        "tie_break": {"type": "array"},
        "datasets": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "dataset",
                    "role",
                    "decides",
                    "notes",
                    "looks",
                    "exposure",
                    "baseline",
                    "groups",
                ],
                "properties": {
                    "dataset": _STR,
                    "role": _STR_OR_NULL,
                    "decides": {"type": "boolean"},
                    "selection": {"type": "boolean"},
                    "notes": {"description": "what the decision on this dataset notes"},
                    "looks": {"description": "the test-set looks said on it"},
                    "exposure": {"description": "the held-out exposure line"},
                    "baseline": _DATASET_BASELINE,
                    "groups": {
                        "type": "array",
                        "description": "per reference scored against: every arm's row, the leader, the contenders, the "
                        "recommended arm and the baseline gap",
                        "items": {
                            "type": "object",
                            "required": ["dataset", "measure", "direction", "arms"],
                            "properties": {
                                "dataset": {"type": "string"},
                                "measure": {"type": "string"},
                                "direction": {"type": "string"},
                                "leader": {"type": ["string", "null"]},
                                "baseline": {"type": ["string", "null"]},
                                "contenders": {"type": "array"},
                                "recommended": {"type": ["string", "null"]},
                                "reference": {"type": ["string", "null"]},
                                "arms": {"type": "array"},
                                "scored_against": {
                                    "type": "string",
                                    "description": "the group's reference or judge",
                                },
                                "shown_only": {"type": "boolean", "description": "shown, not recommended"},
                                "vs_leader": {
                                    "type": "object",
                                    "additionalProperties": {
                                        "type": ["object", "null"],
                                        "required": [
                                            "delta",
                                            "p",
                                            "verdict",
                                            "ci",
                                            "ci_held",
                                            "family",
                                            "family_of",
                                            "threshold",
                                        ],
                                        "properties": {
                                            "delta": {"type": ["number", "null"]},
                                            "p": {"type": ["number", "null"]},
                                            "verdict": {"type": ["string", "null"]},
                                            "ci": {
                                                "type": ["array", "null"],
                                                "description": "the 95% interval of the mean difference, uncorrected: before Holm, so it can exclude 0 where the verdict is not significant; see ci_held for the interval at the verdict's level",
                                            },
                                            "ci_held": {
                                                "type": ["array", "null"],
                                                "description": "the simultaneous interval at the family's Bonferroni level, alpha / family (the same for every arm of the family): one that excludes 0 means Bonferroni rejects, so Holm does; the converse is not promised. The p is the sign-flip test's; the interval inverts that test up to 30 units and is a CR1 t interval above, so near the level they can disagree, and the verdict goes by the p. null when no interval can be drawn at that level (too few units)",
                                            },
                                            "family": {
                                                "type": ["integer", "null"],
                                                "description": "the Holm family the verdict used: k(k-1)/2 pairs among the eligible arms on quality (ADR-0036)",
                                            },
                                            "family_of": {
                                                "type": ["string", "null"],
                                                "description": "what the family counts: pairs (every pair of the eligible arms, on quality) or arms (the arms tested, on any other axis)",
                                            },
                                            "threshold": {
                                                "type": ["number", "null"],
                                                "description": "the level this arm's p was compared with (Holm's, for its rank); null when no test ran",
                                            },
                                        },
                                    },
                                    "description": "per arm id, its paired test against the leader",
                                },
                                "compared_to": {"type": "string", "description": "leader or baseline"},
                                "arms_total": {"type": "integer"},
                                "arms_shown": {"type": "integer"},
                                "arms_left_out": {"type": "integer"},
                                "filter": {
                                    "type": "object",
                                    "description": "the arms and top asked for",
                                    "properties": {
                                        "arms": {"type": "array", "items": _STR},
                                        "top": {"type": ["integer", "null"]},
                                    },
                                },
                                "axes_shown": {
                                    "type": "array",
                                    "items": shapes.record(
                                        "an axis as the goal declares it, with its defaults",
                                        {
                                            "name": _STR,
                                            "measure": _STR,
                                            "direction": _STR,
                                            "stat": _STR,
                                            "role": _STR,
                                        },
                                    ),
                                    "description": "the goal's other axes that have numbers",
                                },
                                "row_kinds": {
                                    "type": "object",
                                    "additionalProperties": _STR,
                                    "description": "per arm id, what kind of score its row is",
                                },
                                "why": {
                                    "type": "array",
                                    "items": _STR,
                                    "description": "the decision's reasons",
                                },
                                "baseline_gap": {
                                    "type": ["object", "null"],
                                    "description": "the recommended arm against the promoted baseline; null when it is it",
                                    "required": [
                                        "recommended",
                                        "baseline",
                                        "measure",
                                        "delta",
                                        "p",
                                        "verdict",
                                        "family",
                                    ],
                                    "properties": {
                                        "recommended": _STR,
                                        "baseline": _STR,
                                        "measure": _STR,
                                        "delta": {"type": ["number", "null"]},
                                        "p": {"type": "number"},
                                        "verdict": _STR,
                                        "family": {"type": "integer"},
                                    },
                                },
                                "baseline_gap_text": {"type": ["string", "null"]},
                                "leader_vs_baseline": {
                                    **shapes.PAIRED_ROW,
                                    "description": "the leader's corrected test, in the group the baseline is in",
                                },
                                "selection": {
                                    "type": "boolean",
                                    "description": "true on a selection-only dataset",
                                },
                            },
                        },
                    },
                },
            },
        },
        "left_out_selection": {
            "type": "array",
            "items": _STR,
            "description": "the selection-only datasets left out (include_selection shows them)",
        },
    },
}
#: A goal's save: what any save answers, with what the goal asks of its runs that they cannot give.
_GOAL_SAVED = {
    **SAVED,
    "required": [*SAVED["required"], "warnings"],
    "properties": {**SAVED["properties"], "warnings": {"type": "array", "items": _STR}},
}

OPS = (
    Op("goal-list", "read", "every goal: its title, status and measure, its datasets, how many systems were filed for it, the arm it recommends, and its studies; with a period, each goal's runs and spend in it and what happened to it",
       "GET", "/goals", "evaluation_harness.ops.goals:list_goals", "evaluation_harness.ops.goals:say_list",
       inputs={"period": _PERIOD}, output=_GOAL_LIST),
    Op("goal-show", "read", "one goal, as stored", "GET", "/goals/{goal}",
       "evaluation_harness.ops.goals:show", "evaluation_harness.ops.goals:say_record", output=_GOAL_SHOW),
    Op("goal-status", "read", "where a goal stands: its datasets, reference, runs, baseline, rounds, what runs now, and the next step",
       "GET", "/goals/{goal}/status", "evaluation_harness.ops.goals:status", "evaluation_harness.ops.goals:say_status", output=_GOAL_STATUS),
    Op("goal-leaderboard", "read", "where each arm of a goal stands on each of its datasets, per reference scored against: its means on the goal's axes, flags and tests, the leader, the contenders, the recommended arm and the baseline; with arms or top, only the arms chosen (the baseline, the leader and the recommended arm stay)",
       "GET", "/goals/{goal}/leaderboard", "evaluation_harness.ops.goals:leaderboard", "evaluation_harness.ops.goals:say_leaderboard",
       inputs={
           "arms": {"type": "array", "items": {"type": "string"}, "description": "only arms whose arm or system id contains PATTERN (or fits it, as a glob when it has * ? or [); comma-separated within a value"},
           "top": {"type": "integer", "minimum": 1, "description": "only the first N arms in the goal's own order"},
           "include_selection": {"type": "boolean", "description": "also the goal's selection-only datasets (use: selection, or the validation side of a split), marked selection; by default they are left out and named"},
       }, output=_GOAL_LEADERBOARD),
    Op("goal-create", "edit", "make a goal, checked against its schema and the datasets and references it names", "POST",
       "/goals/{goal}", "evaluation_harness.ops.goals:new", "evaluation_harness.ops.goals:say_saved",
       inputs={"set": _SET}, required=("set",), output=_GOAL_SAVED),
    Op("goal-set", "edit", "change a goal's fields, checked as a new one is; its comments kept", "PATCH", "/goals/{goal}",
       "evaluation_harness.ops.goals:change", "evaluation_harness.ops.goals:say_saved",
       inputs={"set": _SET, "unset": _UNSET}, output=_GOAL_SAVED),
)  # fmt: skip


def _adapter_view() -> tuple[Any, dict]:
    from evaluation_harness.ops.views import _view  # noqa: PLC0415

    return _view()


def list_goals(period: str | None = None) -> dict[str, Any]:
    """Every goal: its id, title, status and primary measure, its datasets, how many systems were filed for it, the arm each
    of its decisions recommends (with what it costs and how fast it is against the baseline), and its studies; with
    `period`, each goal's runs and spend in the period against the one before, and what happened in it."""
    from evaluation_harness import _common  # noqa: PLC0415
    from evaluation_harness import catalog_build as cb  # noqa: PLC0415
    from evaluation_harness import catalog_periods as cp  # noqa: PLC0415
    from evaluation_harness.model import goal_views as gv  # noqa: PLC0415
    from evaluation_harness.model import period_views  # noqa: PLC0415
    from evaluation_harness.model.goals import GOAL  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415
    from evaluation_harness.ops.views import _period  # noqa: PLC0415

    A, by_ds = _adapter_view()
    seen = gv.glance(A, by_ds)
    studies = getattr(A, "studies", None)
    rows = []
    for g in GOAL.all():
        gid = g.get("goal_id")
        full = next((x for x in A.goals() if x["goal_id"] == gid), g)
        rows.append(
            {
                "goal": gid,
                "title": g.get("title"),
                "status": g.get("status"),
                "measure": (g.get("success_criteria") or {}).get("primary"),
                "datasets": [d.get("dataset_id", "") for d in full.get("datasets") or []],
                "systems_filed": gv.systems_filed(by_ds, full),
                "recommended": [
                    {
                        "dataset": r["dataset"],
                        "arm": r["recommended"],
                        "label": r["recommended_label"],
                        "vs_baseline": r["vs_baseline"],
                    }
                    for r in seen
                    if r["goal"]["goal_id"] == gid and r["recommended"]
                ],
                "studies": [
                    {k: s.get(k) for k in ("study", "status", "baseline", "spent_usd", "end")}
                    | {"trials": len(s.get("rows") or []), "confirms": len(s.get("confirms") or [])}
                    for s in ((studies(gid) if callable(studies) else []) or [])
                ],
            }
        )
    out: dict[str, Any] = {"goals": _plain(rows)}
    key = _period(period)
    if key:
        rows_p = cb.period_goals(A, by_ds)
        got = period_views.rows_in(A, by_ds, rows_p, key)
        for row in out["goals"]:
            row["period"] = _plain(got["rows"].get(row["goal"]))
        b = cp.bounds(key, _common.today(), cb.window(A, by_ds)["first"])
        out["period"] = {
            "key": key,
            "line": got["line"],
            "happened": _plain(
                sorted(
                    (
                        {"when": day, "goal": gid, "what": cb.plain(h)}
                        for gid in rows_p
                        for day, h in rows_p[gid]["events"]
                        if b["since"] <= day <= b["until"]
                    ),
                    key=lambda x: (x["when"], x["goal"]),
                    reverse=True,
                )
            ),
        }
    return out


def show(goal: str) -> dict[str, Any]:
    """One goal, as stored."""
    from evaluation_harness.model.goals import GOAL  # noqa: PLC0415

    return {"goal": goal, "record": GOAL.get(goal)}


def status(goal: str) -> dict[str, Any]:
    """Where the goal stands (the model's view)."""
    from evaluation_harness.model import goals  # noqa: PLC0415

    return goals.status(goal)


def leaderboard(
    goal: str, arms: list[str] | None = None, top: int | None = None, include_selection: bool = False
) -> dict[str, Any]:
    """The goal's decision on each of its datasets (the model's view: what the goal page and `evh goal list` show), read
    with the adapter the server serves when one is set."""
    from evaluation_harness import catalog_serve  # noqa: PLC0415
    from evaluation_harness.catalog_adapter import shared_adapter  # noqa: PLC0415
    from evaluation_harness.model import goal_views  # noqa: PLC0415

    A = getattr(catalog_serve, "A", None) or shared_adapter()
    return goal_views.leaderboard(A, goal, arms=arms, top=top, include_selection=include_selection)


def _with_warnings(saved: dict[str, Any]) -> dict[str, Any]:
    """A save's answer with what the saved goal asks of its runs that they cannot give (`model.goals.warnings`)."""
    from evaluation_harness.model.goals import warnings  # noqa: PLC0415

    return {**saved, "warnings": warnings(saved["record"])}


def new(goal: str, set: dict[str, Any], by: str) -> dict[str, Any]:
    """Make the goal from its fields (dotted keys), checked; an id that is taken is refused."""
    from evaluation_harness.model.goals import GOAL  # noqa: PLC0415

    return _with_warnings(GOAL.make(goal, {"goal_id": goal}, list(set.items()), by))


def change(
    goal: str, by: str, set: dict[str, Any] | None = None, unset: list[str] | None = None
) -> dict[str, Any]:
    """Set and remove the goal's fields (dotted keys), checked; its comments kept."""
    from evaluation_harness.model.goals import GOAL  # noqa: PLC0415

    return _with_warnings(GOAL.patch(goal, list((set or {}).items()), list(unset or []), by))


def say_list(r: dict[str, Any]) -> str:
    """goal-list's answer as text: one goal a row, with its recommendation and, with a period, what moved in it."""
    if not r["goals"]:
        return "no goals yet: evh goal create <id> --set title=... (the GUIDE's step 1)"
    from evaluation_harness import catalog_views  # noqa: PLC0415

    return catalog_views.say(catalog_views.print_goals, r)


def say_record(r: dict[str, Any]) -> str:
    """goal-show's answer as text: the goal as YAML."""
    import yaml  # noqa: PLC0415

    return yaml.safe_dump(r["record"], sort_keys=False, allow_unicode=True, width=110).rstrip()


def say_status(r: dict[str, Any]) -> str:
    """goal-status's answer as text: the datasets, rounds, jobs and the next step."""
    lines = [f"{r['goal']}: {r.get('title') or ''}"]
    m = r.get("measure") or {}
    if m:
        lines.append(f"  measure     {m.get('measure')} ({m.get('direction')} is better)")
    for d in r["datasets"]:
        made = "made" if d["made"] else "not made"
        mat = ", materialized" if d["materialized"] else ""
        ref = ", reference " + ", ".join(d["references"]) if d["references"] else ", no reference"
        base = f", baseline v{d['baseline']['version']}" if d["baseline"] else ", no baseline"
        role = f"{d['role']}" + ("" if d["decides"] else ", does not decide")
        lines.append(
            f"  dataset     {d['dataset']} ({role}): {made}{mat}{ref}, {d['runs']} run(s) of {d['arms']} arm(s){base}"
        )
    for rd in r["rounds"]:
        lines.append(
            f"  round       {rd['round']} {rd['status']}, {rd['arms']} arm(s) in play, {rd['retired']} retired: "
            f"{rd.get('question') or ''}"
        )
    for j in r["running"]:
        lines.append(f"  running     {j['operation']} ({j['state']}), job {j['job']}")
    lines.append(f"  next        {r['next']['what']}: {r['next']['command']}")
    return "\n".join(lines)


def say_leaderboard(r: dict[str, Any]) -> str:
    """goal-leaderboard's answer as text: the goal's statement, its decision rule, its studies and where each arm stands on
    each dataset, per reference scored against, with what the baseline is and how the recommended arm stands against it."""
    from evaluation_harness import catalog_views  # noqa: PLC0415

    return catalog_views.say(catalog_views.print_goal, r)


def say_saved(r: dict[str, Any]) -> str:
    """A save's answer as text: saved, or unchanged."""
    head = f"{r['id']}: {'saved' if r['changed'] else 'unchanged (nothing to save)'}"
    return "\n".join([head, *(f"  WARNING: {w}" for w in r.get("warnings") or [])])
