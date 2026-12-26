"""A faithfulness record (RFC-030): its counts, every disagreement and who named which, and its coverage.

evh faithfulness show signal_fleet
evh faithfulness show 2 signal_fleet --json
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _coderec, _faith, _visibility
from evaluation_harness._actor import said
from evaluation_harness._common import die
from evaluation_harness.model import faithfulness as model_faithfulness


def show(model: str, n: int | None = None) -> dict[str, Any]:
    """One faithfulness record of a code record (the newest when `n` is not given)."""
    _coderec.load(model)
    nums = model_faithfulness.numbers(model)
    n = n or (nums[-1] if nums else None)
    if n is None:
        die(f"no faithfulness record of {model}", "not-found")
    rec = model_faithfulness.load(model, n)
    if not _visibility.text_shown(rec.get("dataset_id"), public=_visibility.public()):
        rec = _visibility.faithfulness_record(rec)
    return {"model": model, "n": n, "record": rec}


def say(r: dict[str, Any]) -> str:
    """The record as text: who replayed what against which production run, its counts, each disagreement and who named
    it, and each commit's coverage."""
    rec, c = r["record"], r["record"]["counts"]
    named = {e["item_id"]: e for e in rec.get("exceptions") or []}
    lines = [
        (
            f"{r['model']}/{r['n']}: replay of {rec['system_id']} on {rec['dataset_id']} at {len(rec['commits'])} commit(s), "
            f"against {rec['production_run']}, {rec['at']} by {said(rec.get('actor'))}"
        ),
        (
            f"  {c['agree']} of {c['items']} agree; {c['differ']} differ, {c['replay_errors']} replay error(s), "
            f"{c['production_missing']} without a production output; {len(named)} named, "
            f"{len(_faith.unnamed(rec))} unnamed"
        ),
    ]
    for d in rec.get("disagreements") or []:
        e = named.get(d["item_id"])
        lines.append(
            f"  {d['kind']:18} {d['item_id']}"
            + (f"  NAMED by {said(e.get('actor'))}: {e['cause']}" if e else "")
        )
    for commit, v in (rec.get("coverage") or {}).items():
        lines.append(
            f"  coverage {commit[:12]}: {v['entered']} of {v['defined']} functions entered; never: {v['never_count']}"
        )
        lines.extend(f"      {name}" for name in v["never"])
    return "\n".join(lines)
