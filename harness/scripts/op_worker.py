"""An operation's worker: `python -m evaluation_harness.op_worker <op name> <inputs file> [--answer-to FILE]`.

It runs the operation in this process, the core code and not the command line (`Op.run_job`): its inputs from the file,
its events on stderr, and on stdout one envelope, `{"command", "version", "result"}`. It ends as the command line does
(`cli.begin` and `cli.guarded`): a refusal is `ERROR (<kind>): <why>` on stderr and exit 1; an error nothing caught is a
traceback and 70; otherwise the operation's exit code.

`run` is the body both entries share: `job_run` binds it to a job's folder (its inputs.json, and refusal.json, which the
supervisor reads for the job's refusal), and a caller that spends runs this entry as a child (`_spend.run_child`), so the
child's spend is charged against the parent's cap and reported back, not merged into it. A caller that shows its child
as it runs (a sweep's arms) passes `--answer-to FILE`: the envelope is written there, and the events go to stdout, so
the child's lines and its stderr reach the caller's streams as the command line's would.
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
from evaluation_harness.ops.cli import inputs_file_of, job_envelope
from evaluation_harness.ops.registry import Op


def run(op: Op, inputs_file: str, refusal_to: Path | None = None, answer_to: Path | None = None) -> None:
    """The operation, ended as a script ends (`SystemExit`): its envelope on stdout, its exit code. A refusal is also
    kept in `refusal_to` (`{"kind", "message"}`) when given, for a reader that must not parse the log.

    What the body refuses is the model's `Problem` (`Op.run_job` turns the helpers' `die` into it); the refusal is
    re-rendered as the ERROR line the command line would print. A bad inputs file is not the operation's refusal: it
    is refused before the body runs and leaves no refusal.json."""
    from evaluation_harness import _common, _events  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    inputs = inputs_file_of(op, inputs_file)
    try:
        with _events.to(sys.stdout) if answer_to is not None else _events.aside():
            # a read runs here too, for a caller that must not run it in its own process (the settings form's check)
            result = op.run_job(inputs) if op.is_job() else op.call(**inputs)
    except Problem as exc:
        if refusal_to is not None:
            _common.write_text_atomic(
                refusal_to,
                json.dumps({"kind": exc.kind, "message": str(exc)}, indent=2, sort_keys=True) + "\n",
            )
        _common.die(str(exc), exc.kind)
    # its text where its lines went (the job's log, stderr; stdout for a caller that shows it as it runs), so the log
    # says what the job did as its command would
    if text := op.say(result):
        print(text, file=sys.stdout if answer_to is not None else sys.stderr)
    if answer_to is not None:
        _common.write_text_atomic(answer_to, job_envelope(op, result) + "\n")
    else:
        print(job_envelope(op, result))
    raise SystemExit(op.exit_code(result))


def main(op_name: str, inputs_file: str, answer_to: str | None = None) -> int:
    """Run one operation (a job, or a read) to its end; the process's exit code."""
    # Before anything imports _common: it loads the project's .env at import, only for a harness command, which it tells
    # by argv[0] (cli.main sets it the same way).
    sys.argv = [
        str(Path(__file__).resolve()),
        op_name,
        inputs_file,
        *(["--answer-to", answer_to] if answer_to else []),
    ]
    op = ops.get(op_name)
    if op is None or not (op.is_job() or op.kind == "read"):
        from evaluation_harness._common import die  # noqa: PLC0415

        die(f"{op_name}: not an operation this worker runs (a job or a read)", "bad-argument")
    line = grammar.line_of(op.name)
    cli.begin(op.name, line)
    return cli.guarded(lambda: run(op, inputs_file, answer_to=Path(answer_to) if answer_to else None), line)


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    _args = sys.argv[1:]
    _to = _args[_args.index("--answer-to") + 1] if "--answer-to" in _args else None
    raise SystemExit(main(_args[0], _args[1], _to))
