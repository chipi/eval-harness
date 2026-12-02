#!/usr/bin/env python3
"""An option that takes one value, given twice, is refused, naming it (robotics-evals, 2026-12-01).

    python tests/test_flag_once.py

`evh round open --keep a --keep b ...` kept only the last value and said nothing: r2 of a goal opened with one arm
kept of five. A repeatable option (an array input) still takes every value.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation_harness._check import check, summary
from evaluation_harness.ops import cli as ops_cli
from evaluation_harness.ops.registry import get


def parse(name: str, line: list[str]) -> tuple[argparse.Namespace | None, str]:
    op = get(name)
    assert op is not None, name
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            return ops_cli.parser(op).parse_args(line), err.getvalue()
        except SystemExit:
            return None, err.getvalue()


base = ["--goal", "g", "--dataset", "d"]
for flag in ("--keep", "--retire"):
    args, err = parse("round-open", [*base, flag, "a", flag, "b"])
    check(f"round-open {flag} twice is refused", args is None, err[-200:])
    check(f"round-open {flag} twice: the refusal names {flag}", flag in err and "once" in err, err[-200:])
args, err = parse("round-open", [*base, "--keep", "a,b", "--retire", "c", "--reason", "three word reason"])
check("round-open --keep a,b once is taken", args is not None and args.keep == "a,b", err[-200:])
args, err = parse("round-open", [*base, "--change", "one", "--change", "two"])
check(
    "a repeatable option still takes every value",
    args is not None and args.change == ["one", "two"],
    err[-200:],
)
args, err = parse("round-open", [*base, "--keep=a", "--keep=b"])
check("--keep=a --keep=b is refused too", args is None and "--keep" in err, err[-200:])
sys.exit(summary("test_flag_once"))
