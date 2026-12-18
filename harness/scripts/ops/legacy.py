"""Operations made from a command's body that prints (RFC-032 step 9): the body runs in the caller's process, its printing
collected as `--json` always collected it, so the answer is what `evh <command> --json` gave: `{"blocks": [...],
"values": {...}}`, the printed lines and tables in the order they were printed and the command's named values.

`pair(body)` gives an operation's two functions from one body: `run(**inputs)`, the collected answer every surface but
the terminal takes, and `print_text(**inputs)`, the body printing as it always printed, which the command line uses for
its text answer (so a table fitted to the terminal stays so). One call at a time runs a body: the printing is collected
by swapping the process's stdout and the held-out reads of a call are module state, and a server answers many calls."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from evaluation_harness._console import table_text
from evaluation_harness.ops.refusing import refusing

_LOCK = threading.RLock()

#: The result of an operation made from a body that prints, as JSON Schema (for the API's description).
BLOCKS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "blocks": {
            "type": "array",
            "description": "what the command prints, in order: {lines: [...]} text, or {columns, rows} a table",
            "items": {"type": "object"},
        },
        "values": {"type": "object", "description": "the command's named results, when it gives some"},
    },
    "required": ["blocks"],
}


def pair(
    body: Callable[..., int | None], as_json: str = ""
) -> tuple[Callable[..., dict[str, Any]], Callable[..., int]]:
    """(run, print_text) of one body that prints; the body may return the command's exit code. `as_json` names the
    input a body that behaves differently when its answer is data (`--json`) takes: true for `run`, false for the text."""

    def run(**inputs: Any) -> dict[str, Any]:
        from evaluation_harness import _jsonout  # noqa: PLC0415

        with _LOCK, refusing(), _jsonout.capture() as c:
            body(**inputs, **({as_json: True} if as_json else {}))
        return c.result()

    def print_text(**inputs: Any) -> int:
        from evaluation_harness import _jsonout  # noqa: PLC0415

        with refusing():
            code = body(**inputs, **({as_json: False} if as_json else {}))
            _jsonout._say_exposed()
        return code or 0

    return run, print_text


def of(
    module: str, fn: str = "body", as_json: str = ""
) -> tuple[Callable[..., dict[str, Any]], Callable[..., int]]:
    """`pair` of the body `fn` of `module`, loaded when the operation is called."""
    import importlib  # noqa: PLC0415

    def body(**inputs: Any) -> int | None:
        return getattr(importlib.import_module(module), fn)(**inputs)

    return pair(body, as_json)


def say_blocks(result: dict[str, Any]) -> str:
    """An answer made of blocks as text: the lines as printed, a table as aligned columns."""
    from evaluation_harness import catalog_build as cb  # noqa: PLC0415

    def cell(v: Any) -> str:
        return "—" if v is None else cb.fmt(v) if isinstance(v, float) else str(v)

    out: list[str] = []
    for b in result.get("blocks") or []:
        if "lines" in b:
            out.extend(b["lines"])
        else:
            cols = b.get("columns") or []
            out.extend(table_text(cols, [[cell(r.get(c)) for c in cols] for r in b.get("rows") or []]))
    return "\n".join(out)
