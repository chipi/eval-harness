"""Add a field a held-out side's counts may be grouped by (RFC-031 H2): a person's decision, recorded.

    evh heldout allow-counts triage_v1_test --add gate --reason "the safety watch needs which gate fired"

The fields were fixed when the side was sealed (`evh dataset split --seal --count-by`), so whoever reads the counts does
not choose what they show. Adding one is a person's command with a reason, kept on the record beside who and when;
an agent is refused. Nothing is ever removed.
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _exposure
from evaluation_harness._common import DATASETS, die, load_dataset, now, read_json, write_json
from evaluation_harness.sealed_counts import allowed, refuse_names


def body(
    *,
    dataset_id: str,
    add: str,
    reason: str,
) -> dict[str, Any]:
    """Add a field; the record keeps who asked and why."""
    from evaluation_harness._actor import require_named  # noqa: PLC0415

    who = require_named("widening what a held-out side's counts show")
    if who["type"] != "person":
        die(
            "what a held-out side's counts may show is a person's decision: an agent is refused",
            "not-allowed",
        )
    if not _exposure.applies(dataset_id):
        die(f"{dataset_id} is not a held-out side (no seal)", "not-allowed")
    if add in allowed(dataset_id):
        return {"dataset_id": dataset_id, "allowed": allowed(dataset_id), "already": True}
    doc = load_dataset(dataset_id)
    if not any(add in (it.get("fields") or {}) for it in doc["items"]):
        die(f"no item of {dataset_id} has the field {add}", "not-found")
    refuse_names(doc["items"], [add])
    path = DATASETS / f"{dataset_id}.json"
    rec = read_json(path)
    rec["sealed"].setdefault("count_by_added", []).append(
        {"field": add, "at": now(), "reason": reason, "actor": who}
    )
    write_json(path, rec)
    return {"dataset_id": dataset_id, "allowed": allowed(dataset_id), "already": False, "reason": reason}


def say_counts(result: dict[str, Any]) -> str:
    """The field the counts may now show, or that it was already allowed."""
    ds = result["dataset_id"]
    add = result["allowed"][-1]
    if result["already"]:
        return f"{ds}: {add} is already allowed"
    return f"{ds}: counts may now be grouped by {add} ({result['reason']})"
