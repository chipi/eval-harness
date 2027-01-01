"""Who may call on a dataset (RFC-044 C): the one refusal every route that sends an item's content to a model uses.

A dataset's record may name `readers`: system ids or globs, and judges as `judge:<scorer_id>/<judge_id>`. A route that
would call a system or a judge on the dataset asks `refuse_reader` first, before any call and before anything is written.
`model.datasets.may_read` decides; this module names the reader of a system and dies with the one message.

`readers` decides who may *call* on a dataset, not who may *see* it (that is `text: hidden` and the seal's exposure
register): a route that makes no call (a re-score, `label from-run`, silver calibration, a reader of stored outputs)
does not ask.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evaluation_harness import _seal
from evaluation_harness._common import die
from evaluation_harness.model import datasets as _datasets

#: The adapter of the system a judge is on a validation (`scorer validate` writes it).
_JUDGE_ADAPTER = "judge_validation.py"


def judge_name(scorer_id: str, judge_id: str) -> str:
    """How a dataset's `readers` names a judge."""
    return f"judge:{scorer_id}/{judge_id}"


def reader_of(cfg: dict[str, Any]) -> str | None:
    """The name a system is read by: its id; for the system that is a judge on a validation, the judge's name. None
    for the validation's random floor, which calls no model."""
    params = cfg.get("params") or {}
    if (
        str(cfg.get("adapter") or "").endswith(_JUDGE_ADAPTER)
        and params.get("scorer")
        and params.get("judge")
    ):
        if params.get("provider") == "random":
            return None
        return judge_name(str(params["scorer"]), str(params["judge"]))
    return str(cfg["system_id"])


def refuse_reader(dataset_id: str | None, reader: str | None, what: str, data: Path | None = None) -> None:
    """Refuse `what` (not-allowed) when the dataset's readers, its own met with those of every ancestor, do not name
    `reader`; and when an ancestor's record is not there, for it cannot be told who may read it."""
    doc = _seal.record_of(dataset_id, data)
    if doc:
        doc.setdefault("dataset_id", dataset_id)
    readers, origins, missing = _datasets.lineage_readers(doc, data)
    if reader is None or (readers is None and not missing):
        return
    if why := _datasets.lineage_problem(doc, data):
        die(
            f"{why}; no one may read {dataset_id} until it is fixed, so {what} is refused before anything is called "
            f"or written (edit data/datasets/{dataset_id}.json, or set them: evh dataset set {dataset_id} "
            "--readers a_v1,b_*)",
            "not-allowed",
        )
    if missing and _datasets.readers_of(doc) is None:
        die(
            f"{dataset_id} is made from {', '.join(missing)}, which is not in this project: who may read it cannot "
            f"be told, so {what} is refused before anything is called or written. Say who may read it: "
            f"evh dataset set {dataset_id} --readers <who may read it>",
            "not-allowed",
        )
    if _datasets.may_read(doc, reader, data):
        return
    where = [o for o in origins if o != dataset_id]
    named = (
        f"read only by {', '.join(readers)}" if readers else "read by no one (its readers is an empty list)"
    )
    die(
        f"{dataset_id} may be {named}; {reader} is not one. {what} is refused before "
        "anything is called or written"
        + (f" (readers it has from {', '.join(where)})" if where else "")
        + f" (who may read it: evh dataset set {dataset_id} --readers a_v1,b_*; readers decides who may call "
        "on a dataset, not who may see it)",
        "not-allowed",
    )
