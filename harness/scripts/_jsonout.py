"""`--json` for the five commands that are not operations (ADR-0033: `init`, `skills`, `check-env`, `capture-scrub`,
`self-test`): what they print, collected as lines, so `--json` still gives the envelope every command gives.

    {"command": "check-env", "version": "0.9.0", "result": {"blocks": [{"lines": [...]}]}}

Every operation answers its own typed result (ADR-0033); this is the one place the printed form remains.
"""

from __future__ import annotations

import contextlib
import io
import sys

from evaluation_harness._console import dump_json
from evaluation_harness._version import __version__


def run_main(command: str, main) -> int:
    """A command that is not an operation, run as its line asks: with --json, what it printed as the envelope. A
    refusal raises through and prints nothing to stdout: its message is on stderr, as without --json."""
    if "--json" not in sys.argv[1:]:
        return main()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = main()
    lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
    result = {"blocks": [{"lines": lines}] if lines else []}
    sys.stdout.write(
        dump_json({"command": command, "version": __version__, "result": result}, default=str) + "\n"
    )
    return code
