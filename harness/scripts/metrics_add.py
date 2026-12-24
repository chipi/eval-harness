"""Add per-item numbers to a finished run, as descriptive metrics (RFC-042 E).

    evh run add-metrics robotics_m2_20261102T100000Z --scores collision.jsonl \\
        --reason "wall hits from the simulator's own log, which the scorer never wrote" --by person:ana

WHY THIS EXISTS
  A run is frozen. `rescore` needs the harness's adapter (an imported run has none) and replaces the arm in goals and
  rounds, and a second `import-run` of the system is a second run of one arm (validate's V8). A project that wants one more
  number per item of a run it already has, such as the 0/1 `collision` its simulator logged, adds it here. Nothing the run
  measured moves: the file is the run's own (`runs/<run>/metrics-added.json`), joined to the run's first score when it is
  read, never part of its fingerprint or its score.

WHAT IT REFUSES, each with its kind (RUNBOOK, "Refusals")
  * a run that is not there, or has no score (`not-found`); a run on a dataset whose text is hidden (`not-public`);
  * no reason (`bad-argument`): who added what, and why, is recorded;
  * a name the run already scores, or has added: it is never overwritten (`would-overwrite`); a name that could not be
    written in `--where metric.NAME:...` (`bad-argument`);
  * an item the run does not have (`not-found`), the same item twice, a value that is not a number (`invalid-file`);
  * a file that adds no metric (`bad-argument`).

WHAT IT RECORDS
  The values, the scores file's sha256, how many of the run's items it covers, who added it (`--by`, EVH_ACTOR) and when.
  The metrics are descriptive: they say what happened, never whether it was good, and no goal, round or promotion reads
  one to decide (`_runs.direction` says neutral for them).

INPUT
  --scores is the JSONL `import-run --scores` reads: {"item_id": "...", "<metric>": <number>, ...}. Every key but item_id
  is a metric; a key starting with "_" is skipped. A file may cover some of the run's items (the count is recorded).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evaluation_harness import _actor, _metrics_added, _runs, _store, _visibility
from evaluation_harness._common import die, now, sha256
from evaluation_harness._record import non_number
from evaluation_harness.import_run import read_scores
from evaluation_harness.model import runs as _model_runs

#: What a metric's name may not hold: `--where metric.NAME:VALUE` and `SCORER/METRIC` could not be written with it.
NAME_REFUSED = (":", "/", " ", "\t")


def _own_names(sd: Any, rec: dict[str, Any]) -> set[str]:
    """Every metric a score says it has: its means, its kinds and its directions, and the keys of its rows."""
    names = (
        set(rec.get("scores") or {})
        | set(rec.get("metric_kinds") or {})
        | set(rec.get("metric_directions") or {})
    )
    for row in _runs.item_rows(sd, strict=False, meta=False):
        names.update(k for k in row if k != "item_id" and not k.startswith("_"))
    return names


def body(*, run: str, scores: Path, why: str) -> dict[str, Any]:
    """Add the file's metrics to the run."""
    run_dir = _model_runs.run_dir(run)
    run_rec = _model_runs.run(run_dir)
    if run_rec is None:
        die(f"no run {run!r} under data/runs", "not-found")
    sd = _model_runs.first_score(run_dir)
    rec = _model_runs.record(sd) if sd else None
    if sd is None or rec is None:
        die(f"run {run} has no score (it did not finish): nothing to add a metric to", "not-found")
    dataset_id = str(run_rec.get("dataset_id") or "")
    if _visibility.hidden(dataset_id):
        die(
            f"run {run} is on {dataset_id}, a dataset whose text is hidden (`text: hidden`): its runs take no added "
            "files, which a release copies whole",
            "not-public",
        )
    note = (why or "").strip()
    if not note:
        die("--reason: say why these metrics are added (it is recorded with who added them)", "bad-argument")

    in_run = {r["item_id"] for r in _runs.item_rows(sd, strict=False, meta=False)}
    seen: set[str] = set()
    metrics: set[str] = set()
    values: dict[str, dict[str, float | int]] = {}
    for row in read_scores(scores):
        iid = row["item_id"]
        if iid in seen:
            die(f"item {iid!r} is scored twice in {scores}", "invalid-file")
        if iid not in in_run:
            die(f"item {iid!r} is not an item of run {run} ({len(in_run)} items)", "not-found")
        seen.add(iid)
        if (bad := non_number(row)) is not None:
            die(f"item {iid!r}: {bad}", "invalid-file")
        mine = {k: v for k, v in row.items() if k != "item_id" and not k.startswith("_")}
        metrics.update(mine)
        if mine:
            values[iid] = mine
    if not metrics:
        die(
            f"{scores} adds no metric: every key but item_id is one (a key starting with _ is skipped)",
            "bad-argument",
        )
    for name in sorted(metrics):
        if any(c in name for c in NAME_REFUSED):
            die(
                f"metric {name!r}: a name has no colon, slash or space (--where metric.NAME:VALUE and SCORER/METRIC "
                "could not write it)",
                "bad-argument",
            )
    taken = _own_names(sd, rec)
    added_already = _metrics_added.who(_metrics_added.read(_model_runs.run_dir(run)) or {"additions": []})
    for name in sorted(metrics & taken):
        said = added_already.get(name)
        has = f"has {name} added, by {_actor.said(said.get('by'))}" if said else f"scores {name}"
        die(
            f"run {run} already {has}: a metric is never overwritten (give it another name)",
            "would-overwrite",
        )

    doc = _metrics_added.read(run_dir) or {
        "version": _metrics_added.VERSION,
        "kinds": {},
        "additions": [],
        "values": {},
    }
    for iid, mine in values.items():
        doc["values"].setdefault(iid, {}).update(mine)
    doc["kinds"].update(dict.fromkeys(metrics, _metrics_added.KIND))
    doc["additions"].append(
        {
            "metrics": sorted(metrics),
            "scores_file": scores.name,
            "scores_sha256": sha256(scores),
            "items": len(seen),
            "items_in_run": len(in_run),
            "why": note,
            "by": _actor.actor(),
            "at": now(),
        }
    )
    where = _metrics_added.file_of(run_dir)
    _store.write_text(where, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    means = {
        k: round(
            sum(float(v[k]) for v in values.values() if k in v) / sum(1 for v in values.values() if k in v), 6
        )
        for k in sorted(metrics)
    }
    return {
        "run_id": run,
        "metrics": sorted(metrics),
        "items": len(seen),
        "items_in_run": len(in_run),
        "scores": means,
        "file": f"runs/{run}/{_metrics_added.FILE}",
    }


def say_added(result: dict[str, Any]) -> str:
    """The metrics added with their means, how many of the run's items they cover, and where they are."""
    cover = f"{result['items']}/{result['items_in_run']} items" + (
        "" if result["items"] == result["items_in_run"] else " (subset)"
    )
    means = ", ".join(f"{k} (mean {v})" for k, v in result["scores"].items())
    return (
        f"added to {result['run_id']}: {means}, {cover}\n"
        "  descriptive: they say what happened, and no goal, round or promotion reads one to decide\n"
        f"  {result['file']}"
    )
