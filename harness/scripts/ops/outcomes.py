"""The outside captures an operation reads outcomes from, as its input's JSON Schema (`_outcome_join` joins them)."""

from __future__ import annotations

from typing import Any

#: The joins as an operation takes them (the API, the MCP tools): one object per outside capture (`_outcome_join.joins_of`).
OUTCOMES: dict[str, Any] = {
    "type": "array",
    "description": "the outside captures the outcome is read from (an outside system's records), each joined to a "
    "decision; the rules read each under its own name",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["capture", "join"],
        "properties": {
            "capture": {"type": "string", "description": "another capture holding the outcome"},
            "join": {
                "type": "string",
                "description": "ITEM_FIELD=RECORD_FIELD: what ties a decision to the other capture's record",
            },
            "as": {
                "type": "string",
                "description": "the name the rules read its fields under, NAME.field (default: the capture's id)",
            },
            "within": {
                "type": "string",
                "description": "a window after the item's time, -1m,+15m: only records made in it match",
            },
            "identity": {
                "type": "string",
                "description": "ITEM_FIELD=RECORD_FIELD that must also agree: a reused id is gone, not another's outcome",
            },
            "gone_if_missing": {
                "type": "boolean",
                "description": "an item whose key no record of the other capture carries is gone from the source",
            },
        },
    },
}
