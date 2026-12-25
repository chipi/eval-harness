"""A past period at its own code, beside a candidate on the same items (RFC-031 P2).

    evh period compare filing_replay_v1 --dataset filing_history_v1 --candidate filing_candidate_v3 \\
        --production filing_production_v1 --period 2          # or --from T --to T

The code changed ten times in nineteen days on the triage fleet, and a reading over the whole window mixed a fix's
before and after (the rollup "buried more than it promoted": all six misses came before the fix). A period's fair
comparison is that period's items: what production recorded, the code that ran then (the replay's run, which must
agree with production on those items or the report says it does not count), and the candidate on the same items,
with the paired test between the last two. It reads the latest run of each system on the dataset (run them first:
nothing is called here). A period is a code record's deployed period (`evh period list ID`) or --from/--to.
"""

from __future__ import annotations

import statistics
from typing import Any

from evaluation_harness import _coderec, _fields, _outputs, _runs
from evaluation_harness._adapter import same_of
from evaluation_harness._common import die, load_dataset
from evaluation_harness.model import runs as _model_runs


def _latest(dataset_id: str, name: str) -> tuple[Any, dict]:
    """A run named by its id, or the latest run of a system named by its system_id (the fleet's beta: `faithfulness
    --production` takes a run id, and the same id given here was refused)."""
    runs = _runs.runs_on(dataset_id)
    by_id = [(d, m) for d, m in runs if m["run_id"] == name]
    if by_id:
        return by_id[0]
    newest = _model_runs.latest([(d, m) for d, m in runs if m.get("system_id") == name])
    if newest is None:
        die(
            f"no run of {name} on {dataset_id}, by run id or system id: run it first (evh run create --system …)",
            "not-found",
        )
    return newest


def window_of(rec: dict, period: int | None, start: str | None, end: str | None) -> tuple[Any, Any, str]:
    """(from, to or None, what it is called) for --period N or --from/--to."""
    if period is not None:
        spans, bad = _coderec.periods(rec)
        if bad:
            die(f"code record {rec['model_id']}: {bad[0]}", "invalid-file")
        if not 1 <= period <= len(spans):
            die(
                f"--period {period}: the record has {len(spans)} deployed period(s) (evh period list {rec['model_id']})",
                "not-found",
            )
        f, t, c = spans[period - 1]
        return f, t, f"period {period} ({c[:12]})"
    if not start:
        die("--period N, or --from T (and --to T)", "bad-argument")
    f = _fields.moment(start)
    t = _fields.moment(end) if end else None
    if f is None or (end and t is None):
        die("--from/--to: ISO date-times with an offset (2026-11-01T00:00:00Z)", "bad-argument")
    return f, t, f"{start} to {end or 'now'}"


def _clusters(ds: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """({item: its cluster}, the field) as the goals on this dataset name it (`cluster:`); ({}, None) when none does, or
    two name different fields (no goal was named to choose between them)."""
    from evaluation_harness import _common  # noqa: PLC0415

    fields = {
        f for g in _common.load_goals().values() if (f := _common.goal_cluster(g, str(ds["dataset_id"])))
    }
    if len(fields) != 1:
        return {}, None
    field = str(next(iter(fields)))
    return _common.item_clusters(str(ds["dataset_id"]), field), field


def compare(system: str, dataset: str, candidate: str, **given: Any) -> dict[str, Any]:
    """Compare a past period's production, as-run replay and a candidate on the period's items."""
    production, metric = given.get("production"), given.get("metric")
    from evaluation_harness.model.systems import arm_of  # noqa: PLC0415

    cfg, _path = arm_of(system, dataset)
    spec = cfg.get("replay") or {}
    tf = spec.get("time_field")
    if not spec or not tf or not cfg.get("model_record"):
        die(
            f"{system}: a replay system with replay.time_field and model_record (RFC-030)",
            "invalid-file",
        )
    rec = _coderec.load(str(cfg["model_record"]))
    start, end, called = window_of(rec, given.get("period"), given.get("from"), given.get("to"))
    ds = load_dataset(cfg["dataset_id"])
    items = [
        it["item_id"]
        for it in ds["items"]
        if (t := _fields.moment(str((it.get("fields") or {}).get(tf) or ""))) is not None
        and t >= start
        and (end is None or t < end)
    ]
    if not items:
        die(f"no item of {ds['dataset_id']} falls in {called}", "not-enough")
    rd, rm = _latest(ds["dataset_id"], cfg["system_id"])
    cd, cm = _latest(ds["dataset_id"], candidate)
    metric = metric or _runs.deciding_metric(ds["dataset_id"], runs=[(rd, rm)])
    same = same_of(rm.get("adapter"))
    counts = True
    disagree: list[str] = []
    prod: dict[str, float] = {}
    if production:
        pd, pm = _latest(ds["dataset_id"], production)
        for i in items:
            a, b = _outputs.output(rd, i), _outputs.output(pd, i)
            if a is None or b is None or not same(a, b):
                disagree.append(i)
        counts = not disagree
        prod = _runs.per_item([(pd, pm)], metric, keep=set(items))
    else:
        counts = bool((rm.get("faithfulness") or {}).get("faithful"))
    asrun = _runs.per_item([(rd, rm)], metric, keep=set(items))
    cand = _runs.per_item([(cd, cm)], metric, keep=set(items))
    shared = sorted(set(asrun) & set(cand))

    def mean(v: dict[str, float]) -> float | None:
        vals = [v[i] for i in items if i in v]
        return statistics.fmean(vals) if vals else None

    p = delta = cluster = None
    if len(shared) >= 2:
        from evaluation_harness.stats import clustered, sign_flip_p  # noqa: PLC0415

        by_item = {i: cand[i] - asrun[i] for i in shared}
        delta = statistics.fmean(by_item.values())
        keys, cluster = _clusters(ds)
        units = clustered(by_item, keys)[0] if keys else list(by_item.values())
        p = sign_flip_p(units) if len(units) >= 2 else None
    return {
        "dataset": ds["dataset_id"],
        "period": called,
        "from": start.isoformat(),
        "to": end.isoformat() if end else None,
        "time_field": tf,
        "items": len(items),
        "metric": metric,
        "arms": {"production": production, "as_run": cfg["system_id"], "candidate": candidate},
        "production": mean(prod) if production else None,
        "as_run": mean(asrun),
        "candidate": mean(cand),
        "counts": counts,
        "disagree": len(disagree),
        "disagreeing": disagree,
        "paired": len(shared),
        "delta": delta,
        "p": p,
        "cluster": cluster,
    }


def say(r: dict[str, Any]) -> str:
    """The period, a row per arm, whether the replay counts, then the paired difference."""
    arms = r["arms"]
    lines = [
        f"{r['dataset']}, {r['period']}: {r['items']} item(s) whose {r['time_field']} falls in it; {r['metric']}"
    ]
    for what, cid, v in (
        ("production (recorded)", arms["production"] or "-", r["production"]),
        ("the code that ran then (replay)", arms["as_run"], r["as_run"]),
        ("the candidate", arms["candidate"], r["candidate"]),
    ):
        lines.append(f"  {what:<34} {cid:<32} {'-' if v is None else f'{v:.4f}'}")
    if arms["production"]:
        lines.append(
            f"  the replay agrees with production on {r['items'] - r['disagree']} of {r['items']}"
            + ("" if r["counts"] else f": DOES NOT COUNT (disagrees on {', '.join(r['disagreeing'][:5])})")
        )
    elif not r["counts"]:
        lines.append("  the replay run is not faithful (its faithfulness record): DOES NOT COUNT")
    if r["delta"] is not None:
        lines.append(
            f"  candidate - the code that ran: {r['delta']:+.4f} on {r['paired']} item(s), sign-flip p {r['p']:.4f}"
        )
    return "\n".join(lines)
