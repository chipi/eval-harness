"""Counts over a held-out side, for safety only, never to judge effect (RFC-031 H2).

    evh heldout counts triage_v1_test [--by disposition,gate] [--capture fleet_live]

Per UTC day (the split's time key) and per value of each allowed field: how many held-out items (and, with
`--capture`, how many of a capture's records on the held-out side of the boundary: what arrived since the split, the
live watch). The fields allowed are the ones the side was sealed with (`evh dataset split --seal --count-by`, extended by a
person with `evh heldout allow-counts`), not chosen by whoever reads the counts: the fleet left out the signal class on
purpose, as what tuning would read. No id or text is printed, and no minimum count hides a small one (one dropped
error is news). A project's own derived counts come from `exposure.counts_hook` in config.yaml (`file.py:fn`, called
with the records, returning (day, name, n) rows). Reading counts is not a read of any item: nothing is recorded.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from evaluation_harness import _exposure, _seal
from evaluation_harness._common import die, dig, load_dataset, load_module
from evaluation_harness._importers import parse_time

SAID = "for safety only, never to judge effect (RFC-031): counts, no item"


def allowed(dataset_id: str) -> list[str]:
    """The fields a held-out side's counts may be grouped by."""
    s = _seal.record_of(dataset_id).get("sealed") or {}
    return list(s.get("count_by") or []) + [
        x["field"] for x in s.get("count_by_added") or [] if x.get("field")
    ]


#: From this many held-out items, a field with another value on each is read as naming them.
NAMES_FROM = 5
#: The share of the items a value of their own must single out.
NAMES_SHARE = 0.8


def names_items(items: list[dict[str, Any]], field: str) -> bool:
    """Whether a field tells the items apart one by one (a ticket's reference, a url), so that counting by it lists them:
    a value of its own on at least four items in five of those that have one (an id that repeats once still lists the
    rest). Dates are not read so: a day or a time says when, not which. A date is written as one (2026-12-01): a number
    that could be read as a time (20261201, 1764547200) is an id."""
    seen = Counter(str(v) for it in items if (v := dig(it.get("fields") or {}, field)) not in (None, ""))
    n = seen.total()
    alone = sum(1 for k in seen.values() if k == 1)
    dates = all(re.match(r"\d{4}-\d\d", v) and parse_time(v) is not None for v in seen)
    return n >= NAMES_FROM and alone >= NAMES_SHARE * n and not dates


def refuse_names(items: list[dict[str, Any]], fields: list[str]) -> None:
    """Refuse fields that name each item: the counts are counts, never a list of ids (RFC-031 H2)."""
    if bad := [f for f in fields if names_items(items, f)]:
        die(
            f"{', '.join(bad)}: a value of its own on (nearly) every held-out item, so counting by it lists the items: "
            "count by a field of categories",
            "not-allowed",
        )


def _value(v: Any) -> str:
    if v is None or v == "":
        return "(none)"
    if isinstance(v, (dict, list)):
        die(
            "a counted field holds a value that is not one word (a mapping or a list): not counted",
            "invalid-file",
        )
    text = str(v)
    if len(text) > 60 or "\n" in text:
        die(
            "a counted field holds text, not a category: not counted (count by a field of categories)",
            "not-allowed",
        )
    return text


def counts(
    dataset: str, by: str | None = None, capture: str | None = None, no_day: bool = False
) -> dict[str, Any]:
    """A held-out side's items, and a capture's records past its boundary, counted per day by the fields it was sealed
    with: `counts` by group (the held-out items, the capture, the project's own), then by day, then `n` and
    `field=value`."""
    if not _exposure.applies(dataset):
        die(f"{dataset} is not a held-out side (no seal)", "not-allowed")
    ok = allowed(dataset)
    fields = [f.strip() for f in (by or "").split(",") if f.strip()] or ok
    refused = [f for f in fields if f not in ok]
    if refused:
        die(
            f"{', '.join(refused)}: not a field this held-out side may be counted by (allowed: "
            f"{', '.join(ok) or 'none'}). A person adds one with evh heldout allow-counts",
            "not-allowed",
        )
    doc = load_dataset(dataset)
    refuse_names(doc["items"], fields)
    split = doc.get("split") or {}
    key = split.get("key") if split.get("split_by") == "time" else None
    boundary = parse_time(split.get("at")) if split.get("at") else None
    groups: list[tuple[str, list[tuple[str, dict]]]] = []
    groups.append(
        (
            "held-out items",
            [
                (str((it.get("fields") or {}).get(key) or "") if key else "", it.get("fields") or {})
                for it in doc["items"]
            ],
        )
    )
    records: list[dict] = []
    if capture:
        if boundary is None:
            die(
                "--capture needs a side split at a time boundary (dataset-split --split-by time --at T)",
                "not-allowed",
            )
        from evaluation_harness.dataset_from_capture import load_capture  # noqa: PLC0415

        _cdoc, recs = load_capture(capture)
        records = [r for r in recs if (t := parse_time(r.get("created_at"))) is not None and t >= boundary]
        groups.append(
            (
                f"capture {capture} since the boundary",
                [(str(r.get("created_at") or ""), r.get("fields") or {}) for r in records],
            )
        )
    out: dict[str, Any] = {}
    for name, rows in groups:
        per_day: dict[str, Counter] = defaultdict(Counter)
        for when, values in rows:
            t = parse_time(when) if when else None
            day = "all" if no_day or t is None else t.date().isoformat()
            per_day[day]["n"] += 1
            for f in fields:
                per_day[day][f"{f}={_value(dig(values, f))}"] += 1
        out[name] = {d: dict(c) for d, c in per_day.items()}
    hook = _exposure_counts_hook()
    if hook is not None:
        extra: dict[str, Counter] = defaultdict(Counter)
        for day, label, n in hook(records or [], doc["items"]) or []:
            extra[str(day)][str(label)] += int(n)
        out["project"] = {d: dict(c) for d, c in extra.items()}
    return {"dataset": dataset, "said": SAID, "fields": fields, "counts": out}


def say(r: dict[str, Any]) -> str:
    """The counts as text: each group's total, then a line a day; the project's own counts as they came."""
    lines = [f"{r['dataset']}: {r['said']}"]
    for name, days in r["counts"].items():
        if name == "project":
            lines.append("the project's own counts:")
            lines.extend(
                f"  {day}  " + "  ".join(f"{k}:{v}" for k, v in sorted(days[day].items()))
                for day in sorted(days)
            )
            continue
        lines.append(f"{name}: {sum(c['n'] for c in days.values())}")
        lines.extend(
            f"  {day}  n={days[day]['n']}  "
            + "  ".join(f"{k}:{v}" for k, v in sorted(days[day].items()) if k != "n")
            for day in sorted(days)
        )
    return "\n".join(lines)


def _exposure_counts_hook():
    from evaluation_harness.exposure_check import settings  # noqa: PLC0415

    spec = settings().get("counts_hook")
    if not spec:
        return None
    from evaluation_harness import _common  # noqa: PLC0415

    path, _, fn = str(spec).rpartition(":")
    if not path or not fn:
        die(f"exposure.counts_hook {spec!r}: path/to/file.py:function", "invalid-file")
    return getattr(load_module((_common.ROOT / path).resolve(), "evh_sealed_counts_hook"), fn)
