"""Capture records from a production system into data/captures/<capture>/ (RFC-019).

    evh capture create --importer jsonl --query '{"path": "export.jsonl"}' --capture fleet_2026_10
    evh capture create fleet_2026_11 --importer fleet --query @query.json --since-capture fleet_2026_10
    evh capture create --importer jsonl --query '{"path": "logs.jsonl"}' --capture logs_1101 --sample-rate 0.001 --seed 7

A capture is a candidate pool, never evidence: no run is scored on it. It records exactly what was
read: capture.json holds the importer, the sha256 of its code, the query verbatim and its window,
when, how many records, and per record its id, created_at, link, the sha256 of the whole record
(`sha256`) and of what would become the item (`body_sha256`); records/<id>.json holds each record.

--since-capture continues from an earlier capture: the query's `since` becomes that capture's
`until` (or its newest record's time), and records it already holds are skipped by id.

--sample-rate R --seed S keeps a share R of the records: those whose seeded hash of their id falls below R,
so the same rule draws the same sample again and an id keeps its side in every capture with that rule. It is
applied as the records arrive, so a source far larger than the sample is never held at once; the importer
receives it as its `sample` option ({"rate", "seed"}) and may sample at the source (a store's own query), and
every record it returns is checked against the rule. A continued capture keeps the earlier one's rule.

Every record must fall inside the window the capture records, [since, until): one outside it (an importer
that ignores `since`, or a record with no time) is named and nothing is written. --late keeps the records
older than `since` that the earlier capture does not hold (a record that became visible after it): they are
captured, and listed in capture.json as `late`.

Commit a capture (and what is made from it) before any billed run: an untracked capture marks
runs dirty, and a dirty run cannot be promoted or author a reference.
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _importers, _store
from evaluation_harness._common import CAPTURES, dataset_id_ok, die, now, read_json, write_json
from evaluation_harness.importer_check import query_of


def earlier(capture_id: str) -> tuple[str | None, set, dict | None]:
    """(where an earlier capture ended, the ids it holds, its sample rule or None)."""
    doc = read_json(CAPTURES / dataset_id_ok(capture_id) / "capture.json")
    times = [r["created_at"] for r in doc.get("records") or [] if r.get("created_at")]
    end = (doc.get("window") or {}).get("until") or (max(times) if times else None)
    rule = doc.get("sample")
    return (
        end,
        {r["id"] for r in doc.get("records") or []},
        ({"rate": rule["rate"], "seed": rule["seed"]} if isinstance(rule, dict) else None),
    )


def _sample_of(sample_rate: float | None, seed: int | None) -> dict[str, Any] | None:
    """The sample rule --sample-rate and --seed name, None when neither is given."""
    sample: dict[str, Any] | None = None
    if sample_rate is not None:
        if not 0 < sample_rate <= 1:
            die("--sample-rate is a share: more than 0, at most 1", "bad-argument")
        if seed is None:
            die("--sample-rate needs --seed, so the same sample can be drawn again", "bad-argument")
        sample = {"rate": sample_rate, "seed": seed}
    elif seed is not None:
        die("--seed goes with --sample-rate", "bad-argument")
    return sample


def _read_records(importer: str, read_query: dict, sample: dict[str, Any] | None) -> tuple[list, Any, int]:
    """(the importer's records the sample keeps, the importer's path, how many were read)."""
    n_read = 0
    try:
        recs, path = _importers.read(importer, read_query, {"sample": sample} if sample else None)
        raw = []
        for r in recs:
            n_read += 1
            if sample and not _importers.sampled(r.get("id") if isinstance(r, dict) else None, **sample):
                continue
            raw.append(r)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 — the importer's own failure, named
        die(f"--importer {importer}: reading failed: {type(exc).__name__}: {exc}", "failed")
    return raw, path, n_read


def _new_records(raw: list, seen: set, read_query: dict, late: bool) -> tuple[list, Any, list]:
    """(the records to write, the window, the late ids): the records checked, and those already held left out."""
    bad = [p for r in raw for p in _importers.problems(r)]
    if bad:
        die(
            f"{len(bad)} malformed record(s), nothing written; `evh capture check-importer` says more:\n  "
            + "\n  ".join(bad[:10]),
            "invalid-file",
        )
    norm = [_importers.normalise(r) for r in raw if r["id"] not in seen]
    ids = [r["id"] for r in norm]
    if len(ids) != len(set(ids)):
        die("the importer yielded the same id twice; nothing written", "invalid-file")
    window = _importers.window_of(read_query)
    why = {r["id"]: _importers.outside(window, r["created_at"]) for r in norm}
    late_ids = [i for i, w in why.items() if w == "before since"] if late else []
    out_of = {i: w for i, w in why.items() if w and i not in late_ids}
    if out_of:
        die(
            f"{len(out_of)} record(s) outside the window {window}, nothing written: the importer must keep to "
            "since/until (evh capture check-importer --importer tests it)"
            + (
                "; --late keeps the ones before since"
                if any(w == "before since" for w in out_of.values())
                else ""
            )
            + ":\n  "
            + "\n  ".join(f"{i}: {w}" for i, w in list(out_of.items())[:10]),
            "invalid-file",
        )
    return norm, window, late_ids


def body(
    *,
    importer: str,
    query: str,
    capture: str,
    since_capture: str | None,
    force: bool,
    late: bool,
    sample_rate: float | None,
    seed: int | None,
) -> dict[str, Any]:
    """Read an importer's records and keep them as a capture."""
    out = CAPTURES / dataset_id_ok(capture)
    sample = _sample_of(sample_rate, seed)
    if _store.exists(out / "capture.json") and not force:
        die(
            f"{out} exists: a capture is not overwritten. Name a new one, or pass --force if nothing is made from it.",
            "would-overwrite",
        )
    read_query = query_of(query)
    seen: set = set()
    if since_capture:
        end, seen, rule = earlier(since_capture)
        if end:
            read_query = {**read_query, "since": end}
        if sample and rule and sample != rule:
            die(
                f"{since_capture} was captured with the sample {rule}: a continued capture keeps it",
                "mismatch",
            )
        sample = sample or rule
    raw, path, n_read = _read_records(importer, read_query, sample)
    norm, window, late_ids = _new_records(raw, seen, read_query, late)

    if _store.exists(out):
        _store.rmtree(out)
    _store.mkdir(out / "records", parents=True)
    for r in norm:
        write_json(out / "records" / f"{r['id']}.json", r)
    doc = {
        "capture_id": capture,
        "importer": importer,
        "importer_sha256": _importers.code_sha256(path),
        "query": read_query,
        "window": window,
        "captured_at": now(),
        "n_records": len(norm),
        "skipped_as_already_captured": len(raw) - len(norm),
        **({"sample": {**sample, "read": n_read, "kept": len(raw)}} if sample else {}),
        "continues": since_capture,
        **({"late": late_ids} if late_ids else {}),
        "records": [
            {
                "id": r["id"],
                "created_at": r["created_at"],
                "url": (r["source"] or {}).get("url"),
                "sha256": _importers.record_sha256(r),
                "body_sha256": _importers.body_sha256(r),
            }
            for r in norm
        ],
    }
    write_json(out / "capture.json", doc)
    return {
        "capture": capture,
        "path": str(out),
        "importer": importer,
        "records": len(norm),
        "since_capture": since_capture,
        "skipped": doc["skipped_as_already_captured"],
        "late": len(late_ids),
        "sample": {**sample, "read": n_read, "kept": len(raw)} if sample else None,
    }


def say_capture(result: dict[str, Any]) -> str:
    """The capture written: its records, what an earlier capture already had, the late ones and the sample."""
    sample = result["sample"]
    return (
        f"{result['path']}: {result['records']} record(s) from {result['importer']}"
        + (f" ({result['skipped']} already in {result['since_capture']})" if result["since_capture"] else "")
        + (f"; {result['late']} late (older than since)" if result["late"] else "")
        + (
            f"; a sample of {sample['kept']} from {sample['read']} read (rate {sample['rate']}, seed {sample['seed']})"
            if sample
            else ""
        )
        + "\n  commit it (and what you make from it) before any billed run: untracked data marks runs dirty"
    )
