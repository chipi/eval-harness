#!/usr/bin/env python3
"""A read of the whole project reads each file a bounded number of times, not once per record or per check.

    python tests/test_reads_once.py

`evh system list` listed every folder a system may be in once for each system it named (623 times on this repository's
311, 2026-12-25), and `evh check` read every score in ten of its checks and every system's file in four. Counted here, not
timed: listing the systems asks for their files a fixed number of times however many there are; a check reads every score
at most twice (its own reading, and V24's of the plain runs) and parses each system's file at most twice (its own reading, and the lineage's kept one); what the checks share is
as the files say when they end; and a second check in the same process sees a file changed since the first.
"""

from __future__ import annotations

import collections
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _cli

proj = Path(tempfile.mkdtemp(prefix="evh-reads-once-"))
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVH_PUBLIC"):
    os.environ.pop(k, None)
os.environ.update(
    EVAL_HOME=str(proj), EVAL_STORE="files", EVH_ACTOR="person:tester", EVAL_BUILD_REF="test-reads-once"
)

import _cli  # noqa: E402
import yaml  # noqa: E402
from evaluation_harness import _common, _store, validate_tree  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as model_runs  # noqa: E402
from evaluation_harness.ops.registry import OPS  # noqa: E402

N = 12


def evh(*args: str) -> None:
    """One command of the setup; the test stops when it fails."""
    r = _cli.run(proj, dict(os.environ), *args)
    if r.returncode:
        raise SystemExit(f"setup: evh {' '.join(args)}: {(r.stdout + r.stderr)[-600:]}")


try:
    evh("init", "--store", "files")
    shutil.copytree(HARNESS / "tutorial" / "tickets", proj / "tickets")
    evh("dataset", "create", "tk_v1", "--source-dir", "tickets", "--limit", "3")
    evh("dataset", "materialize", "tk_v1")
    for i in range(N):
        (proj / "data" / "systems").mkdir(parents=True, exist_ok=True)
        (proj / "data" / "systems" / f"s{i}_v1.yaml").write_text(
            f"system_id: s{i}_v1\nparams: {{provider: echo, sentences: {i + 1}}}\n", encoding="utf-8"
        )
    for i in range(2):
        evh("run", "create", "--system", f"s{i}_v1", "--dataset", "tk_v1")

    calls: collections.Counter = collections.Counter()
    reads: collections.Counter = collections.Counter()
    real_files, real_scored, real_read = _common.system_files, model_runs.scored, _store.read_text

    def system_files() -> list[Path]:
        calls["system_files"] += 1
        return real_files()

    def scored(*a, **k):
        calls["scored"] += 1
        return real_scored(*a, **k)

    def read_text(path, *a, **k):
        reads[str(path)] += 1
        return real_read(path, *a, **k)

    _common.system_files, model_runs.scored, _store.read_text = system_files, scored, read_text

    listed = OPS["system-list"].call()
    check(
        f"system-list: {N} systems, their files looked for a fixed number of times",
        len(listed["systems"]) == N and calls["system_files"] <= 4,
        (len(listed["systems"]), calls),
    )
    check(
        "... each with the file it is in",
        {s["file"] for s in listed["systems"]} == {f"data/systems/s{i}_v1.yaml" for i in range(N)},
        listed["systems"][:2],
    )

    seen: dict = {}
    real_once = validate_tree._once

    def once(key, read):
        got = real_once(key, read)
        if isinstance(key, Path):
            seen[key] = got
        elif key == "scores":
            seen["scores"] = got
        return got

    validate_tree._once = once
    calls.clear()
    reads.clear()
    answer = OPS["check"].call()
    systems = {f: n for f, n in reads.items() if "/data/systems/" in f}
    check("check: passes on the project", answer["passed"], answer["failed"])
    check("check: every score read at most twice for all its checks", calls["scored"] <= 2, calls)
    check(
        "check: each system's file parsed at most twice",
        len(systems) == N and max(systems.values()) <= 2,
        systems,
    )
    changed = [str(k) for k, v in seen.items() if isinstance(k, Path) and v != yaml.safe_load(real_read(k))]
    check(
        "check: what its checks share is still what the files say when it ends",
        len(seen) > N and not changed and seen["scores"] == real_scored(label_is=None),
        changed,
    )
    (proj / "data" / "systems" / "s3_v1.yaml").write_text("system_id: s3_v1\nparams: 5\n", encoding="utf-8")
    after = OPS["check"].call()
    check(
        "a second check in the same process sees a file changed since the first",
        not after["passed"] and any("V1" in f for f in after["failed"]),
        after["failed"],
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
