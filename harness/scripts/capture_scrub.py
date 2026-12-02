#!/usr/bin/env python3
"""Run the project's own scrubber over a capture's records, and record it (RFC-019).

    evh capture scrub fleet_2026_10 --command "python signal-fleet/mvp/scrub.py --dir {records}"

{records} is replaced by the capture's records folder; the scrubber edits the JSON files in place.
The records are re-hashed afterwards: capture.json keeps each record's new `sha256` and
`body_sha256`, and the old hash as `sha256_before_scrub`, and records the command, the sha256 of
every file it names, when, and how many records changed. If the scrubber fails, or leaves a record
that is not valid JSON or no longer the same record, the records are put back as they were and
nothing is recorded.

The harness claims nothing about what a scrubber missed.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import argparse
import hashlib
import json
import shlex
import subprocess
import tempfile
from pathlib import Path

from evaluation_harness import _importers, _store
from evaluation_harness._common import (
    CAPTURES,
    ROOT,
    dataset_id_ok,
    die,
    evh_prog,
    now,
    read_json,
    write_json,
)


def _label(arg: str) -> str:
    """A file the command names, as the capture records it: relative to the project, or its name."""
    p = Path(arg).resolve()
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return p.name


def main() -> int:
    """Scrub a capture's records with the project's command."""
    ap = argparse.ArgumentParser(prog=evh_prog(), description=__doc__.splitlines()[0])
    ap.add_argument("capture", help="the capture's id")
    ap.add_argument("--command", required=True, help="the scrubber; {records} is the records folder")
    ap.add_argument(
        "--json",
        action="store_true",
        help="the answer as one JSON object (the envelope every --json command gives)",
    )
    args = ap.parse_args()
    if "{records}" not in args.command:
        die("--command must name {records}, the folder the scrubber works on", "bad-argument")
    base = CAPTURES / dataset_id_ok(args.capture)
    if not _store.is_file(base / "capture.json"):
        die(f"no capture {args.capture!r} at {base}", "not-found")
    doc = read_json(base / "capture.json")
    records = base / "records"
    with tempfile.TemporaryDirectory() as td:
        # The scrubber works on a copy (a folder it can rewrite whichever the project's store, RFC-025); the records
        # are replaced only when every one comes back well-formed, so a failure leaves them as they were.
        work = Path(td) / "records"
        _store.copy_tree(records, work)
        argv = [a.replace("{records}", str(work)) for a in shlex.split(args.command)]

        def refuse(why: str) -> None:
            die(f"{why}; the records are as they were, nothing recorded", "failed")

        # the scrubber is the project's own command, in any encoding: replaced, never a crash here
        r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            refuse(f"the scrubber exited {r.returncode}: {(r.stderr or r.stdout).strip()[-300:]}")
        changed = 0
        for entry in doc["records"]:
            f = work / f"{entry['id']}.json"
            try:
                rec = json.loads(_store.read_text(f, encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                refuse(f"{f.name} is not valid JSON after scrubbing")
            if not isinstance(rec, dict) or rec.get("id") != entry["id"] or _importers.problems(rec):
                refuse(f"{f.name} is no longer the same well-formed record after scrubbing")
            new = _importers.record_sha256(rec)
            if new != entry["sha256"]:
                changed += 1
                entry.setdefault("sha256_before_scrub", entry["sha256"])
                entry["sha256"] = new
                entry["body_sha256"] = _importers.body_sha256(rec)
        _store.rmtree(records)
        _store.copy_tree(work, records)
    # Keyed relative to the project (never a machine's absolute path in a committed file).
    named = {
        _label(a): hashlib.sha256(_store.read_bytes(Path(a))).hexdigest()
        for a in argv
        if _store.is_file(Path(a))
    }
    doc["scrubbed"] = {
        "command": args.command,
        "files_sha256": named,
        "at": now(),
        "records_changed": changed,
    }
    write_json(base / "capture.json", doc)
    print(f"{base}: scrubbed, {changed} of {len(doc['records'])} record(s) changed")
    if r.stdout.strip():
        print("  the scrubber said:", r.stdout.strip().splitlines()[-1][:200])
    return 0


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    from evaluation_harness import _jsonout

    raise SystemExit(_jsonout.run_main("capture-scrub", main))
