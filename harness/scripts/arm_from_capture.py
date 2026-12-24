"""Production's recorded decisions as a system (RFC-023): scored and compared like any system, nothing called.

    evh arm from-capture --dataset orrery_triage_2026_11 --capture orrery_2026_11 \\
        --as production_2026_11_v1 --like triage_baseline_pro_v1 --goal triage_orrery
    evh arm from-capture --dataset desk_v1 --capture desk_c1 --as desk_production_v1 --field resolution \\
        --labels owner_v1

It writes the system, data/systems/<as>.yaml, with `provider: recorded` and the capture, and runs it on the dataset:
each item's output is the capture's record of the same id, read by the adapter's `recorded_output(record)` (the
deployed system's adapter, from --like), else the record's field named by --field. The run is an ordinary run: the
same scorer, references or labels (--labels), fingerprint (the capture's sha256 in its settings) and tests as any
system; its cost is 0 and its speed is not measured. A system of that name is never overwritten.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from evaluation_harness import _events, _store
from evaluation_harness._common import CAPTURES, DATA, ROOT, dataset_id_ok, die, load_dataset


def body(
    *,
    dataset_id: str,
    capture: str,
    as_: str,
    like: str | None,
    field: str | None,
    goal: str | None,
    labels: str | None,
) -> dict[str, Any]:
    """Write production's recorded system and run it."""
    load_dataset(dataset_id)
    if not _store.is_file(CAPTURES / dataset_id_ok(capture) / "capture.json"):
        die(f"no capture {capture} (evh capture list)", "not-found")
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415

    out = DATA / "systems" / f"{dataset_id_ok(as_)}.yaml"
    if as_ in SYSTEM.ids():
        die(
            f"system {as_} exists: a system is not overwritten. Name it another way (--as).",
            "would-overwrite",
        )
    cfg: dict = {"system_id": as_}
    if like:
        from evaluation_harness.model.systems import arm_of  # noqa: PLC0415

        liked, like_path = arm_of(like, dataset_id)
        if liked.get("adapter"):
            # Written relative to the project (the new system is elsewhere than the one it is like).
            a = (like_path.parent / liked["adapter"]).resolve()
            try:
                cfg["adapter"] = str(a.relative_to(ROOT))
            except ValueError:
                cfg["adapter"] = str(a)
    if not field:
        # Checked before anything is written: a system left behind by a refused run would block the next try.
        from evaluation_harness._adapter import _module_or_none  # noqa: PLC0415

        spec = cfg.get("adapter")
        mod = _module_or_none(
            Path(spec) if spec and Path(spec).is_absolute() else ROOT / spec if spec else None
        )
        if not callable(getattr(mod, "recorded_output", None)):
            die(
                "a recorded system reads each output with the adapter's recorded_output(record) or from the record's "
                f"field named by --field; {spec or 'the bundled adapter'} has no recorded_output: pass --field, or --like "
                "the deployed system",
                "bad-argument",
            )
    cfg["params"] = {
        "provider": "recorded",
        "capture": capture,
        **({"field": field} if field else {}),
    }
    _store.mkdir(out.parent, parents=True, exist_ok=True)
    _store.write_text(
        out,
        "# Production's recorded decisions as an arm (evh arm from-capture, RFC-023): no system is called.\n"
        + yaml.safe_dump(cfg, sort_keys=False),
        encoding="utf-8",
    )
    _events.say(f"{out}: the recorded system {as_}, from the capture {capture}")
    # Its run is run-create's own core in this process, its lines said with this job's, not a command line
    from evaluation_harness import ops  # noqa: PLC0415
    from evaluation_harness.ops import notes  # noqa: PLC0415

    ran = ops.OPS["run-create"].run_job(
        {
            "system": as_,
            "dataset": dataset_id,
            **({"goal": goal} if goal else {}),
            **({"labels": labels} if labels else {}),
        }
    )
    # its run's notes and what its scores left out are this answer's too (the inner call answered them, not this one)
    kept = {k: ran[k] for k in notes.LEFT_OUT if k in ran}
    return {
        "exit": ran["exit"],
        "system": as_,
        "path": str(out),
        "runs": ran["runs"],
        "notes": ran["notes"],
        **kept,
    }


def say_arm(_r: dict[str, Any]) -> str:
    """Nothing of its own: the system written and its run are said as they happen."""
    return ""


def arm_status(r: dict[str, Any]) -> int:
    """The command's exit code: its run's."""
    return int(r["exit"])
