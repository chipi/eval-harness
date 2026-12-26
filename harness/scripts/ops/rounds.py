"""The rounds' reads (RFC-032 step 5): `evh round list`, `round-show`, `round-evidence`, and the resources under
/api/v1/goals/{goal}/rounds. Each answers what `evh round list --json` answers for the same thing: both read the round
through `_rounds.summary`, `view` and `evidence_values`. Opening, carrying and retiring a round are the commands
`round-open`, `round-carry` and `round-retire`; `round-close` is a decision (RFC-032 step 9 P3): a job, `POST
/api/v1/goals/{goal}/rounds/{round}/close`."""

from __future__ import annotations

from typing import Any

from evaluation_harness.ops import shapes
from evaluation_harness.ops.registry import Op
from evaluation_harness.stats import fmt_p

_R = "evaluation_harness.ops.rounds"
_STR = {"type": "string"}
_STR_OR_NULL = {"type": ["string", "null"]}
_NUM_OR_NULL = {"type": ["number", "null"]}
_ACTOR = shapes.actor("who acted: its type, name and where the name came from")
_GUARDS = {
    "type": "array",
    "description": "what a guard on another dataset read when the round closed",
    "items": {
        "type": "object",
        "required": ["axis", "dataset", "runs"],
        "properties": {"axis": _STR, "dataset": _STR, "runs": {"type": "array", "items": _STR}},
    },
}
#: round-list's answer.
_ROUND_LIST = {
    "type": "object",
    "required": ["goal", "rounds"],
    "properties": {
        "goal": _STR,
        "rounds": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["round_id", "status", "dataset_id", "arms", "retired", "conclusion"],
                "properties": {
                    "round_id": _STR,
                    "status": {"type": "string", "description": "open or closed"},
                    "dataset_id": {"type": "string", "description": "the dataset its arms run on"},
                    "arms": {"type": "integer", "description": "the arms in play"},
                    "retired": {"type": "integer", "description": "the arms dropped from it"},
                    "conclusion": {
                        "type": "string",
                        "description": "what it showed; empty until it is closed",
                    },
                },
            },
        },
    },
}
_ARM = {
    "type": "object",
    "required": ["arm", "system", "runs", "entered"],
    "properties": {
        "arm": {"type": "string", "description": "the id the catalog names the arm by"},
        "system": {"type": "string", "description": "its system id"},
        "label": {
            "type": "string",
            "description": "the label its runs are read under, when not the plain runs",
        },
        "runs": {"type": "array", "items": _STR, "description": "the runs the round reads for it"},
        "entered": {
            "type": "object",
            "required": ["how", "at"],
            "properties": {
                "how": {"type": "string", "description": "ran in the round, or was carried in"},
                "at": _STR,
                "from": {"type": "string", "description": "the round it was carried from"},
                "actor": _ACTOR,
            },
        },
        "retired": {
            "type": "object",
            "description": "present once the arm is dropped from the round",
            "required": ["at", "reason"],
            "properties": {"at": _STR, "reason": _STR, "actor": _ACTOR},
        },
    },
}
#: round-show's answer: the round as stored.
_ROUND_SHOW = {
    "type": "object",
    "required": ["goal", "round"],
    "properties": {
        "goal": _STR,
        "round": {
            "type": "object",
            "required": [
                "round_id",
                "status",
                "dataset_id",
                "from",
                "hypothesis",
                "scorer",
                "baseline",
                "harness",
                "budget_usd",
                "opened_at",
                "closed_at",
                "study",
                "changes",
                "arms",
                "scoring",
                "conclusion",
            ],
            "properties": {
                "round_id": _STR,
                "status": {"type": "string", "description": "open or closed"},
                "dataset_id": _STR,
                "from": {"type": ["string", "null"], "description": "the round it continues"},
                "hypothesis": {"type": ["string", "null"], "description": "what it sets out to learn"},
                "scorer": {
                    "type": ["string", "null"],
                    "description": "the scorer that judges it, when it names one",
                },
                "baseline": {"type": ["string", "null"], "description": "the run it starts from"},
                "reference": {
                    "type": ["string", "null"],
                    "description": "the reference it reads; null: the latest baseline and the runs' plain scores",
                },
                "harness": {
                    "type": ["object", "null"],
                    "description": "the harness code it was opened on; null for a round opened before rounds recorded it",
                    "properties": {
                        "version": _STR_OR_NULL,
                        "commit": _STR_OR_NULL,
                        "code_sha256": _STR_OR_NULL,
                        "installed": {"type": ["boolean", "null"]},
                    },
                },
                "budget_usd": {"type": ["number", "null"], "description": "what it may spend"},
                "opened_at": _STR_OR_NULL,
                "closed_at": {"type": ["string", "null"], "description": "null while it is open"},
                "study": {"type": ["string", "null"], "description": "the study whose round it is (RFC-029)"},
                "changes": {"type": "array", "items": _STR, "description": "what changed and why"},
                "arms": {"type": "array", "items": _ARM},
                "scoring": {
                    "type": "array",
                    "description": "the re-scoring the round began with (RFC-022)",
                    "items": {
                        "type": "object",
                        "properties": {
                            "at": _STR,
                            "scorer": _STR,
                            "why": _STR,
                            "written": {"type": "array", "items": _STR},
                            "runs": {"type": "integer"},
                        },
                    },
                },
                "conclusion": {
                    "type": ["string", "null"],
                    "description": "what it showed; null until it is closed",
                },
                "unpriced_allowed": {
                    "type": "array",
                    "description": "the arms started with --allow-unpriced, whose cost its budget leaves out",
                    "items": {
                        "type": "object",
                        "required": ["system", "model"],
                        "properties": {"system": _STR, "model": _STR, "at": _STR, "actor": _ACTOR},
                    },
                },
                "guards": _GUARDS,
            },
        },
    },
}
_EVIDENCE_ROW = {
    "type": "object",
    "required": ["arm", "n", "wins", "losses", "ties", "p", "delta", "verdict"],
    "description": "one arm read against the arm the round compares to: a paired test, Holm across the arms",
    "properties": {
        "arm": _STR,
        "n": {"type": "integer", "description": "the items both arms have"},
        "mean": _NUM_OR_NULL,
        "baseline_mean": {**_NUM_OR_NULL, "description": "the mean of the arm it is read against"},
        "delta": {**_NUM_OR_NULL, "description": "the arm's mean minus that arm's"},
        "wins": {"type": "integer"},
        "losses": {"type": "integer"},
        "ties": {"type": "integer"},
        "min_p": {**_NUM_OR_NULL, "description": "the smallest p the test could give on these items"},
        "ci": {
            "type": ["array", "null"],
            "items": _NUM_OR_NULL,
            "description": "the delta's confidence interval, low then high",
        },
        "p": {**_NUM_OR_NULL, "description": "null when the test could not run"},
        "threshold": {**_NUM_OR_NULL, "description": "the p it had to reach after Holm"},
        "verdict": {
            "type": "string",
            "description": "significant: better or worse, not significant, identical or untestable",
        },
        "clusters": {
            "type": "integer",
            "description": "the units the test was made over, when items are clustered",
        },
        "non_finite": {
            "type": "integer",
            "description": "the items whose score is not a number, counted as 0",
        },
        "note": _STR,
    },
}
#: round-evidence's answer (`_rounds.evidence_values`).
_ROUND_EVIDENCE = {
    "type": "object",
    "required": [
        "goal",
        "round",
        "status",
        "metric",
        "arms",
        "leader",
        "compared_to",
        "baseline_arm",
        "reference",
        "rows",
        "against",
        "out",
        "spent_usd",
        "left_usd",
        "cost_per_item",
        "suggest",
    ],
    "properties": {
        "goal": _STR,
        "round": _STR,
        "status": {"type": "string", "description": "open or closed"},
        "metric": {"type": "string", "description": "the goal's primary measure"},
        "arms": {
            "type": "array",
            "items": _STR,
            "description": "the arms read, by the id the catalog names them by",
        },
        "leader": {
            "type": ["string", "null"],
            "description": "the arm with the best mean; null when no arm records the measure",
        },
        "compared_to": {
            "type": "string",
            "enum": ["leader", "baseline"],
            "description": "what the rows are read against: the goal's `compare_to`",
        },
        "family": {
            "type": ["integer", "null"],
            "description": "the Holm family the rows were corrected over (ADR-0036): every pair of the round's arms "
            "against a leader chosen from them, the arms tested against a baseline; null with no rows",
        },
        "family_of": {
            "type": "string",
            "enum": ["pairs", "arms"],
            "description": "what `family` counts: every pair of the arms (a chosen leader) or the arms (a baseline)",
        },
        "baseline_arm": {"type": ["string", "null"], "description": "the arm the round started from"},
        "reference": {
            "type": ["string", "null"],
            "description": "the reference the arms are read against, when they are scored against different ones",
        },
        "rows": {"type": "array", "items": _EVIDENCE_ROW},
        "against": {
            "type": "array",
            "description": "the leader against the previous round's best, the baseline and the arm that wrote a silver reference",
            "items": {
                "type": "object",
                "required": ["label", "other", "verdict", "p", "delta"],
                "properties": {
                    "label": _STR,
                    "other": {"type": "string", "description": "the arm the leader is read against"},
                    "verdict": _STR,
                    "p": _NUM_OR_NULL,
                    "delta": _NUM_OR_NULL,
                    "p_adjusted": {
                        **_NUM_OR_NULL,
                        "description": "corrected for the leader having been chosen from the arms",
                    },
                    "family": {"type": "integer", "description": "the arms the correction counts"},
                },
            },
        },
        "out": {
            "type": "object",
            "description": "per arm, why the goal's limits rule it out",
            "additionalProperties": {"type": "array", "items": _STR},
        },
        "spent_usd": {**_NUM_OR_NULL, "description": "what its runs cost; null when a run recorded none"},
        "left_usd": {
            **_NUM_OR_NULL,
            "description": "what its budget has left; null with no budget, or once closed",
        },
        "cost_per_item": {
            "type": "object",
            "description": "per arm, the cost of an item: the leader's and of the arms it is read against",
            "additionalProperties": {"type": "number"},
        },
        "guards": _GUARDS,
        "selection_only": {
            "type": "boolean",
            "description": "the dataset is a selection set: no evidence for a claim",
        },
        "suggest": {
            "type": "array",
            "description": "what to decide next, each with its command; none once the round is closed",
            "items": {
                "type": "object",
                "required": ["what", "command"],
                "properties": {"what": _STR, "command": _STR_OR_NULL},
            },
        },
    },
}
#: round-open's answer: the round opened, what it starts from, and what it carried in or dropped.
_ROUND_OPEN = {
    "type": "object",
    "required": [
        "round_id",
        "goal",
        "dataset_id",
        "path",
        "starts_from",
        "harness",
        "carried",
        "dropped",
        "reason",
    ],
    "properties": {
        "round_id": _STR,
        "goal": _STR,
        "dataset_id": _STR,
        "path": {"type": "string", "description": "the round file written, relative to the project"},
        "starts_from": {"type": ["string", "null"], "description": "the run the round starts from"},
        "harness": {
            "type": "object",
            "description": "the harness code the round is opened on",
            "required": ["version", "commit", "code_sha256", "installed"],
            "properties": {
                "version": _STR_OR_NULL,
                "commit": _STR_OR_NULL,
                "code_sha256": _STR_OR_NULL,
                "installed": {"type": ["boolean", "null"]},
            },
        },
        "carried": {"type": "array", "items": _STR, "description": "the arms carried in unchanged"},
        "dropped": {"type": "array", "items": _STR, "description": "the arms retired as it opened"},
        "reason": {"type": "string", "description": "why the dropped arms are dropped"},
    },
}
#: round-carry's answer: the arm carried in, and how its runs are read.
_ROUND_CARRY = {
    "type": "object",
    "required": ["arm", "round_id", "how", "from_round", "runs", "dataset_id", "reference"],
    "properties": {
        "arm": {"type": "string", "description": "its system id"},
        "round_id": _STR,
        "how": {
            "type": "string",
            "enum": ["earlier-round", "reference", "plain-runs"],
            "description": "from an earlier round, through the round's reference, or through plain runs",
        },
        "from_round": {
            "type": ["string", "null"],
            "description": "the earlier round it came from, when it did",
        },
        "runs": {"type": "array", "items": _STR, "description": "the runs the round reads for it"},
        "dataset_id": _STR,
        "reference": {"type": ["string", "null"], "description": "the round's reference, when it has one"},
    },
}
#: round-retire's answer: the arm dropped, with the reason.
_ROUND_RETIRE = {
    "type": "object",
    "required": ["arm", "round_id", "reason", "gone"],
    "properties": {
        "arm": {"type": "string", "description": "its system id"},
        "round_id": _STR,
        "reason": _STR,
        "gone": {"type": "integer", "description": "how many arms of it were dropped"},
    },
}
#: round-close's answer: the round closed, and the run it promoted.
_ROUND_CLOSE = {
    "type": "object",
    "required": ["goal", "round_id", "promoted"],
    "properties": {
        "goal": _STR,
        "round_id": _STR,
        "promoted": {
            "type": ["string", "null"],
            "description": "the run promoted with the conclusion, when asked",
        },
    },
}
#: run-promote's evidence: the comparison that justifies the promotion, frozen as `pair-test` answered it.
_PROMOTE_EVIDENCE = {
    "type": "object",
    "required": ["compared_to"],
    "properties": {
        "compared_to": {
            "type": ["integer", "null"],
            "description": "the version it replaces; null for the first",
        },
        "round": {"type": "string", "description": "the round the comparison reads the arms as"},
        "measure": _STR_OR_NULL,
        "n": {"type": ["integer", "null"], "description": "the items compared"},
        "items_sha256": _STR_OR_NULL,
        "verdict": {
            "type": ["object", "null"],
            "description": "the test's answer; null when the comparison cannot be made",
            "required": ["outcome", "delta", "p", "method", "direction"],
            "properties": {
                "outcome": _STR_OR_NULL,
                "delta": _NUM_OR_NULL,
                "p": _NUM_OR_NULL,
                "method": _STR_OR_NULL,
                "direction": _STR_OR_NULL,
            },
        },
        "not_comparable": {
            "type": "array",
            "items": _STR,
            "description": "why the comparison cannot be made",
        },
        "computed_with": {
            "type": "object",
            "description": "what the comparison was computed with",
            "required": ["harness", "runs_a", "runs_b", "reduce", "cluster", "permutations", "seed"],
            "properties": {
                "harness": _STR,
                "runs_a": {"type": ["array", "null"], "items": _STR},
                "runs_b": {"type": ["array", "null"], "items": _STR},
                "reduce": _STR_OR_NULL,
                "cluster": _STR_OR_NULL,
                "permutations": {"type": ["integer", "null"]},
                "seed": {"type": ["integer", "null"]},
            },
        },
        "look": shapes.record("the look at a test set this promotion is (RFC-029)"),
    },
}
#: run-promote's answer: the baseline version written, its evidence, and the scores it reads by.
_ROLLBACK = {
    "type": "object",
    "required": ["goal", "dataset", "version", "restores", "reference", "path", "line"],
    "properties": {
        "goal": {"type": ["string", "null"], "description": "null for the dataset's own baseline"},
        "dataset": _STR,
        "version": {"type": "integer", "description": "the version written"},
        "restores": {"type": "integer", "description": "the version it restores"},
        "reference": {"description": "the reference the restored version is held against"},
        "path": {"type": "string", "description": "the version's file"},
        "line": {"type": "string", "description": "whose baseline on which dataset, in words"},
    },
}
_PROMOTE = {
    "type": "object",
    "required": [
        "goal",
        "dataset_id",
        "version",
        "path",
        "evidence",
        "line",
        "shown",
        "repeats",
        "system_id",
    ],
    "properties": {
        "goal": {
            "type": ["string", "null"],
            "description": "the goal whose baseline it is; null for the dataset's own",
        },
        "dataset_id": _STR,
        "version": {"type": "integer", "description": "the baseline version written"},
        "path": {"type": "string", "description": "the baseline file written"},
        "evidence": _PROMOTE_EVIDENCE,
        "line": {"type": "string", "description": "the baseline line it joins"},
        "shown": {
            "type": "object",
            "additionalProperties": {"type": "number"},
            "description": "the scores it reads by, not the bookkeeping",
        },
        "repeats": {
            "type": ["object", "null"],
            "description": "the run's repeats and their mean scores, when the arm was run with --repeat",
            "required": ["runs", "mean_scores"],
            "properties": {
                "runs": {"type": "array", "items": _STR},
                "mean_scores": {"type": "object", "additionalProperties": {"type": "number"}},
            },
        },
        "system_id": _STR,
    },
}

OPS = (
    Op("round-list", "read", "a goal's rounds: each one's status, dataset, arms in play and retired, and conclusion",
       "GET", "/goals/{goal}/rounds", f"{_R}:list_rounds", f"{_R}:say_list", output=_ROUND_LIST),
    Op("round-show", "read", "one round as stored: what it set out to learn, its arms (how each entered, its runs, its retirement) and its conclusion",
       "GET", "/goals/{goal}/rounds/{round}", f"{_R}:show_round", f"{_R}:say_round", output=_ROUND_SHOW),
    Op("round-evidence", "read", "what the evidence says about a round: its arms read, the leader, the tests against it and what to decide next",
       "GET", "/goals/{goal}/rounds/{round}/evidence", f"{_R}:round_evidence", f"{_R}:say_evidence", output=_ROUND_EVIDENCE),
    Op("round-open", "decision", "open a round of a goal (optional): its hypothesis, changes, arms kept or dropped",
       "POST", "/goals/{goal}/rounds", "evaluation_harness.rounds:open_body",
       "evaluation_harness.rounds:say_open", output=_ROUND_OPEN,
       locks=(("goal:{goal}", True),), required=("goal", "dataset"), inputs={
           "goal": {"type": "string", "description": "the goal to open a round of"},
           "dataset": {"type": "string", "description": "the dataset its arms run on"},
           "from": {"type": "string", "description": "the round it continues (closed first)"},
           "hypothesis": {"type": "string", "default": "", "description": "what this round sets out to learn"},
           "change": {"type": "array", "items": {"type": "string"}, "x-metavar": "CHANGE", "description": "what changed and why (repeatable)"},
           "keep": {"type": "string", "description": "system ids, comma-separated, already run (in an earlier round or in none) carried in unchanged, not run again; `all`: every arm of --from"},
           "adopt": {"type": "boolean", "description": "the goal's first round, from arms already run on the dataset before any round was opened"},
           "scoring": {"type": "string", "default": "", "description": "this round is judged by the scorer in this tree, and why (RFC-022): carried arms another scorer judged are re-scored first ($0)"},
           "retire": {"type": "string", "description": "system ids, comma-separated, from earlier rounds dropped here"},
           "reason": {"type": "string", "default": "", "description": "why the --retire arms are dropped"},
           "budget_usd": {"type": "number", "description": "what the round may spend"},
           "reference": {"type": "string", "description": "the reference whose promoted baseline the round starts from, when the goal has one per reference on the dataset (ADR-0031; \"\" for none); default: the latest promoted"},
           "baseline": {"type": "string", "description": "the run the round starts from, by its system id (its latest measured run on --dataset) or its run id; default: the dataset's promoted baseline. What `evh stats pair --round` and `evh round evidence` read the round's arms against"},
       }),
    Op("round-carry", "decision", "carry an arm of an earlier round, or a system already measured on the dataset, into the open round, unchanged",
       "POST", "/goals/{goal}/rounds/{round}/carry", "evaluation_harness.rounds:carry_body",
       "evaluation_harness.rounds:say_carry", output=_ROUND_CARRY,
       locks=(("goal:{goal}", True),), required=("goal", "round", "arm"), inputs={
           "goal": {"type": "string", "description": "the goal the round belongs to"},
           "round": {"type": "string", "description": "the open round it joins"},
           "arm": {"type": "string", "description": "its system id"},
           "from": {"type": "string", "description": "the earlier round it comes from (default: the latest round that has it)"},
       }),
    Op("round-retire", "decision", "drop an arm from the open round, with the reason",
       "POST", "/goals/{goal}/rounds/{round}/retire", "evaluation_harness.rounds:retire_body",
       "evaluation_harness.rounds:say_retire", output=_ROUND_RETIRE,
       locks=(("goal:{goal}", True),), why="reason", required=("goal", "round", "arm", "reason"), inputs={
           "goal": {"type": "string", "description": "the goal the round belongs to"},
           "round": {"type": "string", "description": "the round the arm is dropped from"},
           "arm": {"type": "string", "description": "its system id"},
           "label": {"type": "string", "description": "only the arm read under this label (a re-timing's \"linux\", say; \"\" the plain runs); default: every arm of the system in play"},
           "reason": {"type": "string", "description": "why the arm is dropped, a sentence"},
       }),
    Op("run-promote", "decision", "promote a run to a baseline, with a reason",
       "POST", "/runs/{run}/promote", "evaluation_harness.promote_baseline:body",
       "evaluation_harness.promote_baseline:say_promote", output=_PROMOTE,
       locks=(), locks_fn="evaluation_harness.ops.locks:promote_locks", why="reason", required=("run", "reason"), inputs={
           "run": {"type": "string", "description": "the run to promote"},
           "reason": {"type": "string", "description": "why this run earned promotion, a sentence"},
           "goal": {"type": "string", "description": "the goal it is the baseline of (default: the run's own goal)"},
           "no_goal": {"type": "boolean", "description": "the dataset's own baselines, not a goal's (a run with no goal goes there)"},
           "round": {"type": "string", "description": "the round whose conclusion this is: the evidence reads the arms as it does"},
           "allow_dirty": {"type": "boolean", "description": "promote from a dirty tree anyway"},
           "confirm_extra_look": {"type": "boolean", "description": "on a test set past its limit of looks (RFC-029): the person's consent to look again (an agent cannot)"},
           "override_no_evidence": {"type": "boolean", "description": "on a test set whose items could never show the comparison: promote anyway, labelled inconclusive"},
           "allow_unknown_build": {"type": "boolean", "description": "promote a run whose build could not be identified: a DIFFERENT and worse problem than a dirty tree, so it takes its own flag"},
           "unfaithful": {"type": "boolean", "description": "promote a replay (RFC-030) whose faithfulness record does not agree with production, as a person (an agent is refused); the baseline says so"},
           "override_guard": {"type": "boolean", "description": "promote an arm the goal's axis limits rule out (`limit: baseline` is the promoted baseline, or with --round the round's): the person's call; the baseline records what was overridden beside the reason"},
           "reference": {"type": "string", "description": "the reference the promoted score is against, for a run scored against more than one (import-run --onto, a re-score); the baseline is that reference's and leaves another reference's as it is (default: the score the run made when it ran)"},
       }),
    Op("baseline-rollback", "decision", "roll a baseline back to an earlier version, as a new version with its own evidence",
       "POST", "/baselines/rollback", "evaluation_harness.baseline_rollback:body",
       "evaluation_harness.baseline_rollback:say_rollback", output=_ROLLBACK,
       locks=(), locks_fn="evaluation_harness.ops.locks:promote_locks", why="reason", required=("dataset", "to", "reason"), inputs={
           "goal": {"type": "string", "description": "the goal whose baseline it is"},
           "no_goal": {"type": "boolean", "description": "the dataset's own baseline (a run with no goal)"},
           "dataset": {"type": "string", "description": "the dataset the baseline is on"},
           "to": {"type": "integer", "description": "the version to restore"},
           "reason": {"type": "string", "description": "why: a sentence"},
       }),
    Op("round-close", "decision", "close a round with its conclusion, promoting the run it chose",
       "POST", "/goals/{goal}/rounds/{round}/close", "evaluation_harness.rounds:close_body",
       "evaluation_harness.rounds:say_close", output=_ROUND_CLOSE,
       locks=(("goal:{goal}", True),), locks_fn="evaluation_harness.ops.locks:round_close_locks", why="conclusion",
       required=("goal", "round", "conclusion"), inputs={
           "goal": {"type": "string", "description": "the goal the round belongs to"},
           "round": {"type": "string", "description": "the round to close"},
           "conclusion": {"type": "string", "description": "what the round showed, and what it decided"},
           "promote": {"type": "string", "x-metavar": "RUN_ID", "description": "promote this run to the goal's baseline on the round's dataset, the conclusion as its reason"},
           "confirm_extra_look": {"type": "boolean", "description": "--promote on a test set past its limit of looks (RFC-029): the person's consent (passed to run-promote)"},
           "override_no_evidence": {"type": "boolean", "description": "--promote on a test set whose items cannot show it: promote anyway, inconclusive (passed to run-promote)"},
           "override_guard": {"type": "boolean", "description": "--promote an arm the goal's axis limits rule out in this round (`limit: baseline` is the round's baseline): promote anyway, recorded (passed to run-promote)"},
       }),
)  # fmt: skip


def _goal(goal: str) -> None:
    from evaluation_harness._common import load_goals  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    goals = load_goals()
    if goal not in goals:
        raise Problem(f"no goal {goal!r}: one of {', '.join(sorted(goals)) or '(none)'}", "not-found")


def _round(goal: str, round: str) -> dict[str, Any]:
    from evaluation_harness import _rounds  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    _goal(goal)
    rnd = _rounds.find(goal, round)
    if rnd is None:
        have = ", ".join(r["round_id"] for r in _rounds.load_rounds(goal)) or "none"
        raise Problem(f"no round {round!r} for goal {goal!r} (it has: {have})", "not-found")
    return rnd


def list_rounds(goal: str) -> dict[str, Any]:
    """Every round of the goal: its arms in play and retired counted from its stored arms."""
    from evaluation_harness import _rounds  # noqa: PLC0415

    _goal(goal)
    return {"goal": goal, "rounds": [_rounds.summary(r) for r in _rounds.load_rounds(goal)]}


def show_round(goal: str, round: str) -> dict[str, Any]:
    """One round with its arms."""
    from evaluation_harness import _rounds  # noqa: PLC0415

    return {"goal": goal, "round": _rounds.view(_round(goal, round))}


def round_evidence(goal: str, round: str) -> dict[str, Any]:
    """The round's evidence (`model.rounds.evidence`), read with the adapter the server serves when one is set."""
    from evaluation_harness import _rounds, catalog_serve  # noqa: PLC0415
    from evaluation_harness.model import rounds as model_rounds  # noqa: PLC0415

    rnd = _round(goal, round)
    ev = model_rounds.evidence(goal, rnd, getattr(catalog_serve, "A", None))
    return {"goal": goal, "round": rnd["round_id"]} | _rounds.evidence_values(rnd, ev)


def say_list(r: dict[str, Any]) -> str:
    """round-list's answer as text: one round a line."""
    if not r["rounds"]:
        return (
            f"{r['goal']} has no rounds (they are optional): evh round open {r['goal']} --dataset <dataset>"
        )
    return "\n".join(
        f"{x['round_id']:<4} {x['status']:<7} {x['dataset_id']}  {x['arms']} arm(s), {x['retired']} retired"
        + (f"\n       {x['conclusion']}" if x["conclusion"] else "")
        for x in r["rounds"]
    )


def say_round(r: dict[str, Any]) -> str:
    """round-show's answer as text: the round, then each arm a line."""
    x = r["round"]
    lines = [
        f"{x['round_id']} · {x['status']} · {x['dataset_id']}"
        + (f" · from {x['from']}" if x.get("from") else "")
    ]
    if x.get("hypothesis"):
        lines.append(f"  hypothesis: {x['hypothesis']}")
    lines += [f"  changed: {c}" for c in x["changes"]]
    if x.get("harness"):
        h = x["harness"]
        lines.append(
            f"  harness: {h.get('version')}"
            + (f" at {h['commit']}" if h.get("commit") and not h.get("installed") else "")
            + f" (code {str(h.get('code_sha256'))[:12]})"
        )
    if x.get("scorer"):
        lines.append(f"  judged by: {x['scorer']}")
    for u in x.get("unpriced_allowed") or []:
        lines.append(
            f"  budget excludes {u['system']} (model {u['model']}): started with --allow-unpriced, no price declared"
        )
    for sc in x.get("scoring") or []:
        lines.append(
            f"  scoring {str(sc.get('at', ''))[:10]}: {sc.get('why', '')} "
            f"({sc.get('scorer', '')}, {sc.get('runs', 0)} run(s) re-scored into {', '.join(sc.get('written') or []) or '—'})"
        )
    for gd in x.get("guards") or []:
        lines.append(
            f"  guard {gd['axis']} on {gd['dataset']}: read {len(gd['runs'])} run(s), recorded when it closed"
        )
    for a in x["arms"]:
        how = a["entered"]["how"] + (f" from {a['entered']['from']}" if a["entered"].get("from") else "")
        gone = f"; retired: {a['retired']['reason']}" if a.get("retired") else ""
        lines.append(f"  arm {a['arm']}: {len(a['runs'])} run(s), {how}{gone}")
    if x.get("conclusion"):
        lines.append(f"  concluded: {x['conclusion']}")
    return "\n".join(lines)


def say_evidence(r: dict[str, Any]) -> str:
    """round-evidence's answer as text: the leader, each arm against it, the tests, the notes and what to decide."""
    # Imported here, not at the top: `cli` loads every ops module, and _common read before cli sets argv[0] never
    # loads the project's .env (tests/test_installed_commands.py).
    from evaluation_harness.model.datasets import SELECTION_NOTE  # noqa: PLC0415

    lines = [SELECTION_NOTE] if r.get("selection_only") else []
    lines += [
        f"{r['round']} on {r['metric']}: {len(r['arms'])} arm(s) in play"
        + (f", leader {r['leader'].rsplit('/', 1)[-1]}" if r.get("leader") else "")
    ]
    zero = r.get("baseline_arm") if r.get("compared_to") == "baseline" else r.get("leader")
    if r["rows"] and zero:
        from evaluation_harness._goal_view import holm_text  # noqa: PLC0415

        held = holm_text(
            {"family": r.get("family"), "family_of": r.get("family_of"), "threshold": 0}, level=False
        )
        lines.append(
            f"  each arm against the {r.get('compared_to') or 'leader'} {zero.rsplit('/', 1)[-1]} "
            f"(paired, {held.strip()[1:-1] or 'Holm'}):"
        )
    lines += [
        f"  {x['arm'].rsplit('/', 1)[-1]:<32} {x['verdict']:<18} delta {x['delta']:+.4f}  p {fmt_p(x['p'])}"
        for x in r["rows"]
    ]
    lines += [
        f"  against {x['label']} ({x['other'].rsplit('/', 1)[-1]}): {x['verdict']}, delta {x['delta']:+.4f}, p {fmt_p(x['p'])}"
        for x in r["against"]
    ]
    from evaluation_harness._actor import actor  # noqa: PLC0415

    by = " --by person:NAME" if actor()["type"] == "unknown" else ""  # a decision refuses an unnamed actor
    for s in r["suggest"]:
        command = s["command"]
        if command and command.startswith(("evh round close ", "evh round retire ")):
            command += by
        lines.append(f"  next: {s['what']}" + (f"\n        {command}" if command else ""))
    return "\n".join(lines)
