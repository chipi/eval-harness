#!/usr/bin/env python3
"""`evh self-test --json`: its answer's shape, without running the suite it runs.

    python tests/test_self_check_json.py

In a checkout `self-test` runs tests/self_test.py (this suite) as a child and answers one check for it, so its `--json`
could not be tested by running it here: the suite would run itself. The child is replaced by one that says a line and
ends with a given code; what is held is what a caller reads: stdout is one envelope and nothing else (the child's
lines go to stderr), the check's `ok`, the counts and the exit code follow the suite's, and the text form prints no
envelope.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation_harness import self_check
from evaluation_harness._check import check, summary

seen: list[dict] = []


def asked(code: int, argv: list[str]) -> tuple[int, str, str]:
    """(exit code, stdout, stderr) of `self-test` with these arguments, its suite ending with `code`."""

    def child(cmd: list[str], stdout: Any = None, **_kw: object) -> SimpleNamespace:
        """The suite's stand-in: says a line where the suite would and ends with the given code."""
        seen.append({"cmd": cmd, "stdout": stdout})
        print("a line the suite said", file=stdout or sys.stdout)
        return SimpleNamespace(returncode=code)

    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(self_check, "in_checkout", lambda: True),
        mock.patch.object(subprocess, "run", child),
        mock.patch.object(sys, "argv", ["self-test", *argv]),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        got = self_check.main()
    return got, out.getvalue(), err.getvalue()


code, out, err = asked(0, ["--json"])
doc = json.loads(out)
check(
    "--json, the suite passed: stdout is one envelope, {command: self-test, result}, and the exit code is 0",
    code == 0
    and out.count("\n") == 1
    and doc.get("command") == "self-test"
    and isinstance(doc.get("result"), dict),
    (code, out[:200]),
)
result = doc["result"]
check(
    "its result: one check (name, ok, output) for the suite, passed 1, failed 0, and nothing else",
    sorted(result) == ["checks", "failed", "passed"]
    and [sorted(c) for c in result["checks"]] == [["name", "ok", "output"]]
    and result["checks"][0]["ok"] is True
    and (result["passed"], result["failed"]) == (1, 0),
    result,
)
check(
    "what the suite says while it runs goes to stderr, never beside the envelope",
    "a line the suite said" in err and "a line the suite said" not in out,
    (out[:120], err[:120]),
)
check(
    "the child it starts is tests/self_test.py",
    seen[-1]["cmd"][-1].replace("\\", "/").endswith("tests/self_test.py"),
    seen[-1]["cmd"],
)

code, out, err = asked(6, ["--json"])
result = json.loads(out)["result"]
check(
    "--json, the suite failed: the check's ok is false, passed 0, failed 1, and the exit code is the suite's",
    code == 6 and result["checks"][0]["ok"] is False and (result["passed"], result["failed"]) == (0, 1),
    (code, result),
)

code, out, err = asked(0, [])
check(
    "without --json: the suite's own lines on stdout and no envelope",
    code == 0 and "a line the suite said" in out and '"command"' not in out,
    out[:200],
)

sys.exit(summary())
