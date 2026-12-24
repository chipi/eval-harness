#!/usr/bin/env python3
"""tools/complexity_check.py: a function over a limit fails unless the baseline holds it, and the baseline only shrinks."""

from __future__ import annotations

import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HARNESS.parent / "tools"))
import complexity_check as cc  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402


def branches(name: str, n: int, indent: str = "") -> str:
    """A function of cyclomatic complexity n + 1."""
    body = "".join(f"{indent}    if x == {i}:\n{indent}        return {i}\n" for i in range(n))
    return f"{indent}def {name}(x):\n{body}{indent}    return -1\n"


def run(root: Path, *args: str) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cc.main(["--root", str(root), "--baseline", str(root / "baseline.json"), *args])
    return rc, buf.getvalue()


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        src = root / "m.py"
        nested = (
            "class K:\n" + branches("f", 20, "    ") + "\n\n" + "def outer():\n" + branches("f", 18, "    ")
        )
        src.write_text(
            branches("big", 20) + "\n\n" + branches("small", 3) + "\n\n" + nested, encoding="utf-8"
        )

        rc, out = run(root)
        check(
            "with no baseline, a function over the limit fails as NEW",
            rc == 1 and "NEW C901 m.py::big: 21" in out,
            out,
        )
        check("a function under the limit is not listed", "small" not in out, out)
        check(
            "a method and a nested function are named apart",
            "m.py::K.f" in out and "m.py::outer.<locals>.f" in out,
            out,
        )
        check(
            "it prints the one COMPLEXITY line",
            out.startswith("COMPLEXITY: C901 > 15: 4 functions, worst 21"),
            out,
        )

        rc, out = run(root, "--init")
        base = json.loads((root / "baseline.json").read_text(encoding="utf-8"))
        check(
            "--init writes today's offenders",
            rc == 0 and base["functions"]["m.py::big"] == {"C901": 21},
            base,
        )
        check("--init refuses a second time", run(root, "--init")[0] == 1)
        rc, out = run(root)
        check("against its baseline the same code passes", rc == 0 and "COMPLEXITY CHECK: PASS" in out, out)

        src.write_text(
            branches("big", 22) + "\n\n" + branches("small", 3) + "\n\n" + nested, encoding="utf-8"
        )
        rc, out = run(root)
        check("a listed function that grew fails", rc == 1 and "GREW C901 m.py::big: 21 -> 23" in out, out)
        rc, out = run(root, "--update")
        base = json.loads((root / "baseline.json").read_text(encoding="utf-8"))
        check(
            "--update never raises an entry", rc == 1 and base["functions"]["m.py::big"] == {"C901": 21}, base
        )

        src.write_text(
            branches("big", 17) + "\n\n" + branches("added", 16) + "\n\n" + nested, encoding="utf-8"
        )
        rc, out = run(root)
        check(
            "a listed function that shrank fails until it is written down",
            rc == 1 and "SHRANK C901 m.py::big: 21 -> 18" in out,
            out,
        )
        check("a new function over the limit fails", "NEW C901 m.py::added: 17" in out, out)
        rc, out = run(root, "--update")
        base = json.loads((root / "baseline.json").read_text(encoding="utf-8"))
        check("--update writes the shrinking", base["functions"]["m.py::big"] == {"C901": 18}, base)
        check("--update never adds an entry", "m.py::added" not in base["functions"] and rc == 1, base)

        src.write_text(branches("big", 5) + "\n\n" + nested, encoding="utf-8")
        rc, out = run(root)
        check(
            "a listed function under the limit fails until it leaves the list",
            rc == 1 and "UNDER THE LIMIT C901 m.py::big" in out,
            out,
        )
        rc, _ = run(root, "--update")
        base = json.loads((root / "baseline.json").read_text(encoding="utf-8"))
        check("--update takes it off the list", rc == 0 and "m.py::big" not in base["functions"], base)
        check("...and then the check passes", run(root)[0] == 0)

        base["limits"] = {"C901": 25, "PLR0915": 50}
        (root / "baseline.json").write_text(json.dumps(base), encoding="utf-8")
        rc, out = run(root)
        check("a baseline written for other limits fails", rc == 1 and "written for limits" in out, out)
    return summary("complexity check")


if __name__ == "__main__":
    sys.exit(main())
