"""What judging cost (RFC-032 step 8): counted from the stored verdicts, once, for every view of it. A judge's calls are no
run: each verdict under judge-verdicts/<scorer>/<judging set>/<judge>/ records its own cost_usd and whether the provider
reported it (`cost_known`). `evh run cost` reads `judge_costs` (per scorer, judging set and judge) and the catalog's
spend chart `judge_spend` (per day), from the same `verdicts`: `billed` is what the provider reported, `estimated` what
the scorer's price table says of the calls it did not, never added to each other."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evaluation_harness import _common
from evaluation_harness.model import scorers as _scorers


def number(v: Any) -> float | None:
    """A JSON number as a float; None for anything else (a boolean is no number)."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def token_total(tin: Any, tout: Any) -> int | None:
    """Tokens in plus out, or None when neither was reported (unknown is not 0)."""
    vals = [number(x) for x in (tin, tout)]
    return int(sum(x for x in vals if x is not None)) if any(x is not None for x in vals) else None


def verdicts(data: Path | None = None) -> list[dict[str, Any]]:
    """Every stored verdict's cost, in file order: {scorer, set, judge, dataset (the judging set's, "" when the set is
    no longer there), day, cost (USD, or None when it records none), known (the provider reported it), tokens (in plus
    out, or None)}. From the project's data or another data directory's."""
    datasets: dict[str, str] = {}
    out = []
    for scorer, set_id, judge, f in _scorers.verdict_files(data):
        if set_id not in datasets:
            datasets[set_id] = str(
                (_common.json_dict(_scorers.judging_set_file(set_id, data)) or {}).get("dataset_id") or ""
            )
        v = _common.json_dict(f) or {}
        out.append(
            {
                "scorer": scorer,
                "set": set_id,
                "judge": judge,
                "dataset": datasets[set_id],
                "day": (v.get("created_at") or "")[:10],
                "cost": number(v.get("cost_usd")),
                "known": bool(v.get("cost_known", True)),
                "tokens": token_total(v.get("tokens_in"), v.get("tokens_out")),
            }
        )
    return out


def judge_costs(dataset_id: str | None = None, data: Path | None = None) -> list[dict[str, Any]]:
    """What judging cost: one row per scorer, judging set and judge, sorted, {scorer, set, dataset, judge, verdicts,
    billed, estimated, estimated_verdicts}. A verdict whose provider reported no cost is counted at the scorer's price
    table (`cost_known` false): that is `estimated`, never added to `billed`. With `dataset_id`, only the judging sets of
    that dataset (a set names its dataset); a set no longer on disk has no dataset, so only an unfiltered report counts
    its verdicts."""
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    for v in verdicts(data):
        if dataset_id and v["dataset"] != dataset_id:
            continue
        row = rows.setdefault(
            (v["scorer"], v["set"], v["judge"]),
            {
                "scorer": v["scorer"],
                "set": v["set"],
                "dataset": v["dataset"],
                "judge": v["judge"],
                "verdicts": 0,
                "billed": 0.0,
                "estimated": 0.0,
                "estimated_verdicts": 0,
            },
        )
        row["verdicts"] += 1
        if v["known"]:
            row["billed"] += v["cost"] or 0.0
        else:
            row["estimated"] += v["cost"] or 0.0
            row["estimated_verdicts"] += 1
    return [
        {**r, "billed": round(r["billed"], 8), "estimated": round(r["estimated"], 8)}
        for _k, r in sorted(rows.items())
    ]


def smoke_costs(data: Path | None = None) -> list[dict[str, Any]]:
    """Every arm smoke a deployment records that spent something, oldest first: {at, model, deployment, system, dataset,
    usd, basis}. A smoke's calls are in no run: its check on the deployment it ran on records what it spent
    (`report.spent_usd`, the determinism check's repeat call included). Every smoke counts, not only a system's latest;
    a smoke that was not recorded (its system names no model record, or no deployment of several) is in no record and
    so in no count: `evh arm smoke` says so when it prints its spend."""
    from evaluation_harness import _models  # noqa: PLC0415

    data = data or _common.DATA
    out = []
    for rec in _models.load(data):
        mid = str(rec.get("model_id") or "")
        for dep in _models.deployments(data, mid):
            for c in dep.get("checks") or []:
                usd = number(((c or {}).get("report") or {}).get("spent_usd"))
                if c.get("kind") == "smoke" and usd:
                    out.append(
                        {
                            "at": str(c.get("at") or ""),
                            "model": mid,
                            "deployment": str(dep.get("deployment_id") or ""),
                            "system": str(c.get("system") or ""),
                            "dataset": str(c.get("dataset") or ""),
                            "usd": usd,
                            "basis": str((c.get("report") or {}).get("cost_basis") or ""),
                        }
                    )
    return sorted(out, key=lambda r: r["at"])


def smoke_spend(data: Path | None = None) -> list[dict[str, Any]]:
    """The arm smokes' spend entries for the catalog's spend chart (kind "smoke"), one per recorded smoke. A smoke
    belongs to no dataset's spend."""
    return [
        {
            "at": r["at"][:10],
            "usd": r["usd"],
            "tokens": None,
            "kind": "smoke",
            "dataset": "",
            "what": r["system"],
        }
        for r in smoke_costs(data)
    ]


def judge_spend(data: Path | None = None) -> list[dict[str, Any]]:
    """What judging cost per day, scorer and judging set (the catalog's spend chart): {at, usd (billed), estimated_usd
    (priced on the scorer's table: not in usd), tokens, kind "judge", dataset, what (the scorer)}, sorted. A figure is
    None when no verdict of the day records it (unknown is not 0); a day with none of the three is left out."""
    days: dict[tuple[str, str, str], dict[str, Any]] = {}
    for v in verdicts(data):
        if v["cost"] is None and v["tokens"] is None:
            continue
        acc = days.setdefault(
            (v["day"], v["scorer"], v["set"]),
            {"billed": None, "estimated": None, "tokens": None, "dataset": v["dataset"]},
        )
        if v["cost"] is not None:
            key = "billed" if v["known"] else "estimated"
            acc[key] = (acc[key] or 0.0) + v["cost"]
        if v["tokens"] is not None:
            acc["tokens"] = (acc["tokens"] or 0) + v["tokens"]
    return [
        {
            "at": day,
            "usd": round(a["billed"], 8) if a["billed"] is not None else None,
            "estimated_usd": round(a["estimated"], 8) if a["estimated"] is not None else None,
            "tokens": a["tokens"],
            "kind": "judge",
            "dataset": a["dataset"],
            "what": scorer,
        }
        for (day, scorer, _set), a in sorted(days.items())
    ]
