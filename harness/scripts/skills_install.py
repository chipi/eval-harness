#!/usr/bin/env python3
"""Copy the harness's agent skills into a project, for an agent harness to load.

    evh skills [--target DIR] [--force]

Each skill is a folder with a SKILL.md (the Agent Skills format: a name, a description that says
when to use it, the procedure). The default target is .claude/skills/ in the current directory;
any agent's skill directory works. A copy you changed is kept unless --force: re-running it after
an upgrade brings the unchanged ones up to date and names the ones it left alone.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import argparse
import hashlib
import shutil
import sys
from pathlib import Path
from typing import Any

from evaluation_harness import _store
from evaluation_harness._common import die, evh_prog

HERE = Path(__file__).resolve().parent
#: The skills are package data in an install (evaluation_harness/skills) and a sibling of
#: scripts/ in a checkout (harness/skills).
SKILLS = next(
    (p for p in (HERE / "skills", HERE.parent / "skills") if any(_store.glob(p, "*/SKILL.md"))), None
)
#: Where a copy records what it was copied from, so a later run can tell "unchanged" from "edited".
STAMP = ".evh-skill.sha256"


def _digest(folder: Path) -> str:
    """One hash over a skill's files (not the stamp), path by path."""
    h = hashlib.sha256()
    for f in sorted(p for p in _store.rglob(folder, "*") if _store.is_file(p) and p.name != STAMP):
        h.update(f.relative_to(folder).as_posix().encode() + b"\0" + _store.read_bytes(f) + b"\0")
    return h.hexdigest()


def _install_one(src: Path, dst: Path, force: bool) -> str:
    """Bring one skill's copy up to date: `wrote`, `updated`, `current`, or `kept` (edited, and no --force)."""
    new = _digest(src)
    state = "wrote"
    if _store.exists(dst):
        stamp = dst / STAMP
        was = _store.read_text(stamp, encoding="utf-8").strip() if _store.is_file(stamp) else ""
        if _digest(dst) == new:
            return "current"
        if _digest(dst) != was and not force:
            return "kept"  # edited after it was installed
        _store.rmtree(dst)
        state = "updated"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    _store.write_text(dst / STAMP, new + "\n", encoding="utf-8")
    return state


def _install(target: Path, force: bool) -> dict[str, Any]:
    """Install the skills into `target`; what `--json` answers: each skill, its folder and what was done with it."""
    if SKILLS is None:
        die("the skills are not in this installation", "missing-dependency")
    _store.mkdir(target, parents=True, exist_ok=True)
    skills = [
        {
            "name": src.name,
            "path": str(target / src.name),
            "state": _install_one(src, target / src.name, force),
        }
        for src in sorted(p.parent for p in _store.glob(SKILLS, "*/SKILL.md"))
    ]
    return {"target": str(target), "skills": skills}


def _say(f: dict[str, Any]) -> str:
    """What `evh skills` prints of the facts."""
    by_state = {
        state: [s["name"] for s in f["skills"] if s["state"] == state]
        for state in ("wrote", "updated", "current", "kept")
    }
    kept = by_state.pop("kept")
    out = [f"skills: {f['target']}"]
    out += [f"  {word:8} {', '.join(names)}" for word, names in by_state.items() if names]
    if kept:
        out.append(f"  kept     {', '.join(kept)}: changed since installed; --force replaces them")
    return "\n".join(out)


def main() -> int:
    """Install the skills; print what was written, updated and kept."""
    ap = argparse.ArgumentParser(prog=evh_prog(), description=__doc__.splitlines()[0])
    ap.add_argument("--target", type=Path, default=Path(".claude/skills"), help="default: .claude/skills")
    ap.add_argument("--force", action="store_true", help="overwrite copies you changed")
    ap.add_argument(
        "--json",
        action="store_true",
        help="the answer as one JSON object (the envelope every --json command gives)",
    )
    args = ap.parse_args()
    f = _install(args.target, args.force)
    if args.json:
        from evaluation_harness._console import dump_json  # noqa: PLC0415
        from evaluation_harness.ops.notes import envelope  # noqa: PLC0415

        print(dump_json(envelope("skills", f)))
    else:
        print(_say(f))
    return 0


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    sys.exit(main())
