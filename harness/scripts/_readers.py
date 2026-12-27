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
    """Refuse `what` (not-allowed) when the dataset names its readers and `reader` is not one."""
    doc = _seal.record_of(dataset_id, data)
    if _datasets.may_read(doc, reader):
        return
    names = ", ".join(_datasets.readers_of(doc) or [])
    die(
        f"{dataset_id} may be read only by {names}; {reader} is not one. {what} is refused before anything is called "
        f"or written (who may read it: evh dataset set {dataset_id} --readers a_v1,b_*; readers decides who may call "
        "on a dataset, not who may see it)",
        "not-allowed",
    )
