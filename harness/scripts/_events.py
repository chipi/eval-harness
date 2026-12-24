"""The live text of an operation: a line for whoever watches it (a person at the terminal, a job's log).

A helper says what it is doing with `say`, never with `print`: the surface that runs the operation sets where the lines
go (`to`). The command prints them on its stdout, or on its stderr under `--json`, so stdout holds the answer alone; a
job's worker sends them to its stderr, which is the job's log. With no sink set `say` prints to the current stdout, as
`print` would.

The sink is the call's, not the process's (the MCP server answers calls at once, in threads), as the notes are
(`ops/notes.py`).
"""

from __future__ import annotations

import contextlib
import contextvars
import sys
from collections.abc import Iterator
from typing import TextIO

_SINK: contextvars.ContextVar[TextIO | None] = contextvars.ContextVar("evh_events", default=None)


def say(text: str) -> None:
    """A line for whoever watches the operation running now."""
    sink = _SINK.get()
    if sink is None:
        print(text, file=sys.stdout)
    else:
        print(text, file=sink, flush=True)


def sink_set() -> bool:
    """Whether a surface set where `say` writes for this call."""
    return _SINK.get() is not None


def sink() -> TextIO:
    """Where `say` writes now: the sink the surface set, else the current stdout."""
    return _SINK.get() or sys.stdout


@contextlib.contextmanager
def to(stream: TextIO) -> Iterator[None]:
    """What `say` writes while the block runs goes to `stream`, a line at a time."""
    token = _SINK.set(stream)
    try:
        yield
    finally:
        _SINK.reset(token)


@contextlib.contextmanager
def aside() -> Iterator[None]:
    """While the block runs, all it writes to stdout goes to stderr: its lines, a stray print, a library's, and file
    descriptor 1 of a child process it starts. Stdout is left to the answer printed after (`--json`, a worker's
    envelope). The descriptor is the process's: for a process that runs one operation, never the threaded server."""
    import os  # noqa: PLC0415

    sys.stdout.flush()
    sys.stderr.flush()
    try:
        saved: int | None = os.dup(1)
        os.dup2(sys.stderr.fileno(), 1)
    except (OSError, ValueError, AttributeError):  # a stream without a descriptor (a test's)
        saved = None
    try:
        with to(sys.stderr), contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        sys.stderr.flush()
        if saved is not None:
            os.dup2(saved, 1)
            os.close(saved)
