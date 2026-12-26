#!/usr/bin/env python3
"""`evh self-test`: does the installed harness work here?

    evh self-test

In a checkout of eval-harness this is the full development suite (self_test.py, also `make
test`). In a project that pins the package, that suite cannot run: it checks this
repository's own reports, runs and examples. What an upgrading project needs to know is
whether the package works in its environment, so here it runs, $0 and offline:

  - the paired test's own suite (test_stats.py), shipped in the package;
  - the tutorial end to end in a scratch folder, never in your project: init, a dataset with
    fields, materialize, two arms with repeats, stats pair on the recorded primary metric,
    rescore against gold, validate, catalog.

Every step must finish without a traceback. Exit 0 when all pass.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from evaluation_harness import _store

HERE = Path(__file__).resolve().parent


def in_checkout() -> bool:
    """Check whether we are running in an eval-harness checkout."""
    return (
        _store.is_file(HERE.parent / "Makefile")
        and _store.is_file(HERE.parent / "pyproject.toml")
        and _store.is_file(HERE.parent / "tests" / "self_test.py")
    )


def _say_check(c: dict[str, Any]) -> str:
    """One check as the text prints it, with the end of its output when it failed."""
    line = f"  {'ok  ' if c['ok'] else 'FAIL'} {c['name']}"
    if not c["ok"]:
        line += "\n       " + "\n       ".join(c["output"])
    return line


def _say_total(f: dict[str, Any]) -> str:
    """The text's last line: how many checks passed."""
    return f"\nself-check: {f['passed']}/{len(f['checks'])} passed" + (
        "" if not f["failed"] else " — the harness does not work as installed here; the lines above say where"
    )


def _facts(checks: list[dict[str, Any]]) -> dict[str, Any]:
    """What `--json` answers: each check run, how many passed and failed."""
    failed = sum(not c["ok"] for c in checks)
    return {"checks": checks, "passed": len(checks) - failed, "failed": failed}


def _check_install(tell: Callable[[str], None]) -> dict[str, Any]:
    """Run the self-check in a scratch folder, telling each line as its step ends."""
    tell("evaluation-harness self-check (the installed package, in a scratch folder; $0, offline)\n")
    checks: list[dict[str, Any]] = []

    def step(label: str, cmd: list, cwd: Path, env: dict) -> bool:
        r = subprocess.run(
            cmd,
            cwd=cwd,
            env={**env, "PYTHONIOENCODING": "utf-8"},
            capture_output=True,
            text=True,
            timeout=900,
            encoding="utf-8",
            errors="replace",
        )
        out = r.stdout + r.stderr
        good = r.returncode == 0 and "Traceback" not in out
        checks.append({"name": label, "ok": good, "output": [] if good else out.strip().splitlines()[-8:]})
        tell(_say_check(checks[-1]))
        return good

    _run_steps(step)
    return _facts(checks)


def _tutorial_steps() -> list[tuple[str, list[str]]]:
    """(label, `evh` arguments) of the tutorial, end to end, in order."""
    return [
        (
            "dataset create with fields",
            [
                "dataset",
                "create",
                "tickets_v1",
                "--source-dir",
                "tutorial/tickets",
                "--fieldset",
                "tickets",
                "--fields",
                "tutorial/ticket_fields.csv",
            ],
        ),
        ("dataset materialize", ["dataset", "materialize", "tickets_v1"]),
        (
            "label import: the tutorial's hand-written summaries, a person's labels",
            [
                "label",
                "import",
                "tickets_v1",
                "owner_gold",
                "--sheet",
                "tutorial/gold",
                "--by",
                "owner",
            ],
        ),
        (
            "reference promote: those labels, promoted to gold",
            [
                "reference",
                "promote",
                "tickets_v1",
                "--labels",
                "owner_gold",
                "--tier",
                "gold",
                "--reason",
                "The tutorial's hand-written summaries are what the arms are judged by.",
                "--by",
                "owner",
            ],
        ),
        (
            "run lead1, twice",
            [
                "run",
                "create",
                "--system",
                "tickets_lead1_v1",
                "--dataset",
                "tickets_v1",
                "--repeat",
                "2",
            ],
        ),
        (
            "run lead2, twice",
            [
                "run",
                "create",
                "--system",
                "tickets_lead2_v1",
                "--dataset",
                "tickets_v1",
                "--repeat",
                "2",
            ],
        ),
        (
            "stats pair on the recorded primary metric",
            [
                "stats",
                "pair",
                "tickets_v1",
                "--a",
                "tickets_lead2_v1",
                "--b",
                "tickets_lead1_v1",
            ],
        ),
        (
            "rescore against gold",
            [
                "run",
                "rescore",
                "--dataset",
                "tickets_v1",
                "--reference",
                "gold/tickets_v1",
            ],
        ),
        ("check", ["check"]),
        ("catalog build", ["catalog", "build"]),
    ]


def _run_steps(step: Callable[[str, list, Path, dict], bool]) -> None:
    """Each step of the check through `step`, in a scratch folder removed afterwards."""
    tmp = Path(tempfile.mkdtemp(prefix="evh-self-check-"))
    try:
        env = {
            **os.environ,
            "EVAL_HOME": str(tmp),
            "PYTHONDONTWRITEBYTECODE": "1",
            "EVAL_BUILD_REF": "self-check",
        }
        env.pop("EVAL_DATA_DIR", None)
        env.pop("EVAL_MAX_COST_USD", None)  # no cap: every step is $0 (a blank one is refused)
        evh = [sys.executable, str(HERE / "cli.py")]  # by path: an uninstalled checkout has no module to -m
        step(
            "the paired test's own suite (test_stats.py)",
            [sys.executable, str(HERE / "test_stats.py")],
            tmp,
            env,
        )
        if step(
            "init --tutorial",
            [*evh, "init", "--store", os.environ.get("EVAL_STORE") or "files", "--tutorial"],
            tmp,
            env,
        ):
            # The tutorial's settings put in with data-put, the project's own way in: into its files or its database,
            # whichever store it has (a copy from this process wrote to the disk, where SQLite has no data/ folders).
            puts = [("fields/tickets.yaml", "tutorial/fields/tickets.yaml")] + [
                (f"systems/{f.name}", f"tutorial/systems/{f.name}")
                for f in sorted(_store.glob(tmp / "tutorial/systems", "tickets_lead*.yaml"))
                if "noisy" not in f.name
            ]
            for key, src in puts:
                step(f"data set {key}", [*evh, "data", "set", key, "--file", src], tmp, env)
            for label, args in _tutorial_steps():
                if not step(label, evh + args, tmp, env):
                    break
    finally:
        _store.rmtree(tmp, ignore_errors=True)


def main() -> int:
    """Run a self-test of the installed harness."""
    from evaluation_harness._common import EXIT_PROBLEMS, no_options  # noqa: PLC0415

    args = no_options(__doc__, "--json")
    # With --json stdout is the answer alone: what is said while the checks run goes to stderr.
    live = sys.stderr if args.json else sys.stdout
    if in_checkout():
        suite = str(HERE.parent / "tests" / "self_test.py")
        code = subprocess.run([sys.executable, suite], stdout=live if args.json else None).returncode
        f = _facts([{"name": "the development suite (tests/self_test.py)", "ok": code == 0, "output": []}])
    else:
        f = _check_install(lambda line: print(line, file=live))
        code = EXIT_PROBLEMS if f["failed"] else 0
    if args.json:
        from evaluation_harness._console import dump_json  # noqa: PLC0415
        from evaluation_harness.ops.notes import envelope  # noqa: PLC0415

        print(dump_json(envelope("self-test", f)))
    elif not in_checkout():
        print(_say_total(f))
    return code


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    sys.exit(main())
