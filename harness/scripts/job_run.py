"""A converted job's worker: `python -m evaluation_harness.job_run <job id>`, started by the job's supervisor.

It runs the job's operation in this process, the core code and not the command line (`Op.run_job`): its inputs from the
job's inputs.json, its events on stderr (the supervisor points that at the job's log), and on stdout one envelope,
`{"command", "version", "result"}`, which the supervisor keeps as result.json. It ends as the command line does (`cli.begin`
and `cli.guarded`): a refusal is `ERROR (<kind>): <why>` on stderr, which the job's `refusal` is read from, and exit 1;
an error nothing caught is a traceback and 70; otherwise the operation's exit code.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import json
import sys
from pathlib import Path

from evaluation_harness import cli, ops
from evaluation_harness.ops import grammar
from evaluation_harness.ops.cli import _inputs_file, job_envelope
from evaluation_harness.ops.registry import Op


def _run(op: Op, d: Path) -> None:
    """The operation, ended as a script ends (`SystemExit`): its envelope on stdout, its exit code."""
    from evaluation_harness import _common, _events  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    inputs = _inputs_file(op, str(d / "inputs.json"))
    try:
        with _events.to(sys.stderr):
            result = op.run_job(inputs)
    except Problem as exc:
        _common.die(str(exc), exc.kind)
    print(job_envelope(op, result))
    raise SystemExit(op.exit_code(result))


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
    return cli.guarded(lambda: _run(op, d), line)


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    raise SystemExit(main(sys.argv[1]))
