"""A converted job's worker: `python -m evaluation_harness.job_run <job id>`, started by the job's supervisor.

It binds the generic worker (`op_worker`) to the job's folder: the operation's inputs from the job's inputs.json, its
events on stderr (the supervisor points that at the job's log), and on stdout one envelope, `{"command", "version",
"result"}`, which the supervisor keeps as result.json. A refusal is `ERROR (<kind>): <why>` on stderr and exit 1, and
the job's refusal.json (`{"kind", "message"}`), which the supervisor reads for the job's refusal; an error nothing
caught is a traceback and 70; otherwise the operation's exit code.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import json
import sys
from pathlib import Path

from evaluation_harness import cli, op_worker, ops
from evaluation_harness.ops import grammar


def main(job_id: str) -> int:
    """Run one job's operation to its end; the process's exit code."""
    # Before anything imports _common: it loads the project's .env at import, only for a harness command, which it tells
    # by argv[0] (cli.main sets it the same way).
    sys.argv = [str(Path(__file__).resolve()), job_id]
    from evaluation_harness import _jobs  # noqa: PLC0415

    d = _jobs.job_dir(job_id)
    job = json.loads((d / "job.json").read_text(encoding="utf-8"))
    op = ops.get(job["operation"])
    if op is None or not op.converted():
        from evaluation_harness._common import die  # noqa: PLC0415

        die(
            f"{job['operation']}: not a converted job; its supervisor runs it through the command line",
            "bad-argument",
        )
    line = grammar.line_of(op.name)
    cli.begin(op.name, line)
    return cli.guarded(lambda: op_worker.run(op, str(d / "inputs.json"), refusal_to=d / "refusal.json"), line)


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    raise SystemExit(main(sys.argv[1]))
