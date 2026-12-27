"""A filled label sheet, or a folder of answers, as a person's label set (RFC-023).

    evh label import tickets_v1 owner_2026_11 --sheet sheet.csv --by owner
    evh label import tickets_v1 owner_2026_11 --sheet sheet.csv --by owner --guideline labelling.md
    evh label import tickets_v1 owner_gold --sheet answers/ --by owner

A sheet: CSV as Excel saves it (UTF-8 with or without its mark, `,` or `;` between columns; a workbook is refused,
saying how to save it as CSV). Every row with a `label` becomes one label; `yes` takes the row's `proposal`; a row
with no label is left out; a row's `note` is kept beside its label. When more than one answer is right for an item,
`also right` names the others, separated by `|` (`file` and `escalate`: the label accepts either, written
{"accept": [...]}). When the label column's header names the allowed answers (`evh label sheet --choices`), any other is
refused, naming its rows, and nothing is written. A folder: each `<item_id>.txt` in it is that item's label. The
set's source is `person` by default: who (`--by`), and the sheet's (or the folder's files') sha256. A set a script made
(a planted defect's label, a mapping over recorded outcomes) is imported with `--kind dataset` ("known by construction")
or `--kind rule` and `--made-by TEXT`, the generator, a script and its commit: `by` stays the person who imported it
(RFC-044 D). A set is never edited: a second pass is a new set.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from evaluation_harness import _store
from evaluation_harness._actor import stated
from evaluation_harness._common import die
from evaluation_harness._label_sets import answers, label_text, source_line, write_set
from evaluation_harness._sheets import ALSO, read_csv


def labels_from_rows(
    rows: list[dict[str, str]], choices: list[str] | None
) -> tuple[dict[str, str], dict[str, str]]:
    """({item: label}, {item: note}) from a filled sheet's rows (read_csv's): a row with no `label` is left out, `yes`
    takes the row's `proposal`, `also right` joins the others a label accepts. Refused, nothing read further, for
    a `yes` with no proposal and for an answer outside the sheet's `choices`."""
    labels, notes, no_proposal = {}, {}, []
    for r in rows:
        text = (r.get("label") or "").strip()
        if not text:
            continue
        if text.lower() == "yes":
            text = (r.get("proposal") or "").strip()
            if not text:
                no_proposal.append(r["item_id"])
                continue
        also = [a.strip() for a in (r.get(ALSO) or "").split("|") if a.strip()]
        labels[r["item_id"]] = label_text([*answers(text), *also]) if also else text
        if (r.get("note") or "").strip():
            notes[r["item_id"]] = r["note"].strip()
    if no_proposal:
        die(
            f"`yes` with no proposal on {len(no_proposal)} row(s): {', '.join(no_proposal[:8])}",
            "invalid-file",
        )
    if choices:
        off = [(i, a) for i, t in labels.items() for a in answers(t) if a not in choices]
        if off:
            die(
                f"{len(off)} answer(s) not among the sheet's choices ({', '.join(choices)}): "
                + "; ".join(f"{i}: {a!r}" for i, a in off[:8])
                + (" ..." if len(off) > 8 else "")
                + ". Correct them in the sheet and import it again; nothing was written.",
                "invalid-file",
            )
    return labels, notes


KINDS = ("person", "rule", "dataset")


def _kind_source(kind: str, made_by: str | None) -> dict[str, Any]:
    """The source's kind and, for a set a generator made, its `made_by`: refused when a person's set is given a
    generator, or a rule's or a dataset's is given none."""
    if kind not in KINDS:
        die(f"--kind {kind!r}: one of {', '.join(KINDS)}", "bad-argument")
    if kind == "person":
        if made_by is not None:
            die(
                "--made-by names the generator of a rule's or a dataset's labels; a person's have none (--by says "
                "who). Add --kind rule or --kind dataset, or drop --made-by",
                "bad-argument",
            )
        return {"kind": "person"}
    made = (made_by or "").strip()
    if not made:
        die(
            f"--kind {kind} needs --made-by TEXT: what generated the labels (a script and its commit)",
            "bad-argument",
        )
    return {"kind": kind, "made_by": made}


def body(
    *,
    sheet: Path,
    dataset_id: str,
    set_: str,
    guideline: Path | None,
    kind: str = "person",
    made_by: str | None = None,
) -> dict[str, Any]:
    """Import a filled sheet, or a folder of answers, as a label set: a person's, or a generator's (--kind, --made-by)."""
    by = stated("evh label import")
    made = _kind_source(kind, made_by)
    if _store.is_dir(sheet):
        return _folder(sheet, dataset_id, set_, guideline, by, made)
    if not _store.is_file(sheet):
        die(f"no sheet {sheet}", "not-found")
    rows, choices = read_csv(sheet)
    if not rows or "item_id" not in rows[0] or "label" not in rows[0]:
        die(
            f"{sheet}: a sheet has the columns item_id and label (evh label sheet writes one)",
            "invalid-file",
        )
    labels, notes = labels_from_rows(rows, choices)
    source = {
        **made,
        "by": by,
        "sheet": sheet.name,
        "sheet_sha256": hashlib.sha256(_store.read_bytes(sheet)).hexdigest(),
    }
    doc = write_set(dataset_id, set_, labels, source, guideline, notes)
    return {
        "dataset_id": dataset_id,
        "set": set_,
        "n_items": doc["n_items"],
        "rows": len(rows),
        "by": by,
        **made,
    }


def say_import(result: dict[str, Any]) -> str:
    """The label set written: how many labels, of how many rows or files, and whose."""
    of = f"of {result['rows']} row(s)" if "rows" in result else f"from {result['files']} file(s)"
    source = {k: result.get(k) for k in ("kind", "by", "made_by")}
    return (
        f"data/labels/{result['dataset_id']}/{result['set']}: {result['n_items']} label(s) {of}, "
        f"source {source_line({**source, 'kind': source['kind'] or 'person'})}"
    )


def _folder(
    sheet: Path, dataset_id: str, set_: str, guideline: Path | None, by: str | None, made: dict[str, Any]
) -> dict[str, Any]:
    """A folder of answers, one <item_id>.txt per item, as a label set (a person's, or a generator's: `made`)."""
    files = sorted(_store.glob(sheet, "*.txt"))
    if not files:
        die(f"{sheet}: no <item_id>.txt in it", "invalid-file")
    labels = {p.stem: _store.read_text(p, encoding="utf-8") for p in files}
    digest = hashlib.sha256()
    for p in files:
        digest.update(p.name.encode() + b"\0" + _store.read_bytes(p))
    source = {**made, "by": by, "folder": sheet.name, "folder_sha256": digest.hexdigest()}
    doc = write_set(dataset_id, set_, labels, source, guideline)
    return {
        "dataset_id": dataset_id,
        "set": set_,
        "n_items": doc["n_items"],
        "files": len(files),
        "by": by,
        **made,
    }
