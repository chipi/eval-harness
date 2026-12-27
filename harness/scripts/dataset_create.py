"""Freeze a selection of source items into a dataset.

A dataset is not "the data". It is a NAMED, FROZEN selection plus the hash of
every item in it — which is what makes two runs comparable. The `dataset_id` is
the comparison contract:

    A metric compared across two different dataset_ids is not a comparison.
    It is a coincidence.

Sources are immutable. If an item changes, that is a NEW dataset (`_v2`), never
an edit in place — every number already published was measured on the old bytes.

    evh dataset create smoke_v1
    evh dataset create smoke_v1 --limit 3 --tag quick

Items can carry fields a project declares (ADR-0003), and can live at a URL:

    --fieldset tickets --fields fields.csv     values by item_id, typed by data/fields/tickets.yaml
    --manifest items.csv                       one row per item: item_id, source_url (and
                                               source_sha256 to pin it; without it the bytes are
                                               fetched and pinned now); other columns are fields
    --fields-from-item                         JSON items: each field's value is read from the item
                                               itself (a field's `from` pointer, `reduce: count`)
    --update-fields --fields fields.csv        new values on an existing dataset whose items are
                                               unchanged: fields are not its identity, so no run
                                               measured on it is invalidated; with --fields-from-item
                                               instead of --fields, read again from the items' frozen bytes

    --use selection                            a dataset for choosing (a checkpoint, a prompt), never for
                                               evidence: its runs leave the cross-dataset views and cannot be
                                               promoted (RFC-042 A); the validation side of a split is one already
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from evaluation_harness import (
    _card,
    _dataset_version,
    _events,
    _fetch,
    _fields,
    _items,
    _licences,
    _source,
    _sources,
    _store,
)
from evaluation_harness._common import (
    DATASETS,
    ROOT,
    SOURCES,
    dataset_id_ok,
    die,
    how,
    now,
    read_json,
    sha256,
    write_json,
)
from evaluation_harness.model import datasets as _datasets


def _relative_source_dir(source_dir: Path) -> str:
    """``source_dir`` relative to the harness root, or its bare name if it lies outside.

    Never an absolute path: a dataset is copied between machines and checked into git, and
    the directory it was built from is not a property of the host that built it.
    """
    try:
        return source_dir.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return source_dir.name


def _recorded_source_dir(source_dir: Path, dataset_id: str, rels: list[str]) -> str:
    """The `source_dir` a dataset records: the folder, relative to the project, when it lies inside it. A folder outside
    it has the item files `rels` copied into data/sources/<id>/, byte for byte, and that is recorded: a bare folder
    name read nothing anywhere else, so the dataset could not be materialized. Refused, before anything is written,
    when data/sources/<id>/ already holds other content."""
    try:
        source_dir.resolve().relative_to(ROOT)
        return _relative_source_dir(source_dir)
    except ValueError:
        pass
    if not rels:
        return ""
    dest = SOURCES / dataset_id
    have = {p.relative_to(dest).as_posix() for p in _store.rglob(dest, "*") if _store.is_file(p)}
    if have and (
        have != set(rels)
        or any(_store.read_bytes(dest / r) != _store.read_bytes(source_dir / r) for r in rels)
    ):
        die(
            f"{dest} already holds other content than the {len(rels)} item file(s) of {source_dir}: items copied "
            "from a folder outside the project go there. Move it, or name the dataset differently.",
            "would-overwrite",
        )
    for r in rels:
        _store.mkdir((dest / r).parent, parents=True, exist_ok=True)
        _store.write_bytes(dest / r, _store.read_bytes(source_dir / r))
    where = dest.relative_to(ROOT).as_posix()
    _events.say(
        f"  copied {len(rels)} item file(s) from {source_dir.resolve()} to {where}/ (the dataset reads them there)"
    )
    return where


def _identity(items: list) -> list:
    """What freezes a dataset: each item's id, bytes and where they come from. Not its fields."""
    keys = ("item_id", "source_path", "source_url", "source_sha256")
    return [{k: it.get(k) for k in keys} for it in items]


def _fieldset(fieldset_id):
    """The named field set, checked against its schema; None when none is named."""
    if not fieldset_id:
        return None
    fs = _fields.load_fieldset(fieldset_id)
    if fs is None:
        die(
            f"no field set {fieldset_id!r}: expected {_fields.fieldset_path(fieldset_id)}\n"
            "  Declare the fields there first (schemas/fieldset.schema.json, docs: CONCEPTS, item fields).",
            "not-found",
        )
    problems = _fields.fieldset_problems(fieldset_id, fs)
    if problems:
        die(f"{_fields.fieldset_path(fieldset_id)}: {problems[0]}", "invalid-file")
    return fs


def _attach(items: list, fieldset: dict, path: Path) -> None:
    """Put the values in `path` (rows keyed by item_id) on the matching items, typed."""
    if not _store.is_file(path):
        die(f"no fields file at {path}", "not-found")
    by_id = {it["item_id"]: it for it in items}
    bad = []
    for n, row in enumerate(_fields.read_rows(path), 1):
        iid = str(row.get("item_id") or "").strip()
        if iid not in by_id:
            bad.append(f"row {n}: item_id {iid!r} is not an item of this dataset")
            continue
        vals, errs = _fields.values_from(fieldset, row, skip=("item_id",))
        bad += [f"row {n} ({iid}): {e}" for e in errs]
        # An empty cell in a declared column means "this item has no value": it clears one
        # that was there (--update-fields), and on a new dataset leaves it absent.
        cleared = {
            c
            for c, raw in row.items()
            if c in _fields.declared(fieldset) and (raw is None or (isinstance(raw, str) and not raw.strip()))
        }
        merged = {k: v for k, v in by_id[iid].get("fields", {}).items() if k not in cleared}
        merged.update(vals)
        if merged:
            by_id[iid]["fields"] = merged
        else:
            by_id[iid].pop("fields", None)
    if bad:
        die(f"{path}: {len(bad)} problem(s)\n  " + "\n  ".join(bad[:15]), "invalid-file")


def _attach_from_items(items: list, fieldset: dict, read: Callable[[dict], bytes]) -> None:
    """Put the values the items' own JSON holds on the items, typed as `_attach` types a file's rows. Every item file
    is one JSON object (`read` gives an item's bytes); a field set field reads its key, or where its `from` pointer
    lands. A field the item does not hold keeps the value the item had, as a --fields row without that column does."""
    bad = []
    for it in items:
        try:
            doc = json.loads(read(it).decode("utf-8"))
        except ValueError as exc:  # a UnicodeDecodeError is one
            bad.append(f"item {it['item_id']}: not JSON ({exc})")
            continue
        if not isinstance(doc, dict):
            bad.append(f"item {it['item_id']}: is JSON {type(doc).__name__}, not an object")
            continue
        vals, errs = _fields.values_from_item(fieldset, doc)
        bad += [f"item {it['item_id']}: {e}" for e in errs]
        if vals:
            it["fields"] = {**it.get("fields", {}), **vals}
    if bad:
        die(f"--fields-from-item: {len(bad)} problem(s)\n  " + "\n  ".join(bad[:15]), "invalid-file")


def _frozen_reader(record: dict) -> Callable[[dict], bytes]:
    """Each item's bytes as the dataset froze them: its materialized copy, else the folder its record names, the first
    that still hashes to the item's `source_sha256` (a file changed since is not what the dataset measured)."""
    roots = (_datasets.materialized_dir(record["dataset_id"]), _datasets.source_dir(record))

    def read(it: dict) -> bytes:
        rel = it.get("source_path") or it["item_id"]
        seen = False
        for root in roots:
            if _store.is_file(root / rel):
                seen = True
                data = _store.read_bytes(root / rel)
                if not it.get("source_sha256") or hashlib.sha256(data).hexdigest() == it["source_sha256"]:
                    return data
        die(
            f"--fields-from-item: item {it['item_id']} is "
            + ("changed since the dataset was frozen" if seen else "not found")
            + f"; `evh dataset materialize {record['dataset_id']}` says which items and why",
            "not-materialized",
        )

    return read


def _local_refusal(url: str, sha: str) -> str | None:
    """Why a local `source_url` (a path in the project, not an http(s) address) cannot be an item, or None. The harness
    fetches an address to hash it; a local file is not fetched, so the row must bring the hash that pins it, and a
    file that is there must already have it. A file that is not there yet is allowed: validate notes it."""
    why = _fetch.local_problem(url)
    if why:
        return f"{url}: {why}"
    if not sha:
        return (
            f"{url} is a local path, so source_sha256 must pin it (the harness hashes an http(s) address by "
            "fetching it, and does not read a local path to hash it)"
        )
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        return f"source_sha256 {sha!r} is not a sha256"
    f = _fetch.local_file(url)
    if _store.is_file(f) and sha256(f) != sha:
        return f"{url} hashes to {sha256(f)[:12]}, not the pinned {sha[:12]}"
    return None


def _manifest_url(n: int, iid: str, url: str, rel: str, sha: str, item: dict, bad: list) -> int | None:
    """Put a manifest row's `source_url` on its item: how many were fetched and pinned now (0 or 1), None when the
    row is refused (its reason added to `bad`)."""
    pinned = 0
    # A pinned hash is taken as given: materialize fetches and checks it. Without one,
    # the bytes are fetched now and their hash becomes the item's identity.
    got = sha
    if not _fetch.is_web(url):
        why = _local_refusal(url, sha)
        if why:
            bad.append(f"row {n} ({iid}): {why}")
            return None
    elif not got:
        try:
            _, got = _fetch.fetch(url, None)
        except _fetch.FetchError as exc:
            bad.append(f"row {n} ({iid}): {exc}")
            return None
        pinned = 1
    elif len(got) != 64 or any(c not in "0123456789abcdef" for c in got):
        bad.append(f"row {n} ({iid}): source_sha256 {got!r} is not a sha256")
        return None
    item.update(source_path=rel or f"{iid}{_fetch.suffix_of(url)}", source_url=url, source_sha256=got)
    return pinned


def _manifest_columns(n: int, iid: str, row: dict, fieldset, item: dict, bad: list) -> None:
    """A manifest row's other columns, typed as the item's fields; what is wrong with them added to `bad`."""
    known = ("item_id", "source_url", "source_path", "source_sha256")
    extra = {k: v for k, v in row.items() if k not in known}
    if extra and not fieldset:
        bad.append(f"row {n} ({iid}): columns {', '.join(sorted(extra))} need --fieldset to declare them")
    elif fieldset:
        vals, errs = _fields.values_from(fieldset, extra)
        bad += [f"row {n} ({iid}): {e}" for e in errs]
        if vals:
            item["fields"] = vals


def _from_manifest(path: Path, fieldset, source_dir: Path, tags: list) -> list:
    """Items from a manifest: each row an item_id and its source_url (pinned by source_sha256,
    or fetched and pinned now), or a source_path under --source-dir. Other columns are fields."""
    if not _store.is_file(path):
        die(f"no manifest at {path}", "not-found")
    items, bad, pinned = [], [], 0
    for n, row in enumerate(_fields.read_rows(path), 1):
        iid = str(row.get("item_id") or "").strip()
        url, rel = str(row.get("source_url") or "").strip(), str(row.get("source_path") or "").strip()
        sha = str(row.get("source_sha256") or "").strip().lower()
        if not iid:
            bad.append(f"row {n}: no item_id")
            continue
        item: dict = {"item_id": iid}
        if url:
            fetched = _manifest_url(n, iid, url, rel, sha, item, bad)
            if fetched is None:
                continue
            pinned += fetched
        elif rel:
            p = source_dir / rel
            if not _store.is_file(p):
                bad.append(f"row {n} ({iid}): no file {p}")
                continue
            item.update(source_path=rel, source_sha256=sha256(p))
        else:
            bad.append(f"row {n} ({iid}): neither source_url nor source_path")
            continue
        if tags:
            item["tags"] = list(tags)
        _manifest_columns(n, iid, row, fieldset, item, bad)
        items.append(item)
    if len({it["item_id"] for it in items}) != len(items):
        bad.append("an item_id appears more than once")
    if bad:
        die(f"{path}: {len(bad)} problem(s)\n  " + "\n  ".join(bad[:15]), "invalid-file")
    if not items:
        die(f"{path}: no items", "invalid-file")
    if pinned:
        _events.say(f"  pinned {pinned} item(s) now: fetched, and their sha256 recorded")
    return items


def _source_query(query_text: str) -> dict:
    """--query as the object a source takes."""
    import json  # noqa: PLC0415

    try:
        query = json.loads(query_text or "{}")
    except ValueError as e:
        die(f"--query is not JSON: {e}", "bad-argument")
    if not isinstance(query, dict):
        die("--query is a JSON object", "bad-argument")
    return query


def _source_content(it: dict, iid: str, item: dict, out: Path, bad: list) -> bool:
    """Put a source item's text, file or `source_url` on `item`, writing its bytes into `out`; False when the item is
    refused (its reason added to `bad`)."""
    if it.get("text") is not None:
        dest = out / f"{iid}.txt"
        _store.mkdir(dest.parent, parents=True, exist_ok=True)
        _store.write_text(dest, str(it["text"]), encoding="utf-8")
        item.update(source_path=f"{iid}.txt", source_sha256=sha256(dest))
    elif it.get("file"):
        f = Path(it["file"])
        dest = out / f"{iid}{f.suffix}"
        _store.mkdir(dest.parent, parents=True, exist_ok=True)
        _store.copy_file(f, dest)
        item.update(source_path=dest.relative_to(out).as_posix(), source_sha256=sha256(dest))
    elif it.get("source_url"):
        url, pin = str(it["source_url"]), str(it.get("source_sha256") or "")
        if not _fetch.is_web(url):
            why = _local_refusal(url, pin)
            if why:
                bad.append(f"item {iid}: {why}")
                return False
        elif not pin:
            try:
                _, pin = _fetch.fetch(url, None)
            except _fetch.FetchError as exc:
                bad.append(f"item {iid}: {exc}")
                return False
        item.update(source_path=f"{iid}{_fetch.suffix_of(url)}", source_url=url, source_sha256=pin)
    else:
        bad.append(f"item {iid}: no text, file or source_url")
        return False
    return True


def _source_extras(it: dict, iid: str, item: dict, fieldset, answers: dict[str, str], bad: list) -> None:
    """Put a source item's row and fields on `item`, and its answer into `answers`."""
    if it.get("row") is not None:
        item["source_row"] = it["row"]
    if str(it.get("answer") or "").strip():
        answers[iid] = str(it["answer"])
    if it.get("fields"):
        if not fieldset:
            bad.append(f"item {iid}: fields need --fieldset to declare them")
        else:
            vals, errs = _fields.values_from(fieldset, it["fields"])
            bad += [f"item {iid}: {e}" for e in errs]
            if vals:
                item["fields"] = vals


def _from_source(name: str, query_text: str, dataset_id: str, fieldset, force: bool) -> tuple[list, dict]:
    """(items, what the source said) from a dataset source (E5): its items written into data/sources/<id>/, a
    `source_url` one pinned as a manifest's is, its row and fields kept."""
    query = _source_query(query_text)
    cls, _path = _sources.resolve(name)
    src = cls({})
    try:
        said = src.describe(query) or {}
        got = list(src.items(query))
    except (ValueError, OSError) as e:
        die(f"--source {name}: {e}", "invalid-file")
    block = _source.block(said.get("source") or {"provider": name})
    bad = _source.problems(block) + _card.problems(said.get("card") or {})
    out = SOURCES / dataset_id
    if _store.exists(out) and any(_store.iterdir(out)) and not force:
        die(f"{out} has files: the items of another fetch (--force to replace them)", "would-overwrite")
    items, ids = [], set()
    answers: dict[str, str] = {}
    for n, it in enumerate(got, 1):
        iid = str(it.get("item_id") or "")
        if not iid or iid.startswith("/") or ".." in iid.split("/") or iid in ids:
            bad.append(f"item {n}: item_id {iid!r} is empty, a path out of the folder, or repeated")
            continue
        ids.add(iid)
        item: dict = {"item_id": iid}
        if not _source_content(it, iid, item, out, bad):
            continue
        _source_extras(it, iid, item, fieldset, answers, bad)
        items.append(item)
    if bad:
        die(f"--source {name}: {len(bad)} problem(s)\n  " + "\n  ".join(bad[:15]), "invalid-file")
    if not items:
        die(f"--source {name}: no items", "not-found")
    return items, {**said, "source": block, "answers": answers}


def _answer_column(query_text: str) -> str:
    """The expected answer's column the query names (`"answer"`), or "" (a query that is not JSON is the source's to
    refuse)."""
    import json  # noqa: PLC0415

    try:
        query = json.loads(query_text or "{}")
    except ValueError:
        return ""
    return str(query.get("answer") or "") if isinstance(query, dict) else ""


def _write_answers(
    dataset_id: str, name: str, answers: dict[str, str], block: dict, column: str
) -> dict[str, Any]:
    """The answers the data came with, as a label set of source `dataset` (owner, 2026-11-17: the Workbench's "it came
    with one"): which source, which column, at which revision; frozen as every label set is, and promoted to a
    reference by `reference-promote` with who and why."""
    from evaluation_harness import _label_sets  # noqa: PLC0415

    source = {"kind": "dataset", "column": column}
    for k in ("provider", "ref", "url", "revision", "config", "split"):
        if block.get(k) not in (None, ""):
            source[k] = block[k]
    doc = _label_sets.write_set(dataset_id, name, answers, source)
    return {"set": name, "n_items": doc["n_items"], "column": column}


def _lineage(parent_id: str, dataset_id: str, items: list) -> dict:
    """What a new version changes against the dataset it is made from (--from): the item ids
    added, removed, and kept with different bytes."""
    if parent_id == dataset_id:
        die(
            f"--from {parent_id}: a dataset cannot be made from itself; name the new version (e.g. _v2)",
            "bad-argument",
        )
    path = DATASETS / f"{parent_id}.json"
    if not _store.is_file(path):
        die(f"--from {parent_id}: no dataset at {path}", "not-found")
    old = {it["item_id"]: it["source_sha256"] for it in read_json(path).get("items") or []}
    new = {it["item_id"]: it["source_sha256"] for it in items}
    return {
        "dataset_id": parent_id,
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
        "changed": sorted(k for k in new.keys() & old.keys() if new[k] != old[k]),
    }


def _lineage_line(lin: dict) -> str:
    """The line that says what a new version changed against the dataset it is made from."""
    n = {k: len(lin[k]) for k in ("added", "removed", "changed")}
    return (
        f"  derived from {lin['dataset_id']}: {n['added']} added, {n['removed']} removed, "
        f"{n['changed']} changed"
        + ("  (the same items: a new id for the same selection)" if not any(n.values()) else "")
    )


def parent_version(dataset_id: str | None) -> str | None:
    """A dataset's stored version (E3), None when there is no such dataset."""
    path = DATASETS / f"{dataset_id}.json" if dataset_id else None
    return read_json(path).get("version") if path and _store.is_file(path) else None


# The keys _write sets itself; an update passes the record's others through as they are.
_OWN = frozenset(
    ("dataset_id", "version", "description", "created_at", "licence", "source", "source_dir", "fieldset",
     "fields_sha256", "derived_from", "items", "actor")
)  # fmt: skip


def _write(
    out: Path,
    dataset_id: str,
    items: list,
    previous: dict,
    fieldset,
    description: str,
    source_dir: str,
    lineage: dict | None = None,
    extra: dict | None = None,
    licence: str | None = None,
    source: dict | None = None,
    content: str | None = None,
) -> None:
    # A re-create that selects the SAME items keeps its original created_at. Without this
    # the documented first command, `make demo`, rewrites a tracked file on every run and
    # leaves a new clone with a dirty tree — a timestamp presented as a change when nothing
    # about the selection changed. What freezes a dataset is the item hashes; created_at is
    # a label, and it should move when the selection does, not when the clock does (nor when
    # a field is corrected: fields are not the selection).
    unchanged = (
        _identity(previous.get("items") or []) == _identity(items)
        and previous.get("dataset_id") == dataset_id
    )
    created_at = previous.get("created_at") if unchanged and previous.get("created_at") else now()
    if fieldset:
        bad = [p for it in items for p in _fields.problems(fieldset, it["item_id"], it.get("fields") or {})]
        if bad:
            die(f"{len(bad)} field problem(s)\n  " + "\n  ".join(bad[:15]), "invalid-file")
    doc: dict[str, Any] = {
        "dataset_id": dataset_id,
        "version": "",
        "description": description,
        "created_at": created_at,
    }
    if licence:
        doc["licence"] = licence
    if source is None:
        # A fetcher's rows file beside the items (data/sources/<id>.rows.json): where each came from.
        source, rows = _source.from_rows_file(SOURCES / f"{dataset_id}.rows.json", items)
        for it in items:
            if it["item_id"] in rows:
                it["source_row"] = rows[it["item_id"]]
    if source:
        doc["source"] = source
    if source_dir:
        doc["source_dir"] = source_dir
    if fieldset:
        doc["fieldset"] = fieldset["fieldset_id"]
        doc["fields_sha256"] = _fields.digest(items)
    if lineage:
        doc["derived_from"] = lineage
    parent = _parent_record(lineage)
    doc.update(_datasets.inherited(parent))
    if content:  # what the command says the items are, over what the dataset it is made from says
        doc["content"] = content
    doc.update(extra or {})  # optional keys another command records (made_from: dataset-from-capture)
    _carry_readers(doc, dataset_id, previous, parent)
    if doc.get("split"):
        doc["split"] = {**doc["split"], "from_version": parent_version(doc["split"]["from"])}
    doc["version"] = _dataset_version.expected(doc, parent_version)
    from evaluation_harness._actor import actor  # noqa: PLC0415

    # Who wrote this record (RFC-027); a re-create that selects the same items keeps it, as it keeps created_at.
    doc["actor"] = previous["actor"] if unchanged and previous.get("actor") else actor()
    doc["items"] = items
    write_json(out, doc)


def _parent_record(lineage: dict | None) -> dict:
    """The record of the dataset a new version is made from, or {}."""
    path = DATASETS / f"{lineage['dataset_id']}.json" if lineage else None
    return read_json(path) if path and _store.is_file(path) else {}


def _carry_readers(doc: dict[str, Any], dataset_id: str, previous: dict, parent: dict) -> None:
    """A dataset made from another may narrow its readers, never widen them (RFC-044 C): what `doc` names, what the
    dataset it replaces named and what its parent names, whichever of them admit the fewest. The parent's `text` and
    `content` it already took (`inherited`); a hidden parent hides what is made from it."""
    readers = _datasets.meet(
        _datasets.readers_of(doc),
        _datasets.readers_of(previous),
        _datasets.effective_readers(
            {**parent, "dataset_id": (doc.get("derived_from") or {}).get("dataset_id")}
        ),
    )
    if readers is None:
        doc.pop("readers", None)
        return
    if not readers:
        die(
            f"{dataset_id}: the datasets it is made from may be read by no system in common: its readers "
            "would be none (evh dataset set shows each one's)",
            "not-allowed",
        )
    doc["readers"] = readers


def _content_of_new(content: str | None, from_: str | None, previous: dict) -> str:
    """What the items of a dataset being made are (RFC-044 B): what `--content` says, else what the dataset it replaces
    (`--force`) says, else what the dataset it is made `--from` says (a version of pictures is pictures), else text."""
    if content:
        return content
    parent = _parent_record({"dataset_id": from_}) if from_ else {}
    return _items.content_of(previous) or _items.content_of(parent) or _items.TEXT


def _refuse_not_text(content: str, dataset_id: str, items: list, root: Path) -> None:
    """A dataset of text is made only of UTF-8 (RFC-044 B): refused before anything is written, naming the first item
    that is not and the offset of its first bad byte. An item with no file under `root` (a URL not fetched) is left to
    the check that hashes it."""
    if content == _items.TEXT:
        _items.Reader({"content": content, "dataset_id": dataset_id}).scan(items, root)


def _lineage_only(
    dataset_id: str,
    from_: str | None,
    out: Path,
    previous: dict,
    fset,
    update_fields: bool,
    fields: Path | None,
    manifest: Path | None,
    source: str | None,
    force: bool,
) -> dict[str, Any]:
    """--from P --lineage-only: an existing dataset gains the record of the one it was made from (the fleet's
    feedback 16: a version made, and cited by runs, before anyone recorded its parent). Its items, created_at and
    every other key stay as they are; its version is recomputed from the lineage (V22)."""
    if not previous:
        die(f"--lineage-only: no dataset at {out}", "not-found")
    if not from_:
        die("--lineage-only needs --from DATASET_ID: the dataset this one was made from", "bad-argument")
    if update_fields or fields or manifest or source or force:
        die(
            "--lineage-only changes the lineage alone: no --fields, --manifest, --source or --force",
            "bad-argument",
        )
    if previous.get("split"):
        die(
            f"{dataset_id} is a side of a split of {previous['split'].get('from')}: that is its lineage",
            "not-allowed",
        )
    had = (previous.get("derived_from") or {}).get("dataset_id")
    if had and had != from_:
        die(f"{dataset_id} already records it was made from {had}, not {from_}", "not-allowed")
    seen = {dataset_id}
    at: str | None = from_
    while at:  # a lineage is a chain back to a first version, never a loop
        if at in seen:
            die(
                f"--from {from_}: {at} is already derived from {dataset_id} (a loop)",
                "bad-argument",
            )
        seen.add(at)
        path = DATASETS / f"{at}.json"
        at = (read_json(path).get("derived_from") or {}).get("dataset_id") if _store.is_file(path) else None
    lineage = _lineage(from_, dataset_id, previous.get("items") or [])
    before = previous.get("version")
    _write(
        out,
        dataset_id,
        [dict(it) for it in previous.get("items") or []],
        previous,
        fset,
        previous.get("description", ""),
        previous.get("source_dir", ""),
        lineage,
        extra={k: v for k, v in previous.items() if k not in _OWN},
        licence=previous.get("licence"),
        source=previous.get("source") or {},
    )
    return {
        "mode": "lineage",
        "dataset_id": dataset_id,
        "path": str(out.relative_to(DATASETS.parents[1])),
        "before": before,
        "version": read_json(out).get("version"),
        "lineage": lineage,
    }


def _marked(use: str | None, from_: str | None, update_fields: bool, lineage_only: bool) -> dict:
    """What the new record is marked with: `use: selection` for a dataset for choosing, else nothing."""
    if use and (update_fields or lineage_only):
        die(
            "--use marks a dataset as it is made; to change one that exists: evh dataset set --use",
            "bad-argument",
        )
    # A version made from a selection-only dataset (--from) is one too, unless it is said to be evidence.
    choosing = use == "selection" or (use is None and from_ and _datasets.selection_only(from_))
    marked = {"use": "selection"} if choosing else {}
    return marked


def _previous(out: Path) -> dict:
    """The record already at `out`, {} when there is none that reads."""
    previous = {}
    if _store.exists(out):
        try:
            previous = read_json(out)
        except Exception:  # noqa: BLE001 — an unreadable previous file is simply replaced
            previous = {}
    return previous


def _check_field_flags(
    fset,
    fields: Path | None,
    fields_from_item: bool,
    manifest: Path | None,
    source: str | None,
    lineage_only: bool,
) -> None:
    """Refuse --fields and --fields-from-item where they cannot be used."""
    if fields and not fset:
        die(
            "field values need a field set: pass --fieldset <id> (data/fields/<id>.yaml declares them)",
            "bad-argument",
        )
    if fields_from_item:
        if fields:
            die("--fields-from-item and --fields: two places the values come from; pass one", "bad-argument")
        if not fset:
            die(
                "--fields-from-item needs --fieldset <id> (data/fields/<id>.yaml declares the fields to read)",
                "bad-argument",
            )
        if manifest or source or lineage_only:
            die(
                "--fields-from-item reads the JSON files of --source-dir (with --update-fields, of the dataset's "
                "own items): not with --manifest, --source or --lineage-only",
                "bad-argument",
            )


def _update_fields(
    out: Path,
    dataset_id: str,
    previous: dict,
    fset,
    fields: Path | None,
    fields_from_item: bool,
) -> dict[str, Any]:
    """--update-fields: new values on an existing dataset whose items are unchanged."""
    if not previous:
        die(f"--update-fields: no dataset at {out} to update", "not-found")
    if not (fields or fields_from_item):
        die("--update-fields needs --fields FILE or --fields-from-item", "bad-argument")
    # Merged: a value in the file replaces that value; every other value is kept.
    items = [dict(it) for it in previous["items"]]
    if fields:
        _attach(items, fset, fields)
    else:
        _attach_from_items(items, fset, _frozen_reader({**previous, "dataset_id": dataset_id}))
    _write(
        out,
        dataset_id,
        items,
        previous,
        fset,
        previous.get("description", ""),
        previous.get("source_dir", ""),
        previous.get("derived_from"),
        # Every other key of the record (card, tags, text, split, made_from …) is not the fields: kept.
        extra={k: v for k, v in previous.items() if k not in _OWN},
        licence=previous.get("licence"),
        source=previous.get("source") or {},
    )
    return {
        "mode": "fields",
        "dataset_id": dataset_id,
        "path": str(out.relative_to(DATASETS.parents[1])),
        "items": len(items),
    }


def _refuse_frozen(out: Path, dataset_id: str, force: bool) -> None:
    """Refuse to write over a dataset without --force, or one a run cites."""
    if _store.exists(out) and not force:
        die(
            f"{out} already exists.\n"
            "  A dataset is FROZEN — runs cite it by id and were measured on these bytes.\n"
            "  Make a new version (e.g. _v2) instead, or pass --force if nothing cites it yet.\n"
            "  To correct its fields only, pass --update-fields --fields FILE.",
            "would-overwrite",
        )

    if force and _store.exists(out):
        # "if nothing cites it yet": a run is measured on a dataset's bytes and names it by id.
        from evaluation_harness._runs import runs_on  # noqa: PLC0415

        if cited := len(runs_on(dataset_id, label=None)):
            die(
                f"{dataset_id} is cited by {cited} run(s): a dataset is frozen, --force is for one nothing cites. "
                "Make a new version (e.g. _v2) instead.",
                "would-overwrite",
            )


def _refuse_answers_taken(dataset_id: str, answers_name: str) -> None:
    """Refuse when the label set the source's answers would be written as exists."""
    from evaluation_harness import _label_sets  # noqa: PLC0415

    there = _label_sets.set_dir(dataset_id, answers_name)
    if _store.exists(there) and any(_store.iterdir(there)):
        die(
            f"{there} exists: the dataset's answers would be written as label set {answers_name}, and a "
            "label set is never edited (a correction is a new set): name another with --answer-set",
            "would-overwrite",
        )


def _create_from_source(
    out: Path,
    dataset_id: str,
    previous: dict,
    fset,
    *,
    source: str,
    query: str,
    answer_set: str | None,
    manifest: Path | None,
    fields: Path | None,
    force: bool,
    canon: str | None,
    from_: str | None,
    description: str,
    marked: dict,
    content: str,
) -> dict[str, Any]:
    """A dataset made from a dataset source (--source)."""
    if manifest:
        die("--source and --manifest: one way to name the items", "bad-argument")
    column = _answer_column(query)
    answers_name = answer_set or "answers"
    if column:
        _refuse_answers_taken(dataset_id, answers_name)
    items, said = _from_source(source, query, dataset_id, fset, force)
    if fields:
        _attach(items, fset, fields)
    answers = said.pop("answers", {})
    if column and not answers:
        die(
            f"--source {source}: the query names the answer column {column!r} and no item has an answer "
            "in it",
            "not-enough",
        )
    lic = canon or (_licences.canonical(said["licence"]) if said.get("licence") else None)
    if said.get("licence") and not lic:
        die(f"--source {source}: {_licences.problem(said['licence'])}", "invalid-file")
    lineage = _lineage(from_, dataset_id, items) if from_ else None
    _refuse_not_text(content, dataset_id, items, SOURCES / dataset_id)
    _write(
        out,
        dataset_id,
        items,
        previous,
        fset,
        description or said.get("description") or f"{len(items)} item(s) from source {source}",
        _relative_source_dir(SOURCES / dataset_id),
        lineage,
        ({"card": said["card"]} if said.get("card") else {}) | marked or None,
        licence=lic,
        source=said["source"],
        content=content,
    )
    return _made(
        dataset_id,
        out,
        items,
        lineage,
        provider=said["source"]["provider"],
        answers=_write_answers(dataset_id, answers_name, answers, said["source"], column)
        if answers
        else None,
    )


def _create_from_manifest(
    out: Path,
    dataset_id: str,
    previous: dict,
    fset,
    *,
    manifest: Path,
    root: Path,
    tag: list[str],
    fields: Path | None,
    description: str,
    from_: str | None,
    marked: dict,
    canon: str | None,
    content: str,
) -> dict[str, Any]:
    """A dataset made from a manifest (--manifest)."""
    items = _from_manifest(manifest, fset, root, tag)
    if fields:
        _attach(items, fset, fields)
    desc = description or f"{len(items)} item(s) from {manifest.name}"
    lineage = _lineage(from_, dataset_id, items) if from_ else None
    _refuse_not_text(content, dataset_id, items, root)
    _write(
        out,
        dataset_id,
        items,
        previous,
        fset,
        desc,
        _recorded_source_dir(
            root,
            dataset_id,
            [it["source_path"] for it in items if not it.get("source_url")],
        )
        if _store.is_dir(root)
        else "",
        lineage,
        marked or None,
        licence=canon,
        content=content,
    )
    return _made(dataset_id, out, items, lineage)


def _folder_files(
    root: Path,
    glob: str,
    exclude: list[str],
    recursive: bool,
    include_docs: bool,
    limit: int | None,
) -> list[Path]:
    """The files of a source folder that become items."""

    # Skip the directory's own documentation and dotfiles. Every data dir here
    # ships a README explaining what belongs in it, and the first cold drop-in
    # of this skeleton froze `sources/README.md` as a data item — "1 item, all
    # hashes verified" — which is exactly the kind of quiet wrong answer this
    # tooling exists to prevent.
    def is_item(p: Path) -> bool:
        if not _store.is_file(p) or p.name.startswith("."):
            return False
        return include_docs or p.name.lower() not in {"readme.md", "readme.txt", "readme"}

    # through the store: a source folder under data/ is in the database in SQLite mode, where pathlib's glob found
    # nothing ("no items matched", the store matrix, 2026-11-08)
    walk = _store.rglob if recursive else _store.glob
    # an exclude is matched by the same walk, so it reads a path under --source-dir exactly as --glob does
    excluded = {p for pattern in exclude for p in walk(root, pattern)}
    files = sorted(p for p in walk(root, glob) if is_item(p) and p not in excluded)
    if limit:
        files = files[:limit]
    if not files:
        die(
            f"no items matched {glob!r} under {root}\n"
            "  Put your inputs in that directory first. READMEs are skipped by\n"
            "  design — pass --include-docs if documentation really is your data.",
            "not-found",
        )
    return files


def body(
    *,
    dataset_id: str,
    source_dir: Path | None,
    glob: str,
    exclude: list[str],
    recursive: bool,
    limit: int | None,
    tag: list[str],
    description: str,
    licence: str | None,
    use: str | None,
    include_docs: bool,
    force: bool,
    from_: str | None,
    fieldset: str | None,
    fields: Path | None,
    fields_from_item: bool,
    manifest: Path | None,
    source: str | None,
    query: str,
    answer_set: str | None,
    update_fields: bool,
    lineage_only: bool,
    content: str | None = None,
) -> dict[str, Any]:
    """Freeze a dataset from source items."""
    # The dataset's own folder (RUNBOOK §2, as `--help` says); a manifest's `source_path`s stay under data/sources.
    root = source_dir or (SOURCES if manifest else SOURCES / dataset_id_ok(dataset_id))
    why = _licences.problem(licence) if licence is not None else None
    if why:
        die(why, "bad-argument")
    canon = _licences.canonical(licence) if licence else None
    marked = _marked(use, from_, update_fields, lineage_only)

    out = DATASETS / f"{dataset_id_ok(dataset_id)}.json"
    previous = _previous(out)
    fset = _fieldset(fieldset or (previous.get("fieldset") if update_fields or lineage_only else None))
    _check_field_flags(fset, fields, fields_from_item, manifest, source, lineage_only)
    if exclude and (manifest or source or update_fields or lineage_only):
        die(
            "--exclude filters the files of --source-dir: not with --manifest, --source, --update-fields or --lineage-only",
            "bad-argument",
        )

    if limit is not None and (manifest or source or update_fields or lineage_only):
        die(
            "--limit takes the first files of --source-dir: not with --manifest, --source, --update-fields or "
            "--lineage-only"
            + (" (a table source takes one in its query: --query '{\"limit\": 20, ...}')" if source else ""),
            "bad-argument",
        )

    if lineage_only:
        return _lineage_only(
            dataset_id, from_, out, previous, fset, update_fields, fields, manifest, source, force
        )

    if update_fields:
        return _update_fields(out, dataset_id, previous, fset, fields, fields_from_item)

    _refuse_frozen(out, dataset_id, force)
    content = _content_of_new(content, from_, previous)

    if source:
        return _create_from_source(
            out,
            dataset_id,
            previous,
            fset,
            source=source,
            query=query,
            answer_set=answer_set,
            manifest=manifest,
            fields=fields,
            force=force,
            canon=canon,
            from_=from_,
            description=description,
            marked=marked,
            content=content,
        )

    if manifest:
        return _create_from_manifest(
            out,
            dataset_id,
            previous,
            fset,
            manifest=manifest,
            root=root,
            tag=tag,
            fields=fields,
            description=description,
            from_=from_,
            marked=marked,
            canon=canon,
            content=content,
        )

    if not _store.is_dir(root):
        die(f"no source dir at {root} — put your raw inputs there first", "not-found")

    files = _folder_files(root, glob, exclude, recursive, include_docs, limit)

    items = [
        {
            "item_id": p.relative_to(root).as_posix().rsplit(".", 1)[0],
            "source_path": p.relative_to(root).as_posix(),
            "source_sha256": sha256(p),
            **({"tags": list(tag)} if tag else {}),
        }
        for p in files
    ]
    if fields:
        _attach(items, fset, fields)
    if fields_from_item:
        _attach_from_items(items, fset, lambda it: _store.read_bytes(root / it["source_path"]))

    lineage = _lineage(from_, dataset_id, items) if from_ else None
    _refuse_not_text(content, dataset_id, items, root)
    _write(
        out,
        dataset_id,
        items,
        previous,
        fset,
        description or f"{len(items)} item(s) from {root.name}/",
        # Relative to the project when it sits inside it, else the folder's items copied into data/sources/<id>.
        # Never an absolute path: that wrote "/Users/<name>/projects/..." into every committed dataset, a
        # machine's name in a public repo.
        _recorded_source_dir(root, dataset_id, [p.relative_to(root).as_posix() for p in files]),
        lineage,
        marked or None,
        licence=canon,
        content=content,
    )
    return _made(dataset_id, out, items, lineage)


def _made(
    dataset_id: str,
    out: Path,
    items: list,
    lineage: dict | None,
    provider: str | None = None,
    answers: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A dataset made (from a folder, a manifest or a source): what the command says of it."""
    return {
        "mode": "made",
        "dataset_id": dataset_id,
        "path": str(out.relative_to(DATASETS.parents[1])),
        "items": len(items),
        "provider": provider,
        "lineage": lineage,
        "answers": answers,
        "next": how(
            f"evh dataset materialize {dataset_id}", f"make dataset-materialize DATASET_ID={dataset_id}"
        ),
    }


def say_create(r: dict[str, Any]) -> str:
    """The dataset written (its items, where they come from, what it changed against its parent, the answers it came
    with), and what to do next; or its fields updated, or its lineage recorded."""
    if r["mode"] == "fields":
        return (
            f"{r['path']}  fields updated on {r['items']} item(s); "
            "the items, and so every run measured on them, are unchanged"
        )
    lines = []
    if r["mode"] == "lineage":
        lines.append(
            f"{r['path']}  lineage recorded; the items, and so every run measured on them, are unchanged"
            + (
                f"; version {r['before']} -> {r['version']}"
                if r["before"] != r["version"]
                else f"; version {r['version']}"
            )
        )
    else:
        lines.append(
            f"{r['path']}  ({r['items']} item(s)" + (f" from {r['provider']})" if r["provider"] else ")")
        )
        if r["answers"]:
            a = r["answers"]
            lines.append(
                f"data/labels/{r['dataset_id']}/{a['set']}: the dataset's own answers ({a['n_items']} item(s), column "
                f"{a['column']}), a label set; promote it: evh reference promote {r['dataset_id']} --labels {a['set']} "
                '--tier gold|silver --reason "..."'
            )
    if r["lineage"]:
        lines.append(_lineage_line(r["lineage"]))
    if r["mode"] == "made":
        lines.append("Next: " + r["next"])
    return "\n".join(lines)
