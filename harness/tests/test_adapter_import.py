#!/usr/bin/env python3
"""A project adapter that imports a module this environment lacks is refused naming the adapter and the module: $0.

    python tests/test_adapter_import.py

A beta (0.9.0) ran its project in a venv with the harness alone: its adapter's `from podcast_scraper_eval... import`
ended the run in a traceback and "stopped by an error nothing caught (exit 70)". `_adapter.load_adapter` now refuses
(`missing-dependency`) with the adapter's path, the missing module and the question that finds the cause.
"""

from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from evaluation_harness import _adapter  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

root = Path(tempfile.mkdtemp(prefix="evh-adapter-import-"))
try:
    (root / "needs_pkg.py").write_text(
        "from no_such_project_package.guard import require_public  # noqa: F401\n\n"
        "def call_system(text, params):\n    return text\n\n"
        "def score(output, reference):\n    return {}\n",
        encoding="utf-8",
    )
    said, code = io.StringIO(), None
    with contextlib.redirect_stderr(said), contextlib.redirect_stdout(io.StringIO()):
        try:
            _adapter.load_adapter(str(root / "needs_pkg.py"))
        except SystemExit as exc:
            code = exc.code
        except ModuleNotFoundError as exc:
            code = f"raised {exc!r}"
    out = said.getvalue() + str(code)
    check(
        "an adapter importing a missing module: refused (missing-dependency), naming the adapter, the module and the environment",
        code not in (None, 0)
        and not str(code).startswith("raised")
        and "missing-dependency" in out
        and "needs_pkg.py" in out
        and "no_such_project_package" in out
        and "installed in this environment" in out,
        (code, out[-500:]),
    )
finally:
    shutil.rmtree(root, ignore_errors=True)

sys.exit(summary())
