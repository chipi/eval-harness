#!/usr/bin/env python3
"""A cost cap set to nothing is refused, never read as no cap: $0, offline.

    python tests/test_cost_cap_empty.py

`EVAL_MAX_COST_USD=` (a .env line left blank, a shell's `export EVAL_MAX_COST_USD=`) read as unset, and with no cap a
paid run spends without a limit (`_spend.left()` is None). A beta (0.9.0) found it. It is refused `not-configured`, naming
the variable; unset is still no cap, and the other variables read through `env_float` still take blank as unset.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from evaluation_harness._check import check, summary  # noqa: E402

READ = (
    f"import sys; sys.path.insert(0, {str(HARNESS)!r}); from evaluation_harness import _spend, _common; "
    "print('cap', _spend.own_cap(), _common.env_float('EVAL_TIMEOUT_S', 7.0))"
)


def read(**env: str | None) -> subprocess.CompletedProcess:
    e = {k: v for k, v in os.environ.items() if k not in ("EVAL_MAX_COST_USD", "EVAL_TIMEOUT_S")}
    e.update({k: v for k, v in env.items() if v is not None})
    return subprocess.run(
        [sys.executable, "-c", READ], env=e, capture_output=True, text=True, encoding="utf-8", check=False
    )  # nosec B603


def said(r: subprocess.CompletedProcess) -> str:
    return r.stdout + r.stderr


for blank in ("", "  "):
    r = read(EVAL_MAX_COST_USD=blank)
    check(
        f"EVAL_MAX_COST_USD={blank!r}: refused (not-configured), naming the variable and what to do, never no cap",
        r.returncode != 0
        and "not-configured" in said(r)
        and "EVAL_MAX_COST_USD is set to nothing" in said(r)
        and "cap None" not in said(r),
        said(r)[-400:],
    )
r = read()
check(
    "EVAL_MAX_COST_USD unset: no cap, as before",
    r.returncode == 0 and "cap None 7.0" in r.stdout,
    said(r)[-300:],
)
r = read(EVAL_MAX_COST_USD="0.5")
check("EVAL_MAX_COST_USD=0.5: that cap", r.returncode == 0 and "cap 0.5 " in r.stdout, said(r)[-300:])
r = read(EVAL_MAX_COST_USD="abc")
check(
    "EVAL_MAX_COST_USD=abc: refused, not a number, as before",
    r.returncode != 0 and "not a number" in said(r),
    said(r),
)
r = read(EVAL_TIMEOUT_S="")
check(
    "another variable left blank still reads as unset (its default)",
    r.returncode == 0 and "7.0" in r.stdout,
    said(r),
)

sys.exit(summary())
