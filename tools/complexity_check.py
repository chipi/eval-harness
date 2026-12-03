#!/usr/bin/env python3
"""Function size and complexity, held where they are and made to shrink (`make complexity`).

    python tools/complexity_check.py            # the gate: exit 1 on a new offender, one that grew, or one that shrank
    python tools/complexity_check.py --update   # write the shrinking into the baseline; never adds or raises an entry

ruff measures every function: C901 (cyclomatic complexity, mccabe) and PLR0915 (statements). A function over a limit
must be in tools/complexity_baseline.json at or under its recorded number. A new one over a limit fails; one that grew
fails; one that shrank or left the list also fails until `--update` writes it down, so the baseline only goes one way.
podcast_scraper gates flake8's max-complexity 25 with no list; the limits here are lower, and the code over them on
2026-12-03 is the list. Each run prints one COMPLEXITY line, and in CI the job summary gets it.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BASELINE = REPO / "tools" / "complexity_baseline.json"
LIMITS = {"C901": 15, "PLR0915": 50}
_SCORE = re.compile(r"\((\d+) > \d+\)")


def _ruff() -> str:
    here = Path(sys.executable).parent / "ruff"
    return str(here) if here.is_file() else (shutil.which("ruff") or "ruff")


def measure(root: Path, limits: dict[str, int]) -> dict[str, dict[str, int]]:
    """{"path::qualname": {rule: score}} for every function over a limit, under root (ruff's own config and excludes)."""
    r = subprocess.run(
        [
            _ruff(),
            "check",
            ".",
            "--select",
            ",".join(limits),
            "--config",
            f"lint.mccabe.max-complexity={limits['C901']}",
            "--config",
            f"lint.pylint.max-statements={limits['PLR0915']}",
            "--output-format",
            "json",
            "--exit-zero",
            "--no-cache",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if r.returncode != 0:
        sys.exit(f"ruff failed (exit {r.returncode}): {r.stderr.strip()}")
    names: dict[str, dict[int, str]] = {}
    out: dict[str, dict[str, int]] = {}
    for f in json.loads(r.stdout or "[]"):
        path = Path(f["filename"]).resolve().relative_to(root.resolve()).as_posix()
        if path not in names:
            names[path] = _functions(root / path)
        m = _SCORE.search(f["message"])
        if not m:
            sys.exit(f"cannot read a score from ruff's {f['code']} message: {f['message']!r}")
        key = f"{path}::{names[path].get(f['location']['row'], 'line ' + str(f['location']['row']))}"
        out.setdefault(key, {})[f["code"]] = int(m.group(1))
    return out


def _functions(path: Path) -> dict[int, str]:
    """Each function's def line -> its qualified name (Outer.method, f.<locals>.g); a name used twice gets #2, #3."""
    tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    found: dict[int, str] = {}
    seen: dict[str, int] = {}

    def walk(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                seen[name] = seen.get(name, 0) + 1
                found[child.lineno] = name if seen[name] == 1 else f"{name}#{seen[name]}"
                walk(child, name + ".<locals>.")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")
            else:
                walk(child, prefix)

    walk(tree, "")
    return found


def compare(now: dict[str, dict[str, int]], base: dict[str, dict[str, int]]) -> tuple[list[str], list[str]]:
    """(failures, shrunk): failures are new offenders and growth; shrunk is what --update would write down."""
    failures, shrunk = [], []
    for key in sorted(now):
        for rule, score in sorted(now[key].items()):
            was = base.get(key, {}).get(rule)
            if was is None:
                failures.append(f"NEW {rule} {key}: {score} (limit {LIMITS[rule]})")
            elif score > was:
                failures.append(f"GREW {rule} {key}: {was} -> {score}")
            elif score < was:
                shrunk.append(f"SHRANK {rule} {key}: {was} -> {score}")
    for key in sorted(base):
        for rule, was in sorted(base[key].items()):
            if rule not in now.get(key, {}):
                shrunk.append(f"UNDER THE LIMIT {rule} {key}: was {was}")
    return failures, shrunk


def _line(now: dict[str, dict[str, int]]) -> str:
    by = {rule: sorted(s[rule] for s in now.values() if rule in s) for rule in LIMITS}
    parts = [
        f"{rule} > {LIMITS[rule]}: {len(v)} functions, worst {v[-1] if v else 0}, excess {sum(x - LIMITS[rule] for x in v)}"
        for rule, v in by.items()
    ]
    return "COMPLEXITY: " + "; ".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--update", action="store_true", help="write what shrank into the baseline")
    ap.add_argument("--root", type=Path, default=REPO, help=argparse.SUPPRESS)
    ap.add_argument("--baseline", type=Path, default=BASELINE, help=argparse.SUPPRESS)
    ap.add_argument(
        "--init", action="store_true", help="write today's offenders as the baseline, once (none exists)"
    )
    args = ap.parse_args(argv)
    now = measure(args.root, LIMITS)
    if args.init:
        if args.baseline.exists():
            print(f"FAIL {args.baseline} exists: the baseline is written once, then only shrinks (--update)")
            return 1
        args.baseline.write_text(
            json.dumps({"limits": LIMITS, "functions": now}, indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(_line(now))
        print(f"baseline written: {len(now)} functions")
        return 0
    stored = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline.is_file() else {}
    if stored.get("limits", LIMITS) != LIMITS:
        print(f"FAIL the baseline was written for limits {stored.get('limits')}, the check uses {LIMITS}")
        return 1
    base = stored.get("functions", {})
    failures, shrunk = compare(now, base)
    line = _line(now)
    print(line)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"`{line}`\n")
    for f in failures:
        print("FAIL", f)
    if args.update:
        kept = {
            k: {r: min(now[k][r], v[r]) for r in sorted(v) if r in now.get(k, {})}
            for k, v in sorted(base.items())
        }
        kept = {k: v for k, v in kept.items() if v}
        args.baseline.write_text(
            json.dumps({"limits": LIMITS, "functions": kept}, indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"baseline written: {len(kept)} functions ({len(shrunk)} changes)")
        return 1 if failures else 0
    for s in shrunk:
        print("FAIL", s, "(run `make complexity-baseline` to keep it)")
    if failures:
        print(
            "Split the function, or make it simpler, under the limit; the baseline never takes a new entry."
        )
    print("COMPLEXITY CHECK:", "FAIL" if failures or shrunk else "PASS")
    return 1 if failures or shrunk else 0


if __name__ == "__main__":
    sys.exit(main())
