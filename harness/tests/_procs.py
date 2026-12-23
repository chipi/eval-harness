"""Another process's state, command line and memory, read with `ps`: on Linux and on macOS alike, where there is no
/proc. Kept apart from `_jobs._ended` so a test of that function does not answer itself.

    import _procs
    _procs.state(pid)       # "Z" for a zombie, "S", "R"... ; None when there is no such process
"""

from __future__ import annotations

import subprocess


def _ps(*args: str) -> str:
    return subprocess.run(["ps", *args], capture_output=True, text=True, check=False, encoding="utf-8").stdout


def state(pid: int) -> str | None:
    """The process's state letter (`Z` for a zombie), None when there is no such process."""
    out = _ps("-o", "stat=", "-p", str(pid)).strip()
    return out[0] if out else None


def ended(pid: int) -> bool:
    """Gone, or a zombie its parent has not reaped."""
    return state(pid) in (None, "Z")


def commands() -> list[tuple[int, str, str]]:
    """(pid, state letter, the whole command line) of every process: `-ww` so a long command line is not cut."""
    out = []
    for line in _ps("-axww", "-o", "pid=,stat=,command=").splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit():
            out.append((int(parts[0]), parts[1][0], parts[2]))
    return out


def rss_mb(pid: int) -> float:
    """The process's resident memory in MiB (ps reports KiB on both systems); 0 when there is no such process."""
    out = _ps("-o", "rss=", "-p", str(pid)).strip()
    return int(out) / 1024 if out.isdigit() else 0.0
