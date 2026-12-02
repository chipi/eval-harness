"""Descriptive per-item metrics added to a finished run (RFC-042 E): `evh run add-metrics`.

A run is frozen: its record, its fingerprint and its scores say what it measured, and `rescore` is the only way a score
changes (it needs the harness's adapter and replaces the arm in goals and rounds). A project that wants one more number per
item of a run it already has (robotics: the 0/1 `collision` its simulator logged and its scorer never wrote) adds it here:

    runs/<run>/metrics-added.json   {"version", "kinds": {metric: "descriptive"}, "additions": [who, when, why, the scores
                                     file's sha256, the metrics, how many items], "values": {item: {metric: number}}}

The file is the run's own and is never part of its fingerprint or its score: the readers join it to the run's FIRST score
(the measurement the pass made) when they read it, `record` for the means and kinds, `_runs.item_rows` for the items, so a
metric added is a descriptive metric of the run everywhere one is shown (`_runs.direction` says neutral for its kind), and
`added_metrics` on the record is how a reader marks it "added". Nothing else changes: no goal, round or promotion reads a
descriptive metric to decide.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evaluation_harness import _store

FILE = "metrics-added.json"
KIND = "descriptive"
VERSION = 1


def file_of(run_dir: Path) -> Path:
    """Where a run's added metrics are."""
    return Path(run_dir) / FILE


def load(run_dir: Path) -> dict[str, Any] | None:
    """A run's added metrics as the file holds them, None when it has none; ValueError for a file that cannot be read as
    one (validate names it). Readers go through `read`, which does not raise."""
    f = file_of(run_dir)
    if not _store.is_file(f):
        return None
    try:
        doc = json.loads(_store.read_text(f, encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"not JSON ({exc})") from exc
    if (
        not isinstance(doc, dict)
        or not isinstance(doc.get("values"), dict)
        or not isinstance(doc.get("kinds"), dict)
        or not isinstance(doc.get("additions"), list)
    ):
        raise ValueError("not a metrics-added.json: `values`, `kinds` and `additions` are its keys")
    return doc


def read(run_dir: Path) -> dict[str, Any] | None:
    """`load`, with a file that cannot be read the same as none: a page shows the run as it was measured, and validate
    says what is wrong with the file."""
    try:
        return load(run_dir)
    except ValueError:
        return None


def of_score(score_dir: Path, first: bool | None = None) -> dict[str, Any] | None:
    """The added metrics a score reads, None for a score that is not its run's first (the measurement the pass made: a
    re-score or a judging is another measurement of the outputs and keeps its own metrics). `first`: whether it is, when the
    caller has read the score's score.json already."""
    from evaluation_harness.model import runs as _model_runs  # noqa: PLC0415

    sd = Path(score_dir)
    if not _model_runs.is_score(sd):
        return None
    doc = read(_model_runs.run_of(sd))
    if doc is None:
        return None
    if first is None:
        first = bool(_model_runs.meta(sd).get("first"))
    return doc if first else None


def means(doc: dict[str, Any]) -> dict[str, float]:
    """Each added metric's mean over the items that carry it, as a run records a mean (6 places)."""
    acc: dict[str, list[float]] = {}
    for vals in doc["values"].values():
        for k, v in vals.items():
            acc.setdefault(k, []).append(float(v))
    return {k: round(sum(v) / len(v), 6) for k, v in sorted(acc.items())}


def who(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{metric: the addition that made it: {by, at, why, sha256}}; a later addition of a name would be refused, so each
    name has one."""
    out: dict[str, dict[str, Any]] = {}
    for add in doc["additions"]:
        for k in add.get("metrics") or []:
            out[k] = {
                "by": add.get("by"),
                "at": add.get("at"),
                "why": add.get("why"),
                "sha256": add.get("scores_sha256"),
            }
    return out


def merge_record(rec: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    """The record of a run's first score with its added metrics in it: their means in `scores`, their kind (descriptive) in
    `metric_kinds`, and `added_metrics` naming each with who added it and when. A name the record already holds is its own
    (an add refuses one, so only a file written by hand can say it): the record's value stands."""
    out = dict(rec)
    scores = dict(out.get("scores") or {})
    kinds = dict(out.get("metric_kinds") or {})
    taken = []
    for k, mean in means(doc).items():
        if k not in scores:
            scores[k] = mean
            kinds.setdefault(k, doc["kinds"].get(k, KIND))
            taken.append(k)
    out["scores"], out["metric_kinds"] = scores, kinds
    out["added_metrics"] = {k: v for k, v in who(doc).items() if k in taken}
    return out


def merge_row(row: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    """A first score's row with the item's added values in it (the row's own values stand)."""
    added = doc["values"].get(row.get("item_id"))
    return {**added, **row} if added else row


def problems(run_dir: Path, items: set[str], own: set[str]) -> list[str]:
    """What is wrong with a run's metrics-added.json (validate's V32): it cannot be read, holds an item the run does not
    have, names a metric the run scores itself, or a value that is not a number. `items`: the run's items, `own`: the
    metrics its own score has."""
    try:
        doc = load(run_dir)
    except ValueError as exc:
        return [f"{FILE}: {exc}"]
    if doc is None:
        return []
    out = []
    for item, vals in sorted(doc["values"].items()):
        if item not in items:
            out.append(f"{FILE} holds item {item!r}, which the run does not have")
        if not isinstance(vals, dict):
            out.append(f"{FILE}: item {item!r} is not an object of numbers")
            continue
        for k, v in sorted(vals.items()):
            if k in own:
                out.append(f"{FILE}: {k!r} is a metric the run scores itself")
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                out.append(f"{FILE}: item {item!r} {k!r} is not a number: {v!r}")
    return out
