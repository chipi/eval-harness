"""Split a dataset into validation and test (RFC-019): two ordinary datasets, each a version of it.

    evh dataset split --dataset-id triage_v1 --test 0.3 --seed 7
    evh dataset split --dataset-id triage_v1 --test 0.3 --seed 7 --key fingerprint
    evh dataset split --dataset-id triage_v1 --test 0.3 --split-by time --key decision_date
    evh dataset split --dataset-id triage_v1 --split-by time --key decision_date --at 2026-11-07T00:00:00Z --seal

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

import hashlib
from typing import Any

from evaluation_harness import _fields, _seal, _store
from evaluation_harness._actor import stated
from evaluation_harness._common import DATASETS, REFERENCES, dataset_id_ok, die, load_dataset, now, read_json
from evaluation_harness._importers import parse_time
from evaluation_harness.dataset_create import _lineage, _write
from evaluation_harness.ops import legacy


def side(seed: int, key: str, share: float) -> str:
    """validation or test for one key: stable for a seed, whatever else is in the dataset."""
    h = int(hashlib.sha256(f"{seed}:{key}".encode()).hexdigest()[:15], 16) / 16**15
    return "test" if h < share else "validation"


def body(**inputs: Any) -> int:
    """Split a dataset into <D>_validation and <D>_test."""
    args = legacy.namespace(inputs, "dataset-split")
    if args.at is not None and args.split_by != "time":
        die("--at is a time boundary: with --split-by time", "bad-argument")
    if (args.test is None) == (args.at is None):
        die("one of --test (a share) or --at (a time boundary, with --split-by time)", "bad-argument")
    if args.test is not None and not 0 < args.test < 1:
        die("--test is a share between 0 and 1", "bad-argument")
    boundary = parse_time(args.at) if args.at is not None else None
    if args.at is not None and boundary is None:
        die(f"--at {args.at!r}: not an ISO time (2026-11-07T00:00:00Z)", "bad-argument")
    count_by = [f.strip() for f in (args.count_by or "").split(",") if f.strip()]
    if count_by and not args.seal:
        die("--count-by names what a sealed side's counts may show: with --seal", "bad-argument")
    if args.split_by == "time" and not args.key:
        die("--split-by time needs --key: the item field holding each item's date or time", "bad-argument")
    parent = load_dataset(dataset_id_ok(args.dataset_id))
    items = parent["items"]

    def key_of(it: dict) -> str:
        if not args.key:
            return it["item_id"]
        v = (it.get("fields") or {}).get(args.key)
        if v is None:
            die(f"--key {args.key}: item {it['item_id']} has no value for it", "not-found")
        return str(v)

    if args.split_by == "hash":
        assign = {it["item_id"]: side(args.seed, key_of(it), args.test) for it in items}
    elif boundary is not None:
        when = {it["item_id"]: parse_time(key_of(it)) for it in items}
        bad = [i for i, t in when.items() if t is None]
        if bad:
            die(f"--key {args.key}: not an ISO time on {len(bad)} item(s), e.g. {bad[0]}", "invalid-file")
        assign = {i: "test" if t >= boundary else "validation" for i, t in when.items()}  # type: ignore[operator]
    else:
        order = sorted(items, key=lambda it: (key_of(it), it["item_id"]))
        n_held = round(len(order) * args.test)
        newest = {it["item_id"] for it in order[len(order) - n_held :]}
        assign = {it["item_id"]: "test" if it["item_id"] in newest else "validation" for it in items}

    missing = [f for f in count_by if not any(f in (it.get("fields") or {}) for it in items)]
    if missing:
        die(f"--count-by: no item has the field(s) {', '.join(missing)}", "not-found")
    fieldset = _fields.load_fieldset(parent["fieldset"]) if parent.get("fieldset") else None
    share = (
        args.test
        if args.test is not None
        else round(sum(1 for v in assign.values() if v == "test") / len(items), 6)
    )
    rule = {"from": args.dataset_id, "test": share, "split_by": args.split_by, "key": args.key}
    if args.at is not None:
        rule["at"] = args.at
    if args.split_by == "hash":
        rule["seed"] = args.seed
    # Each side gets the parent's references, promoted from the same label sets at the same tiers (owner, 2026-11-19:
    # the 0.8.0 newcomer run copied each side's gold files by hand). A promotion records who made it, so a parent
    # with references is split only by someone named, before anything is written.
    carry = parent_references(args.dataset_id)
    if carry and not stated():
        die(
            f"{args.dataset_id} has {len(carry)} reference(s) ({', '.join(f'{t}/{n}' for t, n, _d, _s in carry)}), "
            "promoted on each side as the split writes it, a decision that records who made it: pass --by person:NAME "
            "(or set EVH_ACTOR)",
            "bad-argument",
        )
    if args.force:
        # `--force` is for a split nothing cites yet: a run is measured on a side's bytes and names it by id.
        from evaluation_harness._runs import runs_on  # noqa: PLC0415

        for part in ("validation", "test"):
            side_id = f"{args.dataset_id}_{part}"
            cited = len(runs_on(side_id, label=None)) if _store.exists(DATASETS / f"{side_id}.json") else 0
            if cited:
                die(
                    f"{side_id} is cited by {cited} run(s): a dataset is frozen, --force is for one nothing cites. "
                    "Make a new version of the parent instead.",
                    "would-overwrite",
                )
    from evaluation_harness.model.datasets import selection_only  # noqa: PLC0415

    # Items already chosen on stay for choosing: neither side of a selection dataset becomes evidence (RFC-042 A).
    chosen_on = {"use": "selection"} if selection_only(args.dataset_id) else {}
    written = []
    open_items = [dict(it) for it in items if assign[it["item_id"]] == "validation"]
    for part in ("validation", "test"):
        out_id = f"{args.dataset_id}_{part}"
        out = DATASETS / f"{dataset_id_ok(out_id)}.json"
        if _store.exists(out) and not args.force:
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
            f"{part} of {args.dataset_id}: {len(mine)} of {len(items)} item(s), split by {args.split_by}"
            + (f" on {args.key}" if args.key else ""),
            parent.get("source_dir", ""),
            _lineage(args.dataset_id, out_id, mine),
            {"split": {**rule, "part": part}}
            | chosen_on
            | (
                {
                    "sealed": {
                        "at": now(),
                        "open_side": f"{args.dataset_id}_validation",
                        "open_sha256": _seal.items_digest(open_items),
                        **({"count_by": count_by} if count_by else {}),
                    }
                }
                if args.seal and part == "test"
                else {}
            ),
            licence=parent.get("licence"),
            source=parent.get("source") or {},
        )
        written.append((out_id, len(mine)))
    for out_id, n in written:
        print(
            f"data/datasets/{out_id}.json  ({n} item(s))"
            + (
                "  SEALED: no run, score or label until evh heldout unseal"
                if args.seal and out_id.endswith("_test")
                else ""
            )
        )
    counts = dict(written)
    n_val, n_test = counts[f"{args.dataset_id}_validation"], counts[f"{args.dataset_id}_test"]
    print(f"  split: {n_val} validation and {n_test} test of {len(items)} item(s)", end="")
    if args.split_by == "hash":
        print(
            f"; you asked for a {args.test:g} test share, a hash split is approximate: each item picks its side on "
            "its own and nothing counts them"
        )
    else:
        print()
    for out_id, _n in written:
        _promote_on_side(args, out_id, carry, sealed=args.seal and out_id.endswith("_test"))
    return 0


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


def _promote_on_side(args: Any, side_id: str, carry: list[tuple[str, str, str, str]], sealed: bool) -> None:
    """Promote each of the parent's references on one side, from the same label set at the same tier; a sealed side
    gets none (nothing is labelled on it until it is unsealed): the command that promotes it then is printed."""
    from evaluation_harness import reference_promote  # noqa: PLC0415

    for tier, name, set_ds, set_name in carry:
        side_name = name.replace(args.dataset_id, side_id) if args.dataset_id in name else f"{name}_{side_id}"
        cmd = (
            f'evh reference promote --dataset-id {side_id} --labels {set_ds}/{set_name} --tier {tier} --reason "…"'
            + (f" --name {side_name}" if side_name != side_id else "")
        )
        if sealed:
            print(f"  {tier}/{side_name}: not promoted on the sealed side; once it is unsealed: {cmd}")
            continue
        if _store.exists(REFERENCES / tier / side_name / "manifest.json"):
            print(f"  {tier}/{side_name}: kept as it is (a reference is never overwritten)")
            continue
        reference_promote.body(
            dataset_id=side_id,
            labels=f"{set_ds}/{set_name}",
            tier=tier,
            reason=f"{args.dataset_id}'s {tier} reference ({tier}/{name}, from {set_ds}/{set_name}), split: the same "
            f"labels on this side's items.",
            name=None if side_name == side_id else side_name,
            items=None,
        )
