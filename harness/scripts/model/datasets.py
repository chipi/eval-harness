"""Datasets and what belongs to them (RFC-032 step 6): the dataset's record and its parts (items, source, profile, the
materialized copy, the sealed side's exposure), and the entities around it (fieldsets, failure-mode lists, label sets,
tag sets, references, captures), with one table of where each lives. Nothing outside the model builds these paths.

A dataset's record is data/datasets/<id>.json; its parts stay where they always were (owner, 2026-11-14: the layout is
named here, nothing is moved):

    the source's item files   the folder its record names (`source_dir`, relative to the project), else data/sources
    the source's row map      data/sources/<id>.rows.json
    its profile               data/profiles/<id>.json (a stored part: it needs item texts git does not hold)
    its materialized copy     data/materialized/<id>/ (local state, rebuilt by dataset-materialize)
    its exposure register     data/exposure/<id>.jsonl (a sealed side's)

The picks are one log for the project, data/picks.jsonl.
"""

from __future__ import annotations

import fnmatch
import json
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _ids, _store
from evaluation_harness.model.entity import Entity

#: A dataset id as dataset-create allows it (capitals too): an id the model's lists would leave out is never made.
DATASET_ID = _ids.NAME
#: A label set's or tag set's own name.
SET_NAME = _ids.SET
_PARTS = _ids.NAME


def _dataset_links(record: dict[str, Any]) -> list[dict[str, Any]]:
    """The fieldset, the parent and the capture a dataset names exist."""
    out = []
    fs = record.get("fieldset")
    if fs and not _store.is_file(FIELDSET.path(str(fs))):
        out.append({"path": ["fieldset"], "message": f"no fieldset {fs!r} in this project"})
    parent = (record.get("derived_from") or {}).get("dataset_id")
    if parent and not _store.is_file(record_file(str(parent))):
        out.append(
            {"path": ["derived_from", "dataset_id"], "message": f"no dataset {parent!r} in this project"}
        )
    capture = (record.get("made_from") or {}).get("capture")
    if capture and not _store.is_file(CAPTURE.path(str(capture))):
        out.append({"path": ["made_from", "capture"], "message": f"no capture {capture!r} in this project"})
    return out


DATASET = Entity(
    name="dataset",
    plural="datasets",
    folder="datasets",
    id_field="dataset_id",
    schema="dataset.schema.json",
    suffix=".json",
    links=_dataset_links,
    id_pattern=DATASET_ID,
    editable=False,
)
FIELDSET = Entity(
    name="fieldset",
    plural="fieldsets",
    folder="fields",
    id_field="fieldset_id",
    schema="fieldset.schema.json",
)
FAILURE_MODES = Entity(
    name="failure-mode list",
    plural="failure-mode lists",
    folder="failure-modes",
    id_field="failure_modes_id",
    schema="failure-modes.schema.json",
)
LABEL_SET = Entity(
    name="label set",
    plural="label sets",
    folder="labels",
    id_field="set",
    parent_field="dataset_id",
    schema="label-set.schema.json",
    suffix="/labels.json",
    id_pattern=_PARTS,
    editable=False,
)
TAG_SET = Entity(
    name="tag set",
    plural="tag sets",
    folder="tags",
    id_field="set",
    parent_field="dataset_id",
    schema="tag-set.schema.json",
    suffix="/tags.json",
    id_pattern=_PARTS,
    editable=False,
)
#: A reference's id is `<tier>/<name>`; its name is the dataset's id unless it was promoted under another
#: (`gold/ag_news_200_adj1`), so the manifest names no field the name must equal.
REFERENCE = Entity(
    name="reference",
    plural="references",
    folder="references",
    id_field="",
    parent_field="tier",
    schema="reference.schema.json",
    suffix="/manifest.json",
    id_pattern=_PARTS,
    editable=False,
)
CAPTURE = Entity(
    name="capture",
    plural="captures",
    folder="captures",
    id_field="capture_id",
    schema="capture.schema.json",
    suffix="/capture.json",
    id_pattern=_PARTS,
    editable=False,
)


def _data(data: Path | None) -> Path:
    """The data directory read: the project's, or another one given (a deployment's copy of it)."""
    return _common.DATA if data is None else Path(data)


def record_file(dataset_id: str, data: Path | None = None) -> Path:
    """The dataset's record."""
    return _data(data) / "datasets" / f"{dataset_id}.json"


#: The line a view that names a selection-only dataset starts with.
SELECTION_NOTE = "selection only: not evidence"


#: What a page or a summary that has no `--include-selection` says shows the datasets it left out.
CATALOG_HOW = "their own pages show them"


def left_out_line(n: int, how: str = "--include-selection shows them") -> str:
    """The one line a cross-dataset view carries when it left `n` selection-only datasets out."""
    return f"left out: {n} dataset(s) for selection only; {how}"


def selection_only(dataset_id: str | None, data: Path | None = None) -> bool:
    """Whether a dataset is for selection, never evidence (RFC-042 A): its record says `use: selection`, or it is the
    validation side of a split (`split.part: validation`). The one place this is worked out; a dataset with no record
    here is not (a goal may name one that is not made yet)."""
    if not dataset_id:
        return False
    f = record_file(dataset_id, data)
    if not _store.is_file(f):
        return False
    rec = _common.read_json(f)
    return rec.get("use") == "selection" or (rec.get("split") or {}).get("part") == "validation"


def _distance(a: str, b: str) -> int:
    """The edit distance of two strings (insertions, deletions, substitutions)."""
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def readers_keys(record: dict[str, Any] | None) -> list[str]:
    """The keys of a dataset's record that are not `readers` and lie within two edits of it (`reader`, `readres`,
    `Readers`): a misspelt rule, which would leave the dataset open."""
    return [k for k in record or {} if isinstance(k, str) and k != "readers" and _distance(k, "readers") <= 2]


def readers_problem(record: dict[str, Any] | None) -> str | None:
    """Why a record's `readers` cannot be read (RFC-044 C), or None: a key that looks like a misspelt `readers`, or a
    value that is not a list of names (`null` included). An empty list is a rule (no one), not a problem. Such a record
    is read by no one until it is fixed."""
    rec = record or {}
    if near := readers_keys(rec):
        return (
            f"readers is malformed: the record has the key `{near[0]}`, which looks like a misspelt `readers`"
        )
    if "readers" in rec:
        got = rec["readers"]
        if not isinstance(got, list) or not all(isinstance(x, str) and x.strip() for x in got):
            return (
                f"readers is malformed: {json.dumps(got)} is not a list of system or judge names "
                "(a_v1, b_*, judge:<scorer_id>/<judge_id>)"
            )
    return None


def readers_of(record: dict[str, Any] | None) -> list[str] | None:
    """The systems and judges a dataset's record names as its readers (RFC-044 C), or None: any system may read it.
    Only a record with no `readers` key (and no key that looks like its misspelling) is open. A value that is not a list
    of names, `null` included (a record edited by hand), is a rule that cannot be read: [] (no one), never None, so it
    closes the dataset rather than opening it."""
    rec = record or {}
    if readers_problem(rec) is not None:
        return []
    if "readers" not in rec:
        return None
    return list(rec["readers"])


def _walk(record: dict[str, Any] | None, data: Path | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """(the record and the records of every ancestor through `derived_from`, `split.from` and `extended_from`, each with
    its `dataset_id`; the ancestors whose record is not there). A loop ends where it closes."""
    rec = record or {}
    seen = {str(rec.get("dataset_id") or "")}
    todo = [rec]
    docs: list[dict[str, Any]] = []
    missing: list[str] = []
    while todo:
        cur = todo.pop(0)
        docs.append(cur)
        for parent in parents_of(cur):
            if parent in seen:
                continue
            seen.add(parent)
            f = record_file(parent, data)
            try:
                got = _common.read_json(f) if _store.is_file(f) else {}
            except (OSError, ValueError):
                got = {}
            if got:
                todo.append({**got, "dataset_id": got.get("dataset_id") or parent})
            else:
                missing.append(parent)
    return docs, missing


def lineage_problem(record: dict[str, Any] | None, data: Path | None = None) -> str | None:
    """Why the readers of a dataset or of an ancestor cannot be read (`readers_problem`), naming the dataset; None when
    they can."""
    docs, _missing = _walk(record, data)
    for cur in docs:
        if (why := readers_problem(cur)) is not None:
            return f"{cur.get('dataset_id') or 'the dataset'}: {why}"
    return None


def lineage_readers(
    record: dict[str, Any] | None, data: Path | None = None
) -> tuple[list[str] | None, list[str], list[str]]:
    """(the readers a dataset has, the datasets that name them, the ancestors that are missing), read when asked: the
    record's own readers met with those of every ancestor through `derived_from`, `split.from` and `extended_from`, so
    a part made before its parent named readers is as closed as the parent. A loop ends where it closes. A parent whose
    record is not there is listed in the third: what it would have said is not known."""
    docs, missing = _walk(record, data)
    lists: list[list[str]] = []
    origins: list[str] = []
    for cur in docs:
        got = readers_of(cur)
        if got is not None:
            lists.append(got)
            origins.append(str(cur.get("dataset_id") or ""))
    return meet(*lists), origins, missing


def effective_readers(record: dict[str, Any] | None, data: Path | None = None) -> list[str] | None:
    """A dataset's readers, its own met with every ancestor's (`lineage_readers`); None: any system."""
    return lineage_readers(record, data)[0]


def may_read(record: dict[str, Any] | None, reader: str | None, data: Path | None = None) -> bool:
    """Whether `reader` (a system id, or `judge:<scorer_id>/<judge_id>`) may have a dataset's items called on it: the
    dataset's readers, its own met with every ancestor's, name none, or one of them (an id or a glob) matches. A reader
    that is None calls nothing. A dataset with a missing ancestor and no readers of its own is read by no one; with
    readers of its own, they are met with the ancestors that are there."""
    readers, _origins, missing = lineage_readers(record, data)
    if missing and readers_of(record) is None:
        return reader is None
    return readers is None or reader is None or any(fnmatch.fnmatchcase(reader, p) for p in readers)


def _is_glob(pattern: str) -> bool:
    return any(c in pattern for c in "*?[")


def covers(parent: str, child: str) -> bool:
    """Whether every name `child` (an id or a glob) matches is one `parent` matches. Decided only where it is sure:
    a literal by matching it, a glob by being the same or by lying under a parent of the form `prefix*`."""
    if child == parent:
        return True
    if not _is_glob(child):
        return fnmatch.fnmatchcase(child, parent)
    if parent.endswith("*") and not _is_glob(parent[:-1]):
        fixed = child[: min(i for i, c in enumerate(child) if c in "*?[")]
        return fixed.startswith(parent[:-1])
    return False


def narrows(child: list[str] | None, parent: list[str] | None) -> bool:
    """Whether `child` readers admit no one `parent`'s do not. A parent that names none admits anyone; a child that
    names none admits anyone, so it narrows only a parent that names none."""
    if parent is None:
        return True
    return child is not None and all(any(covers(p, c) for p in parent) for c in child)


def meet(*lists: list[str] | None) -> list[str] | None:
    """The readers a dataset made from several datasets may have: those every one of them admits (None: all of them
    admit anyone). Empty: no one."""
    named = [x for x in lists if x is not None]
    if not named:
        return None
    out = named[0]
    for nxt in named[1:]:
        both = [x for x in out if any(covers(y, x) for y in nxt)]
        both += [y for y in nxt if y not in both and any(covers(x, y) for x in out)]
        out = both
    return list(dict.fromkeys(out))


#: What a dataset made from another keeps of it: who may read it, whether its text is hidden, what its items are.
INHERITED = ("readers", "text", "content")


def inherited(parent: dict[str, Any] | None) -> dict[str, Any]:
    """The keys of INHERITED that the parent's record holds (`content` may not exist yet)."""
    return {k: parent[k] for k in INHERITED if parent and k in parent}


def parents_of(record: dict[str, Any]) -> list[str]:
    """The datasets a record says it was made from: its lineage, the side of a split it is, the version it extends."""
    got = [
        (record.get("derived_from") or {}).get("dataset_id"),
        (record.get("split") or {}).get("from"),
        (record.get("extended_from") or {}).get("dataset"),
    ]
    return list(dict.fromkeys(str(x) for x in got if x))


def readers_line(dataset_id: str | None, data: Path | None = None) -> str:
    """ "read only by a_v1, b_*" for a dataset whose readers are named, and where they come from when an ancestor names
    them ("(from tk_v1)"); "" when any system may read it."""
    f = record_file(dataset_id, data) if dataset_id else None
    if f is None or not _store.is_file(f):
        return ""
    rec = _common.read_json(f)
    rec.setdefault("dataset_id", dataset_id)
    if why := lineage_problem(rec, data):
        return f"read by no one until it is fixed ({why})"
    names, origins, missing = lineage_readers(rec, data)
    if missing and readers_of(rec) is None:
        return f"read by no one: {', '.join(missing)} is not in this project"
    if names is None:
        return ""
    where = [o for o in origins if o != dataset_id]
    notes = []
    if missing:
        notes.append(f"set on {dataset_id}; its parent {', '.join(missing)} is not in this project")
    if where:
        notes.append(f"from {', '.join(where)}")
    return f"read only by {', '.join(names)}" + (f" ({'; '.join(notes)})" if notes else "")


def source_dir(record: dict[str, Any], data: Path | None = None) -> Path:
    """Where a dataset's item files are: the folder its record names, relative to the project (as dataset-create
    records it), else data/sources (of `data`, when another data directory than the project's is read). The one place
    this is worked out (seven readers did it, one of them against the directory the command ran in: from a subfolder
    every item was missing, 2026-11-14)."""
    rec = record.get("source_dir") if isinstance(record, dict) else None
    if not rec:
        return _common.SOURCES if data is None else Path(data) / "sources"
    p = Path(str(rec))
    return p if p.is_absolute() else _common.ROOT / p


def rows_file(dataset_id: str, data: Path | None = None) -> Path:
    """The source's row map (each item's row and sha256 in the source it was fetched from)."""
    return _data(data) / "sources" / f"{dataset_id}.rows.json"


def profile_file(dataset_id: str, data: Path | None = None) -> Path:
    """The dataset's profile."""
    return _data(data) / "profiles" / f"{dataset_id}.json"


def materialized_dir(dataset_id: str, data: Path | None = None) -> Path:
    """The dataset's materialized copy on this machine."""
    return _data(data) / "materialized" / dataset_id


def exposure_file(dataset_id: str, data: Path | None = None) -> Path:
    """A sealed side's exposure register."""
    return _data(data) / "exposure" / f"{dataset_id}.jsonl"


def picks_file(data: Path | None = None) -> Path:
    """The project's picks."""
    return _data(data) / "picks.jsonl"


def label_set_dir(set_id: str, data: Path | None = None) -> Path:
    """A label set's folder (`<dataset>/<set>`): its labels.json and a text per item."""
    return LABEL_SET.under(data).path(set_id).parent


def reference_dir(reference_id: str, data: Path | None = None) -> Path:
    """A reference's folder (`<tier>/<name>`): its manifest and a text per item."""
    return REFERENCE.under(data).path(reference_id).parent


def reference_items(manifest: dict[str, Any]) -> int:
    """How many items a reference holds: what its manifest says (`n_items`), else the checksums it lists. The manifest,
    not the texts in its folder: a reference a project does not redistribute, or a release's copy, keeps no texts."""
    n = manifest.get("n_items")
    return n if isinstance(n, int) and not isinstance(n, bool) else len(manifest.get("items_sha256") or {})


def reference_text_file(reference_id: str, item_id: str, data: Path | None = None) -> Path:
    """One item's text in a reference (it is there when the file is)."""
    return reference_dir(reference_id, data) / f"{item_id}.txt"


def has_reference_texts(reference_id: str, data: Path | None = None) -> bool:
    """Whether the reference's texts are here (a reference fetched by a script, or a release's copy, holds its manifest
    only)."""
    d = reference_dir(reference_id, data)
    return _store.is_dir(d) and any(_store.glob(d, "*.txt"))


def references_of(dataset_id: str, data: Path | None = None, check_format: bool = True) -> list[str]:
    """The ids of every reference on the dataset, by the dataset its manifest names (a reference promoted under
    another name, `gold/ag_news_200_adj1`, is the dataset's too); sorted."""
    ref = REFERENCE.under(data)
    out = []
    for rid in ref.ids(check_format=check_format):
        try:
            man = ref.get(rid)
        except Exception:  # noqa: BLE001 — a manifest that does not read is validate's (V16) to say
            continue
        if man.get("dataset_id") == dataset_id:
            out.append(rid)
    return out


def label_sets_of(dataset_id: str, data: Path | None = None, check_format: bool = True) -> list[str]:
    """The ids of the dataset's label sets (`<dataset>/<set>`), sorted."""
    return [
        i for i in LABEL_SET.under(data).ids(check_format=check_format) if i.split("/", 1)[0] == dataset_id
    ]


#: How a score read against a label set is labelled: `labels-<dataset>-<set>` (`labels.<dataset>.<set>` in the
#: score's folder name, `labels/<dataset>/<set>` as the reference it is scored against).
LABELS_LABEL = "labels-"


def label_of(set_id: str) -> str:
    """The label a run scored against the label set `<dataset>/<set>` is read under."""
    ds, _, name = set_id.partition("/")
    return f"{LABELS_LABEL}{ds}-{name}"


def is_label_of(label: str, dataset_id: str) -> bool:
    """Whether `label` is one a score against one of the dataset's label sets is read under."""
    return str(label).startswith(f"{LABELS_LABEL}{dataset_id}-")
