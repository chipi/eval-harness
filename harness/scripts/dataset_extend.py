"""The next version of a governed dataset, from its items and the picks you choose (RFC-023, ADR-0023).

    evh dataset extend orrery_triage_v1_labelled --as orrery_triage_v2_labelled --picks
    evh dataset extend orrery_triage_v1_labelled --as orrery_triage_v2_labelled \\
        --pick orrery-ORRERY-PROD-2A-… --pick orrery_triage_2026_12:orrery-ORRERY-PROD-3C-…

V2 is V1's items plus the chosen picks: --picks takes every pick waiting for V1; --pick takes one (ITEM, or
DATASET:ITEM when two datasets hold that id), whatever its target. Each picked item is copied from its dataset as it
was picked (its sha256 is checked), and V2 records where every added item came from (`extended_from`: V1, and per
item its dataset, capture and note), with the lineage dataset-create --from records. The picks used leave the
waiting list. V2 keeps V1's field set, tags and selection-only mark (a picked item keeps its fields only when its dataset has the same
field set), and its text is hidden when V1's or any picked item's is. Its `readers` are those V1 and every dataset a pick
comes from admit (RFC-044 C); with none in common it is refused. Nothing is promoted: an item's labels follow
it by its sha256; promote the ones you choose (evh reference promote).
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _events, _items, _store
from evaluation_harness._common import (
    DATASETS,
    SOURCES,
    dataset_id_ok,
    die,
    how,
    load_dataset,
    sha256,
)
from evaluation_harness._picks import append, waiting
from evaluation_harness.dataset_create import _fieldset, _lineage, _lineage_line, _relative_source_dir, _write
from evaluation_harness.model import datasets as _datasets


def _chosen_picks(dataset: str, picks: bool, pick: list[Any]) -> list[dict[str, Any]]:
    """The waiting picks to add: every one for `dataset` with `picks`, else the one each `pick` names."""
    pool = waiting()
    if picks:
        chosen = [p for p in pool if dataset in (p.get("for") or [])]
        if not chosen:
            die(f"no pick is waiting for {dataset} (evh dataset picks --for {dataset})", "not-found")
    else:
        chosen = []
        for spec in pick:
            ds_id, _, item = (
                spec.rpartition(":") if ":" in spec and not spec.startswith(":") else ("", "", spec)
            )
            hits = [p for p in pool if p["item"] == item and (not ds_id or p["from"] == ds_id)]
            if not hits and ds_id:
                # An item id may itself contain ':' (a fingerprint and a time): try the whole spec as the id.
                hits = [p for p in pool if p["item"] == spec]
            if not hits:
                die(f"--pick {spec}: not waiting (evh dataset picks)", "not-found")
            if len(hits) > 1:
                die(
                    f"--pick {spec}: waiting from {len(hits)} datasets; name one: DATASET:ITEM",
                    "bad-argument",
                )
            chosen.append(hits[0])
    return chosen


def _copy_v1(v1: dict[str, Any], dataset: str, src: Any) -> list[dict]:
    """Copy V1's source files into `src`; its items."""
    v1_src = _datasets.source_dir(v1)
    items: list[dict] = []
    for it in v1.get("items") or []:
        p = v1_src / it.get("source_path", it["item_id"])
        if not _store.is_file(p):
            die(
                f"{dataset}: no source file {p} for {it['item_id']}; fetch or materialize it first",
                "not-materialized",
            )
        _store.copy_file(p, src / it["source_path"])
        items.append(dict(it))
    return items


def _add_picked(
    v1: dict[str, Any],
    dataset: str,
    chosen: list[dict[str, Any]],
    v1_items: dict[str, Any],
    src: Any,
    items: list[dict],
) -> tuple[list[dict[str, Any]], bool]:
    """Copy each chosen pick into `src` and `items`: (where each added item came from, whether the text is hidden)."""
    added, hidden = [], v1.get("text") == "hidden"
    for p in chosen:
        ds = load_dataset(p["from"])
        it = next((x for x in ds.get("items") or [] if x["item_id"] == p["item"]), None)
        if it is None:
            die(f"{p['from']} no longer has {p['item']}", "mismatch")
        if p["item"] in v1_items:
            if v1_items[p["item"]].get("source_sha256") == it.get("source_sha256"):
                _events.say(f"  {p['item']} is already in {dataset}: kept once")
                continue
            die(f"{p['item']} is in {dataset} with other content: an id names one item", "mismatch")
        f = _datasets.source_dir(ds) / it.get("source_path", it["item_id"])
        if not _store.is_file(f) or sha256(f) != p.get("sha256"):
            die(
                f"{p['from']}/{p['item']}: its file is not the one picked (missing, or changed since)",
                "mismatch",
            )
        _store.copy_file(f, src / it["source_path"])
        new = {k: it[k] for k in ("item_id", "source_path", "source_sha256") if k in it}
        if it.get("fields") and ds.get("fieldset") == v1.get("fieldset"):
            new["fields"] = it["fields"]
        items.append(new)
        hidden = hidden or ds.get("text") == "hidden"
        added.append(
            {"item_id": p["item"], "from": p["from"], "capture": p.get("capture"), "note": p.get("note")}
        )
    return added, hidden


def _readers_of_extension(
    dataset_id: str, v1: dict[str, Any], chosen: list[dict[str, Any]]
) -> list[str] | None:
    """Who may read the next version (RFC-044 C): those V1 and every dataset a pick comes from admit; refused, before
    anything is copied, when no one is. Items come into a dataset only with the readers they had."""
    readers = _datasets.meet(
        _datasets.effective_readers(v1),
        *(_datasets.effective_readers(load_dataset(p["from"])) for p in chosen),
    )
    if readers is not None and not readers:
        die(
            f"{dataset_id}: {v1['dataset_id']} and the datasets the picks come from may be read by no system in "
            "common: the extension's readers would be none",
            "not-allowed",
        )
    return readers


def _content_of_extension(
    dataset_id: str, v1: dict[str, Any], chosen: list[dict[str, Any]], items: list[dict], src: Any
) -> str | None:
    """What the next version's items are (RFC-044 B): bytes when V1 or any dataset a pick comes from is; else V1's, which
    `_write` takes from its lineage. A text version is refused an added item that is not UTF-8 (a pick from a dataset
    made before 0.9.0 may hold one)."""
    kinds = {_items.content_of(v1), *(_items.content_of(load_dataset(p["from"])) for p in chosen)}
    if _items.BYTES in kinds:
        return _items.BYTES
    if _items.content_of(v1) == _items.TEXT:
        _items.Reader({"content": _items.TEXT, "dataset_id": dataset_id}).scan(items, src)
    return None


def body(
    *,
    dataset: str,
    dataset_id: str,
    picks: bool,
    pick: list[Any],
    description: str | None,
) -> dict[str, Any]:
    """Make the next version of a dataset from it and chosen picks."""
    v1 = load_dataset(dataset)
    out = DATASETS / f"{dataset_id_ok(dataset_id)}.json"
    if _store.exists(out):
        die(f"{out} exists: a version is a new dataset; name it another way", "would-overwrite")
    src = SOURCES / dataset_id
    if _store.exists(src) and any(_store.iterdir(src)):
        die(f"{src} exists and is not empty", "would-overwrite")
    chosen = _chosen_picks(dataset, picks, pick)
    readers = _readers_of_extension(dataset_id, v1, chosen)
    v1_items = {it["item_id"]: it for it in v1.get("items") or []}
    # `src` is empty or absent (checked above): this command's own. A refusal past here leaves nothing behind.
    _store.mkdir(src, parents=True, exist_ok=True)
    try:
        items = _copy_v1(v1, dataset, src)
        added, hidden = _add_picked(v1, dataset, chosen, v1_items, src, items)
        if not added:
            die("no item to add: every chosen pick is already in V1", "not-enough")
        lineage = _lineage(dataset, dataset_id, items)
        content = _content_of_extension(dataset_id, v1, chosen, items, src)
    except SystemExit:
        _store.rmtree(src, ignore_errors=True)
        raise
    _write(
        out,
        dataset_id,
        items,
        {},
        _fieldset(v1.get("fieldset")),
        description or f"{dataset} and {len(added)} picked item(s)",
        _relative_source_dir(src),
        lineage,
        {
            "extended_from": {"dataset": dataset, "picks": added},
            **({"tags": v1["tags"]} if v1.get("tags") else {}),
            **({"text": "hidden"} if hidden else {}),
            **({"readers": readers} if readers is not None else {}),
            **({"use": "selection"} if _datasets.selection_only(dataset) else {}),
        },
        licence=v1.get("licence"),
        source=v1.get("source") or {},
        content=content,
    )
    append([{"action": "used", "item": a["item_id"], "from": a["from"], "into": dataset_id} for a in added])
    return {
        "dataset_id": dataset_id,
        "dataset": dataset,
        "path": str(out.relative_to(DATASETS.parents[1])),
        "n_items": len(items),
        "from_v1": len(v1_items),
        "added": added,
        "lineage": lineage,
        "hidden": hidden,
    }


def say_extend(result: dict[str, Any]) -> str:
    """The new version's file with its item counts, its lineage, and the next command."""
    out = [
        (
            f"{result['path']}  ({result['n_items']} item(s): {result['from_v1']} of {result['dataset']}, "
            f"{len(result['added'])} picked)"
        ),
        _lineage_line(result["lineage"]),
        "Next: "
        + how(
            f"evh dataset materialize {result['dataset_id']}",
            f"make dataset-materialize DATASET_ID={result['dataset_id']}",
        ),
    ]
    return "\n".join(out)
