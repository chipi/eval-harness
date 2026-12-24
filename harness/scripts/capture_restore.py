"""Rebuild a capture's record files from its source, checked against what it recorded (RFC-019).

    evh capture restore orrery_2026_10
    evh capture restore orrery_2026_10 --query path=exports/decisions.jsonl --query verdicts=exports/verdicts.jsonl

A capture commits capture.json and, often, not its records/ (they can hold what a repository must not).
This reads them again: the importer capture.json names, with the query it recorded (--query KEY=VALUE
replaces one key: the same files somewhere else, e.g. a download), the same sample rule, and only the ids
it holds. A capture that was scrubbed has its recorded scrubber run again. Every record must then have the
sha256 capture.json records; one that differs or is missing is named and nothing is written. The records
are written to a folder beside records/ first and renamed into place, so records/ is whole or untouched.

Then the item files of every dataset made from the capture (`made_from.capture`, under its source_dir, which
git does not hold either) are written from the records, each checked against the dataset's source_sha256; an
item from another capture (a version made with --from) is counted and left to that capture's restore.

An existing records/ whose files already match is not rewritten; one that does not match is replaced only
with --force.
"""

from __future__ import annotations

import hashlib
import json
import shlex
import subprocess
from pathlib import Path
from typing import Any

from evaluation_harness import _importers, _store
from evaluation_harness._common import (
    CAPTURES,
    DATASETS,
    dataset_id_ok,
    die,
    read_json,
    write_json,
)
from evaluation_harness.model import datasets as _datasets


def overrides(pairs: list[str]) -> dict:
    """--query KEY=VALUE pairs as a dict; a VALUE that parses as JSON is taken as JSON, else as text."""
    out: dict = {}
    for p in pairs:
        key, sep, raw = p.partition("=")
        if not sep or not key.strip():
            die(f"--query {p!r}: KEY=VALUE, e.g. --query path=exports/decisions.jsonl", "bad-argument")
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        out[key.strip()] = value
    return out


def mismatched(records: Path, entries: list[dict], key: str = "sha256") -> list[str]:
    """The ids whose file in `records` is missing or whose hash is not the entry's `key`."""
    bad = []
    for e in entries:
        f = records / f"{e['id']}.json"
        try:
            rec = json.loads(_store.read_text(f, encoding="utf-8"))
        except (OSError, ValueError):
            bad.append(e["id"])
            continue
        if _importers.record_sha256(rec) != e.get(key, e["sha256"]):
            bad.append(e["id"])
    return bad


def named(ids: list[str], why: str) -> str:
    """'3 record(s) <why>, e.g. a, b, c'."""
    return f"{len(ids)} record(s) {why}, e.g. {', '.join(ids[:5])}"


def dataset_files(capture_id: str, recs: dict) -> tuple[list[tuple[Path, bytes]], list[str], list[str]]:
    """For every dataset made from the capture: (the item files to write, the items that differ from the
    dataset's hashes, one line per dataset). Nothing is written here."""
    writes: list[tuple[Path, bytes]] = []
    bad: list[str] = []
    said: list[str] = []
    for f in sorted(_store.glob(DATASETS, "*.json")):
        try:
            doc = json.loads(_store.read_text(f, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or (doc.get("made_from") or {}).get("capture") != capture_id:
            continue
        src = _datasets.source_dir(doc)
        here = other = 0
        for it in doc.get("items") or []:
            rec = recs.get(it["item_id"])
            if rec is None:
                other += 1
                continue
            body = rec["body"] if rec.get("body") is not None else rec["fields"]
            data = _importers.canonical(body)
            if hashlib.sha256(data).hexdigest() != it.get("source_sha256"):
                bad.append(f"{doc['dataset_id']}/{it['item_id']}")
                continue
            writes.append((src / it["source_path"], data))
            here += 1
        said.append(
            f"  {doc['dataset_id']}: {here} item file(s) to {doc['source_dir']}"
            + (f"; {other} item(s) from another capture, not restored here" if other else "")
        )
    return writes, bad, said


def _run_scrubber(scrub: str, tmp: Path, entries: list[dict]) -> None:
    """Run the recorded scrubber over the records read, and refuse ones that then differ."""
    argv = [a.replace("{records}", str(tmp)) for a in shlex.split(scrub)]
    # the scrubber is the project's own command, in any encoding: replaced, never a crash here
    proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        die(
            f"the recorded scrubber exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[-300:]}",
            "failed",
        )
    bad = mismatched(tmp, entries)
    if bad:
        die(
            f"{named(bad, 'differ from what the capture recorded after its scrubber ran')}; nothing written",
            "mismatch",
        )


def body(
    *,
    capture: str,
    query: list[str],
    force: bool,
) -> dict[str, Any]:
    """Read a capture's records again and keep them only if every hash matches."""
    base = CAPTURES / dataset_id_ok(capture)
    if not _store.is_file(base / "capture.json"):
        die(f"no capture {capture!r} at {base}", "not-found")
    doc = read_json(base / "capture.json")
    entries = doc.get("records") or []
    records = base / "records"
    if _store.is_dir(records) and any(_store.iterdir(records)) and mismatched(records, entries) and not force:
        die(
            f"{records} exists and does not match capture.json ({named(mismatched(records, entries), 'differ')}). "
            "Pass --force to replace it with the records read again.",
            "would-overwrite",
        )

    read_query = {**(doc.get("query") or {}), **overrides(query)}
    rule = doc.get("sample")
    sample = {"rate": rule["rate"], "seed": rule["seed"]} if isinstance(rule, dict) else None
    try:
        recs, path = _importers.read(doc["importer"], read_query, {"sample": sample} if sample else None)
        wanted = {e["id"] for e in entries}
        got = {}
        for r in recs:
            if isinstance(r, dict) and r.get("id") in wanted and r["id"] not in got:
                got[r["id"]] = _importers.normalise(r)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 — the importer's own failure, named
        die(
            f"capture {capture}: the importer {doc['importer']} failed: {type(exc).__name__}: {exc}",
            "failed",
        )
    code_note = (
        ""
        if _importers.code_sha256(path) == doc.get("importer_sha256")
        else f"  note: {path} is not the code that captured it (sha256 differs); the record hashes decide\n"
    )

    missing = sorted(wanted - set(got))
    if missing:
        die(
            f"{code_note}{named(missing, 'not returned by the importer for this query')}; nothing written",
            "mismatch",
        )
    tmp = _store.staging(records, ".records.partial-")
    try:
        for rid, rec in got.items():
            write_json(tmp / f"{rid}.json", rec)
        bad = mismatched(tmp, entries, "sha256_before_scrub")
        if bad:
            die(
                f"{code_note}{named(bad, 'differ from what the capture recorded')}; nothing written",
                "mismatch",
            )
        scrub = (doc.get("scrubbed") or {}).get("command")
        if scrub:
            _run_scrubber(scrub, tmp, entries)
        # The datasets were cut from the records as kept (scrubbed, when they were): checked from those,
        # every one before anything is written.
        final = {e["id"]: read_json(tmp / f"{e['id']}.json") for e in entries}
        writes, bad_items, said = dataset_files(capture, final)
        if bad_items:
            die(
                f"{len(bad_items)} dataset item(s) differ from their dataset's hashes, e.g. "
                f"{', '.join(bad_items[:5])}; nothing written",
                "mismatch",
            )
        if _store.exists(records):
            _store.rmtree(records)
        _store.adopt(tmp, records)
    finally:
        _store.rmtree(tmp, ignore_errors=True)
    for dest, data in writes:
        _store.mkdir(dest.parent, parents=True, exist_ok=True)
        _store.write_bytes(dest, data)
    return {
        "capture": capture,
        "records": len(entries),
        "path": str(records),
        "scrubbed": bool(scrub),
        "code_note": code_note,
        "datasets": said,
    }


def say_restore(r: dict[str, Any]) -> str:
    """The records restored, whether they were scrubbed again, and the datasets made from them."""
    lines = [
        f"{r['code_note']}capture {r['capture']}: {r['records']} records restored to {r['path']}, hashes ok"
        + (" (scrubbed again with the recorded command)" if r["scrubbed"] else ""),
        "\n".join(r["datasets"]) if r["datasets"] else "  no dataset is made from it",
    ]
    if r["datasets"]:
        lines.append("next: evh dataset materialize <each>")
    return "\n".join(lines)
