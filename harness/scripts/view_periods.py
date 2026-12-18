"""evh period list: a code record's deployed periods, numbered, with how each was dated and its faithfulness (RFC-031 P2).

    evh period list toy_filing [--system filing_replay_v1 --dataset filing_history_v1]

Each period: its number (for `evh period compare --period N`), from and to, the commit, how the deployment was dated
(`dated_by: pull` from the host's own pull time, `commit` from the commit's time when the pull is no longer
recorded: approximate, RFC-031 X2) and the version's faithfulness summary. With a replay system and a dataset, how
many of the dataset's items fall in each.
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _coderec, _fields
from evaluation_harness._common import die, load_dataset
from evaluation_harness.model import faithfulness as model_faithfulness


def periods(model: str, system: str | None = None, dataset: str | None = None) -> dict[str, Any]:
    """A code record's deployed periods, numbered and dated, with their faithfulness; with a replay system and a dataset,
    how many of its items fall in each."""
    rec = model_faithfulness.with_summaries(_coderec.load(model))
    spans, bad = _coderec.periods(rec)
    if bad:
        die(f"code record {model}: {bad[0]}", "invalid-file")
    by_commit = {str(v.get("commit")): v for v in rec.get("versions") or []}
    times: list = []
    if bool(system) != bool(dataset):
        die(
            "--system and --dataset go together: the items of the dataset, by the system's time field",
            "bad-argument",
        )
    if system and dataset:
        from evaluation_harness.model.systems import arm_of  # noqa: PLC0415

        cfg, _path = arm_of(system, dataset)
        tf = (cfg.get("replay") or {}).get("time_field")
        if not tf:
            die(f"{system}: a replay system with replay.time_field", "invalid-file")
        ds = load_dataset(cfg["dataset_id"])
        times = [_fields.moment(str((it.get("fields") or {}).get(tf) or "")) for it in ds["items"]]
    out = []
    for n, (f, t, c) in enumerate(spans, 1):
        v = by_commit.get(c, {})
        out.append(
            {
                "period": n,
                "from": f.isoformat(),
                "to": t.isoformat() if t else None,
                "commit": c,
                "dated_by": next(
                    (
                        p.get("dated_by")
                        for p in v.get("deployed") or []
                        if _fields.moment(str(p.get("from"))) == f
                    ),
                    None,
                ),
                "items": sum(1 for x in times if x is not None and x >= f and (t is None or x < t))
                if system
                else None,
                "faithfulness": v.get("faithfulness") or None,
            }
        )
    return {"model": model, "periods": out}


def say(r: dict[str, Any]) -> str:
    """The periods a line each: number, span, commit, how it was dated, its items and its faithfulness."""
    lines = [f"{r['model']}: {len(r['periods'])} deployed period(s)"]
    for p in r["periods"]:
        dated, faith = p["dated_by"], p["faithfulness"] or {}
        lines.append(
            f"  {p['period']}. {p['from']} to {p['to'] or 'now'}  {p['commit'][:12]}"
            + (f"  dated by {dated}" + (" (approximate)" if dated == "commit" else "") if dated else "")
            + (f"  {p['items']} item(s)" if p["items"] is not None else "")
            + (
                f"  faithful {faith.get('agreed')} of {faith.get('items')}"
                if faith.get("items") is not None
                else ""
            )
        )
    return "\n".join(lines)
