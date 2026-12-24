"""An operation whose core says its lines as it goes (`_events.say`) and answers a dict (ADR-0033): `of(module)` gives
its two functions. `run(**inputs)` is the answer every surface but the terminal takes, the lines going nowhere;
`print_text(**inputs)` is the core with its lines on stdout, which the command line uses for its text answer (a table
fitted to the terminal stays so), then what its scores left out, said once as the print capture said it. Each call
sets where its own lines go, so a server answers many calls at once."""

from __future__ import annotations

import io
import sys
from collections.abc import Callable
from typing import Any

from evaluation_harness.ops.refusing import refusing


def of(
    module: str, fn: str = "body", status: Callable[[dict[str, Any]], int] | None = None
) -> tuple[Callable[..., dict[str, Any]], Callable[..., int]]:
    """(run, print_text) of the core `fn` of `module`, loaded when the operation is called; `status`, when the answer
    is also a verdict, gives the command's exit code from it (`check`: a check failed)."""
    import importlib  # noqa: PLC0415

    def core(**inputs: Any) -> dict[str, Any]:
        return getattr(importlib.import_module(module), fn)(**inputs)

    def run(**inputs: Any) -> dict[str, Any]:
        from evaluation_harness import _events  # noqa: PLC0415

        with refusing(), _events.to(io.StringIO()):
            return core(**inputs)

    def print_text(**inputs: Any) -> int:
        from evaluation_harness import _events  # noqa: PLC0415

        with _events.to(sys.stdout):
            result = told(core, **inputs)
        return status(result) if status is not None else 0

    return run, print_text


def told(core: Callable[..., dict[str, Any]], **inputs: Any) -> dict[str, Any]:
    """The core run with its lines, then its notes (what it noted, what its scores left out), said where its caller's
    lines go (`_events`): the text the command prints, for a command or a core that says it as its own (a sweep's
    ranking). Its answer."""
    from evaluation_harness import _events  # noqa: PLC0415
    from evaluation_harness.ops import notes  # noqa: PLC0415

    said: list[str] = []
    token = notes._SAID.set(said)  # what the core says with note(), said as every answer's notes are
    try:
        with refusing():
            result = core(**inputs)
            for n in [*said, *notes.scores_left_out()[0]]:
                _events.say(notes.line(n))
    finally:
        notes._SAID.reset(token)
    return result
