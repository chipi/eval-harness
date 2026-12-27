"""Replay a system at the commits production ran and compare it with production's arm, item by item (RFC-030).

    evh faithfulness measure --system filing_replay_v1 --dataset filing_history_v1 --production production_v1_20261105T120000
    evh faithfulness measure --system filing_replay_v1 --dataset filing_history_v1 --production <run> --dry-run

Every item of the dataset runs, in the replay's order, at the commit its code record says ran it then; each output is
compared with production's (a recorded arm's run on the same dataset) by the adapter's `same(a, b)`, else as text.
The result is written once, data/faithfulness/<model_id>/<n>.json: the counts, every disagreement with both sides, the
hashes the gate checks (items, the record's deployed versions, adapter and its support modules), and the coverage:
per commit, the functions of the system's code the replay entered and those it never did. The Models page and
`evh model list` read each version's summary from the records. It measures: exit 0 whatever it found. A disagreement whose cause is outside the system is named with `evh faithfulness name`.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from evaluation_harness import (
    _codeload,
    _coderec,
    _coverage,
    _events,
    _faith,
    _outputs,
    _providers,
    _replay,
)
from evaluation_harness._common import (
    DATA,
    EXIT_STOPPED,
    ROOT,
    die,
    load_dataset,
    now,
)
from evaluation_harness.model import faithfulness as model_faithfulness

#: Disagreements printed; the record keeps every one.
SHOWN = 30


def body(*, system: str, dataset: str, production: str, dry_run: bool) -> dict[str, Any]:
    """Replay at the recorded commits and compare with production."""
    return _faithfulness(system=system, dataset=dataset, production=production, dry_run=dry_run)


def _production(run_id: str, ds: dict[str, Any]) -> dict[str, str]:
    from evaluation_harness._fingerprint import items_digest  # noqa: PLC0415
    from evaluation_harness.model import runs as _model_runs  # noqa: PLC0415

    d = _model_runs.first_score(run_id)
    m = _model_runs.record(d) if d else None
    if d is None or m is None:
        die(f"--production {run_id}: no finished run in data/runs", "not-found")
    if m.get("dataset_id") != ds["dataset_id"]:
        die(
            f"--production {run_id} ran on {m.get('dataset_id')}, the replay on {ds['dataset_id']}",
            "mismatch",
        )
    have = ((m.get("fingerprint") or {}).get("data") or {}).get("items_sha256")
    if have and have != items_digest(ds):
        die(
            f"--production {run_id} ran on other items of {ds['dataset_id']} (its items hash differs)",
            "mismatch",
        )
    out = _outputs.outputs(d)
    if not out:
        die(f"--production {run_id} has no outputs", "not-found")
    return out


def _coverage_of(tracer: Any) -> dict[str, Any]:
    """Per commit, the functions of the system's code the replay entered and those it never did."""

    def version(f: str) -> tuple[str | None, str]:
        v = _codeload.version_of(Path(f))
        return (v.name, str(Path(f).resolve().relative_to(v))) if v is not None else (None, f)

    return _coverage.report(tracer.entered, version)


def _say_record(
    plan: Any, n: Any, counts: dict[str, Any], disagreements: list[dict[str, Any]], coverage: dict[str, Any]
) -> None:
    """Say the written record: its counts, its first disagreements and its coverage."""
    agree = counts["agree"]
    _events.say(
        f"\nrecord {plan.model_id}/{n}: {agree} of {counts['items']} agree with production"
        f" ({counts['differ']} differ, {counts['replay_errors']} replay error(s), "
        f"{counts['production_missing']} without a production output)"
    )
    for d in disagreements[:SHOWN]:
        _events.say(
            f"  {d['kind']:18} {d['item_id']}  at {str(d.get('commit') or '')[:12]}"
            f"\n      production: {str(d.get('production'))[:120]!r}\n      replay:     "
            + (d.get("error") or repr(str(d.get("replay"))[:120]))
        )
    if len(disagreements) > SHOWN:
        _events.say(f"  … {len(disagreements) - SHOWN} more in the record")
    _events.say("coverage (functions of the system's code the replay entered):")
    for c, v in coverage.items():
        _events.say(
            f"  {c[:12]}  {v['entered']} of {v['defined']} in {v['files']} file(s); never entered: {v['never_count']}"
        )
        for name in v["never"][:8]:
            _events.say(f"      {name}")
    if disagreements:
        _events.say(
            "A replay is scored against a reference only once every disagreement is fixed or named (evh "
            f"faithfulness-name --model {plan.model_id} --item ITEM --cause ...)."
        )


def _say_plan(plan: Any, ds: dict[str, Any], commits: dict[str, int]) -> None:
    """Say what will be replayed: the items, and each commit with its count."""
    _events.say(
        f"faithfulness of {plan.model_id} on {ds['dataset_id']}: {len(plan.items)} items at {len(commits)} commit(s)"
    )
    for c, k in commits.items():
        have = (_coderec.copies_dir(plan.model_id) / c / ".evh-commit").is_file()
        _events.say(f"  {c[:12]}  {k} item(s)" + ("" if have else "  (to unpack)"))


def _call_config(cfg: dict[str, Any], config: Any, warmup: Any) -> dict[str, Any]:
    """The system as it is called, with the prompts it declares; its adapter warmed up."""
    from evaluation_harness import _prompts  # noqa: PLC0415

    resolved = _prompts.resolve(cfg, config, cfg["system_id"])
    if resolved is not None:
        import atexit  # noqa: PLC0415

        atexit.register(_prompts.remove_copy, resolved)
    call_cfg = {**cfg, "params": {**dict(cfg.get("params") or {}), **(resolved or {}).get("params", {})}}
    if warmup is not None:
        warmup(dict(call_cfg["params"]))
    return call_cfg


def _faithfulness(*, system: str, dataset: str, production: str, dry_run: bool) -> dict[str, Any]:
    from evaluation_harness import _models, _seal  # noqa: PLC0415
    from evaluation_harness import run as _run  # noqa: PLC0415
    from evaluation_harness._actor import actor  # noqa: PLC0415
    from evaluation_harness._adapter import load_adapter, same_at  # noqa: PLC0415
    from evaluation_harness._fingerprint import items_digest  # noqa: PLC0415
    from evaluation_harness.model.systems import arm_of  # noqa: PLC0415

    cfg, config = arm_of(system, dataset)
    try:
        cfg = _models.resolve(cfg, DATA)
    except ValueError as exc:
        die(f"{config}: {exc}", "invalid-file")
    from evaluation_harness import _readers  # noqa: PLC0415

    # before the replay unpacks any commit or the dry run plans: who may read the dataset (RFC-044 C)
    _readers.refuse_reader(cfg["dataset_id"], _readers.reader_of(cfg), "a faithfulness replay")
    if not _replay.is_replay(cfg):
        die(f"{system} is not a replay system (it has no replay:)", "invalid-file")
    call_system, score, adapter_id, adapter_path, warmup, _hook = load_adapter(cfg.get("adapter"), config)
    ds = load_dataset(cfg["dataset_id"])
    plan = _replay.prepare(cfg, config, ds, adapter_path)
    assert plan is not None
    if plan.candidate:
        die(
            f"{config} runs every item at the candidate {plan.candidate[:12]}: faithfulness replays the commits "
            "production ran. Use the replay system the candidate was made from.",
            "bad-argument",
        )
    production_out = _production(production, ds)
    commits = plan.commits()
    _say_plan(plan, ds, commits)
    if dry_run:
        _events.say("DRY RUN: nothing was called")
        return {
            "exit": 0,
            "plan": {
                "model_id": plan.model_id,
                "dataset_id": ds["dataset_id"],
                "items": len(plan.items),
                "commits": commits,
            },
            "faithfulness": None,
        }
    _seal.refuse_if_sealed(cfg["dataset_id"], "a faithfulness replay", cfg["system_id"])
    _replay.environment()
    call_cfg = _call_config(cfg, config, warmup)
    live = ROOT / ".build" / "faithfulness" / plan.model_id / f"{now().replace(':', '')}-{os.getpid()}"
    try:
        with _coverage.Tracer(_coderec.copies_dir(plan.model_id)) as tracer:
            result = _run.one_pass(
                {**ds, "items": plan.items},
                call_cfg,
                0,
                live_dir=live,
                call_system=call_system,
                score=score,
                scored_against=(None, None),
                per_item=_replay.item_params(plan),
                once=True,
            )
    except (_run.SystematicFailure, _run.ServerUnreachable) as exc:
        said = _providers.redact(str(exc), _providers.secret_values(dict(call_cfg.get("params") or {})))
        die(f"the replay stopped: {said}; nothing was recorded", "failed")
    finally:
        shutil.rmtree(live, ignore_errors=True)
    if result["capped_at"]:
        _events.say(
            f"STOPPED by the cost cap at item {result['capped_at']}: a partial replay is not recorded"
        )
        return {"exit": EXIT_STOPPED, "plan": None, "faithfulness": None}
    failed = {f["item_id"]: f["error"] for f in result.get("failed_items") or []}
    counts, disagreements = _faith.compare(
        [it["item_id"] for it in plan.items],
        result["outputs"],
        failed,
        production_out,
        same_at(adapter_path),
        plan.commit_of,
    )

    coverage = _coverage_of(tracer)
    from evaluation_harness._replay import adapter_identity  # noqa: PLC0415

    rec = {
        "model_id": plan.model_id,
        "system_id": cfg["system_id"],
        "dataset_id": ds["dataset_id"],
        "items_sha256": items_digest(ds),
        "versions_sha256": _coderec.versions_sha256(plan.record),
        "adapter_sha256": adapter_identity(adapter_id, adapter_path, plan)["sha256"],
        "commits": commits,
        "production_run": production,
        "counts": counts,
        "disagreements": disagreements,
        "coverage": coverage,
        "at": now(),
        "actor": actor(),
    }
    n = model_faithfulness.write(rec)
    _say_record(plan, n, counts, disagreements, coverage)
    return {"exit": 0, "plan": None, "faithfulness": {**rec, "n": n}}


def say_measure(_r: dict[str, Any]) -> str:
    """Nothing of its own: a replay says its plan, its record and its coverage as it goes."""
    return ""


def measure_status(r: dict[str, Any]) -> int:
    """The command's exit code: 0 whatever it found, EXIT_STOPPED when the cost cap stopped the replay."""
    return int(r["exit"])
