"""What a person should know about an answer that is not one of its fields: a default taken, a run left out (ADR-0031).

An operation says it with `note`; the runner (`Op.call`, through `answered`) adds what was said to the result's `notes`,
which every result schema reserves (`SCHEMA`), with what its scores left out. Imports no project code at import, as the
rest of the ops package.
"""

from __future__ import annotations

import contextlib
import contextvars
import sys
from collections.abc import Callable, Iterator
from typing import Any

_SAID: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("evh_notes", default=None)

#: `notes` in every result's schema.
SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {"type": "string"},
    "description": "what a person should know that is not a field: a default taken, a run left out",
}
_COUNTS = {"type": "object", "additionalProperties": {"type": "integer"}}
#: What an answer's scores left out, each a field beside `notes` when there is some (RFC-031).
LEFT_OUT: dict[str, Any] = {
    "left_out_exposed": {
        **_COUNTS,
        "description": "per dataset, the held-out items left out: read on the held-out side",
    },
    "not_scorable": {**_COUNTS, "description": "per arm, the items not scorable under its variant"},
    "history_confound": {
        "type": "object",
        "description": "per replay arm, how many of its items met a human reaction to an action production took",
        "additionalProperties": {
            "type": "object",
            "properties": {"items": {"type": "integer"}, "of": {"type": "integer"}},
        },
    },
}


def line(text: str) -> str:
    """A note as the text of an answer ends with it: the one spelling, whoever prints it (an operation's text, a
    printer read, a family test)."""
    return f"  NOTE: {text}"


def note(text: str) -> None:
    """Say it beside the answer of the operation running now; a script run outside one prints it on stderr."""
    said = _SAID.get()
    if said is None:
        print(text, file=sys.stderr)
    else:
        said.append(text)


def keep(text: str) -> None:
    """Keep it beside the answer of the operation answering now, and say nothing otherwise: for a line a reader also
    says in its text (`_events.say`), so the text is not said twice where no answer is collected."""
    said = _SAID.get()
    if said is not None:
        said.append(text)


def scores_left_out() -> tuple[list[str], dict[str, Any]]:
    """What this call's scores left out: (a line for each, the `LEFT_OUT` fields there is something in)."""
    from evaluation_harness import _exposure, _runs  # noqa: PLC0415

    unscorable, confound, left = _runs.not_scorable(), _runs.confound(), _exposure.left()
    lines = [
        f"{cid}: {len(ids)} item(s) not scorable under this variant (its action differs from production's, under which "
        "their labels hold; RFC-031)"
        for cid, ids in sorted(unscorable.items())
    ]
    lines += [
        f"{cid}: history confound: {hc['items']} of {hc['of']} item(s) met a human reaction to an action production "
        "took and this variant did not (RFC-031)"
        for cid, hc in sorted(confound.items())
    ]
    lines += _exposure.said()
    fields: dict[str, Any] = {}
    if unscorable:
        fields["not_scorable"] = {c: len(ids) for c, ids in sorted(unscorable.items())}
    if confound:
        fields["history_confound"] = dict(sorted(confound.items()))
    if left:
        fields["left_out_exposed"] = {ds: len(ids) for ds, ids in sorted(left.items())}
    return lines, fields


def plain(v: Any) -> Any:
    """An answer as JSON carries it, all the way down: a NaN or an infinity (which JSON cannot carry, and a stored
    score can be) as null, a tuple or a set as a list, any other value that is not JSON's as its text. Every surface answers what `answered` gives, so none prints an
    answer a JSON reader refuses."""
    import math  # noqa: PLC0415

    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {str(k): plain(x) for k, x in v.items()}  # a key as JSON holds it, its text
    if isinstance(v, (set, frozenset)):
        return [plain(x) for x in sorted(v)]
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    if v is None or isinstance(v, (str, int, bool)):
        return v
    import os  # noqa: PLC0415

    if os.environ.get(
        "EVH_STRICT_PLAIN"
    ):  # the schema gate: a value that is not JSON's is a defect to name, not hide
        raise TypeError(f"not a JSON value in an answer: {type(v).__name__} {str(v)[:80]!r}")
    # a value JSON cannot carry (a date, a path) as its text, as the print capture's default=str gave it
    return str(v)


def envelope(command: str, result: Any) -> dict[str, Any]:
    """An answer as every surface gives it (the command's --json, a job's result.json, the API, MCP): the operation,
    the release, and the result as JSON carries it (`plain`). The one place the envelope is built."""
    from evaluation_harness._version import __version__  # noqa: PLC0415

    return {"command": command, "version": __version__, "result": plain(result)}


@contextlib.contextmanager
def own_notes() -> Iterator[None]:
    """The block's notes (held-out items left out, items not scorable, history confounds) start empty and are its own: a
    process that answers many calls is not a process per call."""
    from evaluation_harness import _exposure, _runs  # noqa: PLC0415

    left, unscorable, confound = _exposure._LEFT.set({}), _runs._NOT_SCORABLE.set({}), _runs._CONFOUND.set({})
    noted = _runs._NOTED.set(set())
    try:
        yield
    finally:
        _runs._NOTED.reset(noted)
        _runs._CONFOUND.reset(confound)
        _runs._NOT_SCORABLE.reset(unscorable)
        _exposure._LEFT.reset(left)


def answered(run: Callable[[], Any]) -> Any:
    """`run()`'s result with its notes: what it said, then what its scores left out, after the result's own `notes`;
    and the `LEFT_OUT` fields. What a call says and leaves out is its own, whatever else the process answers. A result
    that is not an object is as it was."""
    from evaluation_harness import _exposure, _runs  # noqa: PLC0415

    said: list[str] = []
    own_said, left = _SAID.set(said), _exposure._LEFT.set({})
    unscorable, confound = _runs._NOT_SCORABLE.set({}), _runs._CONFOUND.set({})
    noted = _runs._NOTED.set(set())
    try:
        result = run()
        if not isinstance(result, dict):
            return result
        lines, fields = scores_left_out()
        return plain({**result, "notes": [*(result.get("notes") or []), *said, *lines], **fields})
    finally:
        _runs._NOTED.reset(noted)
        _runs._CONFOUND.reset(confound)
        _runs._NOT_SCORABLE.reset(unscorable)
        _exposure._LEFT.reset(left)
        _SAID.reset(own_said)
