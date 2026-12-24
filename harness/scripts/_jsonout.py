"""`--json` for four of the five commands that are not operations (ADR-0033: `init`, `skills`, `capture-scrub`,
`self-test`; `check-env` answers its facts): what they print, collected as lines, so `--json` still gives the envelope every command gives
(`notes.envelope`), its result `{"blocks": [{"lines": [...]}]}`.

Every operation answers its own typed result (ADR-0033); this is the one place the printed form remains.
"""

from __future__ import annotations

import contextlib
import io
import sys

from evaluation_harness._console import dump_json
from evaluation_harness.ops.notes import envelope


def run_main(command: str, main) -> int:
    """A command that is not an operation, run as its line asks: with --json, what it printed as the envelope. A
    refusal raises through and prints nothing to stdout: its message is on stderr, as without --json."""
    args = sys.argv[1:]
    if "--json" not in (args[: args.index("--")] if "--" in args else args):  # after `--` it is an argument
        return main()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = main()
    lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
    result = {"blocks": [{"lines": lines}] if lines else []}
    sys.stdout.write(dump_json(envelope(command, result)) + "\n")
    return code
