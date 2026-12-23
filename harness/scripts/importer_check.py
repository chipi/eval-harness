"""Check an importer against the record contract: does what it reads make a valid capture?

    evh capture check-importer --importer jsonl --query '{"path": "export.jsonl"}'
    evh capture check-importer --importer fleet --query @query.json --limit 50

It reads the records twice and checks that every record is well-formed (an id that can be a file
name, a body or fields, a parsable created_at), that no id repeats, that both reads give the
same hashes (an importer whose records change between two reads cannot be captured), and that it
keeps to a window: every record inside the query's [since, until), and, when the query names no
since, a third read from the middle record's time on returns nothing older (`evh capture create
--since-capture` relies on it). One PASS or FAIL line per check; exit 1 on any failure. Nothing is
written.
"""

from __future__ import annotations

import itertools
import json
from collections import Counter
from pathlib import Path
from typing import Any

from evaluation_harness import _importers, _store
from evaluation_harness._common import EXIT_PROBLEMS, die


def query_of(text: str) -> dict:
    """A query given as JSON, or as @path to a JSON file."""
    try:
        q = json.loads(_store.read_text(Path(text[1:]), encoding="utf-8") if text.startswith("@") else text)
    except (OSError, json.JSONDecodeError) as exc:
        die(f"--query: {exc}", "bad-argument")
    if not isinstance(q, dict):
        die("--query is a JSON object", "bad-argument")
    return q


def read_all(name: str, query: dict, limit: int | None) -> list:
    """The importer's records (at most `limit`), as it yields them."""
    try:
        recs, _ = _importers.read(name, query)
        return list(itertools.islice(recs, limit) if limit else recs)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 — an importer's own failure is the check's answer
        die(f"--importer {name}: reading failed: {type(exc).__name__}: {exc}", "failed")


def body(*, importer: str, query: str, limit: int | None) -> dict[str, Any]:
    """Check an importer: one row per check, and how many failed (the command exits 1 on any, `check_status`)."""
    query_doc = query_of(query)
    first = read_all(importer, query_doc, limit)
    second = read_all(importer, query_doc, limit)
    checks: list[dict[str, Any]] = []

    def line(ok: bool, label: str, detail: str = "") -> None:
        checks.append({"ok": ok, "check": label, "detail": detail if detail and not ok else ""})

    line(bool(first), "it yields records", "none")
    bad = [p for rec in first for p in _importers.problems(rec)]
    line(
        not bad,
        "every record is well-formed",
        "; ".join(bad[:5]) + (f" (+{len(bad) - 5})" if len(bad) > 5 else ""),
    )
    ids = Counter(r.get("id") for r in first if isinstance(r, dict))
    dupes = [i for i, n in ids.items() if n > 1]
    line(not dupes, "no id repeats", ", ".join(map(str, dupes[:5])))
    if not bad:
        h1 = [_importers.record_sha256(_importers.normalise(r)) for r in first]
        h2 = [_importers.record_sha256(_importers.normalise(r)) for r in second]
        line(h1 == h2, "two reads give the same records", f"{sum(a != b for a, b in zip(h1, h2))} differ")
        window = _importers.window_of(query_doc)
        if window:
            out = [
                r["id"] for r in first if _importers.outside(window, _importers.normalise(r)["created_at"])
            ]
            line(
                not out,
                f"every record is inside the window {window}",
                f"{len(out)} outside: {', '.join(out[:5])}",
            )
        times = sorted(t for t in (_importers.normalise(r)["created_at"] for r in first) if t)
        if not query_doc.get("since") and len(times) > 1:
            mid = times[len(times) // 2]
            probe = read_all(importer, {**query_doc, "since": mid}, limit)
            old = [
                r["id"]
                for r in probe
                if _importers.outside({"since": mid}, _importers.normalise(r)["created_at"])
            ]
            line(
                not old,
                "it keeps to since (read again from the middle record's time)",
                f"{len(old)} older than {mid}: {', '.join(old[:5])}",
            )
    return {
        "importer": importer,
        "records": len(first),
        "checks": checks,
        "failed": sum(1 for c in checks if not c["ok"]),
    }


def say_check(result: dict[str, Any]) -> str:
    """One PASS or FAIL line per check, then the verdict."""
    lines = [f"importer {result['importer']}: {result['records']} record(s)"]
    for c in result["checks"]:
        lines.append(
            f"  {'PASS' if c['ok'] else 'FAIL'} {c['check']}" + (f": {c['detail']}" if c["detail"] else "")
        )
    lines.append("PASS" if not result["failed"] else f"FAIL: {result['failed']} check(s)")
    return "\n".join(lines)


def check_status(result: dict[str, Any]) -> int:
    """The command's exit code: EXIT_PROBLEMS when a check failed."""
    return EXIT_PROBLEMS if result["failed"] else 0
