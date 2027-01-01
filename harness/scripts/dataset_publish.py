"""Publish a dataset where a source can write it: a new repo, checked by reading it back (PLAN_0.8.0 P1).

    evh dataset publish D --to huggingface --query '{"repo": "owner/name"}'       private
    evh dataset publish D --to huggingface --query '{"repo": "owner/name", "public": true}'

The items must be materialized here (their bytes are what is written, each checked against its sha256 first). A
dataset whose text is hidden is refused: publishing is the one thing hidden text never allows. The source writes the
items, the record and the card in one commit, reads them back, and the record keeps where it went (`published`:
provider, repo, revision, url, private, when, each file's sha256); no new version, the items are the same.
A dataset that names its `readers` is refused too (RFC-044 C): publishing would hand it to anyone.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from evaluation_harness import _sources, _store
from evaluation_harness._common import (
    DATASETS,
    dataset_id_ok,
    die,
    item_path,
    now,
    read_json,
    write_json,
)
from evaluation_harness.model import datasets as _datasets


def body(*, dataset_id: str, to: str, query: str) -> dict[str, Any]:
    """Publish one dataset through a source's publish(), and record where it went."""
    f = DATASETS / f"{dataset_id_ok(dataset_id)}.json"
    if not _store.is_file(f):
        die(f"no dataset {dataset_id!r} (evh dataset list lists them)", "not-found")
    record = read_json(f)
    if record.get("text") == "hidden":
        die(f"{dataset_id}: its text is hidden; a hidden dataset is never published", "not-public")
    if why := _datasets.lineage_problem({**record, "dataset_id": dataset_id}):
        die(f"{why}; no one may read {dataset_id} until it is fixed, so it is not published", "not-allowed")
    names, origins, missing = _datasets.lineage_readers({**record, "dataset_id": dataset_id})
    if missing and _datasets.readers_of(record) is None:
        die(
            f"{dataset_id} is made from {', '.join(missing)}, which is not in this project: who may read it cannot "
            "be told, so it is not published",
            "not-allowed",
        )
    if names is not None:
        where = [o for o in origins if o != dataset_id]
        die(
            f"{dataset_id} may be read only by {', '.join(names)}"
            + (f" (readers it has from {', '.join(where)})" if where else "")
            + ": a dataset that names its readers is never published (it would leave the machine for anyone). "
            f"Clear them first: evh dataset set {', '.join(where or [dataset_id])} --readers open",
            "not-allowed",
        )
    try:
        query_doc = json.loads(query)
    except ValueError as e:
        die(f"--query is not JSON: {e}", "bad-argument")
    cls, _path = _sources.resolve(to)
    if not callable(getattr(cls, "publish", None)):
        die(f"--to {to}: that source cannot publish (it has no publish())", "bad-argument")
    items, bad = [], []
    for it in record.get("items") or []:
        p = item_path(dataset_id, it["item_id"])
        if p is None:
            bad.append(f"{it['item_id']}: not materialized here")
            continue
        data = _store.read_bytes(p)
        if hashlib.sha256(data).hexdigest() != it["source_sha256"]:
            bad.append(f"{it['item_id']}: its bytes are not its sha256")
            continue
        items.append((it, data))
    if bad:
        die(
            f"{len(bad)} item(s) cannot be published: "
            + "; ".join(bad[:5])
            + f" (evh dataset materialize {dataset_id} first)",
            "not-materialized",
        )
    try:
        got = cls({}).publish(record, items, query_doc)
    except Exception as e:  # noqa: BLE001 — every failure of the publish (the Hub's own errors too) is the same refusal
        if "exists" in str(e):
            die(f"--to {to}: {e}", "would-overwrite")
        die(f"--to {to}: {e}", "failed")
    at = now()
    record.setdefault("published", []).append({**got, "at": at})
    write_json(f, record)
    return {
        "dataset_id": dataset_id,
        "to": to,
        "repo": got["repo"],
        "revision": got["revision"],
        "private": bool(got.get("private")),
        "url": got["url"],
        "n_items": len(items),
        "at": at,
    }


def say_publish(result: dict[str, Any]) -> str:
    """Where the dataset went, its revision and visibility, and its url."""
    return (
        f"{result['dataset_id']}: published to {result['repo']} at {result['revision']} "
        f"({'private' if result['private'] else 'public'}), {result['n_items']} item(s), "
        "every file read back and matching\n"
        f"  {result['url']}"
    )
