"""Promote the labels a script builds (a fetch script's gold) where they are, and write their manifest.

    evh reference manifest gold/<dataset> --source examples/<example>/fetch.py \\
        --labelled-by "the dataset's authors" --reason "…" --by <you> [--not-redistributed]

A reference is made only by promoting labels (ADR-0022). Labels a script fetches are not a label set here (their
text may not be redistributed), so this records the promotion in the manifest itself: whose labels they are (the
source, `--labelled-by` and `--kind`, and how they are built, `--source`), why they are the yardstick and who
said so. The manifest (schemas/reference.schema.json) also holds the checksum of every item's text and is committed
even when the text is not: anyone who rebuilds the reference proves they rebuilt the same one (validate's V16).
Labels a person, a model or a rule gives in the harness are promoted with `evh reference promote`.
"""

from typing import Any

from evaluation_harness import _common, _store
from evaluation_harness._actor import stated
from evaluation_harness._common import die, now
from evaluation_harness._label_sets import source_line
from evaluation_harness._references import write_manifest
from evaluation_harness.reference_promote import CAVEAT


def body(
    *,
    reference_id: str,
    source: str,
    not_redistributed: bool,
    dataset_id: str | None,
    labelled_by: str,
    kind: str,
    reason: str,
) -> dict[str, Any]:
    """Write the manifest of the named reference from the texts in its directory."""
    by = stated("evh reference manifest")
    if len(reason.split()) < 3:
        die(
            'REFUSED: --reason must be a sentence, not a word. It answers "why is this the yardstick?" later.',
            "bad-argument",
        )
    tier, _, name = reference_id.partition("/")
    if tier not in ("gold", "silver") or not name:
        die(f"{reference_id!r}: expected gold/<name> or silver/<name>", "bad-argument")
    of_dataset = dataset_id or name
    ref_dir = _common.DATA / "references" / tier / name
    if not any(_store.glob(ref_dir, "*.txt")):
        die(f"{ref_dir} has no reference texts: build them first ({source})", "not-found")
    origin = {"kind": kind, "by": labelled_by, "via": source}
    doc = write_manifest(
        ref_dir,
        tier,
        of_dataset,
        caveat=CAVEAT[tier].format(set="the labels its script fetches", source=source_line(origin)),
        source=source,
        redistributed=not not_redistributed,
        created_at=now(),
        promoted_from={"labels": None, "dataset_id": of_dataset, "source": origin},
        reason=reason,
        promoted_by=by,
    )
    return {
        "reference_id": reference_id,
        "path": str(ref_dir / "manifest.json"),
        "n_items": doc["n_items"],
        "tier": tier,
        "dataset_id": of_dataset,
        "promoted_from": source_line(origin),
    }


def say_manifest(result: dict[str, Any]) -> str:
    """The manifest written, its items, its tier and whose labels they are."""
    return f"{result['path']}  ({result['n_items']} item(s), {result['tier']}, promoted from {result['promoted_from']})"
