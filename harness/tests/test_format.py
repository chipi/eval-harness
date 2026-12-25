#!/usr/bin/env python3
"""The project's data format and the numbered migrations (RFC-032).

    python tests/test_format.py

`evh init` stamps a new project at this release's format and `migrate --check` holds, `migrate` has nothing to do; the
deploy's gate holds on a release's stamped data and stops one without the stamp; data older than the oldest format
this release migrates from (no stamp: format 0) is refused as old-format, naming the release that migrates it; data
stamped by a later release is refused, naming it; a malformed stamp is an invalid file; in a SQLite project the stamp
lives in the database; the steps are numbered on from the oldest format without a gap.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
HERE = HARNESS / "scripts"
sys.path.insert(0, str(HARNESS))
from evaluation_harness import _format, migrations  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness._version import __version__  # noqa: E402

base = Path(tempfile.mkdtemp(prefix="evh-format-"))


sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _cli
import _cli  # noqa: E402


def evh(proj: Path, *args: str, store: str = "files") -> subprocess.CompletedProcess:
    """`evh <args>` in the project `proj`, with the store given."""
    env = {k: v for k, v in os.environ.items() if k != "EVAL_DATA_DIR"}
    env.update(EVAL_HOME=str(proj), EVAL_STORE=store, EVAL_BUILD_REF="test-format")
    return _cli.run(proj, env, *args, timeout=300)


try:
    files = base / "files"
    r = evh(base, "init", str(files), "--store", "files")
    stamp = files / "data" / _format.NAME
    check(
        "evh init stamps a new project at this release's format",
        r.returncode == 0 and stamp.is_file(),
        r.stderr[-300:],
    )
    r = evh(files, "migrate", "--check")
    check(
        "migrate --check holds on a stamped project",
        r.returncode == 0 and f"data format {_format.FORMAT}" in r.stdout,
        (r.returncode, r.stdout[-200:]),
    )
    r = evh(files, "migrate")
    check(
        "migrate on a project at this release's format does nothing",
        r.returncode == 0 and "nothing to do" in r.stdout,
        r.stdout[-200:],
    )

    # The deploy's gate (infra/deploy/render.sh): the release's copy of the data carries the stamp, and --check on it
    # holds; a copy of data with no stamp stops the deploy.
    rel = base / "release"
    gates = []
    # _release copies only what git tracks: the project is a git checkout, its data committed
    git = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "a project", "--no-gpg-sign"]):
        subprocess.run(["git", *args], cwd=files, env=git, check=True, capture_output=True, timeout=60)
    for stamped in (True, False):
        shutil.rmtree(rel, ignore_errors=True)
        if not stamped:
            stamp.rename(base / "kept.yaml")
        cp = subprocess.run(
            [sys.executable, str(HERE / "_release.py"), "copy-data", str(files / "data"), str(rel / "data"), "--store", "files"],
            cwd=files, env=dict(os.environ, EVAL_HOME=str(files), EVAL_STORE="files"), capture_output=True,
            text=True, timeout=300, encoding="utf-8",
        )  # fmt: skip
        g = evh(rel, "migrate", "--check")
        gates.append((cp.returncode, (rel / "data" / _format.NAME).is_file(), g.returncode))
        if not stamped:
            (base / "kept.yaml").rename(stamp)
    check(
        "the deploy's gate: a release's data carries the stamp and passes; without it the deploy stops",
        gates == [(0, True, 0), (0, False, 1)],
        gates,
    )

    stamp.unlink()
    r1, r2 = evh(files, "migrate", "--check"), evh(files, "migrate")
    check(
        "a project with no stamp is format 0, refused as old-format by --check and by migrate, naming the release that "
        "migrates it",
        all(
            x.returncode == 1
            and "ERROR (old-format)" in x.stderr
            and _format.OLDEST_BY in x.stderr
            and not stamp.exists()
            for x in (r1, r2)
        )
        and "data format 0" in r1.stdout,
        (r1.returncode, r1.stderr[-300:], r2.returncode, r2.stderr[-300:]),
    )

    stamp.write_text(f"format: {_format.FORMAT + 1}\nwritten_by: 9.9.9\n", encoding="utf-8")
    r1, r2 = evh(files, "migrate", "--check"), evh(files, "migrate")
    check(
        "data a later release wrote is refused, naming it, by --check and by migrate",
        all(x.returncode == 1 and "ERROR (mismatch)" in x.stderr and "9.9.9" in x.stderr for x in (r1, r2)),
        (r1.stderr[-200:], r2.stderr[-200:]),
    )
    stamp.write_text("format: one\n", encoding="utf-8")
    r = evh(files, "migrate", "--check")
    check(
        "a malformed stamp is an invalid file",
        r.returncode == 1 and "ERROR (invalid-file)" in r.stderr,
        r.stderr[-200:],
    )

    db = base / "db"
    r = evh(base, "init", str(db), "--store", "sqlite", store="sqlite")
    r = evh(db, "migrate", "--check", store="sqlite")
    check(
        "in a SQLite project the stamp is in the database and --check holds",
        r.returncode == 0 and not (db / "data" / _format.NAME).exists(),
        (r.returncode, r.stderr[-300:]),
    )
    import sqlite3

    con = sqlite3.connect(db / "data" / "project.sqlite")
    con.execute("DELETE FROM files WHERE path = ?", (_format.NAME,))
    con.commit()
    con.close()
    r = evh(db, "migrate", "--check", store="sqlite")
    check(
        "a SQLite project whose database has no stamp is refused as old-format",
        r.returncode == 1 and "ERROR (old-format)" in r.stderr and _format.OLDEST_BY in r.stderr,
        (r.returncode, r.stderr[-300:]),
    )

    # 0.9.0 shipped without m0001-m0007, so the release older data goes through first must be an earlier one (0.8.3).
    def release(v: str) -> tuple[int, ...]:
        return tuple(int(x) for x in v.split()[-1].split(".")[:3])

    check(
        "the release that brings older data to the oldest format migrated is an earlier one, not this release",
        release(_format.OLDEST_BY) < release(__version__),
        (_format.OLDEST_BY, __version__),
    )

    numbers = [m.NUMBER for m in migrations.steps()]
    check(
        "the steps are numbered on from the oldest format migrated, without a gap, the last this release's format",
        numbers == list(range(_format.OLDEST + 1, _format.OLDEST + 1 + len(numbers)))
        and (numbers[-1] if numbers else _format.OLDEST) == _format.FORMAT,
        numbers,
    )

    # Every command refuses a project at an older format, not only the ones that read a record through the model:
    # `evh dataset create` wrote into a format-7 project and `evh check` passed it (the 0.9.0 notes check, 2026-12-25).
    old = base / "old"
    evh(base, "init", str(old), "--store", "files", "--tutorial")
    old_stamp = old / "data" / _format.NAME
    old_stamp.write_text(
        old_stamp.read_text(encoding="utf-8").replace(
            f"format: {_format.FORMAT}", f"format: {_format.FORMAT - 1}"
        ),
        encoding="utf-8",
    )
    refused = {
        c: evh(old, *c.split())
        for c in (
            "run list",
            "metric list",
            "data list",
            "baseline list",
            "heldout list",
            "check",
            "dataset create zz --source-dir tutorial/tickets",
            "job list",
        )
    }
    check(
        "a project one format behind: reads, check, a write and the job list are all refused as old-format",
        all(r.returncode == 1 and "ERROR (old-format)" in r.stderr for r in refused.values()),
        {c: (r.returncode, (r.stderr or r.stdout)[:80]) for c, r in refused.items()},
    )
    check(
        "the refused write wrote nothing",
        not (old / "data" / "datasets" / "zz.json").exists(),
        sorted(x.name for x in (old / "data").iterdir()),
    )
    allowed = {
        c: evh(old, *c.split()) for c in ("migrate --dry-run", "docs", "check --env", "run list --help")
    }
    check(
        "what an old project still needs is not refused: migrate --dry-run, docs, check --env, a command's --help",
        all("old-format" not in r.stderr for r in allowed.values())
        and allowed["migrate --dry-run"].returncode == 0,
        {c: (r.returncode, (r.stderr or r.stdout)[:80]) for c, r in allowed.items()},
    )
finally:
    shutil.rmtree(base, ignore_errors=True)
sys.exit(summary())
