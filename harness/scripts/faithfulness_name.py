"""Name a replay's disagreement with production whose cause is outside the system (RFC-030).

    evh faithfulness name signal_fleet --item d0412 --cause "the freezer lost this issue's labels" --by person:ana

The name is appended beside the record (data/faithfulness/<model_id>/<n>.exceptions.jsonl, who and when), never edited
into it, and every page and command that shows the record shows it. A named disagreement no longer holds back the gate.
It is a person's decision: an agent is refused, as for `evh run create --unfaithful`.
"""

from __future__ import annotations

import os
from typing import Any

from evaluation_harness import _coderec, _faith
from evaluation_harness._common import die, now
from evaluation_harness.model import faithfulness as model_faithfulness


def body(*, model: str, n: int | None, item: str, cause: str) -> dict[str, Any]:
    """Append one named exception to a faithfulness record."""
    from evaluation_harness._actor import require_named  # noqa: PLC0415

    _coderec.load(model)
    who = require_named("naming a replay's disagreement")
    if who["type"] != "person":
        die(
            "an agent cannot name a disagreement; it lets a replay be scored (RFC-030). A person names it.",
            "not-allowed",
        )
    if not cause.strip():
        die("--cause: say what outside the system caused the disagreement", "bad-argument")
    nums = model_faithfulness.numbers(model)
    count = n or (nums[-1] if nums else None)
    if count is None:
        die(f"no faithfulness record of {model}: run evh faithfulness measure first", "not-found")
    rec = model_faithfulness.load(model, count)
    if item not in {d["item_id"] for d in rec.get("disagreements") or []}:
        die(f"{item} is not a disagreement of record {model}/{count}", "not-found")
    if item in {e.get("item_id") for e in rec.get("exceptions") or []}:
        die(f"{item} is named already in record {model}/{count}", "would-overwrite")
    ev = {"item_id": item, "cause": cause.strip(), "actor": who, "at": now()}
    from evaluation_harness import _jobs  # noqa: PLC0415

    key = f"faithfulness:{model}"
    with _jobs.holding([(key, True)], os.environ.get("EVH_JOB") or f"pid {os.getpid()}", _jobs.say_waiting):
        model_faithfulness.append_exception(model, count, ev)
    now_rec = model_faithfulness.load(model, count)
    return {**ev, "record": f"{model}/{count}", "unnamed_left": len(_faith.unnamed(now_rec))}


def say_name(result: dict[str, Any]) -> str:
    """The exception named, and how many of the record's disagreements are left unnamed."""
    return (
        f"named {result['item_id']} in record {result['record']}: {result['cause']}\n"
        f"  {result['unnamed_left']} disagreement(s) of the record left unnamed"
    )
