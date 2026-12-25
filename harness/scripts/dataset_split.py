"""Split a dataset into validation and test (RFC-019): two ordinary datasets, each a version of it.

    evh dataset split triage_v1 --test 0.3 --seed 7
    evh dataset split triage_v1 --test 0.3 --seed 7 --key fingerprint
    evh dataset split triage_v1 --test 0.3 --split-by time --key decision_date
    evh dataset split triage_v1 --split-by time --key decision_date --at 2026-11-07T00:00:00Z --seal

Writes <D>_validation and <D>_test. They point at the parent's own source files (nothing is copied),
record the parent as `derived_from` (with the items each leaves out) and the rule as `split`, and a
goal names them with the roles it has today.

--split-by hash (default): an item goes to test when the hash of (seed, its key) falls below the share.
The key is the item id, or with --key an item field, so all items sharing a value (one fingerprint)
land on one side. Items keep their side in every later version, and new items fall in proportion. The share is
approximate: each item's hash picks its side on its own, nothing counts them (--test 0.4 on 20 items can give 10 and 10).
--split-by time: the newest share by --key (a date or time field) is test, or with --at every item at or after
that time. --seal holds the test side out (_seal): nothing runs, is scored or labelled on it until
`evh heldout unseal` names a candidate system whose hypothesis is committed.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
from typing import Any

from evaluation_harness import _fields, _seal, _store
from evaluation_harness._actor import stated
from evaluation_harness._common import DATASETS, REFERENCES, dataset_id_ok, die, load_dataset, now, read_json
from evaluation_harness._importers import parse_time
from evaluation_harness.dataset_create import _lineage, _write


def side(seed: int, key: str, share: float) -> str:
    """validation or test for one key: stable for a seed, whatever else is in the dataset."""
    h = int(hashlib.sha256(f"{seed}:{key}".encode()).hexdigest()[:15], 16) / 16**15
    return "test" if h < share else "validation"


def _checked_args(
    *,
    test: float | None,
    split_by: str,
    key: str | None,
    at: str | None,
    seal: bool,
    count_by: str | None,
) -> tuple[_dt.datetime | None, list[str]]:
    """The --at boundary (None without it) and the --count-by fields, once the arguments agree."""
    if at is not None and split_by != "time":
        die("--at is a time boundary: with --split-by time", "bad-argument")
    if (test is None) == (at is None):
        die("one of --test (a share) or --at (a time boundary, with --split-by time)", "bad-argument")
    if test is not None and not 0 < test < 1:
        die("--test is a share between 0 and 1", "bad-argument")
    boundary = parse_time(at) if at is not None else None
    if at is not None and boundary is None:
        die(f"--at {at!r}: not an ISO time (2026-11-07T00:00:00Z)", "bad-argument")
    count_fields = [f.strip() for f in (count_by or "").split(",") if f.strip()]
    if count_fields and not seal:
        die("--count-by names what a sealed side's counts may show: with --seal", "bad-argument")
    if split_by == "time" and not key:
        die("--split-by time needs --key: the item field holding each item's date or time", "bad-argument")
    return boundary, count_fields


def _assignment(
    items: list[dict],
    *,
    split_by: str,
    boundary: _dt.datetime | None,
    key: str | None,
    seed: int,
    test: float | None,
) -> dict[str, str]:
    """Which side each item goes to, by item id."""

    def key_of(it: dict) -> str:
        if not key:
            return it["item_id"]
        v = (it.get("fields") or {}).get(key)
        if v is None:
            die(f"--key {key}: item {it['item_id']} has no value for it", "not-found")
        return str(v)

    if split_by == "hash":
        assign = {it["item_id"]: side(seed, key_of(it), float(test or 0)) for it in items}
    elif boundary is not None:
        when = {it["item_id"]: parse_time(key_of(it)) for it in items}
        bad = [i for i, t in when.items() if t is None]
        if bad:
            die(f"--key {key}: not an ISO time on {len(bad)} item(s), e.g. {bad[0]}", "invalid-file")
        assign = {i: "test" if t >= boundary else "validation" for i, t in when.items()}  # type: ignore[operator]
    else:
        order = sorted(items, key=lambda it: (key_of(it), it["item_id"]))
        n_held = round(len(order) * float(test or 0))
        newest = {it["item_id"] for it in order[len(order) - n_held :]}
        assign = {it["item_id"]: "test" if it["item_id"] in newest else "validation" for it in items}
    return assign


def _refuse_cited(dataset_id: str) -> None:
    """Refuse --force on a side that a run cites."""
    # `--force` is for a split nothing cites yet: a run is measured on a side's bytes and names it by id.
    from evaluation_harness._runs import runs_on  # noqa: PLC0415

    for part in ("validation", "test"):
        side_id = f"{dataset_id}_{part}"
        cited = len(runs_on(side_id, label=None)) if _store.exists(DATASETS / f"{side_id}.json") else 0
        if cited:
            die(
                f"{side_id} is cited by {cited} run(s): a dataset is frozen, --force is for one nothing cites. "
                "Make a new version of the parent instead.",
                "would-overwrite",
            )


def _write_sides(
    dataset_id: str,
    parent: dict[str, Any],
    assign: dict[str, str],
    *,
    rule: dict[str, Any],
    fieldset: Any,
    split_by: str,
    key: str | None,
    seal: bool,
    count_fields: list[str],
    force: bool,
) -> list[tuple[str, int]]:
    """Write the validation and the test side: each one's id and item count."""
    from evaluation_harness.model.datasets import selection_only  # noqa: PLC0415

    items = parent["items"]
    # Items already chosen on stay for choosing: neither side of a selection dataset becomes evidence (RFC-042 A).
    chosen_on = {"use": "selection"} if selection_only(dataset_id) else {}
    written = []
    open_items = [dict(it) for it in items if assign[it["item_id"]] == "validation"]
    for part in ("validation", "test"):
        out_id = f"{dataset_id}_{part}"
        out = DATASETS / f"{dataset_id_ok(out_id)}.json"
        if _store.exists(out) and not force:
            die(
                f"{out} already exists: a dataset is frozen. --force if nothing cites it yet.",
                "would-overwrite",
            )
        mine = [dict(it) for it in items if assign[it["item_id"]] == part]
        if not mine:
            die(f"the {part} side is empty: a larger dataset or another share", "not-enough")
        _write(
            out,
            out_id,
            mine,
            read_json(out) if _store.exists(out) else {},
            fieldset,
            f"{part} of {dataset_id}: {len(mine)} of {len(items)} item(s), split by {split_by}"
            + (f" on {key}" if key else ""),
            parent.get("source_dir", ""),
            _lineage(dataset_id, out_id, mine),
            {"split": {**rule, "part": part}}
            | chosen_on
            | (
                {
                    "sealed": {
                        "at": now(),
                        "open_side": f"{dataset_id}_validation",
                        "open_sha256": _seal.items_digest(open_items),
                        **({"count_by": count_fields} if count_fields else {}),
                    }
                }
                if seal and part == "test"
                else {}
            ),
            licence=parent.get("licence"),
            source=parent.get("source") or {},
        )
        written.append((out_id, len(mine)))
    return written


def body(
    *,
    dataset_id: str,
    test: float | None,
    split_by: str,
    key: str | None,
    seed: int,
    at: str | None,
    seal: bool,
    count_by: str | None,
    force: bool,
) -> dict[str, Any]:
    """Split a dataset into <D>_validation and <D>_test."""
    boundary, count_fields = _checked_args(
        test=test, split_by=split_by, key=key, at=at, seal=seal, count_by=count_by
    )
    parent = load_dataset(dataset_id_ok(dataset_id))
    items = parent["items"]

    assign = _assignment(items, split_by=split_by, boundary=boundary, key=key, seed=seed, test=test)

    missing = [f for f in count_fields if not any(f in (it.get("fields") or {}) for it in items)]
    if missing:
        die(f"--count-by: no item has the field(s) {', '.join(missing)}", "not-found")
    if count_fields:
        from evaluation_harness.sealed_counts import refuse_names  # noqa: PLC0415

        refuse_names([it for it in items if assign.get(it["item_id"]) == "test"], count_fields)
    fieldset = _fields.load_fieldset(parent["fieldset"]) if parent.get("fieldset") else None
    share = (
        test if test is not None else round(sum(1 for v in assign.values() if v == "test") / len(items), 6)
    )
    rule = {"from": dataset_id, "test": share, "split_by": split_by, "key": key}
    if at is not None:
        rule["at"] = at
    if split_by == "hash":
        rule["seed"] = seed
    # Each side gets the parent's references, promoted from the same label sets at the same tiers (owner, 2026-11-19:
    # otherwise each side's gold files are copied by hand). A promotion records who made it, so a parent
    # with references is split only by someone named, before anything is written.
    carry = parent_references(dataset_id)
    if carry and not stated():
        die(
            f"{dataset_id} has {len(carry)} reference(s) ({', '.join(f'{t}/{n}' for t, n, _d, _s in carry)}), "
            "promoted on each side as the split writes it, a decision that records who made it: pass --by person:NAME "
            "(or set EVH_ACTOR)",
            "bad-argument",
        )
    if force:
        _refuse_cited(dataset_id)
    written = _write_sides(
        dataset_id,
        parent,
        assign,
        rule=rule,
        fieldset=fieldset,
        split_by=split_by,
        key=key,
        seal=seal,
        count_fields=count_fields,
        force=force,
    )
    counts = dict(written)
    promoted = [
        entry
        for out_id, _n in written
        for entry in _promote_on_side(dataset_id, out_id, carry, sealed=seal and out_id.endswith("_test"))
    ]
    return {
        "dataset_id": dataset_id,
        "sides": [
            {"dataset_id": out_id, "items": n, "sealed": bool(seal and out_id.endswith("_test"))}
            for out_id, n in written
        ],
        "validation": counts[f"{dataset_id}_validation"],
        "test": counts[f"{dataset_id}_test"],
        "items": len(items),
        "split_by": split_by,
        "test_share": test,
        "references": promoted,
    }


def say_split(r: dict[str, Any]) -> str:
    """The two sides written, how the items split, and each reference carried onto a side (or why it was not)."""
    from evaluation_harness.reference_promote import say_promote  # noqa: PLC0415

    lines = [
        f"data/datasets/{s['dataset_id']}.json  ({s['items']} item(s))"
        + ("  SEALED: no run, score or label until evh heldout unseal" if s["sealed"] else "")
        for s in r["sides"]
    ]
    split = f"  split: {r['validation']} validation and {r['test']} test of {r['items']} item(s)"
    if r["split_by"] == "hash":
        split += (
            f"; you asked for a {r['test_share']:g} test share, a hash split is approximate: each item picks its side on "
            "its own and nothing counts them"
        )
    lines.append(split)
    for ref in r["references"]:
        if ref["outcome"] == "sealed":
            lines.append(
                f"  {ref['reference']}: not promoted on the sealed side; once it is unsealed: {ref['command']}"
            )
        elif ref["outcome"] == "kept":
            lines.append(f"  {ref['reference']}: kept as it is (a reference is never overwritten)")
        else:
            lines.append(say_promote(ref["promoted"]))
    return "\n".join(lines)


def parent_references(dataset_id: str) -> list[tuple[str, str, str, str]]:
    """The dataset's references promoted from a label set: (tier, name, the set's dataset, the set's name)."""
    out = []
    for m in sorted(_store.glob(REFERENCES, "*/*/manifest.json")):
        doc = read_json(m)
        frm = doc.get("promoted_from") or {}
        if doc.get("dataset_id") == dataset_id and frm.get("labels"):
            out.append(
                (m.parent.parent.name, m.parent.name, frm.get("dataset_id") or dataset_id, frm["labels"])
            )
    return out


def _promote_on_side(
    dataset_id: str, side_id: str, carry: list[tuple[str, str, str, str]], sealed: bool
) -> list[dict[str, Any]]:
    """Promote each of the parent's references on one side, from the same label set at the same tier; a sealed side
    gets none (nothing is labelled on it until it is unsealed): the command that promotes it then is kept."""
    from evaluation_harness import reference_promote  # noqa: PLC0415

    out: list[dict[str, Any]] = []
    for tier, name, set_ds, set_name in carry:
        side_name = name.replace(dataset_id, side_id) if dataset_id in name else f"{name}_{side_id}"
        cmd = f'evh reference promote {side_id} --labels {set_ds}/{set_name} --tier {tier} --reason "…"' + (
            f" --name {side_name}" if side_name != side_id else ""
        )
        entry: dict[str, Any] = {"side": side_id, "reference": f"{tier}/{side_name}", "command": cmd}
        if sealed:
            out.append({**entry, "outcome": "sealed"})
            continue
        if _store.exists(REFERENCES / tier / side_name / "manifest.json"):
            out.append({**entry, "outcome": "kept"})
            continue
        promoted = reference_promote.body(
            dataset_id=side_id,
            labels=f"{set_ds}/{set_name}",
            tier=tier,
            reason=f"{dataset_id}'s {tier} reference ({tier}/{name}, from {set_ds}/{set_name}), split: the same "
            f"labels on this side's items.",
            items=[],
            name=None if side_name == side_id else side_name,
        )
        out.append({**entry, "outcome": "promoted", "promoted": promoted})
    return out
