"""Run several systems on one dataset, then rank them.

Comparing four models should be one command, not four invocations and six
pairwise comparisons. This runs each system in turn, keeps going when one
fails — a provider outage on the third should not throw away the first two —
and ends with the leaderboard.

    evh run sweep --systems arm_a_v1 arm_b_v1 --dataset smoke_v1 --repeat 2
    evh run sweep --systems arm_a_v1 arm_b_v1 --dataset smoke_v1 --dry-run
    evh run sweep --systems arm_a_v1 arm_b_v1 --dataset smoke_v1 --scratch   # a smoke: no run kept, nothing ranked

Always dry-run first. It costs nothing and tells you what the sweep will.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from evaluation_harness import _events, _progress, _spend
from evaluation_harness._common import EXIT_PARTLY, EXIT_STOPPED, ROOT, die, write_text_atomic


def body(
    *,
    systems: list[Any],
    dataset: str,
    goal: str | None,
    round_: str | None,
    repeat: int,
    dry_run: bool,
    scratch: bool,
    sort: str | None,
    allow_unpriced: bool,
) -> dict[str, Any]:
    """Run several systems on one dataset, then rank them."""
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415

    # Every system is known before the first one runs: a typo found after three paid runs wastes them.
    known = set(SYSTEM.ids())
    missing = [s for s in systems if s not in known]
    if missing:
        die(f"no system {', '.join(missing)} (evh system list)", "not-found")
    configs = list(dict.fromkeys(systems))
    dataset_id = dataset

    _events.say(f"sweep: {len(configs)} arm(s) on {dataset_id}, repeat={repeat}\n")

    failed: list[str] = []
    # The notes a dry run of one arm says once for a model (no model record) are said once for the whole sweep: the
    # arms are processes of their own, and share this file to tell each other.
    seen = ""
    if dry_run:
        seen = _spend.notes_file()
    with tempfile.TemporaryDirectory(prefix="evh-sweep-") as td:
        _arms(configs, dataset_id, repeat, goal, round_, dry_run, scratch, allow_unpriced, seen, failed, td)
    _progress.step(len(configs), len(configs))
    _spend.drop_notes_file(seen)
    if failed:
        _events.say(f"  {len(failed)} arm(s) failed: {', '.join(failed)}")
        if len(failed) < len(configs):
            _events.say("  The rest still ran; their results are on the leaderboard below.\n")

    if dry_run:
        _events.say("Dry run — nothing was called and nothing was spent.")
        return _swept(configs, failed, ranked=False, partly=False)
    if scratch:
        # The leaderboard reads data/runs: after a scratch sweep it would rank the real arms, not these.
        _events.say(
            "Scratch sweep — the runs are under .build/scratch/runs, which nothing that reads runs sees: no ranking."
        )
        return _swept(configs, failed, ranked=False)

    # The ranking is the operation's own, said as the command prints it, among the sweep's own lines.
    from evaluation_harness import leaderboard  # noqa: PLC0415
    from evaluation_harness.ops import said  # noqa: PLC0415

    said.told(leaderboard.body, dataset=dataset_id, **({"sort": sort} if sort else {}))
    return _swept(configs, failed, ranked=True)


def _arms(
    configs: list[str],
    dataset_id: str,
    repeat: int,
    goal: str | None,
    round_: str | None,
    dry_run: bool,
    scratch: bool,
    allow_unpriced: bool,
    seen: str,
    failed: list[str],
    td: str,
) -> None:
    """Each arm in turn, said as it runs; one that fails is in `failed` and the rest still run."""
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415

    py = sys.executable
    for i, c in enumerate(configs, 1):
        _progress.step(i - 1, len(configs))
        _events.say(f"── [{i}/{len(configs)}] {c} " + "─" * max(0, 50 - len(c)))
        # Each arm is run-create in a process of its own, the generic worker's (ADR-0033): its lines on this
        # command's stdout and its answer in a file, so the arm shows as `evh run create` would.
        inputs = {
            "system": c,
            "dataset": dataset_id,
            "repeat": repeat,
            **({"goal": goal} if goal else {}),
            **({"round": round_} if round_ else {}),
            **({"dry_run": True} if dry_run else {}),
            **({"allow_unpriced": True} if allow_unpriced else {}),
            **({"scratch": True} if scratch else {}),
        }
        arm = Path(td) / f"{i}"
        write_text_atomic(arm.with_suffix(".json"), json.dumps(inputs, sort_keys=True) + "\n")
        from evaluation_harness import _cmdline  # noqa: PLC0415

        cmd = _cmdline.worker_argv("run-create", arm.with_suffix(".json"), py)
        cmd += ["--answer-to", str(arm.with_suffix(".answer.json"))]
        sys_params = SYSTEM.get(c).get("params")
        if not dry_run and _spend.exhausted(sys_params):
            # The sweep's cap is spent (RFC-026 step 5), or 0 for a system not known to be free: not run.
            _events.say(
                f"   NOT RUN — the cap is spent (${_spend.spent():.4f} of ${_spend.cap():.4f})"
                + (f": {_spend.ZERO_CAP_HINT}" if _spend.zero_blocked(_spend.cap(), sys_params) else "")
            )
            failed.append(c)
            continue
        if dry_run:
            r = subprocess.run(cmd, cwd=ROOT, env={**os.environ, "EVH_DRY_SEEN": seen})
        else:
            # Each arm gets what the arms before it left of the cap, from what each wrote it spent.
            r, paid = _spend.run_child(cmd, cwd=ROOT)
            if paid:
                _events.say(
                    f"   spent ${paid:.4f}"
                    + (f", ${_spend.left():.4f} left" if _spend.left() is not None else "")
                )
        if r.returncode == EXIT_STOPPED:
            # Stopped at the cap (the sweep's, or the round's): its partial run is kept and resumable.
            failed.append(c)
            _events.say(f"   ARM STOPPED at the cost cap (exit {r.returncode}) — its partial run is kept")
        elif r.returncode != 0:
            # Keep going: one provider's outage should not discard the arms
            # that already succeeded and were paid for.
            failed.append(c)
            _events.say(f"   ARM FAILED (exit {r.returncode}) — continuing with the rest")
        _events.say("")


def _swept(configs: list[str], failed: list[str], ranked: bool, partly: bool = True) -> dict[str, Any]:
    """The sweep's answer: its arms, those not finished, what it spent, whether it ranked them, and its exit (partly
    when an arm did not finish; a dry run's is 0, as it ran nothing to finish)."""
    return {
        "exit": EXIT_PARTLY if failed and partly else 0,
        "arms": configs,
        "not_finished": failed,
        "spent_usd": round(_spend.spent(), 8),
        "ranked": ranked,
    }


def say_sweep(_r: dict[str, Any]) -> str:
    """Nothing of its own: a sweep says each arm as it runs, and the leaderboard after."""
    return ""


def sweep_status(r: dict[str, Any]) -> int:
    """The command's exit code: 0, or EXIT_PARTLY when an arm did not finish."""
    return int(r["exit"])
