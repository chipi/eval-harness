"""Pieces of the operations' result schemas that more than one operation answers with."""

from __future__ import annotations

from typing import Any

_STR = {"type": "string"}
_STR_NULL = {"type": ["string", "null"]}
_INT = {"type": "integer"}
_NUM = {"type": "number"}
_NUM_NULL = {"type": ["number", "null"]}


def record(description: str, properties: dict[str, Any] | None = None, null: bool = False) -> dict[str, Any]:
    """A record read from the project's files: the fields the harness writes, when named, and any other it holds."""
    out: dict[str, Any] = {"type": ["object", "null"] if null else "object", "description": description}
    if properties:
        out["properties"] = properties
    out["additionalProperties"] = True
    return out


def keyed(description: str, value: dict[str, Any] | bool, null: bool = False) -> dict[str, Any]:
    """An object whose keys are data (ids, metric names, settings): `value` is every value's schema."""
    return {
        "type": ["object", "null"] if null else "object",
        "description": description,
        "additionalProperties": value,
    }


def actor(description: str) -> dict[str, Any]:
    """Who acted, as `_actor.actor` records it."""
    return record(
        description,
        {
            "type": {"type": "string", "description": "person, agent or unknown"},
            "name": _STR,
            "from": {
                "type": "string",
                "description": "where the name came from: flag, environment, api, ...",
            },
            "for": {"type": "string", "description": "the person an agent acts for"},
        },
        null=True,
    )


#: How many of an arm's items its per-item cost is over (`catalog_arms._cost_coverage`, `run._cost_coverage`).
COST_COVERAGE: dict[str, Any] = {
    "type": ["object", "null"],
    "description": "how many items the cost is over, when that is not all of them",
    "required": ["items_with_cost", "items"],
    "properties": {"items_with_cost": _INT, "items": _INT},
}

#: A paired test's row as `stats.compare` writes it, `corrected` adding `p_adjusted` and `family`.
PAIRED_ROW: dict[str, Any] = {
    "type": ["object", "null"],
    "required": [
        "arm",
        "n",
        "mean",
        "baseline_mean",
        "delta",
        "wins",
        "losses",
        "ties",
        "min_p",
        "ci",
        "p",
        "threshold",
        "verdict",
    ],
    "properties": {
        "arm": _STR,
        "n": {"type": "integer", "description": "the items both arms scored"},
        "mean": _NUM_NULL,
        "baseline_mean": _NUM_NULL,
        "delta": {"type": ["number", "null"], "description": "arm minus baseline"},
        "wins": _INT,
        "losses": _INT,
        "ties": _INT,
        "min_p": {"type": ["number", "null"], "description": "the smallest p these units can reach"},
        "ci": {"type": ["array", "null"], "items": _NUM, "description": "the interval of the difference"},
        "p": _NUM_NULL,
        "threshold": _NUM_NULL,
        "verdict": _STR,
        "clusters": {"type": "integer", "description": "the units the items fall in, with a cluster"},
        "non_finite": {"type": "integer", "description": "items with a score that is not a number, as 0"},
        "note": _STR,
        "p_adjusted": {"type": ["number", "null"], "description": "p corrected for the arm's selection"},
        "family": {"type": "integer", "description": "the arms it was chosen from"},
    },
}

#: What changed from a system's parent to it on a dataset (`_lineage.delta`).
DELTA_PROPERTIES: dict[str, Any] = {
    "dataset": _STR,
    "run": _STR_NULL,
    "parent_run": _STR_NULL,
    "comparable": {"type": ["boolean", "null"], "description": "null when a side has no run on the dataset"},
    "reason": _STR_NULL,
    "changed": {
        "type": ["array", "null"],
        "items": _STR,
        "description": "the parts that moved; null when none can be named",
    },
    "names": {"type": "array", "items": _STR},
    "detail": {"type": "array"},
    "more_than_one": {"type": "boolean"},
}
