"""Everything under a project's data/, read and written only here (RFC-025): files, or one SQLite database.

The project's store is `store: files` or `store: sqlite` in its config.yaml, or EVAL_STORE (which wins); a project that names none is refused. Every function
takes a path. In the files store, and for any path outside data/ in either store, it is the filesystem, as pathlib
would do it. In the sqlite store a path under data/ is a row of `data/project.sqlite`, addressed by its path relative
to data/: directories are the paths' prefixes, so a directory exists while it holds a file, and removing one removes
everything under it, a run's outputs and rows included (they are in the same database, `_outputs`).

A project is either files or the database, never both: in the sqlite store nothing under data/ is read from or
written to the disk but the database itself.
"""

from __future__ import annotations

import fnmatch
import functools
import hashlib
import io
import os
import re
import shutil
import sqlite3
import threading
import time
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from evaluation_harness import _common

DB = "project.sqlite"
SCHEMA_VERSION = "1"
#: A score set's key, `runs/<run>/scores/<key>`: group 1 is its run's. Call facts are held per run (`_outputs`), so a
#: score set anywhere else has none, and deleting the last score set of a run deletes them.
SCORE_SET = re.compile(r"(runs/[^/]+)/scores/[^/]+")
#: One lock for the one connection: a server answers requests on several threads at once, and a sqlite3
#: connection used by two threads at once can crash the process (catalog-serve died that way, 2026-11-06).
#: `_outputs` takes the same lock for its tables in the same database.
_LOCK = threading.RLock()


def _locked(fn: Any) -> Any:
    """`fn` with the connection's lock held for the whole call (reentrant: a locked function may call another)."""

    @functools.wraps(fn)
    def run(*args: Any, **kwargs: Any) -> Any:
        with _LOCK:
            return fn(*args, **kwargs)

    return run


#: Counts the writes made through this module to what a kept view can have read (`_read_by_views`), in either store:
#: what a view cache (model/view_cache) compares to know that this process changed the data. A file made, changed or
#: removed elsewhere on disk (an exported page, a file under .build/) is not counted. The sqlite store's own change counter does not move for the writing process's
#: connection, and a write the files store's stat fingerprint has not been asked about yet is not seen either. Bumped
#: after the write, not before it: a reader that looks between the two must not keep what it read as the new state. A
#: bare `+= 1`: two threads racing lose a count, never the change (the number still differs from what a reader saw).
_WRITES = [0]


def generation() -> int:
    """How many writes this process has made through the store."""
    return _WRITES[0]


def wrote(path: Any = None) -> None:
    """A write was made (what the functions below call; `_outputs` for its tables in the same database). With `path`,
    a file or folder on disk: counted only where a kept view can have read it (`_read_by_views`)."""
    if path is None or _read_by_views(path):
        _WRITES[0] += 1


_CONN: dict[str, sqlite3.Connection] = {}
#: [(the `_common.DATA` object a connection was found for, its key in `_CONN`)]: asked for on every read, so the database's
#: path is resolved once per project, not once per call (`Path.resolve` was 0.33 s of a 2.4 s view: 7,258 calls). One
#: tuple in one slot, so a reader on another thread sees a whole pair; the connection itself is still `_CONN`'s. The one connection per process (below) is kept:
#: it is what makes `PRAGMA data_version` mean "another process committed" (a connection per thread would also see its
#: own process's other threads) and what `_LOCK` serialises.
_CUR: list[Any] = [None]


def sqlite() -> bool:
    """Whether the project's store is the database."""
    return _common.store() == "sqlite"


def db_path() -> Path:
    """The project's database."""
    return _common.DATA / DB


def readonly() -> bool:
    """Whether the project's database is read-only: `EVAL_STORE_READONLY=1`, or the folder it is in is not writable
    (a release on the deployment's read-only mount). Such a database is opened immutable: no lock file, no journal,
    nothing set up, and a write is refused. Decided when the database is opened; `close()` and open again after the
    folder's mode changes."""
    if os.environ.get("EVAL_STORE_READONLY", "").strip() == "1":
        return True
    folder = db_path().parent
    return folder.is_dir() and not os.access(folder, os.W_OK)


def require_writable() -> None:
    """Refuse a write to a database that is read-only (a release is never written in place)."""
    if readonly():
        _common.die(
            f"{db_path()} is read-only (EVAL_STORE_READONLY=1, or its folder is not writable: a release is never"
            " written in place); nothing was changed",
            "not-allowed",
        )


def _open_readonly(path: Path) -> sqlite3.Connection:
    """The database as a file nothing writes: SQLite's `immutable` mode takes no lock and reads no `-wal`, so a
    database that is mid-write elsewhere would be read stale; a release is never that."""
    uri = f"file:{urllib.parse.quote(str(path))}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, timeout=60, isolation_level=None, check_same_thread=False)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'files'").fetchone():
            raise sqlite3.DatabaseError("no files table")
    except sqlite3.DatabaseError:
        conn.close()
        _common.die(f"{path} is not a project's database (it has no files table)", "invalid-file")
    return conn


def connect(create: bool = True) -> sqlite3.Connection | None:
    """The project's database, opened once per process (write-ahead logged, every commit synced); None when it does
    not exist and `create` is False. Its tables: `files` (everything under data/ that is not per item) and, from
    `_outputs`, `outputs`, `rows_partial` and the score sets' tables. A read-only database (`readonly`) is opened as it is, and `create` (a write) is
    refused."""
    if create:
        require_writable()
    data = _common.DATA
    cur = _CUR[0]
    if cur is not None and cur[0] is data and (conn := _CONN.get(cur[1])) is not None:
        return conn
    path = db_path()
    key = str(path.resolve())
    with _LOCK:
        conn = _CONN.get(key)
        if conn is not None:
            _CUR[0] = (data, key)
            return conn
        if not create and not path.is_file():
            return None
        if readonly():
            conn = _open_readonly(path)
            _CONN[key] = conn
            _CUR[0] = (data, key)
            return conn
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=60, isolation_level=None, check_same_thread=False)
        # One process at a time sets the database up: SQLite answers "database is locked" at once, without waiting
        # out the timeout, to a journal-mode change another connection races, and eight processes opening a new
        # project's database together crashed (2026-11-11). The lock file is the database's own (its name starts with
        # the database's, as its -wal does), never project data.
        import fcntl  # noqa: PLC0415

        with open(path.with_name(f"{DB}-setup-lock"), "a", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=FULL")
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, data BLOB NOT NULL, sha256 TEXT NOT NULL,"
                    " mtime_ns INTEGER NOT NULL)"
                )
                conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
                conn.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
        _CONN[key] = conn
        _CUR[0] = (data, key)
        return conn


def close() -> None:
    """Every open database closed (a test that changes project, a migration done)."""
    with _LOCK:
        _CUR[0] = None
        for conn in _CONN.values():
            conn.close()
        _CONN.clear()
        wrote()


def _pathlike(x: Any) -> bool:
    """A path (str or os.PathLike): what this module stores. Anything else (a zip member, a package resource, an
    HTTP response) keeps its own methods, which every function here passes the call through to."""
    return isinstance(x, (str, os.PathLike))


_DATA_ABS: list[Any] = [None, ""]


def _data_abs() -> str:
    """data/'s absolute path, kept while `_common.DATA` is the same object (a test that moves the project replaces it)."""
    if _DATA_ABS[0] is not _common.DATA:
        _DATA_ABS[:] = [_common.DATA, os.path.abspath(_common.DATA)]
        _real_dir.cache_clear()  # another project: a folder's resolved path is not kept from the last
        _ignores_case.cache_clear()
    return str(_DATA_ABS[1])


@functools.lru_cache(maxsize=64)
def _ignores_case(folder: str) -> bool:
    """Whether the volume this folder is on takes two spellings that differ only in letter case for one file."""
    other = folder.swapcase()
    try:
        return other != folder and os.path.samefile(folder, other)
    except OSError:
        return False


@functools.lru_cache(maxsize=4096)
def _real_dir(d: str) -> str:
    """A folder's path with its symbolic links resolved: asked for each path outside data/ by its spelling, so a
    folder's few stat calls are made once."""
    return os.path.realpath(d)


def _read_by_views(path: Any) -> bool:
    """Whether a file or a folder made on disk is one a kept view can have read: data/ or the goals folder and what is under them, or the
    project's config.yaml or .gitignore (what `model/view_cache` fingerprints). A file elsewhere (a page a catalog
    build exports, a file under .build/) is not the project's data: counted as a write, each exported page dropped
    every kept view, and a build read every system's file again for each of its arm pages."""
    absolute = os.path.abspath(path)
    real = os.path.join(_real_dir(os.path.dirname(absolute)), os.path.basename(absolute))
    roots = [_data_abs()]
    goals = getattr(_common, "GOALS", None)
    if goals is not None:
        roots += [os.path.abspath(goals), _real_dir(os.path.abspath(goals))]
    project = getattr(_common, "ROOT", None)
    # On a volume that takes DATA/ and data/ for one folder (macOS's default), a write spelled the other way is a
    # write to the data all the same: not counted, a kept view answered from before it.
    same = str.casefold if _ignores_case(_real_dir(os.path.abspath(project or roots[0]))) else str
    absolute, real = same(absolute), same(real)
    for root in map(same, roots):
        prefix = root if root.endswith(os.sep) else root + os.sep
        if root in (absolute, real) or absolute.startswith(prefix) or real.startswith(prefix):
            return True
    return (
        project is not None
        and os.path.basename(real) in ("config.yaml", ".gitignore")
        and os.path.dirname(real) == same(_real_dir(os.path.abspath(project)))
    )


def rel(path: Any) -> str | None:
    """A path's key in the database (its place under data/, `/`-separated) when the store is the database and the
    path is under data/; None for a path the filesystem keeps. Strings, not pathlib: a Path built for each of the
    12,583 calls of one view was 1.1 s of its 2.4 s. (Keeping the answers per path was tried and measured: no
    faster, the 4 µs left are the store setting's and the data root's lookups.)"""
    if not _pathlike(path):
        return None
    absolute = os.path.abspath(path)
    base = _data_abs()
    prefix = base if base.endswith(os.sep) else base + os.sep
    # The store is asked only for a path under data/: a project that names none refuses there, and a path outside it
    # (a package file, a target folder) is read the same in either, in a directory that is no project too.
    if not absolute.startswith(prefix):
        # data/ is resolved (project_root); a path through a symbolic link to it (macOS's /var is /private/var) is
        # resolved too, only when the quick test misses, and before the store is asked
        absolute = os.path.join(_real_dir(os.path.dirname(absolute)), os.path.basename(absolute))
        if not absolute.startswith(prefix):
            return None
    if not sqlite():
        return None
    key = absolute[len(prefix) :]
    if os.sep != "/":
        key = key.replace(os.sep, "/")
    if key == DB or key.startswith(DB + "-"):
        return None
    return key


#: The keys under a directory: every key that starts with `<dir>/` sorts in [`<dir>/`, `<dir>0`), since `0` follows
#: `/`, so each query below takes that range on its primary key, a SEARCH of the index; the LIKE pattern it replaces
#: scanned the whole table (11.6 ms for one glob against 0.045 ms on disk, architecture review 2026-11-06).
def _under(key: str) -> tuple[str, str]:
    return key + "/", key + "0"


def _disk(path: Any) -> Path:
    """A path the filesystem keeps, as the OS should find it. In the database's store a folder under data/ is only a
    key, not on disk, so a path that climbs out through one (a system's `adapter: ../../bonus_adapter.py`, from
    data/systems/) is normalised first instead of walked, which failed (the store matrix, 2026-11-08). On disk, as
    given."""
    p = Path(path)
    return Path(os.path.abspath(p)) if ".." in p.parts and sqlite() else p


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────
@_locked
def _get(key: str) -> bytes | None:
    conn = connect(create=False)
    if conn is None:
        return None
    got = conn.execute("SELECT data FROM files WHERE path = ?", (key,)).fetchone()
    return bytes(got[0]) if got else None


def _missing(path: Any) -> FileNotFoundError:
    return FileNotFoundError(2, "No such file or directory (in the project's database)", str(path))


def read_bytes(path: Any) -> bytes:
    """The file's bytes."""
    if not _pathlike(path):
        return path.read_bytes()
    key = rel(path)
    if key is None:
        return _disk(path).read_bytes()
    got = _get(key)
    if got is None:
        raise _missing(path)
    return got


def read_text(path: Any, encoding: str = "utf-8", errors: str | None = None) -> str:
    """The file's text."""
    if not _pathlike(path):
        return path.read_text(encoding=encoding, errors=errors)
    key = rel(path)
    if key is None:
        return _disk(path).read_text(encoding=encoding, errors=errors)
    return read_bytes(path).decode(encoding, errors or "strict")


@_locked
def is_file(path: Any) -> bool:
    """Whether the path is a file."""
    if not _pathlike(path):
        return path.is_file()
    key = rel(path)
    if key is None:
        return _disk(path).is_file()
    conn = connect(create=False)
    return bool(conn and conn.execute("SELECT 1 FROM files WHERE path = ?", (key,)).fetchone())


@_locked
def is_dir(path: Any) -> bool:
    """Whether the path is a directory (in the database: a prefix some file has; data/ itself always is)."""
    if not _pathlike(path):
        return path.is_dir()
    key = rel(path)
    if key is None:
        p = _disk(path)
        return p.is_dir() or (_is_data_root(p) and sqlite())
    conn = connect(create=False)
    return bool(
        conn
        and conn.execute("SELECT 1 FROM files WHERE path >= ? AND path < ? LIMIT 1", _under(key)).fetchone()
    )


def fingerprint(top: Any, newest: bool = False) -> tuple[int, int, int]:
    """(a count, a checksum, the newest modification time in ns) that changes when anything under `top` changes, without
    opening a file: a server that asks before every request learns that the data moved under it (catalog-serve).
    The files store: every entry's path, modification time and size under `top`, stat only, so a file added, removed,
    changed or moved in with an old modification time all change the checksum (~14,500 entries, ~25 ms). The sqlite
    store's data/: the database's own change counter (`PRAGMA data_version`, which moves when another connection
    commits, and not for a reader, a checkpoint or this process's own writes on its one connection), and the newest
    row's time when `newest` asks for it (a scan of the table, for the start of a server)."""
    top = Path(top)
    if _is_data_root(top) and sqlite():
        with _LOCK:
            conn = connect(create=False)
            if conn is None:
                return 0, 0, 0
            version = conn.execute("PRAGMA data_version").fetchone()[0]
            latest = conn.execute("SELECT max(mtime_ns) FROM files").fetchone()[0] if newest else 0
        return 0, version, latest or 0
    n = acc = latest = 0
    stack = [str(top)]
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for entry in it:
                try:
                    st = entry.stat(follow_symlinks=False)
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:  # gone since it was listed
                    continue
                n += 1
                acc = (acc + hash((entry.path, st.st_mtime_ns, st.st_size))) & ((1 << 63) - 1)
                latest = max(latest, st.st_mtime_ns)
                if is_dir:
                    stack.append(entry.path)
    return n, acc, latest


def _is_data_root(p: Path) -> bool:
    a, d = os.path.abspath(p), os.path.abspath(_common.DATA)
    return a == d or os.path.realpath(a) == os.path.realpath(d)  # through a symbolic link, as rel() takes one


def exists(path: Any) -> bool:
    """Whether the path is a file or a directory."""
    if not _pathlike(path):
        return path.exists()
    return is_file(path) or is_dir(path)


@dataclass(frozen=True)
class Stat:
    """What callers read of a stat: when it last changed and how big it is."""

    st_mtime: float
    st_mtime_ns: int
    st_size: int


@_locked
def stat(path: Any) -> Any:
    """os.stat for the filesystem; size and modification time for a file in the database."""
    if not _pathlike(path):
        return path.stat()
    key = rel(path)
    if key is None:
        return _disk(path).stat()
    conn = connect(create=False)
    got = (
        conn.execute("SELECT length(data), mtime_ns FROM files WHERE path = ?", (key,)).fetchone()
        if conn
        else None
    )
    if got is None:
        if is_dir(path):
            return Stat(0.0, 0, 0)
        raise _missing(path)
    return Stat(got[1] / 1e9, int(got[1]), int(got[0]))


@_locked
def _keys_under(key: str) -> list[str]:
    conn = connect(create=False)
    if conn is None:
        return []
    if key in ("", "."):
        return [r[0] for r in conn.execute("SELECT path FROM files ORDER BY path")]
    return [
        r[0]
        for r in conn.execute(
            "SELECT path FROM files WHERE path >= ? AND path < ? ORDER BY path", _under(key)
        )
    ]


def _root_key(path: Any) -> str | None:
    """The key of a directory path (data/ itself is the empty key) in the sqlite store; None for the filesystem."""
    if _is_data_root(Path(path)) and sqlite():
        return ""
    return rel(path)


def iterdir(path: Any) -> Iterator[Path]:
    """The directory's entries."""
    if not _pathlike(path):
        yield from path.iterdir()
        return
    key = _root_key(path)
    if key is None:
        yield from Path(path).iterdir()
        return
    base = Path(path)
    cut = len(key) + 1 if key else 0
    seen: set[str] = set()
    for k in _keys_under(key):
        name = k[cut:].split("/", 1)[0]
        if name not in seen:
            seen.add(name)
            yield base / name


def _match(paths: list[str], pattern: str) -> list[str]:
    """The relative paths `pattern` matches, as Path.glob would (`*` within one part, `**` across parts), with every
    directory the files imply."""
    parts = pattern.split("/")
    cands: set[str] = set()
    for k in paths:
        segs = k.split("/")
        for i in range(1, len(segs) + 1):
            cands.add("/".join(segs[:i]))
    out = []
    for c in cands:
        if _glob_ok(c.split("/"), parts):
            out.append(c)
    return sorted(out)


def _glob_ok(segs: list[str], parts: list[str]) -> bool:
    if not parts:
        return not segs
    if parts[0] == "**":
        return any(_glob_ok(segs[i:], parts[1:]) for i in range(len(segs) + 1))
    return bool(segs) and fnmatch.fnmatchcase(segs[0], parts[0]) and _glob_ok(segs[1:], parts[1:])


def glob(path: Any, pattern: str) -> Iterator[Path]:
    """Path.glob."""
    if not _pathlike(path):
        yield from path.glob(pattern)
        return
    key = _root_key(path)
    if key is None:
        yield from Path(path).glob(pattern)
        return
    cut = len(key) + 1 if key else 0
    for m in _match([k[cut:] for k in _keys_under(key)], pattern):
        yield Path(path) / m


def rglob(path: Any, pattern: str) -> Iterator[Path]:
    """Path.rglob."""
    if not _pathlike(path):
        yield from path.rglob(pattern)
        return
    yield from glob(path, "**/" + pattern)


# ── writing ──────────────────────────────────────────────────────────────────────────────────────────────────────
@_locked
def _put(key: str, data: bytes, mtime_ns: int | None = None) -> None:
    conn = connect()
    assert conn is not None
    conn.execute(
        "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)",
        (key, sqlite3.Binary(data), hashlib.sha256(data).hexdigest(), mtime_ns or time.time_ns()),
    )
    wrote()


def create_new(path: Any, data: bytes) -> bool:
    """Write `path` only if nothing is there yet; False when it exists (another writer got there first). A record
    written once (a baseline version, RFC-027) is created this way, so two writers never overwrite each other: on
    disk an exclusive create (O_EXCL), in the database a plain INSERT that the primary key refuses."""
    key = rel(path)
    if key is None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            return False
        with os.fdopen(fd, "wb") as fh:
            fh.write(bytes(data))
        wrote(path)
        return True
    with _LOCK:
        conn = connect()
        assert conn is not None
        try:
            conn.execute(
                "INSERT INTO files VALUES (?, ?, ?, ?)",
                (key, sqlite3.Binary(bytes(data)), hashlib.sha256(bytes(data)).hexdigest(), time.time_ns()),
            )
        except sqlite3.IntegrityError:
            return False
    wrote()
    return True


def _replace(path: Path, data: bytes) -> None:
    """A file on disk written whole (RFC-026 step 1): into a new file beside it, then renamed over it, so a reader
    (a job's, the server's) sees the old file or the new one, never a half. The new file is made with the mode a
    plain write would give (0666 less the umask), not mkstemp's 0600; no fsync: this is about what a reader sees,
    not about surviving a power cut, and the path writes thousands of item files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for n in range(100):
        tmp = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.{n}.tmp"
        try:
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            break
        except FileExistsError:
            continue
    else:  # pragma: no cover - 100 leftovers of this very process and thread
        raise FileExistsError(f"no free temporary name beside {path}")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_bytes(path: Any, data: bytes, mtime_ns: int | None = None) -> None:
    """The file written whole: renamed into place on disk, one committed statement in the database (atomic either
    way: a reader sees the old file or the new one); `mtime_ns` keeps a moved file's time (data-migrate), else it is
    now."""
    if not _pathlike(path):
        path.write_bytes(data)
        return
    key = rel(path)
    if key is None:
        _replace(Path(path), bytes(data))
        if mtime_ns:
            os.utime(path, ns=(mtime_ns, mtime_ns))
        wrote(path)
        return
    with _LOCK:
        _put(key, bytes(data), mtime_ns)


def write_text(path: Any, text: str, encoding: str = "utf-8", newline: str | None = None) -> None:
    """The file written whole; `newline` as Path.write_text takes it (None or "\n" keeps "\n" on POSIX)."""
    if not _pathlike(path):
        path.write_text(text, encoding=encoding, newline=newline)
        return
    if newline not in (None, "", "\n"):
        text = text.replace("\n", newline)
    write_bytes(path, text.encode(encoding))


def mkdir(path: Any, parents: bool = False, exist_ok: bool = False) -> None:
    """Path.mkdir; nothing in the database, where a directory is the files it holds."""
    if not _pathlike(path):
        path.mkdir(parents=parents, exist_ok=exist_ok)
        return
    if rel(path) is None and not (_is_data_root(Path(path)) and sqlite()):
        Path(path).mkdir(parents=parents, exist_ok=exist_ok)
        wrote(path)


def data_folder(project: Any) -> None:
    """A project's data/ made on disk, in either store: the database lives in it, and a command run from a subfolder
    finds the project by it (init; `mkdir` makes no folder under data/ in the database, data/ itself included)."""
    os.makedirs(Path(project) / "data", exist_ok=True)


@_locked
def prune(path: Any, until: Any) -> None:
    """The folders above `path`, up to `until` (kept), removed while empty, so a file moved out leaves none behind.
    The database keeps no folders."""
    if rel(path) is not None and sqlite():
        return
    for d in Path(path).parents:
        if d == Path(until) or not d.is_dir() or any(d.iterdir()):
            break
        d.rmdir()


@_locked
def unlink(path: Any, missing_ok: bool = False) -> None:
    """The file removed."""
    if not _pathlike(path):
        path.unlink(missing_ok=missing_ok)
        return
    key = rel(path)
    if key is None:
        Path(path).unlink(missing_ok=missing_ok)
        wrote(path)
        return
    require_writable()
    conn = connect(create=False)
    gone = conn.execute("DELETE FROM files WHERE path = ?", (key,)).rowcount if conn else 0
    if gone:
        wrote()
    if not gone and not missing_ok:
        raise _missing(path)


#: Called with a directory's key after rmtree deletes it from the database: what a module keeps read of it goes too
#: (_outputs forgets a deleted run's outputs and rows; a long-running catalog-serve kept answering with them).
ON_REMOVE: list[Any] = []


@_locked
def rmtree(path: Any, ignore_errors: bool = False) -> None:
    """The directory and everything under it removed; in the database a run's outputs and rows go with it."""
    key = rel(path)
    if key is None:
        try:
            shutil.rmtree(path, ignore_errors=ignore_errors)
        finally:
            wrote(path)
        return
    require_writable()
    conn = connect(create=False)
    if conn is None:
        if not ignore_errors:
            raise _missing(path)
        return
    with _LOCK:
        conn.execute("BEGIN IMMEDIATE")
        try:
            n = conn.execute("DELETE FROM files WHERE path >= ? AND path < ?", _under(key)).rowcount
            _delete_per_item(conn, key)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:  # a failed COMMIT too: never leave the shared connection in a transaction
                conn.execute("ROLLBACK")
            raise
    wrote()
    for hook in ON_REMOVE:
        hook(key)
    if not n and not ignore_errors:
        raise _missing(path)


def staging(dst: Any, prefix: str) -> Path:
    """A new, empty directory on disk to build the directory `dst` in, then put in place with `adopt`: beside `dst`
    for a path on disk (one rename, never a half directory), under the project's .build/staging/ for a path in the
    database (whose directories are only keys). Always on disk, so a command the caller runs on it (a capture's
    scrubber) sees real files; mode as a plain mkdir's."""
    import tempfile  # noqa: PLC0415

    if rel(dst) is None:
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        base = Path(dst).parent
    else:
        base = _common.ROOT / ".build" / "staging"
        base.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix=prefix, dir=base))
    umask = os.umask(0)
    os.umask(umask)
    d.chmod(0o777 & ~umask)  # a plain mkdir's mode, not mkdtemp's private 0700
    return d


def adopt(src: Path, dst: Any) -> None:
    """The directory `src` (from `staging`) becomes the directory `dst`, which must not exist or be empty: renamed on
    disk; in the database every file under it written under `dst` in one transaction (all of it, or none), then `src`
    removed."""
    key = rel(dst)
    if key is None:
        if Path(dst).is_dir():
            Path(dst).rmdir()  # empty: the rename needs the name free
        Path(src).rename(dst)
        wrote(dst)
        return
    files = sorted(p for p in Path(src).rglob("*") if p.is_file())
    with _LOCK:
        conn = connect()
        assert conn is not None
        conn.execute("BEGIN IMMEDIATE")
        try:
            for f in files:
                _put(f"{key}/{f.relative_to(src).as_posix()}", f.read_bytes())
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    wrote()
    shutil.rmtree(src)


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _sets_under(conn: sqlite3.Connection, key: str) -> list[tuple[int, str]]:
    """The score sets (id, key) at `key` or under it."""
    return [
        (r[0], r[1])
        for r in conn.execute(
            "SELECT id, key FROM score_sets WHERE key = ? OR (key >= ? AND key < ?)", (key, *_under(key))
        )
    ]


def _delete_per_item(conn: sqlite3.Connection, key: str) -> None:
    """The per-item tables' rows for the run, score set or folder `key` and everything under it deleted, in the
    transaction the caller holds (`_outputs` creates the tables on first use): outputs and the checkpoint by run; a score
    set's rows and values through `score_sets.key` (one id range each); a run's call facts with its last score set, and
    those of every run under `key`."""
    have = _tables(conn)
    args = (key, *_under(key))
    if "outputs" in have:
        conn.execute("DELETE FROM outputs WHERE run = ? OR (run >= ? AND run < ?)", args)
    if "rows_partial" in have:
        conn.execute("DELETE FROM rows_partial WHERE run = ? OR (run >= ? AND run < ?)", args)
    if "score_sets" not in have:
        return
    gone = _sets_under(conn, key)
    for sid, _k in gone:
        lo = sid << 20
        conn.execute("DELETE FROM score_values WHERE row BETWEEN ? AND ?", (lo, lo + (1 << 20) - 1))
        conn.execute("DELETE FROM score_rows WHERE id BETWEEN ? AND ?", (lo, lo + (1 << 20) - 1))
        conn.execute("DELETE FROM score_sets WHERE id = ?", (sid,))
    conn.execute("DELETE FROM call_facts WHERE run = ? OR (run >= ? AND run < ?)", args)
    for run in {m.group(1) for _sid, k in gone if (m := SCORE_SET.fullmatch(k))}:
        conn.execute(
            "DELETE FROM call_facts WHERE run = ? AND NOT EXISTS (SELECT 1 FROM score_sets WHERE key >= ? AND key < ?)",
            (run, run + "/scores/", run + "/scores0"),
        )


@_locked
def _per_item_under(key: str) -> int:
    """How many outputs and rows the database keeps for the run `key` or any run under it."""
    conn = connect(create=False)
    if conn is None:
        return 0
    have = _tables(conn)
    args = (key, *_under(key))
    n = 0
    for t, sql in (
        ("outputs", "SELECT count(*) FROM outputs WHERE run = ? OR (run >= ? AND run < ?)"),
        ("rows", "SELECT count(*) FROM rows WHERE run = ? OR (run >= ? AND run < ?)"),
        ("rows_partial", "SELECT count(*) FROM rows_partial WHERE run = ? OR (run >= ? AND run < ?)"),
    ):
        if t in have:
            n += conn.execute(sql, args).fetchone()[0]
    if "score_sets" in have:
        n += conn.execute(
            "SELECT count(*) FROM score_rows WHERE score_set IN"
            " (SELECT id FROM score_sets WHERE key = ? OR (key >= ? AND key < ?))",
            args,
        ).fetchone()[0]
    return n


def _refuse_per_item(src: Any, what: str) -> None:
    key = rel(src)
    if key is not None and _per_item_under(key):
        raise ValueError(
            f"{src}: a run's outputs and rows are kept beside its files in the project's database, and {what} would"
            " leave them behind; a release copies a run with them, a folder copy cannot"
        )


def replace(src: Any, dst: Any) -> None:
    """os.replace: the file at `src` becomes the file at `dst`; a directory in the database is refused (its files are
    keys, a run's outputs and rows are rows: nothing moves them as one)."""
    ks, kd = rel(src), rel(dst)
    if ks is None and kd is None:
        os.replace(src, dst)
        if _read_by_views(src) or _read_by_views(dst):
            wrote()
        return
    if ks is not None and not is_file(src) and is_dir(src):
        _refuse_per_item(src, "moving it")
        raise ValueError(
            f"{src}: a directory in the project's database is moved file by file (copy_tree, then rmtree)"
        )
    data = read_bytes(src)
    write_bytes(dst, data)
    unlink(src)


def copy_file(src: Any, dst: Any) -> None:
    """shutil.copy2: a file copied, in or out of the database (into `dst` when it is a directory)."""
    if rel(src) is None and rel(dst) is None:
        shutil.copy2(src, dst)
        wrote(dst)
        return
    if is_dir(dst) or str(dst).endswith(("/", os.sep)):
        dst = Path(dst) / Path(src).name
    if rel(dst) is None:
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
    write_bytes(dst, read_bytes(src))


def copy_tree(src: Any, dst: Any, files_only: bool = False) -> None:
    """shutil.copytree (into an existing tree too): every file under `src`, in or out of the database. A run's
    outputs and rows are not files: copying a run is refused unless `files_only` says the caller copies them itself."""
    if rel(src) is None and rel(dst) is None:
        try:
            shutil.copytree(src, dst, dirs_exist_ok=True)
        finally:
            wrote(dst)
        return
    if not files_only:
        _refuse_per_item(src, "copying it")
    for f in rglob(src, "*"):
        if is_file(f):
            copy_file(f, Path(dst) / Path(f).relative_to(Path(src)))


class _Writer(io.BytesIO):
    """A file opened for writing in the database: what is written is saved when it is closed."""

    def __init__(self, path: Path | str, initial: bytes = b"") -> None:
        super().__init__(initial)
        self.seek(0, io.SEEK_END)
        self._path = path

    def close(self) -> None:
        if not self.closed:
            write_bytes(self._path, self.getvalue())
        super().close()


class _Counted:
    """A file on disk open for writing, counted as a write when it is closed (`wrote`): what a reader of the data checks
    is the count, and a write is only a write once its bytes are in."""

    def __init__(self, fh: IO[Any], path: Any) -> None:
        self._fh = fh
        self._path = path

    def __getattr__(self, name: str) -> Any:
        return getattr(self._fh, name)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._fh)

    def __enter__(self) -> _Counted:
        self._fh.__enter__()
        return self

    def __exit__(self, *exc: Any) -> Any:
        try:
            return self._fh.__exit__(*exc)
        finally:
            wrote(self._path)

    def close(self) -> None:
        try:
            self._fh.close()
        finally:
            wrote(self._path)


def open_file(
    path: Any,
    mode: str = "r",
    buffering: int = -1,
    encoding: str | None = None,
    errors: str | None = None,
    newline: str | None = None,
) -> IO[Any]:
    """open() and Path.open: read (`r`, `rb`), write (`w`, `wb`) or append (`a`, `ab`)."""
    if isinstance(path, int) or not _pathlike(path):
        return (
            open(path, mode, buffering, encoding, errors, newline)
            if isinstance(path, int)
            else path.open(mode)
        )
    if rel(path) is None:
        fh = open(_disk(path), mode, buffering, encoding, errors, newline)  # noqa: SIM115 -- the caller closes it
        return fh if mode.startswith("r") and "+" not in mode else _Counted(fh, path)  # type: ignore[return-value]
    if "+" in mode or "x" in mode or mode[:1] not in ("r", "w", "a"):
        raise ValueError(
            f"{path}: mode {mode!r} is not kept in the project's database: read (r), write (w) or append (a) only"
        )
    text = "b" not in mode
    enc = encoding or "utf-8"
    if not mode.startswith("r"):
        require_writable()  # refused at the open, not when the file is closed
    if mode.startswith("r"):
        data = read_bytes(path)
        return io.StringIO(data.decode(enc, errors or "strict")) if text else io.BytesIO(data)
    initial = (read_bytes(path) if is_file(path) else b"") if mode.startswith("a") else b""
    raw = _Writer(path, initial)
    return io.TextIOWrapper(raw, encoding=enc, errors=errors, write_through=True) if text else raw


def held_elsewhere() -> bool:
    """Whether another process has the project's database open. This process closes its own and asks to leave WAL
    mode, which SQLite allows only with no other connection open (a crashed process's locks went with it), then goes
    back to WAL. The `-wal` and `-shm` files are no sign: macOS's SQLite keeps them after the last close."""
    path = db_path()
    if not path.is_file():
        return False
    close()
    import fcntl  # noqa: PLC0415
    import sqlite3 as _sq  # noqa: PLC0415

    # under connect()'s setup lock: a journal-mode change it races is refused at once
    with open(path.with_name(f"{DB}-setup-lock"), "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        c = _sq.connect(str(path), timeout=0, isolation_level=None)
        try:
            if c.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                return True
            c.execute("PRAGMA journal_mode=WAL")
        except _sq.OperationalError:  # database is locked
            return True
        finally:
            c.close()
            fcntl.flock(fh, fcntl.LOCK_UN)
    return False


def held_after(wait_s: float) -> bool:
    """Whether another process still has the project's database open after up to `wait_s` seconds (asked every half
    second): a migration run as a job gives a server on the project the second it needs to let go (RFC-026)."""
    import time  # noqa: PLC0415

    end = time.monotonic() + wait_s
    while held_elsewhere():
        if time.monotonic() >= end:
            return True
        time.sleep(0.5)
    return False


def stray_files() -> list[Path]:
    """Files on disk under data/ other than the database: none when the project's store is the database (never both,
    RFC-025); what validate names."""
    data = _common.DATA
    out = []
    for root, dirs, files in os.walk(data):
        dirs.sort()
        # a symbolic link to a folder is not walked into, but it is on disk all the same (advisor review, 2026-11-06)
        out += [Path(root) / d for d in dirs if os.path.islink(os.path.join(root, d))]
        for f in sorted(files):
            q = Path(root) / f
            if not (q.parent == data and (f == DB or f.startswith(DB + "-"))):
                out.append(q)
    return out


def glob_str(pattern: str) -> list[str]:
    """glob.glob: the paths a pattern matches, as strings; one under data/ in the sqlite store matched in the
    database."""
    import glob as _glob  # noqa: PLC0415

    parts = Path(pattern).parts
    lit = next((i for i, x in enumerate(parts) if any(c in x for c in "*?[")), len(parts))
    base = Path(*parts[:lit]) if lit else Path(".")
    if rel(base) is None and not (_is_data_root(base) and sqlite()):
        return _glob.glob(pattern)
    rest = "/".join(parts[lit:])
    if not rest:
        return [str(base)] if exists(base) else []
    return [str(q) for q in glob(base, rest)]
