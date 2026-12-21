"""Pick production items for the next version of governed datasets (RFC-023, ADR-0023), or drop a pick.

    evh dataset pick orrery_triage_2026_11 --item orrery-ORRERY-PROD-2A-… --for orrery_triage_v1_labelled \\
        --tag case=missed-regression --note "dismissed a real regression; v1 has no case like it" --by owner
    evh dataset pick orrery_triage_2026_11 --item orrery-ORRERY-PROD-2A-… --for other_dataset_v1   # retarget
    evh dataset pick orrery_triage_2026_11 --item orrery-ORRERY-PROD-2A-… --drop

Every pick is a line of the project's one list, data/picks.jsonl, which is never rewritten: the latest line for an
item wins, so picking it again retargets or retags it, and a drop takes it off the waiting list with its history
kept. A pick may name several target datasets (--for, repeatable) or none yet. `evh dataset picks` lists what waits;
`evh dataset extend` makes a version of a governed dataset from the picks you choose.
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _store
from evaluation_harness._common import DATASETS, dataset_id_ok, die, load_dataset
from evaluation_harness._picks import append, state


def body(
    *,
    dataset_id: str,
    item: list[Any],
    targets: list[Any],
    tag: list[Any],
    note: str,
    drop: bool,
) -> dict[str, Any]:
    """Pick items, or drop picks; the list keeps every line."""
    from evaluation_harness._actor import actor, stated  # noqa: PLC0415

    ds = load_dataset(dataset_id)
    items = {it["item_id"]: it for it in ds.get("items") or []}
    unknown = sorted(set(item) - set(items))
    if unknown:
        die(f"not in {dataset_id}: {', '.join(unknown[:8])}", "not-found")
    if drop:
        now_state = state()
        missing = [i for i in item if (now_state.get((dataset_id, i)) or {}).get("action") != "pick"]
        if missing:
            die(f"not waiting, so nothing to drop: {', '.join(missing[:8])} (evh dataset picks)", "not-found")
        append(
            [
                {
                    "action": "drop",
                    "item": i,
                    "from": dataset_id,
                    "by": stated(),
                    "actor": actor(),
                }
                for i in item
            ]
        )
        return {"action": "drop", "dataset_id": dataset_id, "items": list(item)}
    tags = {}
    for t in tag:
        k, sep, v = t.partition("=")
        if not sep or not k:
            die(f"--tag {t!r}: KEY=VALUE", "bad-argument")
        tags[k] = v
    for t in targets:
        if not _store.is_file(DATASETS / f"{dataset_id_ok(t)}.json"):
            die(f"--for {t}: no such dataset", "not-found")
    capture = (ds.get("made_from") or {}).get("capture")
    append(
        [
            {
                "action": "pick",
                "item": i,
                "from": dataset_id,
                "sha256": items[i].get("source_sha256"),
                "capture": capture,
                "for": sorted(set(targets)),
                "tags": tags,
                "note": note or None,
                "by": stated(),
                "actor": actor(),
            }
            for i in item
        ]
    )
    return {
        "action": "pick",
        "dataset_id": dataset_id,
        "items": list(item),
        "targets": sorted(set(targets)),
        "tags": tags,
    }


def say_pick(result: dict[str, Any]) -> str:
    """What was picked or dropped, and where it waits."""
    ds = result["dataset_id"]
    if result["action"] == "drop":
        return f"dropped {len(result['items'])} pick(s) of {ds}"
    where = f" for {', '.join(result['targets'])}" if result["targets"] else " (no target yet)"
    return f"picked {len(result['items'])} item(s) of {ds}{where}; evh dataset picks lists what waits"
