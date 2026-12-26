"""The catalog's views as resources (RFC-032 step 8): `evh view overview`, `arm-list`, `arm-show`,
`metric-list`, `metric-show`, `activity-show`, `comparison-show` and `label-coverage-show`, and the resources under
/api/v1/overview, /arms, /metrics, /activity, /compare and /datasets/{dataset}/label-coverage.
Each reads what the command of the same name reads (model/overview_views, arm_views, metric_views, activity_views,
compare, label_coverage.coverage) and says it in the words the command prints: the API gives `evh <op> --json`.

A read's inputs reach the server as the query's strings, so every input here is a string: a flag is `1`, a period one of
`catalog_periods.PERIODS`."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from evaluation_harness.catalog_periods import DEFAULT, PERIODS
from evaluation_harness.ops import outcomes, shapes
from evaluation_harness.ops.refusing import refusing
from evaluation_harness.ops.registry import Op

_V = "evaluation_harness.ops.views"
_PERIOD: dict[str, Any] = {
    "type": "string",
    "enum": [k for k, *_ in PERIODS],
    "description": "counted from today: " + ", ".join(f"{k} ({label})" for k, label, _ in PERIODS),
}
_DATASET = {"type": "string", "description": "only this dataset's"}
_ARMS = {
    "where": {
        "type": "string",
        "enum": ["local", "hosted"],
        "description": "only arms run locally, or only hosted ones",
    },
    "tier": {"type": "string", "description": "only arms of this price tier (free, small, mid, large, ...)"},
    "weights": {
        "type": "string",
        "enum": ["open", "proprietary"],
        "description": "only arms whose model's weights are open, or proprietary (the model records)",
    },
    "quality": {
        "type": "string",
        "enum": ["contender", "below"],
        "description": "only arms a goal counts as contenders beside its quality leader, or only those it ranks below the leader",
    },
    "systems": {
        "type": "string",
        "enum": ["1"],
        "description": "1: also one row per system across the datasets it ran on, with its rank on each goal",
    },
    "period": {**_PERIOD, "description": "add each arm's numbers in a period, " + _PERIOD["description"]},
}
_COMPARE = {
    "runs": {
        "type": "string",
        "description": "the arms compared, comma-separated: arm ids, or system ids (looked up under label)",
    },
    "round": {
        "type": "string",
        "description": "instead of runs: the arms in play in this round of a goal (rN; ADR-0004)",
    },
    "goal": {"type": "string", "description": "the goal the round belongs to, when several goals have one"},
    "label": {
        "type": "string",
        "description": 'the label system ids are looked up under: "", silver, repeats, "rescored cd35dc1f", judged/<scorer> (default: the plain arm); `evh run list` shows what is there',
    },
    "baseline": {
        "type": "string",
        "description": "the arm the others are tested against (default: a round's leader, else the first)",
    },
    "metric": {
        "type": "string",
        "description": "the metric compared (default: the metric that decides on the dataset: its goal's measure, else the arms' primary metric)",
    },
    "where": {
        "type": "array",
        "items": {"type": "string"},
        "description": "FIELD:VALUE or FIELD:LO..HI, keep only matching items",
    },
    "disagree": {
        "type": "string",
        "enum": ["1"],
        "description": "1: only the items where the arms decided differently from the baseline",
    },
    "by": {"type": "string", "description": "break the comparison down by a choice or yes/no field"},
    "rescore": {
        "type": "string",
        "enum": ["0", "1"],
        "description": "0: read only what is on record, as the inspector's re-score box unticked",
    },
    "family": {
        "type": "string",
        "description": "the number of comparisons Holm corrects across (default: the arms compared)",
    },
    "threshold": {"type": "string", "description": "the level the paired test is held to (default: 0.05)"},
    "cluster": {
        "type": "string",
        "description": "a field whose equal values count as one item in every test",
    },
    "analysis": {
        "type": "boolean",
        "description": "also the analysis charts as numbers: the spread per arm, the difference from the baseline, and with x each arm's mean on a second metric",
    },
    "x": {"type": "string", "description": "with analysis: each arm's mean on this metric too (the scatter)"},
    "series": {
        "type": "boolean",
        "description": "also each arm's score on every item and the other metrics' per item (what the inspector draws its charts from): large, a megabyte for thirty arms",
    },
}
_COVERAGE = {
    "items": {
        "type": "boolean",
        "description": "the command also prints every item with its class (and maturing date): the answer always carries them",
    },
    "capture": {"type": "string", "description": "the capture whose records hold the outcomes"},
    "map": {
        "type": "string",
        "description": "the rules: a YAML file inside the project, the mapping label-from-capture reads",
    },
    "from_set": {
        "type": "string",
        "description": "also say what a relabel of this earlier label set would add and change today",
    },
    "outcomes": outcomes.OUTCOMES,
}

_STR = {"type": "string"}
_STR_NULL = {"type": ["string", "null"]}
_INT = {"type": "integer"}
_STRS = {"type": "array", "items": _STR}
_OBJECT = {"type": "object"}


def _item(required: dict[str, Any], **more: Any) -> dict[str, Any]:
    """An array's item: the fields every one has (`required`, name to schema) and the others it can have."""
    return {"type": "object", "required": sorted(required), "properties": {**required, **more}}


_NUM_NULL = {"type": ["number", "null"]}
#: A period's numbers for one row (catalog_periods.in_period); each `_prev` is null for all time, which has no period before.
_NUMBERS: dict[str, Any] = {
    "type": "object",
    "required": [
        "new",
        "runs",
        "arms",
        "usd",
        "usd_known",
        "tokens",
        "events",
        "runs_prev",
        "arms_prev",
        "usd_prev",
        "tokens_prev",
        "events_prev",
    ],
    "properties": {
        "new": {"type": "boolean", "description": "first made within the period"},
        "runs": _INT,
        "arms": {"type": "integer", "description": "distinct arms that ran"},
        "usd": {"type": "number"},
        "usd_known": {"type": "boolean", "description": "a cost was recorded in the period (0 included)"},
        "tokens": _INT,
        "events": _INT,
        "runs_prev": {"type": ["integer", "null"], "description": "the same in the period before"},
        "arms_prev": {"type": ["integer", "null"]},
        "usd_prev": {"type": ["number", "null"]},
        "tokens_prev": {"type": ["integer", "null"]},
        "events_prev": {"type": ["integer", "null"]},
    },
}
_PERIOD_SPAN = {
    "type": "object",
    "required": ["key", "label", "against", "since", "until", "prev"],
    "properties": {
        "key": _STR,
        "label": _STR,
        "against": {"type": "string", "description": "what trends compare with"},
        "since": {"type": ["string", "null"], "description": "first day"},
        "until": {"type": ["string", "null"], "description": "last day"},
        "prev": {
            "type": ["array", "null"],
            "items": _STR,
            "description": "first and last day of the period before; null for all time",
        },
    },
}
_BETTER = {"type": "string", "description": "lower, higher, neutral or mixed"}
_BETTER_ON = {
    "type": "object",
    "description": "per dataset, which way is better there",
    "additionalProperties": _STR,
}
_OVERVIEW = {
    "type": "object",
    "required": ["period", "tiles", "goals", "first", "item_word", "activity", "spend", "coverage", "events"],
    "properties": {
        "period": _PERIOD_SPAN,
        "tiles": {
            "type": "array",
            "description": "the home page's tiles: what, href, kind (stock or flow), group, value; a stock has new, a flow prev, trend and spark",
            "items": _item(
                {
                    "what": {"type": "string"},
                    "kind": {"type": "string"},
                    "value": {"type": ["number", "null"]},
                },
                href={"type": "string"},
                group={"type": "string"},
                new={"type": ["number", "null"]},
                prev={"type": ["number", "null"]},
                trend={
                    "type": ["object", "null"],
                    "required": ["pct", "text"],
                    "properties": {
                        "pct": {"type": ["number", "null"], "description": "change in percent"},
                        "text": {"type": "string", "description": "how the trend reads"},
                    },
                },
                spark={"type": "array"},
            ),
        },
        "goals": {
            "type": "array",
            "description": "each goal's answer on a dataset at a glance",
            "items": {
                "type": "object",
                "required": ["goal", "verdict"],
                "properties": {
                    "goal": {"type": "string", "description": "the goal's id"},
                    "verdict": {"type": "string", "description": "the decision in a line"},
                    "dataset": _STR,
                    "measure": _STR,
                    "lower": {"type": "boolean"},
                    "leader": _STR_NULL,
                    "recommended": _STR_NULL,
                    "baseline": _STR_NULL,
                    "baseline_label": {"type": "string"},
                    "baseline_reason": {"type": "string", "description": "why it was promoted"},
                    "baseline_mean": {"type": ["number", "null"]},
                    "leader_label": {"type": "string"},
                    "leader_mean": {"type": ["number", "null"]},
                    "recommended_label": {"type": "string"},
                    "strategy": {"type": "string", "description": "how the goal picks among contenders"},
                    "test": {
                        **shapes.PAIRED_ROW,
                        "description": "the leader's paired test against the baseline; null without both",
                    },
                    "group": {"type": "string", "description": "what the deciding arms are scored against"},
                    "gold": {"type": "boolean", "description": "the deciding group is scored against gold"},
                    "vs_baseline": {
                        "type": "array",
                        "items": _STR,
                        "description": "the recommended arm against the baseline, one axis a line",
                    },
                    "why": {"type": "array", "items": _STR, "description": "the decision's reasons"},
                },
            },
        },
        "first": {
            "type": ["string", "null"],
            "description": "the first day anything is recorded with a date",
        },
        "item_word": {"type": "string", "description": "what the project calls an item"},
        "activity": {
            "type": ["object", "null"],
            "description": "measured runs per day: dataset, then day, then count; null when nothing is dated",
            "additionalProperties": {"type": "object", "additionalProperties": {"type": "integer"}},
        },
        "spend": {
            "type": ["object", "null"],
            "description": "per unit (usd, tokens), each name's spend per day; null when nothing is dated",
            "additionalProperties": {
                "type": "object",
                "additionalProperties": {"type": "object", "additionalProperties": {"type": "number"}},
            },
        },
        "coverage": {
            "type": "array",
            "description": "what each dataset has: items, scores, references, metrics and its goals",
            "items": {
                "type": "object",
                "required": ["goals"],
                "properties": {
                    "dataset": _STR,
                    "goals": {"type": "array", "items": _STR},
                    "parent": {
                        "type": "string",
                        "description": "the version it was made from; empty when none",
                    },
                    "items": {"type": "integer"},
                    "scored": {
                        "type": "object",
                        "additionalProperties": {"type": "integer"},
                        "description": "arms by what they are scored against (gold, silver, labels, judged, none)",
                    },
                    "references": {"type": "array", "items": _STR},
                    "metrics": {"type": "array", "items": _STR},
                    "last": {"type": "string", "description": "day of its last run; empty when none"},
                },
            },
        },
        "events": {
            "type": ["array", "null"],
            "description": "what was recorded since the period began; null without a start",
            "items": {
                "type": "object",
                "required": ["at", "what", "kind"],
                "properties": {"at": _STR, "what": _STR, "kind": _STR},
            },
        },
        "left_out_selection": {
            "type": "array",
            "description": "the selection-only datasets the glance leaves out; absent when none",
            "items": _STR,
        },
    },
}
_ARM_ROW = {
    "type": "object",
    "required": ["arm", "prefix", "label", "dataset", "system", "roles", "how", "repeats"],
    "properties": {
        "arm": {"type": "string", "description": "the arm's id: <prefix>/<dataset>/<system>"},
        "prefix": {
            "type": "string",
            "description": "where its scores are read: `runs`, or the name of a re-score, an adjudication or a judging; "
            "with `dataset` and `system`, what arm-show takes",
        },
        "label": {
            "type": "string",
            "description": "the arm's name as it is shown (its system, and how it is read)",
        },
        "dataset": _STR,
        "system": _STR,
        "model": _STR,
        "provider": _STR,
        "family": _STR,
        "tier": {"type": "string", "description": "the price tier"},
        "local": {"type": "boolean", "description": "run locally, not hosted"},
        "weights": {"type": "string", "description": "open, proprietary or empty when unknown"},
        "record": {"type": "string", "description": "the model record the arm uses"},
        "deployment": _STR,
        "smoke": {"type": "string", "description": "the record's latest smoke: pass, check or none"},
        "quality": {
            "type": "string",
            "description": "a contender, below the leader, or empty when no goal weighs it",
        },
        "scored": _STR,
        "kind": _STR,
        "reference": _STR,
        "how": {"type": "string", "description": "measured, rescored, judged, re-parsed or run again"},
        "roles": {"type": "array", "items": _STR, "description": "its roles under the goals"},
        "goal": {"type": ["string", "null"], "description": "the goal that weighs it"},
        "measure": {"type": ["string", "null"]},
        "value": {"type": ["number", "null"], "description": "its mean on that measure"},
        "lower": {"type": ["boolean", "null"]},
        "repeats": {"type": "integer", "description": "how many runs"},
        "cost": {"type": ["number", "null"], "description": "mean cost per item in USD"},
        "cost_coverage": shapes.COST_COVERAGE,
        "latency": {"type": ["number", "null"], "description": "mean latency in ms"},
        "first": {"type": "string", "description": "day of its first run"},
        "last": {"type": "string", "description": "day of its last run"},
        "source": {
            "type": ["string", "null"],
            "description": "for a derived arm, the measured arm it comes from",
        },
        "moved": {
            "type": ["number", "null"],
            "description": "how far the deciding measure moved from that arm",
        },
        "superseded_by": _STR,
    },
}
_ARM_LIST = {
    "type": "object",
    "required": ["filters", "item_word", "has_record", "period", "arms", "systems"],
    "properties": {
        "filters": {
            "type": "object",
            "description": "the filters asked for; null where none",
            "required": ["dataset", "where", "tier", "weights", "quality", "systems", "period"],
            "properties": {
                "dataset": _STR_NULL,
                "where": _STR_NULL,
                "tier": _STR_NULL,
                "weights": _STR_NULL,
                "quality": _STR_NULL,
                "systems": {"type": ["boolean", "string", "null"], "description": "also one row per system"},
                "period": _STR_NULL,
            },
        },
        "item_word": _STR,
        "has_record": {"type": "boolean", "description": "some arm uses a model record"},
        "period": {
            "type": "object",
            "required": ["rows", "line"],
            "properties": {
                "rows": shapes.keyed("per arm id, its numbers in the period; empty without one", _NUMBERS),
                "line": {"type": "string", "description": "the line that says the period; empty without one"},
            },
        },
        "arms": {"type": "array", "items": _ARM_ROW},
        "systems": {
            "type": ["array", "null"],
            "description": "one row per system across the datasets it ran on; null without systems",
            "items": {
                "type": "object",
                "required": ["system", "datasets", "arms", "ranks"],
                "properties": {
                    "system": _STR,
                    "model": _STR,
                    "provider": _STR,
                    "family": _STR,
                    "tier": _STR,
                    "local": {"type": "boolean"},
                    "datasets": _STRS,
                    "arms": {"type": "integer", "description": "how many of its arms"},
                    "usd": {"type": ["number", "null"], "description": "its spend"},
                    "ranks": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["goal", "dataset", "rank", "of"],
                            "properties": {"goal": _STR, "dataset": _STR, "rank": _INT, "of": _INT},
                        },
                    },
                },
            },
        },
    },
}
_ARM_SHOW = {
    "type": "object",
    "required": [
        "arm",
        "label",
        "baseline",
        "dataset",
        "scored_against",
        "goal",
        "runs",
        "headline",
        "last",
        "wrote",
        "superseded_by",
        "parent",
        "item_word",
        "cost_speed",
        "metrics",
        "run_list",
        "config",
        "conditions",
        "siblings",
        "rounds",
    ],
    "properties": {
        "arm": {"type": "string", "description": "the arm's id: <label>/<dataset>/<system>"},
        "label": _STR,
        "baseline": {"type": "boolean", "description": "a goal's promoted baseline"},
        "dataset": _STR,
        "scored_against": {"type": "string", "description": "its judge or its reference"},
        "goal": {"type": ["string", "null"]},
        "runs": _INT,
        "headline": {
            "type": "object",
            "required": ["metric", "mean"],
            "properties": {"metric": _STR_NULL, "mean": {"type": ["number", "null"]}},
        },
        "last": {"type": "string", "description": "when it last ran"},
        "wrote": {"type": "boolean", "description": "it wrote its own reference"},
        "superseded_by": _STR_NULL,
        "parent": {
            "type": ["object", "null"],
            "description": "the system it was made from; null without one",
            "required": ["system", "change", "text", *shapes.DELTA_PROPERTIES],
            "properties": {
                "system": _STR,
                "change": {
                    "type": "string",
                    "description": "what was changed, as the system's record states it",
                },
                "text": {"type": "string", "description": "the step in words"},
                **shapes.DELTA_PROPERTIES,
            },
        },
        "item_word": _STR,
        "cost_speed": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["axis", "text"],
                "properties": {"axis": _STR, "text": _STR},
            },
        },
        "metrics": {
            "type": "array",
            "description": "every metric it records, the headline first",
            "items": {
                "type": "object",
                "required": ["metric", "mean", "shown", "n", "better", "added"],
                "properties": {
                    "metric": _STR,
                    "mean": {"type": "number"},
                    "shown": {"type": "string", "description": "the mean as the pages print it"},
                    "n": {"type": "integer", "description": "how many items"},
                    "better": _STR,
                    "added": {"type": "boolean", "description": "added to the run after the fact"},
                },
            },
        },
        "run_list": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["run", "made", "items", "cost_usd", "cost_coverage", "how"],
                "properties": {
                    "run": _STR,
                    "made": _STR,
                    "items": {"type": ["integer", "null"]},
                    "cost_usd": {"type": ["number", "null"]},
                    "cost_coverage": shapes.COST_COVERAGE,
                    "how": {"type": "string", "description": "measured, or how it was derived"},
                },
            },
        },
        "config": {
            "type": ["object", "null"],
            "description": "what it was run with (credentials and prompts left out); null without params",
            "required": ["system_id", "adapter", "deployment", "params"],
            "properties": {
                "system_id": _STR_NULL,
                "adapter": _STR_NULL,
                "deployment": _STR_NULL,
                "params": shapes.keyed("the system's own params", True, null=True),
            },
        },
        "conditions": shapes.keyed("the conditions it ran under; the keys are the conditions' names", True),
        "siblings": {
            "type": "array",
            "description": "the same system scored other ways",
            "items": {
                "type": "object",
                "required": ["arm", "scored_against", "metric", "mean", "row"],
                "properties": {
                    "arm": _STR,
                    "scored_against": _STR,
                    "metric": _STR_NULL,
                    "mean": {"type": ["number", "null"]},
                    "row": {"type": "string", "description": "silver, judged, wrote its reference, or empty"},
                },
            },
        },
        "rounds": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["round", "goal", "retired", "status"],
                "properties": {"round": _STR, "goal": _STR, "retired": {"type": "boolean"}, "status": _STR},
            },
        },
    },
}
_METRIC_LIST = {
    "type": "object",
    "required": ["period", "metrics"],
    "properties": {
        "period": {"type": "string", "description": "the line that says the period; empty without one"},
        "metrics": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "metric",
                    "better",
                    "better_on",
                    "description",
                    "datasets",
                    "decides",
                    "weighs",
                    "period",
                ],
                "properties": {
                    "metric": _STR,
                    "better": _BETTER,
                    "better_on": _BETTER_ON,
                    "description": _STR_NULL,
                    "datasets": {
                        "type": "object",
                        "description": "per dataset, how many arms record it",
                        "additionalProperties": _INT,
                    },
                    "decides": {"type": "array", "items": _STR, "description": "goals that decide on it"},
                    "weighs": {"type": "array", "items": _STR, "description": "goals that weigh it"},
                    "period": {
                        **_NUMBERS,
                        "type": ["object", "null"],
                        "description": "its numbers in the period; null without one",
                    },
                },
            },
        },
    },
}
_METRIC_SHOW = {
    "type": "object",
    "required": [
        "metric",
        "better",
        "better_on",
        "description",
        "details",
        "kind",
        "decides",
        "weighs",
        "item_word",
        "datasets",
    ],
    "properties": {
        "metric": _STR,
        "better": _BETTER,
        "better_on": _BETTER_ON,
        "description": _STR_NULL,
        "details": {"type": "string", "description": "how it is computed and read"},
        "kind": _STR,
        "decides": {"type": "array", "items": _STR, "description": "goals that decide on it"},
        "weighs": {"type": "array", "items": _STR, "description": "goals that weigh it"},
        "item_word": _STR,
        "datasets": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["dataset", "arms"],
                "properties": {
                    "dataset": _STR,
                    "arms": {
                        "type": "array",
                        "description": "best first, the reference-scored rows ahead of the rest",
                        "items": {
                            "type": "object",
                            "required": ["arm", "arm_id", "mean", "shown", "n", "scored_against", "row"],
                            "properties": {
                                "arm": {"type": "string", "description": "its label"},
                                "arm_id": _STR,
                                "mean": {"type": "number"},
                                "shown": _STR,
                                "n": _INT,
                                "scored_against": _STR,
                                "row": {
                                    "type": "string",
                                    "description": "silver, judged, wrote its reference, or empty",
                                },
                            },
                        },
                    },
                },
            },
        },
    },
}
_ACTIVITY = {
    "type": "object",
    "required": ["period", "by_dataset", "by_arm", "by_kind"],
    "properties": {
        "period": {
            "type": "string",
            "description": "the line that says the period and what it is compared with",
        },
        "by_dataset": {
            "type": "array",
            "items": {
                **_NUMBERS,
                "required": ["dataset", *_NUMBERS["required"]],
                "properties": {**_NUMBERS["properties"], "dataset": _STR},
            },
        },
        "by_arm": {
            "type": "object",
            "required": ["active", "rows"],
            "properties": {
                "active": {"type": "integer", "description": "every arm that ran, spent or used tokens"},
                "rows": {
                    "type": "array",
                    "description": "the arms that moved most",
                    "items": {
                        **_NUMBERS,
                        "required": ["arm", *_NUMBERS["required"]],
                        "properties": {**_NUMBERS["properties"], "arm": _STR},
                    },
                },
            },
        },
        "by_kind": {
            "type": "array",
            "items": {
                **_NUMBERS,
                "required": ["kind", "name", *_NUMBERS["required"]],
                "properties": {**_NUMBERS["properties"], "kind": _STR, "name": _STR},
            },
        },
    },
}
#: per item id, a score; a score that is no number is null
_PER_ITEM: dict[str, Any] = {"type": "object", "additionalProperties": _NUM_NULL}
_CONDITION = _item({"name": _STR, "values": shapes.keyed("per arm, its value of the condition", True)})
_SPREAD = _item(
    {
        "arm": _STR,
        "label": _STR,
        **{k: {"type": "number"} for k in ("mean", "min", "p25", "median", "p75", "max")},
    }
)
_COMPARISON = {
    "type": "object",
    "description": "a comparison that cannot be scored (state: not scorable) carries only state, can_rescore, arms, metrics, warnings and what is required here",
    "required": ["state", "can_rescore", "arms", "metrics", "warnings", "item_word", "labels", "round", "by"],
    "properties": {
        "state": {
            "type": "string",
            "description": "compared, average only, no shared metric, or not scorable when no arm has a score per item",
        },
        "can_rescore": {"type": "boolean"},
        "metric": {"type": "string", "description": "the metric compared"},
        "higher_is_better": {"type": "boolean"},
        "neutral": {"type": "boolean"},
        "baseline": {"type": "string", "description": "the arm the others are tested against"},
        "baseline_mean": {
            "type": ["number", "null"],
            "description": "the baseline's mean; absent when the answer carries the series",
        },
        "metrics": {
            "type": "array",
            "description": "every metric the arms record: name, added, arms, lower_is_better, neutral, baseline_has, format, archived",
            "items": _item(
                {"name": {"type": "string"}},
                added={"type": "boolean"},
                arms={"type": "integer"},
                lower_is_better={"type": ["boolean", "null"]},
                neutral={"type": "boolean"},
                baseline_has={"type": "boolean"},
                format={"type": "string"},
                archived={"type": "boolean"},
            ),
        },
        "arms": {
            "type": "array",
            "description": "each arm compared: id, label, dataset, task, primary, runs, goal, format, reference, judge and more",
            "items": _item(
                {"id": {"type": "string"}, "label": {"type": "string"}, "runs": {"type": "integer"}},
                dataset={"type": "string"},
                task={"type": "string"},
                primary={"type": ["string", "null"]},
                goal={"type": ["string", "null"]},
                reference={"type": ["string", "null"]},
                format={"type": "string"},
                judge={"type": "string", "description": "the judge that scored it; empty when none did"},
                wrote_reference={"type": "boolean", "description": "graded against its own outputs"},
                reference_author={"type": "string"},
                labels_source={"type": "string", "description": "of a label set: person, model or rule"},
                recorded={"type": "string", "description": "the capture its recorded decisions came from"},
                no_calls={"type": "boolean", "description": "an arm that calls nothing"},
                replay={
                    "type": ["object", "null"],
                    "description": "a replay of a system's code (RFC-030); null for any other arm",
                    "properties": {
                        "record": _STR,
                        "candidate": _STR_NULL,
                        "commits": {"type": "integer"},
                        "faithfulness": shapes.record("as the run recorded it", null=True),
                        "history_confound": shapes.record("as the run recorded it", null=True),
                    },
                },
                failed_every_item={"type": "boolean", "description": "every item of its latest run failed"},
                source={"type": "string", "description": "where its scores on the metric are read from"},
            ),
        },
        "series": shapes.keyed("only with series: per arm, its score on each item id", _PER_ITEM),
        "shape": shapes.keyed(
            "only with series: per other metric, per arm, its value on each item id",
            {"type": "object", "additionalProperties": _PER_ITEM},
        ),
        "items": {"type": "array", "description": "the items compared"},
        "rows": {
            "type": "array",
            "description": "each arm tested against the baseline: arm, n, mean, baseline_mean, delta, wins, losses, ties, p, min_p, ci, threshold, verdict",
            "items": _item(
                {"arm": {"type": "string"}, "n": {"type": "integer"}, "verdict": {"type": "string"}},
                mean=_NUM_NULL,
                baseline_mean=_NUM_NULL,
                delta=_NUM_NULL,
                wins={"type": "integer"},
                losses={"type": "integer"},
                ties={"type": "integer"},
                p=_NUM_NULL,
                min_p=_NUM_NULL,
                threshold=_NUM_NULL,
                ci={"type": ["array", "null"]},
                clusters={"type": "integer", "description": "the units the items fall in, with a cluster"},
            ),
        },
        "family_size": {"type": "integer", "description": "the number of comparisons Holm corrects across"},
        "dataset": _STR,
        "selection_only": {
            "type": "boolean",
            "description": "present and true when the dataset is a selection only",
        },
        "averages": shapes.keyed("per arm with only an average, no score per item: that average", _NUM_NULL),
        "repeats": shapes.keyed("per arm not drawn again, the arm that recorded the same", _STR),
        "warnings": {"type": "array", "items": _STR},
        "cluster": _STR_NULL,
        "fields": {
            "type": "array",
            "description": "the fields a where or a by can name",
            "items": _item(
                {
                    "name": _STR,
                    "label": _STR,
                    "type": _STR,
                    "values": {"type": ["array", "null"]},
                    "unit": _STR,
                    "groupable": {"type": "boolean"},
                },
                metric={"type": "boolean", "description": "an added metric, offered as a filter"},
            ),
        },
        "where": {"type": "array", "description": "the where filters in force"},
        "disagree": {"type": "boolean"},
        "flips": {
            "type": ["object", "null"],
            "description": "the commands that list the items that flipped, for a 0/1 metric; null otherwise",
            "required": ["command", "commands"],
            "properties": {"command": _STR, "commands": _STRS},
        },
        "breakdown": {
            "type": ["object", "null"],
            "description": "with by, the comparison per value of that field",
            "required": ["groups", "family_size"],
            "properties": {
                "groups": {
                    "type": "array",
                    "items": _item(
                        {
                            "group": _STR,
                            "items": _INT,
                            "rows": {"type": "array", "items": {**shapes.PAIRED_ROW, "type": "object"}},
                        }
                    ),
                },
                "family_size": _INT,
            },
        },
        "conditions": {
            "type": ["object", "null"],
            "description": "the conditions the arms ran under; null when the adapter cannot say",
            "required": ["fields", "differ", "varies", "warnings"],
            "properties": {
                "fields": {"type": "integer", "description": "how many conditions there are"},
                "differ": {"type": "array", "items": _CONDITION},
                "varies": {"type": "array", "items": _CONDITION, "description": "what an arm varies"},
                "warnings": _STRS,
            },
        },
        "item_word": _STR,
        "labels": {"type": "object", "description": "arm id to label", "additionalProperties": _STR},
        "round": {
            "type": ["object", "null"],
            "description": "with round, the round compared; null otherwise",
            "required": ["id", "leader", "baseline_is_leader"],
            "properties": {
                "id": _STR,
                "leader": _STR_NULL,
                "baseline_is_leader": {"type": "boolean"},
            },
        },
        "by": {"type": "string", "description": "the field broken down by; empty without one"},
        "analysis": {
            "type": "object",
            "description": "only with analysis: the charts as numbers",
            "required": ["metric", "spread", "difference", "x", "x_recorded", "scatter"],
            "properties": {
                "metric": _STR,
                "spread": {"type": "array", "items": _SPREAD},
                "difference": {
                    "type": "array",
                    "items": _SPREAD,
                    "description": "each arm's per-item difference from the baseline",
                },
                "x": _STR_NULL,
                "x_recorded": _STRS,
                "scatter": {
                    "type": "array",
                    "items": _item(
                        {
                            "arm": _STR,
                            "label": _STR,
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                            "n": _INT,
                        }
                    ),
                },
            },
        },
    },
}
_COVERAGE_ANSWER = {
    "type": "object",
    "required": [
        "dataset_id",
        "capture",
        "relabel",
        "captured_at",
        "items",
        "counts",
        "rules",
        "lacking",
        "by_item",
        "map",
    ],
    "properties": {
        "dataset_id": _STR,
        "capture": _STR,
        "map": {"type": "string", "description": "the rules file as it was named"},
        "captured_at": _STR_NULL,
        "items": {"type": "integer", "description": "how many items the dataset has"},
        "counts": {
            "type": "object",
            "description": "items per class (labelled, skipped, not_mature, unmatched, gone, no_record)",
            "additionalProperties": _INT,
        },
        "rules": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["rule", "text", "now", "when_mature", "first_matures", "last_matures"],
                "properties": {
                    "rule": {"type": "integer", "description": "its number, from 1"},
                    "text": _STR,
                    "now": {"type": "integer", "description": "items it takes today"},
                    "when_mature": {"type": "integer", "description": "items it takes once mature"},
                    "first_matures": _STR_NULL,
                    "last_matures": _STR_NULL,
                },
            },
        },
        "lacking": {
            "type": "object",
            "description": "per outcome field, how many unmatched items lack it",
            "additionalProperties": _INT,
        },
        "relabel": {
            "type": ["object", "null"],
            "description": "with from_set, what a relabel of it would do today; null otherwise",
            "required": ["from_set", "in_set", "would_add", "would_change", "no_longer_given"],
            "properties": {
                "from_set": _STR,
                "in_set": _INT,
                "would_add": _INT,
                "would_change": _INT,
                "no_longer_given": _INT,
            },
        },
        "by_item": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["item_id", "class"],
                "properties": {
                    "item_id": _STR,
                    "class": {
                        "type": "string",
                        "description": "labelled, skipped, not_mature, unmatched, gone or no_record",
                    },
                    "rule": {
                        "type": "integer",
                        "description": "the rule that takes it (or will, when not mature)",
                    },
                    "label": {
                        "type": "array",
                        "items": _STR,
                        "description": "the label it gets, when labelled",
                    },
                    "matures": {"type": "string", "description": "when it matures, when not mature"},
                    "today": {
                        "type": ["string", "array", "null"],
                        "items": _STR,
                        "description": "when not mature: the label it gets today (a list when more than one answer "
                        "is right), skip, or null",
                    },
                    "lacks": {
                        "type": "array",
                        "items": _STR,
                        "description": "when unmatched: the outcome fields it lacks",
                    },
                    "last_seen": {"description": "when gone: when the record was last seen"},
                },
            },
        },
    },
}

OPS = (
    Op("view-overview", "read", "the catalog's home page: the period's tiles with trends, each goal's decision at a glance, runs per day, spend, what each dataset has, what was recorded",
       "GET", "/overview", f"{_V}:overview", f"{_V}:say_overview", inputs={"period": _PERIOD}, output=_OVERVIEW),
    Op("arm-list", "read", "every arm: how it was measured, its model and provider, its roles under the goals, its cost and speed; with systems, one row per system across the datasets it ran on",
       "GET", "/arms", f"{_V}:list_arms", f"{_V}:say_arms", inputs={"dataset": _DATASET, **_ARMS}, output=_ARM_LIST),
    Op("arm-show", "read", "one arm in full: where it ran, what it was scored against, its headline, cost and speed, metrics, runs, config and conditions, the same system scored other ways, its rounds and notes",
       "GET", "/arms/{prefix}/{dataset}/{system}", f"{_V}:show_arm", f"{_V}:say_arm", output=_ARM_SHOW),
    Op("metric-list", "read", "what each metric measures: which way is better, where it is recorded, the goals that decide on it or weigh it",
       "GET", "/metrics", f"{_V}:list_metrics", f"{_V}:say_metrics", inputs={"dataset": _DATASET, "period": _PERIOD}, output=_METRIC_LIST),
    Op("metric-show", "read", "one metric in full: how it is computed, its kind, and the arms recording it on each dataset, best first",
       "GET", "/metrics/{metric}", f"{_V}:show_metric", f"{_V}:say_metric", inputs={"dataset": _DATASET}, output=_METRIC_SHOW),
    Op("view-activity", "read", "runs, spend and tokens in a period by dataset, by arm and by kind, against the period before",
       "GET", "/activity", f"{_V}:activity", f"{_V}:say_activity",
       inputs={"period": _PERIOD, "arms": {"type": "string", "description": "how many arms to list, what moved most first (default 20)"}}, output=_ACTIVITY),
    Op("comparison-show", "read", "arms compared on one metric: each tested against the baseline with the paired test, Holm across them, the conditions that differ and, with by, a breakdown; the inspector's /api/compare",
       "GET", "/compare", f"{_V}:comparison", f"{_V}:say_comparison", printer=f"{_V}:print_comparison", inputs=_COMPARE,
       one_of=("runs", "round"), output=_COMPARISON),
    Op("label-coverage", "read", "how far an outcome rule set labels a dataset now: each item labelled, skipped, not yet mature (and when), unmatched or not in the capture; per rule, what it takes now and when mature",
       "GET", "/datasets/{dataset}/label-coverage", f"{_V}:label_coverage", f"{_V}:say_label_coverage", printer=f"{_V}:print_label_coverage",
       inputs=_COVERAGE, required=("capture", "map"), output=_COVERAGE_ANSWER,
       public_dropped="it reads a rules file by path and the captures, which are this machine's"),
)  # fmt: skip


def _choice(name: str, value: str | None, allowed: tuple[str, ...]) -> str | None:
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    if value in (None, "") or value in allowed:
        return value or None
    raise Problem(f"{name}: one of {', '.join(allowed)}; got {value!r}", "bad-argument")


def _flag(name: str, value: str | None) -> bool:
    return _choice(name, value, ("1",)) == "1"


def _period(value: str | None) -> str | None:
    return _choice("period", value, tuple(k for k, *_ in PERIODS))


def _adapter() -> Any:
    """The adapter the server serves when one is set (its scores read once), else the project's catalog adapter."""
    from evaluation_harness import catalog_serve  # noqa: PLC0415
    from evaluation_harness.catalog_adapter import shared_adapter  # noqa: PLC0415

    return getattr(catalog_serve, "A", None) or shared_adapter()


def _view() -> tuple[Any, dict]:
    """The adapter and what the catalog collects from it: the arms by dataset."""
    from evaluation_harness import catalog_build as cb  # noqa: PLC0415

    A = _adapter()
    return A, cb.collect(A)


def _say(printer: str, r: dict[str, Any]) -> str:
    from evaluation_harness import catalog_views  # noqa: PLC0415

    return catalog_views.say(getattr(catalog_views, printer), r)


def overview(period: str | None = None) -> dict[str, Any]:
    """The home page for the period (default the last 14 days)."""
    from evaluation_harness.model import overview_views  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    A, by_ds = _view()
    return _plain(overview_views.overview(A, by_ds, (_period(period) or DEFAULT)))


def say_overview(r: dict[str, Any]) -> str:
    """overview-show's answer as text: what `evh view overview` prints."""
    return _say("print_overview", r)


def _arms(dataset, where, tier, weights, quality, systems, period, known: bool = False) -> dict[str, Any]:
    from evaluation_harness.model import arm_views  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    A, by_ds = _view()
    fn = getattr(A, "datasets", None)
    if known and dataset not in {*by_ds, *(fn() if callable(fn) else [])}:
        raise Problem(f"no dataset {dataset!r} in this project", "not-found")
    return _plain(
        arm_views.arms(
            A,
            by_ds,
            dataset or None,
            _choice("where", where, ("local", "hosted")),
            tier or None,
            _choice("weights", weights, ("open", "proprietary")),
            _choice("quality", quality, ("contender", "below")),
            _flag("systems", systems),
            _period(period),
        )
    )


def list_arms(
    dataset: str | None = None,
    where: str | None = None,
    tier: str | None = None,
    weights: str | None = None,
    quality: str | None = None,
    systems: str | None = None,
    period: str | None = None,
) -> dict[str, Any]:
    """Every arm that fits the filters, and with `systems` one row per system; a dataset named has to exist (frozen or
    with an arm)."""
    return _arms(dataset, where, tier, weights, quality, systems, period, known=bool(dataset))


def say_arms(r: dict[str, Any]) -> str:
    """arm-list's answer as text: what `evh arm list` prints, the arms grouped by dataset as the arms page groups them."""
    return _say("print_arms", r)


def show_arm(prefix: str, dataset: str, system: str) -> dict[str, Any]:
    """The arm `<prefix>/<dataset>/<system>` in full (an arm-list row's `prefix`, `dataset` and `system`)."""
    from evaluation_harness.model import arm_views  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    A, by_ds = _view()
    return _plain(arm_views.arm(A, by_ds, f"{prefix}/{dataset}/{system}"))


def say_arm(r: dict[str, Any]) -> str:
    """arm-show's answer as text: what `evh arm show` prints."""
    return _say("print_arm", r)


def list_metrics(dataset: str | None = None, period: str | None = None) -> dict[str, Any]:
    """Every metric recorded (on the dataset, when given)."""
    from evaluation_harness.model import metric_views  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    A, by_ds = _view()
    return _plain(metric_views.metrics(A, by_ds, dataset or None, _period(period)))


def say_metrics(r: dict[str, Any]) -> str:
    """metric-list's answer as text: what `evh metric list` prints."""
    return _say("print_metrics", r)


def show_metric(metric: str, dataset: str | None = None) -> dict[str, Any]:
    """One metric in full, its arms on the dataset when one is given."""
    from evaluation_harness.model import metric_views  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    A, by_ds = _view()
    return _plain(metric_views.metric(A, by_ds, metric, dataset or None))


def say_metric(r: dict[str, Any]) -> str:
    """metric-show's answer as text: what `evh metric show METRIC` prints."""
    return _say("print_metric", r)


def activity(period: str | None = None, arms: str | None = None) -> dict[str, Any]:
    """The period's runs, spend and tokens (default the last 14 days), the `arms` that moved most (default 20)."""
    from evaluation_harness.model import activity_views  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    if arms not in (None, "") and not str(arms).isdigit():
        raise Problem(f"arms: a number; got {arms!r}", "bad-argument")
    A, by_ds = _view()
    return _plain(activity_views.activity(A, by_ds, (_period(period) or DEFAULT), int(arms) if arms else 20))


def say_activity(r: dict[str, Any]) -> str:
    """activity-show's answer as text: what `evh view activity` prints."""
    return _say("print_activity", r)


def comparison(series: bool = False, **inputs: Any) -> dict[str, Any]:
    """The arms compared, as the inspector's /api/compare answers (the paired test of each against the baseline), without
    the score of every arm on every item unless `series` asks for them (see `compared`)."""
    out = compared(**inputs)
    if not series:
        import statistics  # noqa: PLC0415

        base = list((out.get("series") or {}).get(out.get("baseline"), {}).values())
        out["baseline_mean"] = (
            statistics.fmean(base) if base else None
        )  # what the text says beside the verdicts
        for k in ("series", "shape"):
            out.pop(k, None)
    return out


def compared(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """The arms compared (_compared), the comparison's adapter set back to the project's whole one afterwards: a round's
    is read through its own runs only, and the inspector's next question reads every run again."""
    from evaluation_harness.model import compare  # noqa: PLC0415

    before = compare.A
    try:
        return _compared(*args, **kwargs)
    finally:
        if before is not None and compare.A is not before:
            compare.set_adapter(before)


def _compare_given(given: dict[str, Any], where: list[str] | None) -> dict[str, Any]:
    """The inspector's comparison of the parameters given; refuses with what it refuses."""
    from evaluation_harness.model import compare  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    params = {k: [v] for k, v in given.items() if v not in (None, "")}
    if where:
        params["where"] = list(where)
    got = compare.compare(params)
    if got.get("error"):
        raise Problem(str(got["error"]), "bad-argument")
    return got


def _chosen_family(arms: list[str], base: str, leader: str | None) -> str | None:
    """The family of a comparison whose baseline is the round's leader, chosen from its arms (ADR-0036), else None."""
    from evaluation_harness import stats  # noqa: PLC0415

    return str(stats.pairs_among(len(arms))) if leader and base == leader else None


def _compared(
    runs: str | None = None,
    round: str | None = None,
    goal: str | None = None,
    label: str | None = None,
    baseline: str | None = None,
    metric: str | None = None,
    where: list[str] | None = None,
    disagree: str | None = None,
    by: str | None = None,
    rescore: str | None = None,
    family: str | None = None,
    threshold: str | None = None,
    cluster: str | None = None,
    analysis: bool = False,
    x: str | None = None,
) -> dict[str, Any]:
    """The arms compared, whole: the arms named by `runs` (arm ids, or system ids read under `label`) or those in play in a
    `round`, whose leader is the baseline unless one is named; with `analysis`, the charts as numbers."""
    from evaluation_harness.model import arm_views, compare  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    A = _adapter()
    if compare.A is not A:
        compare.set_adapter(A)
    label = label or ""
    if bool(runs) == bool(round):
        raise Problem("one of runs or round names the arms compared", "bad-argument")
    notes: list[str] = []
    round_leader = None
    if round:
        from evaluation_harness._rounds import resolve  # noqa: PLC0415
        from evaluation_harness.model import rounds as model_rounds  # noqa: PLC0415
        from evaluation_harness.rounds import _goal  # noqa: PLC0415

        with refusing():
            rnd = resolve(round, goal)
            # The round's arms through the runs it recorded (model.rounds.round_view): a later run of one of its systems
            # never moves what it shows. `compared` sets the full adapter back when this is answered.
            A = model_rounds.round_view(A, rnd)
            compare.set_adapter(A)
            known = set(A.arms())
            tokens = [a for a in model_rounds.arm_ids(rnd) if a in known]
            if not tokens:
                raise Problem(f"round {round} has no arms in play yet", "not-enough")
            # A round is read on its goal's measure, against its leader: defaulting to the first arm made an arm with no
            # score the baseline and fell back to cost_usd.
            prim = (_goal(rnd["goal"]).get("success_criteria") or {}).get("primary") or {}
            if not metric and prim.get("measure"):
                metric = prim["measure"]
            unscored = [a for a in tokens if not (A.scores(a).get(metric) or {}).get("values")]
            if unscored:
                notes.append(
                    f"no {metric} recorded for {', '.join(a.rsplit('/', 1)[-1] for a in unscored)}: left out of the comparison"
                )
                tokens = [t for t in tokens if t not in unscored]
                if not tokens:
                    raise Problem(f"no arm of round {round} records {metric} yet", "not-enough")
            round_leader = model_rounds.evidence(rnd["goal"], rnd, A).get("leader")
    else:
        tokens = [t.strip() for t in (runs or "").split(",") if t.strip()]
    arms = arm_views.arm_ids(A, tokens, label)
    base = (
        arm_views.arm_ids(A, [baseline], label)[0]
        if baseline
        else (round_leader if round_leader and round_leader in arms else arms[0])
    )
    given = {
        "runs": ",".join(arms),
        "baseline": base,
        "metric": metric,
        "disagree": _choice("disagree", disagree, ("1",)),
        "by": by,
        "rescore": _choice("rescore", rescore, ("0", "1")),
        "family": family or _chosen_family(arms, base, None if baseline else round_leader),
        "threshold": threshold,
        "cluster": cluster,
    }
    got = _compare_given(given, where)
    names = {a["id"]: a["label"] for a in got.get("arms") or []} | {a: A.describe(a)["label"] for a in arms}
    leader_is_baseline = False
    if round_leader and not baseline and got["baseline"] == round_leader:
        from evaluation_harness.model import runs as model_runs  # noqa: PLC0415
        from evaluation_harness.rounds import _dirs  # noqa: PLC0415

        # The round's leader stands in as the baseline unless the round started from a promoted one.
        leader_is_baseline = not any(
            model_runs.run_of(d).name == rnd.get("baseline") for d in _dirs(A, round_leader)
        )
    out = {
        **got,
        "item_word": A.item_word,
        "labels": names,
        "notes": notes,
        "round": {"id": round, "leader": round_leader, "baseline_is_leader": leader_is_baseline}
        if round
        else None,
        "by": by or "",
    }
    if analysis:
        out["analysis"] = compare_analysis(got, names, x)
    return _plain(out)


def compare_analysis(d: dict[str, Any], names: dict[str, str], x: str | None) -> dict[str, Any]:
    """The inspector's analysis charts as numbers: each arm's spread over the items, each arm's per-item difference from the
    baseline, and each arm's mean on a second metric (`x`, else the first other metric the arms record per item)."""
    import statistics  # noqa: PLC0415

    def spread(vals: list[float]) -> dict[str, float]:
        v = sorted(vals)
        q = statistics.quantiles(v, n=4, method="inclusive") if len(v) > 1 else [v[0]] * 3
        return {"min": v[0], "p25": q[0], "median": q[1], "p75": q[2], "max": v[-1]}

    series = d.get("series") or {}
    base = series.get(d["baseline"], {})
    diffs = {a: [s[i] - base[i] for i in s if i in base] for a, s in series.items() if a != d["baseline"]}
    shape = d.get("shape") or {}
    xm = x or next(iter(shape), None)
    scatter = []
    if xm and xm in shape:
        for a, ys in series.items():
            pts = [(shape[xm].get(a, {})[i], y) for i, y in ys.items() if i in shape[xm].get(a, {})]
            if pts:
                scatter.append(
                    {
                        "arm": a,
                        "label": names.get(a, a),
                        "y": statistics.fmean(y for _, y in pts),
                        "x": statistics.fmean(v for v, _ in pts),
                        "n": len(pts),
                    }
                )
    return {
        "metric": d["metric"],
        "spread": [
            {
                "arm": a,
                "label": names.get(a, a),
                "mean": statistics.fmean(s.values()),
                **spread(list(s.values())),
            }
            for a, s in series.items()
            if s
        ],
        "difference": [
            {"arm": a, "label": names.get(a, a), "mean": statistics.fmean(v), **spread(v)}
            for a, v in diffs.items()
            if v
        ],
        "x": xm,
        "x_recorded": list(shape),
        "scatter": scatter,
    }


def say_comparison(r: dict[str, Any]) -> str:
    """comparison-show's answer as text: what `evh comparison show` prints (the verdicts, the arms with only an average,
    the conditions that differ, with `by` the breakdown, with `analysis` the charts as numbers)."""
    from evaluation_harness import _events, catalog_views  # noqa: PLC0415
    from evaluation_harness.model.datasets import SELECTION_NOTE  # noqa: PLC0415

    def show(d: dict[str, Any]) -> None:
        if d.get("selection_only"):
            _events.say(SELECTION_NOTE)
        for w in d.get("warnings") or []:
            _events.say(f"NOTE: {w}")
        if d.get("state") == "not scorable":
            return
        what = " (the round's leader)" if (d.get("round") or {}).get("baseline_is_leader") else ""
        catalog_views.print_comparison(
            d,
            d["labels"],
            d["item_word"],
            what,
            d.get("by") or "",
            bool(d.get("analysis")),
            (d.get("analysis") or {}).get("x"),
        )

    return catalog_views.say(show, r)


def _project_file(path: str) -> Path:
    """A file inside the project: a read over the API names no file of the machine's beyond it."""
    from evaluation_harness import _common, _store  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    root = _common.project_root().resolve()
    p = (root / path).resolve()
    if not p.is_relative_to(root):
        raise Problem(f"map: {path!r} is outside the project; name a file inside it", "bad-argument")
    if not _store.is_file(p):
        raise Problem(f"map: no file {path}", "not-found")
    return p


def label_coverage(
    dataset: str,
    capture: str,
    map: str,
    from_set: str | None = None,
    items: bool = False,  # noqa: ARG001 - the printed form's option (print_label_coverage): the answer has every item
    outcomes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The dataset's labels against the capture under the rules (`evh label coverage`, nothing written); with
    `outcomes` the outcome read from other captures, joined to each decision."""
    from evaluation_harness import _outcome_join, _visibility  # noqa: PLC0415
    from evaluation_harness._outcome_rules import load_rules  # noqa: PLC0415
    from evaluation_harness.label_coverage import coverage  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.ops.notes import plain as _plain  # noqa: PLC0415

    if _visibility.public():  # a public MCP server's call: the captures and the rules are this machine's
        raise Problem(
            "label coverage reads a rules file and the captures, which are this machine's", "not-allowed"
        )
    path = _project_file(map)
    with refusing():
        cov = coverage(dataset, capture, load_rules(path), _outcome_join.joins_of(outcomes), from_set or None)
    return _plain({**cov, "map": map})


def say_label_coverage(r: dict[str, Any]) -> str:
    """label-coverage-show's answer as text: what `evh label coverage` prints, without the item list."""
    from evaluation_harness import _events, label_coverage  # noqa: PLC0415

    buf = io.StringIO()
    with _events.to(buf):
        label_coverage.show(r, r["map"])
    return buf.getvalue().rstrip("\n")


def print_label_coverage(dataset: str, capture: str, map: str, items: bool = False, **rest: Any) -> None:
    """`evh label coverage` on the terminal: the answer as `say_label_coverage` gives it, and with `items` every item
    with its class (and maturing date)."""
    from evaluation_harness import label_coverage as coverage_module  # noqa: PLC0415

    cov = label_coverage(dataset, capture, map, **rest)
    coverage_module.show(cov, cov["map"], items)


def print_comparison(**inputs: Any) -> None:
    """`evh comparison show` on the terminal: the comparison whole (the analysis charts need each item's score), said as
    `say_comparison` says it."""
    inputs.pop("series", None)
    print(say_comparison(compared(**inputs)))
