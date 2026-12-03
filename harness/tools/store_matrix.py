#!/usr/bin/env python3
"""Every test file in both stores (RFC-025): `tests/test_*.py` run with EVAL_STORE=files and again with
EVAL_STORE=sqlite, a few at a time, each in its own process. Prints one line per file and store as it finishes and a
table of the files whose result differs between the stores at the end; exits 1 when a file fails in either store.

    python tools/store_matrix.py [--jobs 6] [--only PATTERN] [--store sqlite] [--shard I/N] [--log DIR]

A test that builds its own project inherits EVAL_STORE; one that pins its store (test_store, test_outputs) keeps it.
The log of each run is kept in --log (default .build/store-matrix/). `--shard I/N` runs the I-th of N parts of the files
(I from 1), the same split on every machine: CI runs each part in a job of its own.
"""

import argparse
import fnmatch
import os
import secrets
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
import _share

HARNESS = Path(__file__).resolve().parents[1]

#: Files that are not tests of the store's behaviour: a browser (needs Chromium, the browser gate runs them), the whole
#: self-test (it runs every file here, and checks this repository's own committed data, which is files), the
#: inspector's budget and the catalog's pages rendered against their export (this repository's runs, files; the budget its own
#: CI job, sharing .build/budget-catalog between runs), and
#: the judges' frozen messages (they need the materialized articles: CI runs them in rerun.yml's summarization job),
#: and the complexity gate's own test (it runs ruff, a development tool: `make complexity` runs it, in the quality job).
SKIP = (
    "test_*_browser.py",
    "self_test.py",
    "test_catalog_real_browser.py",
    "test_inspector_budget.py",
    "test_catalog_render_real.py",
    "test_judge_message_frozen.py",
    "test_complexity_check.py",
)


#: Seconds a file took on a developer machine, one test at a time (2026-11-24), for the files that take longest: what
#: `--shard` balances the parts by. A file not named here counts DEFAULT_SECONDS; a stale figure makes a part longer than
#: the others and fails nothing.
SECONDS = {
    "test_checks_can_fail.py": 100,
    "test_study.py": 53,
    "test_jobs.py": 40,
    "test_scores_once.py": 33,
    "test_charts.py": 33,
    "test_arm_membership.py": 33,
    "test_data_mutations.py": 31,
    "test_spend.py": 26,
    "test_report_tools.py": 26,
    "test_judge_validate.py": 23,
    "test_stats_edges.py": 22,
    "test_installed_commands.py": 22,
    "test_fingerprint_v5.py": 18,
    "test_foreign_projects.py": 17,
    "test_data_page.py": 16,
    "test_writers_refuse.py": 14,
    "test_rounds.py": 14,
    "test_results_e2e.py": 14,
    "test_run_progress.py": 13,
    "test_prompts.py": 12,
    "test_mcp_cancel.py": 12,
    "test_call_once.py": 12,
    "test_arm_smoke_report.py": 12,
    "test_replay.py": 11,
}
DEFAULT_SECONDS = 2


def shard(tests: list[Path], part: int, parts: int) -> list[Path]:
    """The `part`-th (from 1) of `parts` parts of `tests`: each file, longest first, goes to the part with the least so far
    (ties to the lower one), so the parts are about as long and every file is in exactly one."""
    load = [0] * parts
    mine: list[Path] = []
    for t in sorted(tests, key=lambda t: (-SECONDS.get(t.name, DEFAULT_SECONDS), t.name)):
        k = load.index(min(load))
        load[k] += SECONDS.get(t.name, DEFAULT_SECONDS)
        if k == part - 1:
            mine.append(t)
    return sorted(mine)


def parse_shard(text: str) -> tuple[int, int]:
    """`I/N` as (I, N), 1 <= I <= N."""
    try:
        part, parts = (int(x) for x in text.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not I/N") from None
    if not 1 <= part <= parts:
        raise argparse.ArgumentTypeError(f"{text!r}: I must be from 1 to N")
    return part, parts


def run(test: Path, store: str, log: Path) -> tuple[str, str, int, float]:
    """One test file in one store, its output kept in `log`: (file, store, exit code, seconds)."""
    env = {k: v for k, v in os.environ.items() if k != "EVAL_STORE"}
    env["EVAL_STORE"] = store
    env.setdefault(
        "EVH_FREEZE_ROWS", "1"
    )  # the rows the cache shares are frozen: a test that changes one fails (_outputs)
    # A TMPDIR of its own, removed after, whatever the test leaves (leaked test projects filled /tmp's inodes, shared by
    # every session, 2026-11-11): on the main disk and outside any git checkout (a project inside one reads only the runs
    # git keeps); a short name, since a test's Unix sockets live under it.
    own = Path.home() / ".cache" / "evh-tests" / secrets.token_hex(3)
    own.mkdir(parents=True)
    env["TMPDIR"] = str(own)
    t0 = time.time()
    try:
        # a child prints in its own console encoding: decoded with replacement, never a crash
        r = subprocess.run(  # nosec B603 - this interpreter and our own test files
            [sys.executable, str(test)], cwd=HARNESS, env=env, capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=1800, check=False, encoding="utf-8", errors="replace",
        )  # fmt: skip
        code, out = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:

        def text(x: str | bytes | None) -> str:
            return x.decode(errors="replace") if isinstance(x, bytes) else (x or "")

        code, out = 124, f"{text(e.stdout)}{text(e.stderr)}\nTIMEOUT after 1800 s"
    finally:
        shutil.rmtree(own, ignore_errors=True)
    (log / f"{test.stem}.{store}.log").write_text(out if isinstance(out, str) else str(out), encoding="utf-8")
    return test.name, store, code, time.time() - t0


def main() -> int:
    """Every test file in each store asked for, a few at a time; 1 when any fails."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # 6 side by side, 4 on a shared machine; EVH_TEST_JOBS sets it (tests/_share.py)
    ap.add_argument("--jobs", type=int, default=_share.jobs(6))
    ap.add_argument("--only", default="test_*.py", help="which test files (a glob on the name)")
    ap.add_argument("--store", action="append", choices=("files", "sqlite"), help="default: both")
    ap.add_argument(
        "--shard",
        type=parse_shard,
        help="I/N: only the I-th of N parts of the files (the same split everywhere)",
    )
    ap.add_argument("--log", default=str(HARNESS / ".build" / "store-matrix"))
    args = ap.parse_args()
    _share.share()
    log = Path(args.log)
    log.mkdir(parents=True, exist_ok=True)
    tests = sorted(
        p for p in (HARNESS / "tests").glob(args.only) if not any(fnmatch.fnmatch(p.name, s) for s in SKIP)
    )
    if args.shard:
        tests = shard(tests, *args.shard)
    stores = args.store or ["files", "sqlite"]
    got: dict[tuple[str, str], int] = {}
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futs = [pool.submit(run, t, s, log) for t in tests for s in stores]
        for f in as_completed(futs):
            name, store, code, secs = f.result()
            got[(name, store)] = code
            print(f"{'ok  ' if code == 0 else 'FAIL'} {store:6} {name} ({secs:.0f} s)", flush=True)
    differ = [t.name for t in tests if len({got[(t.name, s)] == 0 for s in stores}) > 1]
    failed = sorted({n for (n, _s), c in got.items() if c != 0})
    print(f"\n{len(tests)} test files × {len(stores)} store(s); failing: {len(failed)}")
    for n in differ:
        print(
            f"  differs between the stores: {n} ("
            + ", ".join(f"{s} {'ok' if got[(n, s)] == 0 else 'FAIL'}" for s in stores)
            + ")"
        )
    for n in failed:
        if n not in differ:
            print(f"  fails in every store: {n}")
    # What failed, here: CI keeps no logs, and a failure that does not reproduce elsewhere is read from this alone.
    for (n, s), c in sorted(got.items()):
        if c == 0:
            continue
        logf = log / f"{Path(n).stem}.{s}.log"
        lines = logf.read_text(errors="replace", encoding="utf-8").splitlines() if logf.is_file() else []
        said = [ln for ln in lines if ln.lstrip().startswith("FAIL")][:10]
        print(f"\n--- {n} ({s}): its failed checks, then its last lines ---")
        print("\n".join([*said, "  ...", *lines[-15:]]))
    print(f"logs: {log}")
    print("STORE MATRIX: " + ("PASS" if not failed else "FAIL"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    raise SystemExit(main())
