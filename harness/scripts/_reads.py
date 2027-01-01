"""Which changed files a run read (RFC-044 H, ADR-0038).

`build.dirty` is what git says of the tree. `build.dirt_read` is the changed paths among the files the run read, and a
promotion refuses a dirty run only when it is not empty. What a run read is observed with a PEP 578 audit hook: every
`open`, `import` and `exec` of a file, and the program and arguments of every process started. The hook cannot be
removed, so it is installed once and records only while a command runs (`recording`); it does no I/O and resolves
nothing (a set add, a list append), and the paths are resolved once at the end (`settle`).

EVERY UNCERTAINTY FAILS CLOSED: when the hook could not be installed or raised, when git cannot name the tree's top, when
a resumed run's earlier reads were not recorded, `dirt_read` is left off and `dirt_unobserved` says why, and the run is
refused as a dirty run was before this field. A child process's own reads are not seen (an adapter declares them with
`READS`), and that is the one limit this does not close.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from evaluation_harness import _store

#: The events whose arguments name a process to start: what each carries is (argv, cwd) after the key's position.
_SPAWN = frozenset({"subprocess.Popen", "os.exec", "os.posix_spawn", "os.spawn", "os.system"})

_lock = threading.Lock()
_on = False
_depth = 0
_installed = False
_failed: str | None = None  # why nothing can be said; set once, for the life of the process
_lost: str | None = None  # an event the hook could not record in this recording
_opened: set[Any] = set()
_spawned: list[tuple[str, tuple]] = []
#: The project files already imported when a pass began, with their mtime then (`mark_loaded`): their code is loaded
#: once, so an edit after that is not the code the run ran.
_loaded: dict[str, int] = {}


def _hook(event: str, args: tuple) -> None:
    """Cheap by construction: a flag test, then a set add or a list append. An exception here would stop the program
    that raised the event, so none leaves it: it is remembered, and the run says it could not observe."""
    if not _on:
        return
    global _lost
    try:
        if event == "open":
            if not isinstance(args[0], int):
                _opened.add(args[0])
        elif event == "exec":
            _opened.add(args[0].co_filename)
        elif event == "import":
            if args[1]:
                _opened.add(args[1])
        elif event in _SPAWN:
            _spawned.append((event, args))
        elif event in ("sqlite3.connect", "ctypes.dlopen"):
            _opened.add(args[0])
    except Exception as exc:  # noqa: BLE001
        _lost = f"the audit hook failed on {event}: {type(exc).__name__}"


def _install() -> None:
    global _installed, _failed
    if _installed or _failed:
        return
    try:
        sys.addaudithook(_hook)
        _installed = True
    except Exception as exc:  # noqa: BLE001  # a hook already installed may refuse another
        _failed = f"the audit hook could not be installed: {type(exc).__name__}: {exc}"


@contextlib.contextmanager
def recording() -> Iterator[None]:
    """Reads are recorded while this is open. Nested and concurrent uses share one record, which only ever holds more
    than one of them read (a superset: it can refuse a promotion, never allow one)."""
    global _on, _depth, _lost
    with _lock:
        _install()
        if _depth == 0:
            _opened.clear()
            _spawned.clear()
            _loaded.clear()
            _lost = None
        _depth += 1
        _on = _installed
    try:
        yield
    finally:
        with _lock:
            _depth -= 1
            _on = _installed and _depth > 0


def launch_state(top: str | None, lines: list[str], at_ns: int) -> dict[str, Any]:
    """What `build_info` keeps private to the run in progress: the tree's top, the changed lines when the run started
    (none when it was clean), and the clock then, which a file read and touched since is compared with."""
    return {"top": top, "lines": lines, "at_ns": at_ns}


def mark_loaded() -> None:
    """Called when a pass begins: a project module already imported is loaded once, and is recorded with its mtime. An
    edit after that is not the code the run ran (ADR-0038): a file imported later is not marked, so an edit before its
    import counts."""
    if not _on:
        return
    for m in list(sys.modules.values()):
        with contextlib.suppress(Exception):
            f = getattr(m, "__file__", None)
            if f:
                real = os.path.realpath(f)
                _loaded.setdefault(real, _store.stat(Path(real)).st_mtime_ns)


def public(build: dict[str, Any]) -> dict[str, Any]:
    """The build as it is written: without the private `dirt` (the changed lines when the run started)."""
    return {k: v for k, v in build.items() if k != "dirt"}


def _paths_of(lines: list[str]) -> list[tuple[str, bool]]:
    """(path, escaped) of each changed line of `git status --porcelain`. A rename names both its paths. A path git
    quotes with escapes (a non-ASCII name) cannot be matched to what a program opened: it counts as read."""
    out: list[tuple[str, bool]] = []
    for line in lines:
        raw = line[3:].strip()
        for part in raw.split(" -> ") if "R" in line[:2] or "C" in line[:2] else [raw]:
            quoted = part.startswith('"') and part.endswith('"') and len(part) > 1
            part = part.strip('"')
            out.append((part, quoted and "\\" in part))
    return out


def _absolute(raw: Any, bases: tuple[str, ...]) -> list[str]:
    try:
        s = os.fsdecode(raw)
    except (TypeError, ValueError):
        return []
    if not s:
        return []
    if s.endswith(".pyc") and "__pycache__" in s:
        import importlib.util  # noqa: PLC0415

        try:
            s = importlib.util.source_from_cache(s)
        except (ValueError, NotImplementedError):
            pass
    return (
        [os.path.normpath(s)] if os.path.isabs(s) else [os.path.normpath(os.path.join(b, s)) for b in bases]
    )


def _tokens(event: str, args: tuple) -> tuple[list[str], str | None]:
    """The arguments of a started process that can name a path, and the directory it started in."""
    cwd: str | None = None
    if event == "subprocess.Popen":  # executable, args, cwd, env
        argv, cwd = [args[0], *(args[1] if isinstance(args[1], (list, tuple)) else [args[1]])], args[2]
    elif event == "os.system":
        argv = [args[0]]
    elif event == "os.spawn":  # mode, path, args, env
        argv = [args[1], *args[2]]
    else:  # os.exec, os.posix_spawn: path, argv, env
        argv = [args[0], *args[1]]
    out: list[str] = []
    for a in argv:
        try:
            s = os.fsdecode(a)
        except (TypeError, ValueError):
            continue
        out.append(s)
        if "=" in s:
            out.append(s.split("=", 1)[1])
        if any(c.isspace() for c in s):
            try:
                out.extend(shlex.split(s))
            except ValueError:
                out.extend(s.split())
    for i, a in enumerate(out[:-1]):
        if a == "-m":  # python -m pkg.mod: its file
            mod = out[i + 1].replace(".", "/")
            out += [mod + ".py", mod + "/__init__.py", mod + "/__main__.py"]
    return [t for t in out if t], (os.fsdecode(cwd) if cwd else None)


def _read_paths(top: str, root: str) -> tuple[set[str], set[str]]:
    """(the files read, the paths a started process was given), absolute and inside `top`; resolved here and not in the
    hook. A relative path is tried against the current directory and the project's, both: the union only adds."""
    top_real = os.path.realpath(top)
    tops = tuple({top, top_real})
    here = os.getcwd()
    bases = (here, root)
    mods = []
    for m in list(
        sys.modules.values()
    ):  # imported before recording began (or cached): an editable harness is read
        with contextlib.suppress(Exception):
            if getattr(m, "__file__", None):
                mods.append(m.__file__)
    skip = tuple({sys.prefix, sys.base_prefix, sys.exec_prefix})

    def inside(p: str) -> bool:
        return any(p == t or p.startswith(t + os.sep) for t in tops)

    def keep(found: set[str], p: str) -> None:
        if inside(p):
            found.update((p, os.path.realpath(p)))
        elif not p.startswith(skip) and inside(real := os.path.realpath(p)):  # a link from outside
            found.update((p, real))

    files: set[str] = set()
    for raw in [*_opened.copy(), *mods]:
        for p in _absolute(raw, bases):
            keep(files, p)
    # An argument that is the project itself (`.`, its path) names no file: left in, it would put every changed file read.
    # A subdirectory still counts for what is under it.
    whole = {os.path.normpath(x) for x in (*tops, root, os.path.realpath(root))}
    given: set[str] = set()
    for event, args in list(_spawned):
        toks, cwd = _tokens(event, args)
        for t in toks:
            for p in _absolute(t, (cwd, *bases) if cwd else bases):
                if p not in whole and os.path.realpath(p) not in whole:
                    keep(given, p)
    return files, given


def _git_rc(top: str, *args: str) -> int:
    """git's exit status in `top`; 128 when it could not be run, so that the caller fails closed."""
    try:
        return subprocess.run(  # nosec B603 B607
            ["git", "-C", top, *args], capture_output=True, timeout=10, stdin=subprocess.DEVNULL
        ).returncode
    except (OSError, subprocess.SubprocessError):
        return 128


def _touched(top: str, root: str, at_ns: int, data_dir: str) -> list[str]:
    """The files the run read whose mtime is at or after the run's start, as paths from the tree's top: edited while it
    ran, and perhaps put back (git's status then says nothing, the mtime does). A file git ignores is not code; one
    under the data folder counts only when git tracks it (the run writes and reads its own outputs there). A module
    already imported when the pass began is exempt (`mark_loaded`). Failing to ask git keeps the file."""
    files, _ = _read_paths(top, root)
    top_real = os.path.realpath(top)
    data_real = os.path.realpath(data_dir)
    out: set[str] = set()
    for p in {os.path.realpath(f) for f in files}:
        if not p.startswith(top_real + os.sep):
            continue
        try:
            if not _store.is_file(Path(p)) or _store.stat(Path(p)).st_mtime_ns < at_ns:
                continue
        except OSError:
            continue  # gone: git's status says so when the file is tracked
        if p in _loaded and _loaded[p] < at_ns:
            continue
        rel = os.path.relpath(p, top_real).replace(os.sep, "/")
        if p.startswith(data_real + os.sep):
            keep = _git_rc(top, "ls-files", "--error-unmatch", "--", rel) != 1
        else:
            keep = _git_rc(top, "check-ignore", "-q", "--", rel) != 0
        if keep:
            out.add(rel)
    return sorted(out)


def _midrun(lines: list[str], start: list[str], top: str, at_ns: int) -> list[str]:
    """The lines that appeared since the run started, less those of a module already loaded then (old code ran)."""
    top_real = os.path.realpath(top)
    out = []
    for line in lines:
        if line in start:
            continue
        loaded = False
        for path, escaped in _paths_of([line]):
            real = os.path.realpath(os.path.join(top_real, path))
            loaded = not escaped and real in _loaded and _loaded[real] < at_ns
        if not loaded:
            out.append(line)
    return out


def _read_of(lines: list[str], top: str, root: str, declared: list[str]) -> list[str]:
    """The changed paths of `lines` that were read, or are under a path a child process was given or declares."""
    files, given = _read_paths(top, root)
    for rel in declared:
        for p in _absolute(rel, (root,)):
            given.update((p, os.path.realpath(p)))
    tops = {top, os.path.realpath(top)}
    read: list[str] = []
    for path, escaped in _paths_of(lines):
        if escaped:
            read.append(path)
            continue
        absolute = {os.path.normpath(os.path.join(t, path)) for t in tops}
        absolute |= {os.path.realpath(a) for a in absolute}
        if path.endswith("/"):  # an untracked directory, named whole: any file read under it
            hit = any(f.startswith(a + os.sep) for a in absolute for f in files | given)
        else:
            hit = bool(absolute & files) or any(
                a.startswith(g + os.sep) or a == g for a in absolute for g in given
            )
        if hit:
            read.append(path)
    return read


def settle(
    build: dict[str, Any],
    *,
    prior: dict[str, Any] | None = None,
    resumed: bool = False,
    adapter_path: Path | None = None,
) -> dict[str, Any]:
    """The build a finished (or stopped) run records: `dirt_count` and `dirt_read` when its tree was dirty, which is the
    changed paths it read, with those of the run it resumes (`prior`, its build) added. `dirt_unobserved` and no
    `dirt_read` when that cannot be said.

    A tree that was clean when the run started is looked at again here (ADR-0038): a file the run read that changed
    since, or was touched and put back, makes the run dirty with that path in `dirt_read`."""
    out = public(build)
    watched = build.get("dirty") is False and isinstance(build.get("dirt"), dict)
    if build.get("dirty") is not True and not watched:
        if resumed and (prior or {}).get("dirty") is True:
            # The edit was committed between the stop and the resume: the tree is clean now, the run still is not.
            carried = (prior or {}).get("dirt_read")
            out["dirty"] = True
            if isinstance(carried, list):
                out["dirt_read"] = sorted(carried)
                out["dirt_count"] = (prior or {}).get("dirt_count") or len(carried)
            else:
                out["dirt_unobserved"] = "the run it resumed did not record what it read"
        return out
    carried_dirty = resumed and (prior or {}).get("dirty") is True
    launch = build.get("dirt") or {}
    start = list(launch.get("lines") or [])
    top = launch.get("top")
    at_ns = int(launch.get("at_ns") or 0)
    why = _why_not(build, prior, resumed)
    now: tuple[list, str | None] | None = None
    data_dir = ""
    try:
        from evaluation_harness._common import _paths, project_root  # noqa: PLC0415
        from evaluation_harness._fingerprint import tree_dirt_detail  # noqa: PLC0415

        data_dir = str(_paths()["DATA"])
        now = tree_dirt_detail(project_root(), _paths()["DATA"])
    except Exception as exc:  # noqa: BLE001
        why = why or f"the tree could not be read at the end of the run: {type(exc).__name__}"
    if now is None and why is None:
        why = "git could not say, at the end of the run, what had changed"
    read: list[str] = []
    lines = start
    if why is None and now is not None:
        try:
            lines = list(dict.fromkeys([*start, *_midrun(now[0], start, str(top), at_ns)]))
            touched = _touched(str(top), str(project_root()), at_ns, data_dir) if at_ns else []
            read = sorted(
                {
                    *_read_of(lines, str(top), str(project_root()), declared_reads(adapter_path)),
                    *touched,
                }
            )
            lines = list(dict.fromkeys([*lines, *(f" M {t}" for t in touched)]))
        except Exception as exc:  # noqa: BLE001
            why = f"the reads could not be matched to the changed files: {type(exc).__name__}"
    if watched and not start and not carried_dirty:
        # Clean when it began: it stays clean unless a file it read changed, or it cannot be said whether one did.
        if why is None and not read:
            return out
        if why is not None and now is not None and not now[0]:
            return out
    out["dirty"] = True
    out["dirt_count"] = max(
        len(start), len(lines), ((prior or {}).get("dirt_count") or 0) if carried_dirty else 0
    )
    if why is None:
        carried = list((prior or {}).get("dirt_read") or []) if resumed else []
        out["dirt_read"] = sorted({*read, *carried})
    else:
        out.pop("dirt_read", None)
        out["dirt_unobserved"] = why
    return out


def _why_not(build: dict[str, Any], prior: dict[str, Any] | None, resumed: bool) -> str | None:
    if _failed:
        return _failed
    if not _on:
        return "no recording was open when the run finished"
    if _lost:
        return _lost
    top = (build.get("dirt") or {}).get("top")
    if not top or build.get("dirt") is None:
        return "git could not name the project's top-level folder"
    if (
        resumed
        and (prior or {}).get("dirty") is not False
        and not isinstance((prior or {}).get("dirt_read"), list)
    ):
        return "the run it resumed did not record what it read"
    return None


def settle_derived(build: dict[str, Any] | None) -> dict[str, Any] | None:
    """A re-score's build: its parent's, with what this process read (its scorer and what it imports) added. A parent
    that recorded no `dirt_read` stays without one. What the process read is one record for the whole command, and a
    module any run's adapter imported stays imported: one run of several re-scored together carries a superset, the
    changed files all of them read (it can refuse a promotion, never allow one)."""
    if not isinstance(build, dict) or build.get("dirty") is not True or "dirt_read" not in build:
        return build
    out = dict(build)
    why = _failed or (None if _on else "no recording was open when the re-score was made") or _lost
    try:
        from evaluation_harness._common import _paths, project_root  # noqa: PLC0415
        from evaluation_harness._fingerprint import tree_dirt_detail  # noqa: PLC0415

        now = tree_dirt_detail(project_root(), _paths()["DATA"]) if why is None else None
        if why is None and (now is None or not now[1]):
            why = "git could not name the project's top-level folder"
        if why is None and now is not None:
            read = _read_of(now[0], str(now[1]), str(project_root()), [])
            out["dirt_read"] = sorted({*out["dirt_read"], *read})
    except Exception as exc:  # noqa: BLE001
        why = f"the reads could not be matched to the changed files: {type(exc).__name__}"
    if why is not None:
        out.pop("dirt_read", None)
        out["dirt_unobserved"] = why
    return out


def allows(build: dict[str, Any]) -> bool:
    """Whether a dirty run may be promoted without `--allow-dirty`: it records what it read, and read no changed file."""
    read = build.get("dirt_read")
    return isinstance(read, list) and not read and "dirt_unobserved" not in build


def says(build: dict[str, Any]) -> str:
    """What a page or answer says of a dirty run, beyond that it is: which files, or that nothing can be said. A public
    server says how many files it read, never which (a project's file names are its own)."""
    from evaluation_harness import _visibility  # noqa: PLC0415

    read = build.get("dirt_read")
    if not isinstance(read, list):
        why = build.get("dirt_unobserved")
        return "dirty: what it read was not recorded" + (f" ({why})" if why else " (a run made before 0.9.0)")
    if read and _visibility.public():
        return f"dirty: it read {len(read)} changed file{'s' if len(read) != 1 else ''}"
    if read:
        return "dirty: it read " + ", ".join(read)
    n = build.get("dirt_count")
    if isinstance(n, int) and n > 0:
        return f"dirty: {n} file{'s' if n != 1 else ''} it did not read"
    return "dirty: files it did not read"


def dirt_fields(build: dict[str, Any]) -> dict[str, Any]:
    """What an answer about a dirty build adds (RFC-044 H, ADR-0038): `dirt_read` the paths (null: not recorded) and `dirt`
    the sentence; a public server's answer names no path (a project's file names are its own): `dirt_read_count` and the
    sentence of the count. Nothing for a build that was not dirty."""
    from evaluation_harness import _visibility  # noqa: PLC0415

    if build.get("dirty") is not True:
        return {}
    read = build.get("dirt_read")
    if _visibility.public():
        return {"dirt_read_count": len(read) if isinstance(read, list) else None, "dirt": says(build)}
    return {"dirt_read": read if isinstance(read, list) else None, "dirt": says(build)}


def declared_reads(adapter_path: Path | None) -> list[str]:
    """What the adapter declares its child processes read: `READS = [...]`, paths from the project's root."""
    if adapter_path is None:
        return []
    from evaluation_harness._adapter import _module_or_none  # noqa: PLC0415

    declared = getattr(_module_or_none(adapter_path), "READS", None)
    if declared is None:
        return []
    if isinstance(declared, str):
        return [declared]
    if not isinstance(declared, (list, tuple)) or not all(isinstance(x, str) for x in declared):
        raise ValueError("READS is not a list of paths")
    return list(declared)
