"""Import per-item scores produced OUTSIDE the harness, as a run the harness can test.

    evh run import --dataset-id my_v1 --system-id arm_a \\
        --scores scores.jsonl --primary-metric wer --asc \\
        --build-ref <commit of the system that produced the outputs> \\
        --source path/to/original/run --scorer-id my_scorer --scorer-file path/to/scorer.py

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
  --onto RUN with --reference-id REF adds the scores to an imported run as another score, against a reference it is
  not scored against yet (the dataset relabelled): one run, read under REF's id as its own arm, and promoted
  with `evh run-promote --reference REF` as that reference's baseline.

A SCORER IS ITS CODE
  Pass --scorer-file (repeatable): the run then records the hash of the scoring code, and two runs that both record
  one and agree were scored by one scorer, whatever their --scorer-id (comparisons, a round's promotion hold and a repeat's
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

from evaluation_harness import _jsonout, _outputs, _store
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
from evaluation_harness.ops import legacy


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
    `silver/<name>` id names. The id is otherwise free-form (0.8.0 took any, and a project keeps its references where it
    likes). A tier with no reference is refused: it would say scored against nothing."""
    if tier and not reference_id:
        die(f"--reference-tier {tier} names a tier of --reference-id, and none is given", "bad-argument")
    if not reference_id:
        return None
    found, _, name = reference_id.partition("/")
    if found not in ("gold", "silver") or not name:
        return tier
    if tier and tier != found:
        die(
            f"--reference-tier {tier} but --reference-id {reference_id} is {found}: a reference's tier is the one its id "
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


def _onto(args: Any) -> dict:
    """--onto RUN: the scores are another score of an imported run already here, against another reference (a dataset
    relabelled): the run stays one run (V8), the score is written beside its others and read under its reference.
    Refused for a run that was not imported (its outputs are stored: `evh rescore` scores them again), for another
    dataset or system than the run's, without --reference-id, and against a reference the run is already scored against.
    Returns the run's record."""
    if args.run_id:
        die(
            "--onto names the run the score is added to; --run-id names a new one: one or the other",
            "bad-argument",
        )
    if not args.reference_id:
        die(
            "--onto needs --reference-id: a run's next score is against another reference than the ones it has",
            "bad-argument",
        )
    rec = _model_runs.run(_model_runs.run_dir(args.onto))
    if rec is None:
        die(f"--onto {args.onto}: no such run", "not-found")
    if not (rec.get("params") or {}).get("imported"):
        die(
            f"--onto {args.onto}: the run was not imported; its outputs are stored, and evh rescore scores them again",
            "not-allowed",
        )
    if (rec.get("dataset_id"), rec.get("system_id")) != (args.dataset_id, args.system_id):
        die(
            f"--onto {args.onto}: the run is {rec.get('system_id')} on {rec.get('dataset_id')}, not "
            f"{args.system_id} on {args.dataset_id}",
            "mismatch",
        )
    for sd in _model_runs.scores_of(args.onto):
        ref = (((_model_runs.record(sd) or {}).get("fingerprint") or {}).get("data") or {}).get(
            "reference_id"
        )
        if ref == args.reference_id:
            die(
                f"{args.onto} is already scored against {ref} ({sd.name}): a score is not written over, so nothing is",
                "would-overwrite",
            )
    return rec


def body(**inputs: Any) -> int:
    """Import external scores as a harness run."""
    args = legacy.namespace(inputs, "run-import")
    plain_id_ok(args.system_id, "--system-id")
    if args.run_id:
        plain_id_ok(args.run_id, "--run-id")
    _goal_named(args.goal)
    made_at = None
    if args.made_at:
        from evaluation_harness._fields import moment  # noqa: PLC0415

        t = moment(args.made_at)
        if t is None:
            die(
                f"--made-at {args.made_at!r}: an ISO date-time with an offset (2026-11-01T10:00:00Z)",
                "bad-argument",
            )
        if t > moment(now()):
            die(
                f"--made-at {args.made_at}: is after now ({now()}); a run is imported after it was made",
                "bad-argument",
            )
        made_at = t.isoformat()
    reference_tier = _reference_tier(args.reference_id, args.reference_tier)
    if args.reference_id:
        refuse_unknown_reference(args.reference_id)
    ds_file = DATASETS / f"{dataset_id_ok(args.dataset_id)}.json"
    if not _store.is_file(ds_file):
        die(
            f"dataset {args.dataset_id} is not frozen: {ds_file} does not exist. "
            f"Freeze the items first (evh dataset create).",
            "not-found",
        )
    dataset = read_json(ds_file)
    known = {it["item_id"] for it in dataset["items"]}

    rows = read_scores(args.scores)
    seen: set[str] = set()
    metrics: set[str] = set()
    for row in rows:
        iid = row["item_id"]
        if iid in seen:
            die(f"item {iid!r} is scored twice in {args.scores}", "invalid-file")
        if iid not in known:
            die(f"item {iid!r} is not in dataset {args.dataset_id}", "not-found")
        seen.add(iid)
        if (
            bad := non_number(row)
        ) is not None:  # the one test of every writer (infinity too: the old one let it by)
            die(f"item {iid!r}: {bad}", "invalid-file")
        metrics.update(k for k in row if k != "item_id" and not k.startswith("_"))
    if args.primary_metric not in metrics:
        die(
            f"--primary-metric {args.primary_metric!r} is not among the scored metrics: {sorted(metrics)}",
            "bad-argument",
        )
    missing = sorted(known - seen)
    if missing and not args.allow_subset:
        die(
            f"{len(missing)} of {len(known)} items have no scores (first: {missing[0]}). "
            f"Pass --allow-subset to import anyway; the coverage is recorded on the run.",
            "not-enough",
        )

    kinds = {}
    for spec in args.metric_kind:
        k, _, v = spec.partition("=")
        if v not in ("quality", "descriptive", "cost", "speed"):
            die(
                f"--metric-kind {spec!r}: kind must be quality, descriptive, cost or speed",
                "bad-argument",
            )
        kinds[k] = v

    scores = {}
    for m in sorted(metrics):
        vals = [r[m] for r in rows if m in r]
        scores[m] = round(sum(vals) / len(vals), 6)

    onto = _onto(args) if args.onto else None
    run_id = args.onto or args.run_id or f"{args.system_id}_{now().replace('-', '').replace(':', '')}"
    run_dir = _model_runs.run_dir(run_id)
    if onto is None and _store.exists(run_dir):
        die(f"{run_dir} already exists", "would-overwrite")

    scorer_sha256 = None
    if args.scorer_file:
        from evaluation_harness._codeid import file_sha256  # noqa: PLC0415

        parts = []
        for f in args.scorer_file:
            h = file_sha256(f)
            if h is None:
                die(f"cannot read --scorer-file {f}", "not-found")
            parts.append(h)
        # One file: its own hash. Several: one hash over theirs, in the order given.
        scorer_sha256 = parts[0] if len(parts) == 1 else hashlib.sha256("\n".join(parts).encode()).hexdigest()
    imported = {
        "source": args.source,
        "scorer_id": args.scorer_id,
        "scorer_sha256": scorer_sha256,
        "scores_file": args.scores.name,
        # The exact bytes imported: a name can be reused, a hash cannot.
        "scores_sha256": sha256(args.scores),
        "items_scored": len(seen),
        "items_in_dataset": len(known),
    }
    params = {"imported": True, "source": args.source}
    fingerprint = build_fingerprint(
        root=ROOT,
        data_dir=DATA,
        dataset=dataset,
        reference_id=args.reference_id,
        reference_tier=reference_tier,
        system_id=args.system_id,
        params=params,
        adapter_id=f"imported:{args.scorer_id}",
        adapter_path=None,
        # The scoring code is the instrument: inside the hash, so two imports scored by different
        # versions of it are not "the same conditions". `imported` (added below) stays outside:
        # its scores_sha256 is the result, unique to every run.
        adapter_sha256=scorer_sha256,
    )
    fingerprint["imported"] = imported
    # A score added to a run keeps the run's own record (its hypothesis among it): only the measurement is new.
    hypothesis = _hypothesis_of(args.system_id, made_at) if onto is None else {}

    metrics_doc = run_record(
        run_id=run_id,
        dataset_id=args.dataset_id,
        system_id=args.system_id,
        build={"ref": args.build_ref, "dirty": None, "source": "import-run --build-ref"},
        scores=scores,
        n_items=len(rows),
        params=params,
        adapter=f"imported:{args.scorer_id}",
        metric_kinds=kinds,
        # --asc is the importer's way of saying what an adapter says with METRIC_DIRECTIONS.
        metric_directions={args.primary_metric: "lower"} if args.asc else None,
        primary_metric=args.primary_metric,
        fingerprint=fingerprint,
        imported=imported,
        reference_tier=reference_tier,
        goal=args.goal or None,
        **hypothesis,
    )
    # An import without scorer files has no instrument hash: the scorer's id stands in, hashed, so the score has
    # a key.
    scorer = _model_runs.scorer_of(metrics_doc) or imported_scorer_key(args.scorer_id)
    cover = f"{len(seen)}/{len(known)} items" + (" (subset)" if missing else "")
    if onto is not None:
        # Read under the reference's id: a run's scores against two references are two arms, each with its own baseline
        # (rescore's label names every silver reference `silver`, and one shadowed the other: eval, 2026-12-16).
        label_as = args.reference_id
        score_dir = _model_runs.write_score(
            run_id, scorer, args.reference_id, {**onto, **metrics_doc}, label_as=label_as
        )
        _outputs.write_rows(score_dir, rows)
        print(
            f"scored {run_id} again, against {args.reference_id}: {cover}, {len(metrics)} metric(s), "
            f"{args.primary_metric}={scores[args.primary_metric]}, read as {label_as!r}"
        )
    else:
        _model_runs.write_run(
            run_id,
            {
                **_model_runs.run_part(metrics_doc),
                "started_at": now(),
                "purpose": "run",
                "machine": _model_runs.machine_of(fingerprint),
            },
        )
        score_dir = _model_runs.write_score(run_id, scorer, args.reference_id, metrics_doc, first=True)
        _outputs.write_rows(score_dir, rows)
        print(
            f"imported {run_id}: {cover}, {len(metrics)} metric(s), "
            f"{args.primary_metric}={scores[args.primary_metric]}"
        )
    print(f"  {run_dir}")
    if hypothesis:
        from evaluation_harness._hypothesis import said  # noqa: PLC0415

        print(f"  hypothesis  named in advance: {said(hypothesis['hypothesis_in_advance'])}")
    if args.reference_id and not reference_found(args.reference_id):
        print(f"note: {missing_reference_note(args.reference_id, {run_id})}", file=sys.stderr)
    _jsonout.values({"run_id": run_id, "dir": str(run_dir), "items": len(seen), "scores": scores})
    return 0
