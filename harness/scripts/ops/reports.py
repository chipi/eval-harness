"""The reports that are jobs (RFC-032 step 9 P3): `evh run cost` and its resource, `POST /api/v1/reports/cost`. Its core
reads the runs and the judges' verdicts and answers what they cost; it writes nothing, so its job holds the project only."""

from __future__ import annotations

from evaluation_harness.ops.registry import Op

_STR = {"type": "string"}
_STR_OR_NULL = {"type": ["string", "null"]}
_NUM_OR_NULL = {"type": ["number", "null"]}

#: run-cost's answer: each arm's bill against its recorded cost, the runs with no bill, and what judging cost.
_COST = {
    "type": "object",
    "required": [
        "rows",
        "no_bill",
        "judging",
        "smokes",
        "total_smokes",
        "total_billed",
        "total_recorded",
        "unrecorded",
    ],
    "properties": {
        "rows": {
            "type": "array",
            "description": "arms with a full provider bill, most billed first",
            "items": {
                "type": "object",
                "required": ["arm", "billed", "recorded", "dataset"],
                "properties": {
                    "arm": {
                        **_STR,
                        "description": "the arm, with its repeat number when the system ran more than once",
                    },
                    "billed": {
                        "type": "number",
                        "description": "what the provider charged, summed over the items",
                    },
                    "recorded": {
                        **_NUM_OR_NULL,
                        "description": "the run's own cost_usd; null when nothing recorded a cost",
                    },
                    "dataset": _STR_OR_NULL,
                },
            },
        },
        "no_bill": {
            "type": "array",
            "description": "runs with no provider bill (or only a partial one): the price table is all there is, not in the total",
            "items": {
                "type": "object",
                "required": ["arm", "recorded", "dataset", "coverage"],
                "properties": {
                    "arm": _STR,
                    "recorded": _NUM_OR_NULL,
                    "dataset": _STR_OR_NULL,
                    "coverage": {
                        "type": ["object", "null"],
                        "description": "how many of the run's items the recorded cost covers",
                        "properties": {
                            "items": {"type": "integer"},
                            "items_with_cost": {"type": "integer"},
                        },
                    },
                },
            },
        },
        "judging": {
            "type": "array",
            "description": "what judging cost, one row per scorer, judging set and judge (left out with --match)",
            "items": {
                "type": "object",
                "required": [
                    "scorer",
                    "set",
                    "dataset",
                    "judge",
                    "verdicts",
                    "billed",
                    "estimated",
                    "estimated_verdicts",
                ],
                "properties": {
                    "scorer": _STR,
                    "set": _STR,
                    "dataset": {
                        **_STR,
                        "description": "the dataset the judging set belongs to; empty when the set is gone",
                    },
                    "judge": _STR,
                    "verdicts": {"type": "integer"},
                    "billed": {"type": "number"},
                    "estimated": {"type": "number"},
                    "estimated_verdicts": {
                        "type": "integer",
                        "description": "verdicts with no provider bill, priced from the scorer's table",
                    },
                },
            },
        },
        "smokes": {
            "type": "array",
            "description": "what the arm smokes cost, one row per smoke a deployment records with a spend, oldest "
            "first (left out with --match); a smoke that was not recorded is not here",
            "items": {
                "type": "object",
                "required": ["at", "model", "deployment", "system", "dataset", "usd", "basis"],
                "properties": {
                    "at": _STR,
                    "model": _STR,
                    "deployment": _STR,
                    "system": _STR,
                    "dataset": _STR,
                    "usd": {
                        "type": "number",
                        "description": "what the smoke spent, its repeat call included",
                    },
                    "basis": {
                        **_STR,
                        "description": "bill, price, mixed or none: where the figure comes from",
                    },
                },
            },
        },
        "total_smokes": {"type": "number", "description": "the sum of the smokes' spend"},
        "total_billed": {"type": "number", "description": "the sum of the billed column"},
        "total_recorded": {
            **_NUM_OR_NULL,
            "description": "the recorded total of the runs that recorded one; null when none did",
        },
        "unrecorded": {
            "type": "integer",
            "description": "how many billed runs recorded no cost: an unknown is not $0",
        },
    },
}

OPS = (
    Op("run-cost", "work", "billed cost per arm, and what judging cost",
       "POST", "/reports/cost", "evaluation_harness.cost_report:body", "evaluation_harness.cost_report:say_cost",
       locks=(), output=_COST, inputs={
            "dataset_id": {"type": "string", "description": "only this dataset; default every dataset"},
            "match": {"type": "string", "description": "only runs whose system_id contains this (judging, which is not by arm, is then left out)"},
        }),
)  # fmt: skip
