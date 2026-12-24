"""Import per-item scores produced OUTSIDE the harness, as a run the harness can test.

    evh run import --dataset my_v1 --system arm_a \\
        --scores scores.jsonl --primary-metric wer --asc \\
        --build-ref <commit of the system that produced the outputs> \\
        --source path/to/original/run --scored-by my_scorer --scorer-file path/to/scorer.py

WHY THIS EXISTS
  A project that already has runs -- made by its own pipeline, scored by its own scorers
  -- should not have to re-run anything to get significance tests on them. What the
  paired tests need is one score per item per arm, on the same frozen items. This writes
  exactly that as an ordinary run (run.json, and under it the score: metrics.json + predictions.jsonl),
  so pair-test, family-test, leaderboard, rank-stability and validate read it like any
  other run.

WHAT IT REFUSES
  * a dataset that is not frozen here (the items, and their hashes, are the contract);
  * scores for an item the dataset does not have, or the same item twice;
  * a non-numeric score, or a NaN;
  * items missing from the scores, unless --allow-subset, and then the coverage is
    recorded on the run, so a test on 40 of 50 items cannot pass for a test on 50;
  * a build ref that is not given: the system that produced the outputs is half of what
    the numbers mean, and the project's own commit is not it.

WHAT IT RECORDS
  The fingerprint marks the run `imported`, with where it came from (`--source`), which
  scorer produced the numbers and that scorer's hash, and the harness version that
  imported it. The harness did not call the system or score the outputs; the run says so.
  A hypothesis in the system's file is recorded as `evh run` records it, named in advance when it was committed
  before --made-at (the run's own time; without it, not determinable).

A SECOND SCORE (ADR-0031)
  --onto RUN with --reference REF adds the scores to an imported run as another score, against a reference it is
  not scored against yet (the dataset relabelled): one run, read under REF's id as its own arm, and promoted
  with `evh run promote --reference REF` as that reference's baseline.

A SCORER IS ITS CODE
  Pass --scorer-file (repeatable): the run then records the hash of the scoring code, and two runs that both record
  one and agree were scored by one scorer, whatever their --scored-by (comparisons, a round's promotion hold and a repeat's
  membership read them as one). Name the scorer by the commit that last changed it, not the project's HEAD. Without a
  file the id decides, and a comparison with a file on one side only names the run that has none.

INPUT
  --scores is JSONL, one row per item: {"item_id": "...", "<metric>": <number>, ...}.
  Every key but item_id is a metric; a key starting with "_" is carried as metadata.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from evaluation_harness import _outputs, _store
from evaluation_harness._common import (
    DATA,
    DATASETS,
    ROOT,
    dataset_id_ok,
    die,
    goal_required_from,
    imported_scorer_key,
    jsonl_lines,
    load_goals,
    missing_reference_note,
    now,
    plain_id_ok,
    read_json,
    reference_found,
    refuse_unknown_reference,
    sha256,
)
from evaluation_harness._fingerprint import build_fingerprint
from evaluation_harness._record import non_number, run_record
from evaluation_harness.model import runs as _model_runs


def read_scores(path: Path) -> list:
    """The rows of a --scores file: a JSON object with an item_id on each line (`metrics-add` reads the same file)."""
    rows = []
    for n, raw in enumerate(jsonl_lines(_store.read_text(path, encoding="utf-8")), 1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError as exc:
            die(f"{path}:{n}: not JSON ({exc})", "invalid-file")
        if not isinstance(row, dict) or "item_id" not in row:
            die(f"{path}:{n}: each row must be an object with an item_id", "invalid-file")
        rows.append(row)
    return rows


def _reference_tier(reference_id: str | None, tier: str | None) -> str | None:
    """The tier recorded for the reference the scores are against: the one given, else the one a `gold/<name>` or
    `silver/<name>` id names. The id is otherwise free-form (a project keeps its references where it
    likes). A tier with no reference is refused: it would say scored against nothing."""
    if tier and not reference_id:
        die(f"--reference-tier {tier} names a tier of --reference, and none is given", "bad-argument")
    if not reference_id:
        return None
    found, _, name = reference_id.partition("/")
    if found not in ("gold", "silver") or not name:
        return tier
    if tier and tier != found:
        die(
            f"--reference-tier {tier} but --reference {reference_id} is {found}: a reference's tier is the one its id "
            "names",
            "mismatch",
        )
    return found


def _goal_named(goal: str | None) -> None:
    """The goal the import answers is one of the project's; with none named, the project's goal policy (data/goals/
    policy.yaml) must not require one yet, as `evh run create` is held to it."""
    if goal:
        if goal not in load_goals():
            die(
                f"--goal {goal!r} is not in {', '.join(sorted(load_goals())) or 'the project (no goals)'}",
                "not-found",
            )
    elif since := goal_required_from():
        die(
            f"goals are required from {since} (data/goals/policy.yaml): name the goal this run answers with --goal "
            "(evh goal list)",
            "bad-argument",
        )


def _hypothesis_of(system_id: str, made_at: str | None) -> dict:
    """The system's hypothesis as `evh run` records it (ADR-0025): {} when the project has no file for the system or
    it holds none. An import comes after its run, so named in advance is tested against the run's own time, --made-at;
    without it the import cannot say when the run was made, and whether it was named in advance is not determinable."""
    from evaluation_harness import _hypothesis, _models  # noqa: PLC0415
    from evaluation_harness._fingerprint import _git  # noqa: PLC0415

    f = _hypothesis.system_ids().get(system_id)
    h = _hypothesis.of(_models._read(f) or {}) if f else None
    if f is None or not h:
        return {}
    if made_at is None:
        why = "the import does not say when the run was made: pass --made-at"
        return {
            "hypothesis": h,
            "hypothesis_in_advance": {"named": None, "commit": None, "committed_at": None, "why": why},
        }
    # Ancestry from the project's HEAD at the import, the time from the run: a hypothesis committed after the run
    # (and before the import) is not named in advance.
    head = _git(Path(f).resolve().parent, "rev-parse", "HEAD") or ""
    rec = _hypothesis.record_for({"hypothesis": h}, Path(f), {"source": "git", "ref": head}, made_at)
    rec["hypothesis_in_advance"]["before"] = made_at
    return rec


def _onto(
    *, onto: str, run_id: str | None, reference_id: str | None, dataset_id: str, system_id: str
) -> dict:
    """--onto RUN: the scores are another score of an imported run already here, against another reference (a dataset
    relabelled): the run stays one run (V8), the score is written beside its others and read under its reference.
    Refused for a run that was not imported (its outputs are stored: `evh run rescore` scores them again), for another
    dataset or system than the run's, without --reference, and against a reference the run is already scored against.
    Returns the run's record."""
    if run_id:
        die(
            "--onto names the run the score is added to; RUN names a new one: one or the other",
            "bad-argument",
        )
    if not reference_id:
        die(
            "--onto needs --reference: a run's next score is against another reference than the ones it has",
            "bad-argument",
        )
    rec = _model_runs.run(_model_runs.run_dir(onto))
    if rec is None:
        die(f"--onto {onto}: no such run", "not-found")
    if not (rec.get("params") or {}).get("imported"):
        die(
            f"--onto {onto}: the run was not imported; its outputs are stored, and evh run rescore scores them again",
            "not-allowed",
        )
    if (rec.get("dataset_id"), rec.get("system_id")) != (dataset_id, system_id):
        die(
            f"--onto {onto}: the run is {rec.get('system_id')} on {rec.get('dataset_id')}, not "
            f"{system_id} on {dataset_id}",
            "mismatch",
        )
    for sd in _model_runs.scores_of(onto):
        ref = (((_model_runs.record(sd) or {}).get("fingerprint") or {}).get("data") or {}).get(
            "reference_id"
        )
        if ref == reference_id:
            die(
                f"{onto} is already scored against {ref} ({sd.name}): a score is not written over, so nothing is",
                "would-overwrite",
            )
    return rec


def _parse_made_at(made_at: str | None) -> str | None:
    """The normalized ISO date-time --made-at stands for, or None when it was not given."""
    if made_at:
        from evaluation_harness._fields import moment  # noqa: PLC0415

        t = moment(made_at)
        if t is None:
            die(
                f"--made-at {made_at!r}: an ISO date-time with an offset (2026-11-01T10:00:00Z)",
                "bad-argument",
            )
        if t > moment(now()):
            die(
                f"--made-at {made_at}: is after now ({now()}); a run is imported after it was made",
                "bad-argument",
            )
        made_at = t.isoformat()
    return made_at


def _check_rows(
    rows: list,
    *,
    known: set[str],
    seen: set[str],
    metrics: set[str],
    scores: Path,
    dataset_id: str,
) -> None:
    """Check every scored row against the frozen dataset, filling in the items seen and the metrics scored."""
    for row in rows:
        iid = row["item_id"]
        if iid in seen:
            die(f"item {iid!r} is scored twice in {scores}", "invalid-file")
        if iid not in known:
            die(f"item {iid!r} is not in dataset {dataset_id}", "not-found")
        seen.add(iid)
        if (
            bad := non_number(row)
        ) is not None:  # the one test of every writer (infinity too: the old one let it by)
            die(f"item {iid!r}: {bad}", "invalid-file")
        metrics.update(k for k in row if k != "item_id" and not k.startswith("_"))


def _metric_kinds(metric_kind: list[str]) -> dict[str, str]:
    """The kinds --metric-kind named, as a mapping from metric name to kind."""
    kinds = {}
    for spec in metric_kind:
        k, _, v = spec.partition("=")
        if v not in ("quality", "descriptive", "cost", "speed"):
            die(
                f"--metric-kind {spec!r}: kind must be quality, descriptive, cost or speed",
                "bad-argument",
            )
        kinds[k] = v
    return kinds


def _scorer_sha256(scorer_file: list[str]) -> str | None:
    """The hash of the scorer files given: one file's own hash, or one hash over all of them in order."""
    scorer_sha256 = None
    if scorer_file:
        from evaluation_harness._codeid import file_sha256  # noqa: PLC0415

        parts = []
        for f in scorer_file:
            h = file_sha256(Path(f))
            if h is None:
                die(f"cannot read --scorer-file {f}", "not-found")
            parts.append(h)
        # One file: its own hash. Several: one hash over theirs, in the order given.
        scorer_sha256 = parts[0] if len(parts) == 1 else hashlib.sha256("\n".join(parts).encode()).hexdigest()
    return scorer_sha256


def _write_scores(
    rid: str,
    scorer: str,
    reference_id: str | None,
    *,
    metrics_doc: dict[str, Any],
    rows: list[dict],
    onto_rec: dict | None,
    fingerprint: dict[str, Any],
) -> str | None:
    """Write a new run with its first score, or one more score of the --onto run: then the name it is read as."""
    if onto_rec is not None:
        # Read under the reference's id: a run's scores against two references are two arms, each with its own baseline
        # (rescore's label names every silver reference `silver`, and one shadowed the other: eval, 2026-12-16).
        label_as = reference_id or ""
        score_dir = _model_runs.write_score(
            rid, scorer, reference_id, {**onto_rec, **metrics_doc}, label_as=label_as
        )
        _outputs.write_rows(score_dir, rows)
        return label_as
    else:
        _model_runs.write_run(
            rid,
            {
                **_model_runs.run_part(metrics_doc),
                "started_at": now(),
                "purpose": "run",
                "machine": _model_runs.machine_of(fingerprint),
            },
        )
        score_dir = _model_runs.write_score(rid, scorer, reference_id, metrics_doc, first=True)
        _outputs.write_rows(score_dir, rows)
    return None


def body(
    *,
    dataset_id: str,
    system_id: str,
    scores: Path,
    primary_metric: str,
    asc: bool,
    build_ref: str,
    source: str,
    scorer_id: str,
    scorer_file: list[str],
    reference_id: str | None,
    reference_tier: str | None,
    metric_kind: list[str],
    allow_subset: bool,
    run_id: str | None,
    onto: str | None,
    made_at: str | None,
    goal: str | None,
) -> dict[str, Any]:
    """Import external scores as a harness run."""
    plain_id_ok(system_id, "--system")
    if run_id:
        plain_id_ok(run_id, "RUN")
    _goal_named(goal)
    made_at = _parse_made_at(made_at)
    tier = _reference_tier(reference_id, reference_tier)
    if reference_id:
        refuse_unknown_reference(reference_id)
    ds_file = DATASETS / f"{dataset_id_ok(dataset_id)}.json"
    if not _store.is_file(ds_file):
        die(
            f"dataset {dataset_id} is not frozen: {ds_file} does not exist. "
            f"Freeze the items first (evh dataset create).",
            "not-found",
        )
    dataset = read_json(ds_file)
    known = {it["item_id"] for it in dataset["items"]}

    rows = read_scores(scores)
    seen: set[str] = set()
    metrics: set[str] = set()
    _check_rows(rows, known=known, seen=seen, metrics=metrics, scores=scores, dataset_id=dataset_id)
    if primary_metric not in metrics:
        die(
            f"--primary-metric {primary_metric!r} is not among the scored metrics: {sorted(metrics)}",
            "bad-argument",
        )
    missing = sorted(known - seen)
    if missing and not allow_subset:
        die(
            f"{len(missing)} of {len(known)} items have no scores (first: {missing[0]}). "
            f"Pass --allow-subset to import anyway; the coverage is recorded on the run.",
            "not-enough",
        )

    kinds = _metric_kinds(metric_kind)

    means = {}
    for m in sorted(metrics):
        vals = [r[m] for r in rows if m in r]
        means[m] = round(sum(vals) / len(vals), 6)

    onto_rec = None
    if onto:
        onto_rec = _onto(
            onto=onto, run_id=run_id, reference_id=reference_id, dataset_id=dataset_id, system_id=system_id
        )
    rid = onto or run_id or f"{system_id}_{now().replace('-', '').replace(':', '')}"
    run_dir = _model_runs.run_dir(rid)
    if onto_rec is None and _store.exists(run_dir):
        die(f"{run_dir} already exists", "would-overwrite")

    scorer_sha256 = _scorer_sha256(scorer_file)
    imported = {
        "source": source,
        "scorer_id": scorer_id,
        "scorer_sha256": scorer_sha256,
        "scores_file": scores.name,
        # The exact bytes imported: a name can be reused, a hash cannot.
        "scores_sha256": sha256(scores),
        "items_scored": len(seen),
        "items_in_dataset": len(known),
    }
    params = {"imported": True, "source": source}
    fingerprint = build_fingerprint(
        root=ROOT,
        data_dir=DATA,
        dataset=dataset,
        reference_id=reference_id,
        reference_tier=tier,
        system_id=system_id,
        params=params,
        adapter_id=f"imported:{scorer_id}",
        adapter_path=None,
        # The scoring code is the instrument: inside the hash, so two imports scored by different
        # versions of it are not "the same conditions". `imported` (added below) stays outside:
        # its scores_sha256 is the result, unique to every run.
        adapter_sha256=scorer_sha256,
    )
    fingerprint["imported"] = imported
    # A score added to a run keeps the run's own record (its hypothesis among it): only the measurement is new.
    hypothesis = _hypothesis_of(system_id, made_at) if onto_rec is None else {}

    metrics_doc = run_record(
        run_id=rid,
        dataset_id=dataset_id,
        system_id=system_id,
        build={"ref": build_ref, "dirty": None, "source": "import-run --build-ref"},
        scores=means,
        n_items=len(rows),
        params=params,
        adapter=f"imported:{scorer_id}",
        metric_kinds=kinds,
        # --asc is the importer's way of saying what an adapter says with METRIC_DIRECTIONS.
        metric_directions={primary_metric: "lower"} if asc else None,
        primary_metric=primary_metric,
        fingerprint=fingerprint,
        imported=imported,
        reference_tier=tier,
        goal=goal or None,
        **hypothesis,
    )
    # An import without scorer files has no instrument hash: the scorer's id stands in, hashed, so the score has
    # a key.
    scorer = _model_runs.scorer_of(metrics_doc) or imported_scorer_key(scorer_id)
    cover = f"{len(seen)}/{len(known)} items" + (" (subset)" if missing else "")
    label_as = _write_scores(
        rid,
        scorer,
        reference_id,
        metrics_doc=metrics_doc,
        rows=rows,
        onto_rec=onto_rec,
        fingerprint=fingerprint,
    )
    if reference_id and not reference_found(reference_id):
        # stderr, as before: a note outside the answer (ops/notes would print it on stdout, as `NOTE:`)
        print(f"note: {missing_reference_note(reference_id, {rid})}", file=sys.stderr)
    from evaluation_harness._hypothesis import said  # noqa: PLC0415

    return {
        "run_id": rid,
        "dir": str(run_dir),
        "items": len(seen),
        "scores": means,
        "again": onto_rec is not None,
        "reference_id": reference_id,
        "label_as": label_as if onto_rec is not None else None,
        "cover": cover,
        "metrics": len(metrics),
        "primary_metric": primary_metric,
        "hypothesis": said(hypothesis["hypothesis_in_advance"]) if hypothesis else None,
    }


def say_import(r: dict[str, Any]) -> str:
    """The run imported (or scored again against another reference), what it covers and its primary score."""
    primary = f"{r['primary_metric']}={r['scores'][r['primary_metric']]}"
    lines = [
        f"scored {r['run_id']} again, against {r['reference_id']}: {r['cover']}, {r['metrics']} metric(s), "
        f"{primary}, read as {r['label_as']!r}"
        if r["again"]
        else f"imported {r['run_id']}: {r['cover']}, {r['metrics']} metric(s), {primary}",
        f"  {r['dir']}",
    ]
    if r["hypothesis"]:
        lines.append(f"  hypothesis  named in advance: {r['hypothesis']}")
    return "\n".join(lines)
