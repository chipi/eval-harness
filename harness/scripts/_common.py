"""Shared helpers: paths and environment, metric semantics, adapter resolution, run grouping."""

from __future__ import annotations

import sys as _sys
from collections import OrderedDict
from collections.abc import Iterable
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import errno
import functools
import hashlib
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, NoReturn

from evaluation_harness import _ids

#: Where the harness CODE lives: this directory. Schemas and sibling scripts are found
#: relative to it, so they travel with the code whether it runs from a checkout or from an
#: installed package.
CODE = Path(__file__).resolve().parent


@functools.cache
def project_root() -> Path:
    """Where the PROJECT lives: its data/, its .env, its git history.

    `EVAL_HOME` if set, else the nearest directory from the current one up that has a `data/` folder (what `evh init`
    makes), so a command run from a subfolder finds its project; else the current directory. The same whether the code
    is installed (`pip install evaluation-harness @ git+...`) or run from a checkout (owner, 2026-11-17): a checkout's
    scripts once preferred the checkout's own harness/ wherever they ran, and a command meant for another project wrote
    into the repository's data. This repository's project is its harness/ folder: run from there, or name it. Kept
    apart from CODE because a project that depends on the harness must never write its data into site-packages.

    Resolved on first use, not at import: a program that imports the harness as a library
    (an adapter, a notebook) can set `EVAL_HOME` or change directory first.
    """
    home = os.environ.get("EVAL_HOME", "").strip()
    if home:
        return Path(home).expanduser().resolve()
    here = Path.cwd().resolve()
    return next((d for d in (here, *here.parents) if (d / "data").is_dir()), here)


def p_cache_path(project: Path | None = None) -> str:
    """The file the paired tests' estimated p's are kept in between processes (stats' EVH_P_CACHE): the project's
    ignored .cache/."""
    return str((project or project_root()) / ".cache" / "evh-p.jsonl")


def use_p_cache() -> None:
    """Keep the estimated p's in the project's .cache/ in this process, unless EVH_P_CACHE names another file (an empty
    value turns it off). What every process that computes views calls once: a command (`evh`), the server's own reads
    (catalog-serve: a view takes ~10 s of tests once per data change, and every restart redrew them), the MCP
    server."""
    os.environ.setdefault("EVH_P_CACHE", p_cache_path())


#: Where a project's own ports start (ADR-0024): catalog-serve in 18000-18999, mcp --http in 19000-19999, the same
#: offset in each, so a project's two servers read as a pair.
PORT_BASE = {"catalog": 18000, "mcp": 19000}


def port_offset(root: Path) -> int:
    """Where in each port range a project's servers sit: from its root's resolved path, 0 to 999."""
    return int(hashlib.sha256(str(root.resolve()).encode()).hexdigest(), 16) % 1000


def project_port(kind: str, root: Path | None = None) -> int:
    """A port of the project's own for a local server (ADR-0024): the offset of its root's path in the kind's
    range, so the same project gets the same URL every time and two projects do not take one port; the next free
    one when another program holds it."""
    base = PORT_BASE[kind]
    off = port_offset(root or project_root())
    for k in range(1000):
        port = base + (off + k) % 1000
        with socket.socket() as s:
            # As the servers bind (HTTPServer's allow_reuse_address): a port a stopped server left in TIME_WAIT
            # is still the project's; one another program listens on is not.
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    die(f"no free port in {base}-{base + 999}: pass --port N", "failed")


def stray_home() -> str:
    """A warning when EVAL_HOME names one project and the folder you are in belongs to another (ADR-0024): a
    shell left pointing at a project would otherwise send every command there without a word; "" otherwise."""
    home = os.environ.get("EVAL_HOME", "").strip()
    if not home:
        return ""
    here = Path.cwd().resolve()
    mine = next((d for d in (here, *here.parents) if (d / "data").is_dir()), None)
    target = Path(home).expanduser().resolve()
    if mine is None or mine == target:
        return ""
    return f"note: EVAL_HOME is {target}, so this command acts on that project, not on {mine} where you are"


def imported_scorer_key(scorer_id: str) -> str:
    """The key of the score of an import made without a scorer file, which has no instrument hash: the scorer's id,
    hashed, stands in (`evh run import`, and `evh migrate` for an import made before it did)."""
    return hashlib.sha256(f"imported:{scorer_id}".encode()).hexdigest()[:12]


def how(evh: str, make: str) -> str:
    """The command a hint should name: `evh …` when the harness runs as the installed tool,
    the Makefile target in a checkout. A pinned project has no Makefile, so a `make …` hint
    sends its user to a command that does not exist."""
    return evh if os.environ.get("EVAL_VIA_EVH") else make


def load_dotenv(path: Path | None = None) -> int:
    """Read `.env` into the environment. No dependency, no surprises.

    Loaded when a harness command starts (below), so keys are never exported by hand and
    never pasted into a command that lands in shell history. An already-exported variable
    WINS — so `ANTHROPIC_API_KEY=... make run-create` overrides the file for one call
    without editing it.

    Create `.env` in the project with the keys your providers read (`evh check --env` lists
    them). `evh init` gitignores it.
    """
    env_path = path or (project_root() / ".env")
    loaded = 0
    for key, val in dotenv_pairs(env_path):
        if key not in os.environ:
            os.environ[key] = val
            DOTENV_SET.add(key)
            loaded += 1
    return loaded


#: The variables `.env` set when this command started (one already exported was left as it was): env-check says which
#: came from where, so a person can tell their shell's keys from their .env's.
DOTENV_SET: set[str] = set()


def dotenv_pairs(path: Path) -> list[tuple[str, str]]:
    """The (name, value) lines of a `.env` file, as load_dotenv reads them; [] when there is none."""
    if not path.is_file():
        return []
    return dotenv_lines(path.read_text(encoding="utf-8"))


def dotenv_lines(text: str) -> list[tuple[str, str]]:
    """The (name, value) lines of a `.env` file's text."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and val:
            out.append((key, val))
    return out


def env_origin(var: str) -> str:
    """Where a set variable came from: the project's .env, the shell, or the shell over a .env value (an exported
    variable wins, so the file's is not used)."""
    if var in DOTENV_SET:
        return ".env"
    return "shell, over .env" if var in {k for k, _v in dotenv_pairs(project_root() / ".env")} else "shell"


def key_file_path(value: str) -> Path:
    """The file a system's `key_file` names: `~` expanded, a relative path from the project root (not from wherever
    the command runs, so a system reads the same file from any folder)."""
    return (project_root() / Path(value).expanduser()).resolve()


#: A key file holds a few lines; one larger than this is not a key file.
KEY_FILE_BYTES = 4096


def read_key_file(value: Any, name: str = "key_file") -> tuple[dict[str, str] | None, str | None]:
    """(the variables of the dotenv-format file a system's `key_file` names, None) or (None, why it cannot be read).
    Refused unless it is a regular file (a symbolic link is not followed: it could be pointed anywhere), owned by the user
    running the command, closed to the group and to others, at most KEY_FILE_BYTES, and ASCII: a key file anyone else can
    read or swap is a key anyone else holds. The why names the file as written (`name`: the param or the setting it came
    from) and never a line of it."""
    if not isinstance(value, str) or not value.strip():
        return None, f"{name} must be a path, as a string; got {value!r}"
    path = project_root() / Path(value).expanduser()

    def refused(why: str) -> tuple[None, str]:
        return None, f"{name} {value} cannot be read: {why} ({path})"

    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return refused("no such file")
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            return refused("it is a symbolic link; name the file itself")
        return refused(type(exc).__name__)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return refused("it is not a file")
        if os.name == "posix":
            if st.st_mode & 0o077:
                return refused(
                    f"its mode is {st.st_mode & 0o777:04o}, open to the group or others; chmod 600 it"
                )
            if st.st_uid != os.geteuid():
                return refused("it is owned by another user")
        raw = b""
        while chunk := os.read(fd, KEY_FILE_BYTES + 1 - len(raw)):
            raw += chunk
            if len(raw) > KEY_FILE_BYTES:
                return refused(f"it is over {KEY_FILE_BYTES} bytes, larger than a key file")
    except OSError as exc:
        return refused(type(exc).__name__)
    finally:
        os.close(fd)
    try:
        return dict(dotenv_lines(raw.decode("ascii"))), None
    except UnicodeDecodeError:
        return refused("it is not ASCII")


def key_file_uncovered(value: str) -> bool:
    """Whether a key file sits inside the project, in a git checkout, with nothing ignoring it: one `git add .`
    from being committed. False for a file outside the project, or a project that is not a checkout."""
    root, path = project_root(), key_file_path(value)
    if not path.is_relative_to(root):
        return False
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", str(path)], capture_output=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 1  # 0: ignored; 128: not a checkout


def _is_harness_command() -> bool:
    """Whether this process is one of the harness's own commands: a script in this directory
    run directly (the Makefile) or through `evh` (which points argv[0] at the script before
    running it). Importing the package from anything else changes no one's environment."""
    return bool(sys.argv and sys.argv[0]) and Path(sys.argv[0]).resolve().parent == CODE


#: How many variables `.env` set when this command started; 0 for a library import.
DOTENV_LOADED = load_dotenv() if _is_harness_command() else 0


#: Variables whose blank value is refused, not read as unset: with no cap a paid run spends without a limit, and a .env
#: line left blank (`EVAL_MAX_COST_USD=`) is a cap someone meant to set (a beta, 0.9.0).
NEVER_BLANK = ("EVAL_MAX_COST_USD",)


def env_float(name: str, default: float | None = None) -> float | None:
    """Parse an environment variable as a float, or return the default."""

    raw = os.environ.get(name, "").strip()
    if not raw and name in NEVER_BLANK and name in os.environ:
        die(
            f"{name} is set to nothing: give it an amount in dollars (0 spends nothing), or remove it for no cap",
            "not-configured",
        )
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        die(f"{name}={raw!r} is not a number", "not-configured")


def env_int(name: str, default: int) -> int:
    """Parse an environment variable as an integer, or return the default."""
    v = env_float(name, float(default))
    return int(v) if v is not None else default


@functools.cache
def _paths() -> dict[str, Path]:
    root = project_root()
    # The data root. `EVAL_DATA_DIR` moves it, for a project whose own layout puts the
    # harness's records somewhere other than <project>/data (a relative path is taken from
    # the project root). Everything below is derived from it.
    data_override = os.environ.get("EVAL_DATA_DIR", "").strip()
    data = (root / Path(data_override).expanduser()).resolve() if data_override else root / "data"
    # Goals can live outside the data root: a project whose harness records sit in a
    # subdirectory keeps one copy of its goals where the rest of its tooling reads them.
    # Relative to the project root, as EVAL_DATA_DIR is.
    goals_override = os.environ.get("EVAL_GOALS_DIR", "").strip()
    return {
        "ROOT": root,
        "DATA": data,
        "SOURCES": data / "sources",
        "DATASETS": data / "datasets",
        "MATERIALIZED": data / "materialized",
        "SYSTEMS": data / "systems",
        # Every run, each score of it under it (RFC-032 step 4: model/runs).
        "RUNS": data / "runs",
        # A throwaway pass (`evh run create --scratch`): the same layout, outside the data, read by nothing that reads runs.
        "SCRATCH_RUNS": root / ".build" / "scratch" / "runs",
        "BASELINES": data / "baselines",
        "REFERENCES": data / "references",
        # What each evaluation is FOR (ADR-0002): one <goal_id>.yaml per goal, plus policy.yaml.
        "GOALS": root / Path(goals_override).expanduser() if goals_override else data / "goals",
        # Field sets (ADR-0003): one <fieldset_id>.yaml each, declaring the fields items may carry.
        "FIELDS": data / "fields",
        # Eval rounds (ADR-0004), optional: data/rounds/<goal_id>/<round_id>.yaml.
        "ROUNDS": data / "rounds",
        # Items fetched from a source_url, by their sha256. Derived and gitignored, like materialized/.
        "ITEM_CACHE": root / ".cache" / "items",
        # Captures from production systems (RFC-019): data/captures/<capture_id>/.
        "CAPTURES": data / "captures",
        # Label sets (RFC-023): data/labels/<dataset>/<set>/, what is right for an item and who said it.
        "LABELS": data / "labels",
    }


# The project's paths, read as module attributes (`_common.DATA`, `from _common import DATA`)
# and resolved on the first read, after `.env` has had its say on EVAL_DATA_DIR.
ROOT: Path
DATA: Path
SOURCES: Path
DATASETS: Path
MATERIALIZED: Path
SYSTEMS: Path
RUNS: Path
SCRATCH_RUNS: Path
BASELINES: Path
REFERENCES: Path
GOALS: Path
FIELDS: Path
ROUNDS: Path
ITEM_CACHE: Path
CAPTURES: Path
LABELS: Path


def __getattr__(name: str) -> Path:
    # The name is checked before anything resolves: `from _common import x` probes
    # `__path__` through here, and that probe must not fix the project's paths.
    if not (name.isupper() and name in __annotations__):
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return _paths()[name]


#: The JSON Schemas the harness validates against. Inside the installed package they sit
#: beside the code; in a checkout they are one level up, in harness/schemas.
SCHEMAS = next(
    (p for p in (CODE / "schemas", CODE.parent / "schemas") if p.is_dir()), CODE.parent / "schemas"
)


def data_rel(path: Path) -> str:
    """`path` relative to the project root, as git and the run records spell it. Falls
    back to the absolute path when the data root sits outside the project."""
    try:
        return Path(path).resolve().relative_to(project_root()).as_posix()
    except ValueError:
        return str(Path(path).resolve())


def _report_spent() -> None:
    from evaluation_harness import _spend  # noqa: PLC0415

    _spend._report()


#: Where this process writes what it spent at exit, when a command that runs others (sweep, model-onboard) asked;
#: taken out of the environment so a process this one starts does not write over it.
SPENT_TO = os.environ.pop("EVH_SPENT_TO", "")
if SPENT_TO:
    # Said however the command ends, a refusal before any call included (RFC-026 step 5): 0 then, not all it was
    # given.
    import atexit

    atexit.register(_report_spent)

#: Where a job's command keeps what it has spent so far, rewritten at each counted call: a job stopped by a signal says
#: nothing at exit, and `jobs-resume` gives the next job what this one left (RFC-026 step 5). Taken out of the
#: environment like EVH_SPENT_TO: a sweep's arms report to the sweep, which counts them here.
SPENT_LIVE = os.environ.pop("EVH_SPENT_LIVE", "")
#: Where a job's command keeps how far it has got ({done, total, at}, `_progress.step`), for the job's record. Taken out of
#: the environment the same way: a sweep's arms are its steps, not writers of its progress.
PROGRESS_LIVE = os.environ.pop("EVH_PROGRESS_LIVE", "")


class CostCapExceeded(RuntimeError):
    """Raised mid-run when EVAL_MAX_COST_USD is reached.

    Deliberately an abort rather than a pre-flight estimate: estimates are
    usually wrong (token counts vary, cache hits change pricing), and an abort
    stops the bill the moment the cap is hit. Callers catch it and write
    whatever they have, so a capped run still yields a usable partial report.
    """


def ignored_by_git(path: Path) -> bool:
    """Whether git ignores `path` (a runs directory, say): runs written there are not committed, and a
    published catalog, which copies only what git tracks, will not show them. False outside a checkout."""
    import subprocess  # noqa: PLC0415

    # A run's record, not the directory: the re-allow block admits `data/runs/<run>/run.json` under a denied
    # `data/runs/*/*`, so only that path answers the question. Absolute, because `-C` moves git's working
    # directory and a relative probe would then name some other file.
    target = Path(path).resolve()
    # In the database a run's place is its key under data/, wherever the database file is (a copy under .build/,
    # make serve STORE=sqlite): asked as the project's own data/<key>, a copy shows what the project shows.
    data = _paths()["DATA"].resolve()
    if store() == "sqlite" and target.is_relative_to(data):
        target = _paths()["ROOT"].resolve() / "data" / target.relative_to(data)
    probe = target / "_probe_run" / "run.json"
    anchor = next((p for p in probe.parents if p.exists()), Path.cwd())
    try:
        r = subprocess.run(
            ["git", "-C", str(anchor), "check-ignore", "-q", str(probe)], capture_output=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def ignored_paths(paths: list[Path]) -> set[Path]:
    """Of these files (runs' run.json, say), the ones git ignores: one question to git for all of them; none outside a
    checkout. Asked from the first folder of theirs that exists on disk, so a project other than this process's own
    answers with its own .gitignore."""
    import subprocess  # noqa: PLC0415

    if not paths:
        return set()
    # In the database a file's place is its key under data/, wherever the database file is (a copy under .build/):
    # asked as the project's own data/<key>, a copy shows what the project shows (as `ignored_by_git`).
    data = _paths()["DATA"].resolve()
    asked: dict[str, Path] = {}
    for f in paths:
        t = Path(f).resolve()
        if store() == "sqlite" and t.is_relative_to(data):
            t = _paths()["ROOT"].resolve() / "data" / t.relative_to(data)
        asked[str(t)] = f
    anchor = next((q for q in Path(next(iter(asked))).parents if q.exists()), Path.cwd())
    try:
        r = subprocess.run(
            ["git", "-C", str(anchor), "check-ignore", "-z", "--stdin"],
            input="\0".join(asked).encode(),
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if r.returncode not in (0, 1):  # 128: not a git checkout
        return set()
    return {asked[x] for x in r.stdout.decode().split("\0") if x in asked}


def warn_if_ignored(run_dir: Path) -> None:
    """Say, loudly, when a run is about to land where git will not keep it (the project ignores data/runs)."""
    if not ignored_by_git(Path(run_dir)):
        return
    from evaluation_harness import _events  # noqa: PLC0415

    _events.say(
        f"  WARNING: {run_dir} is ignored by git: its runs are not committed, so no clone, CI run or catalog (this one "
        "included) has them. A throwaway pass is `evh run create --scratch`, which writes under .build/."
    )


def now() -> str:
    """Return the current UTC time in ISO 8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today() -> date:
    """Today's date in UTC: the zone runs are stamped in (`now`) and periods compare `created_at[:10]` in. The only way a
    reader asks which day it is: the machine's local date is another day for some hours of each (test_today.py)."""
    return datetime.now(timezone.utc).date()


def goal_required_from() -> str | None:
    """The date (`required_from` of data/goals/policy.yaml) from which every run names a goal, when today is on or after
    it; None while goals are optional. The writers refuse at write time what validate V14 fails for it later."""
    since = str(goal_policy().get("required_from") or "")
    return since if since and today().isoformat() >= since else None


def sha256(path: Path) -> str:
    """Return the SHA-256 digest of a file's contents."""
    from evaluation_harness import _store  # noqa: PLC0415

    h = hashlib.sha256()
    with _store.open_file(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    """The SHA-256 digest of a text's UTF-8 bytes."""
    return sha256_bytes(text.encode("utf-8"))


def sha256_bytes(data: bytes) -> str:
    """The SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path) -> Any:
    """Parse and return the JSON object from a file."""
    from evaluation_harness import _store  # noqa: PLC0415

    return json.loads(_store.read_text(path, encoding="utf-8"))


def json_dict(path: Path | None) -> dict[str, Any] | None:
    """The JSON object in a file, or None when there is no file, it is unreadable, not JSON or not an object."""
    from evaluation_harness import _store  # noqa: PLC0415

    if path is None:
        return None
    try:
        v = json.loads(_store.read_text(path, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def dig(d: Any, dotted: str | tuple[str, ...]) -> Any:
    """A value by a dotted path (or the keys as a tuple, when a key may hold a dot) through nested objects; None where
    the path stops."""
    for part in dotted.split(".") if isinstance(dotted, str) else dotted:
        if not isinstance(d, dict):
            return None
        d = d.get(part)
    return d


def jsonl_lines(text: str) -> list[str]:
    """A JSON-lines text's lines: split on "\\n" only (a trailing "\\r" dropped, and the empty piece after a final
    newline), as `str.splitlines` would split such a file but for the characters JSON leaves raw in a string
    (U+2028, U+2029, U+0085, ...): splitlines splits there too, and the line's two halves are not JSON."""
    parts = text.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return [p[:-1] if p.endswith("\r") else p for p in parts]


def write_text_atomic(path: Path, text: str) -> None:
    """Write via a temp file in the same directory, then rename.

    `write_text` truncates the target and then writes into it, so a crash, a full disk
    or a kill signal partway leaves a SHORT FILE where a complete one should be. That
    matters here more than in most places, because `--resume` treats the presence of
    an output file as proof the item is done: a half-written output is replayed as if
    it were the model's answer, and scored. The failure looks like a bad answer rather
    than a broken file.

    `os.replace` is atomic on POSIX and on Windows, so a reader sees either the old
    file or the whole new one and never a partial. The temp file is created in the
    same directory because rename is only atomic within a filesystem.
    """
    _write_atomic(path, text, "w")


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """`write_text_atomic` for bytes: a reader sees the old file or the whole new one."""
    _write_atomic(path, data, "wb")


def _write_atomic(path: Path, data: str | bytes, mode: str) -> None:
    from evaluation_harness import _store  # noqa: PLC0415

    if (
        _store.rel(path) is not None
    ):  # RFC-025: the sqlite store writes one committed statement, atomic already
        _store.write_bytes(path, data.encode("utf-8") if isinstance(data, str) else data)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, mode, encoding=None if "b" in mode else "utf-8") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json(path: Path, obj: Any) -> None:
    """Write an object as formatted JSON to a file atomically."""
    write_text_atomic(path, json.dumps(obj, indent=2, sort_keys=True) + "\n")


def build_info() -> dict[str, Any]:
    """Identify the SYSTEM UNDER TEST.

    Three inputs decide what an eval means: the system under test, the
    instrument (this harness), and the data (`dataset_id`). Record the first
    here, or a delta cannot be attributed to a code change rather than an
    instrument change.

    Replace this with whatever identifies YOUR system — a package version, an
    image digest, a model id. The git SHA is only the default because most
    skeletons start life inside a repo.
    """
    # A drop-in often lives outside a git repo — a copied directory, a mounted
    # folder, a container. The first cold walk of this skeleton produced four
    # runs with ref="unknown" for exactly that reason, and `make validate`
    # (correctly) refused them. So identity is CONFIGURABLE, not code:
    #
    #     EVAL_BUILD_REF=v2.3.1              a release
    #     EVAL_BUILD_REF=sha256:ab12…        an image digest
    #     EVAL_BUILD_REF=$(pip show pkg …)   an installed version
    #
    # Falling back to this tree's git SHA only when nothing is declared.

    declared = os.environ.get("EVAL_BUILD_REF")
    if declared:
        # `dirty` was hardcoded False here, which asserts "the thing under test was built
        # from a clean tree" on zero evidence -- we are being handed a string by an
        # environment variable and cannot see the tree it came from. None means unknown,
        # and unknown is the truth. It also sat in the same run record as
        # `instrument.harness.dirty: true`, two flags with the same name meaning different
        # things and appearing to contradict each other.
        return {"ref": declared, "dirty": None, "source": "EVAL_BUILD_REF"}

    def git(*args: str) -> str | None:
        try:
            out = subprocess.run(
                ["git", *args],
                cwd=project_root(),
                capture_output=True,
                text=True,
                timeout=5,
                encoding="utf-8",
            )
            return out.stdout.strip() if out.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None

    at_ns = time.time_ns()  # before git looks: a file touched after this, and read, is touched during the run
    ref = git("rev-parse", "HEAD")
    # The same rule as the instrument's flag: untracked run output is not code, so a
    # previous run's directory no longer marks the next run dirty. One rule, one place.
    from evaluation_harness import _reads  # noqa: PLC0415
    from evaluation_harness._fingerprint import _git, tree_dirt  # noqa: PLC0415

    dirt = tree_dirt(project_root(), _paths()["DATA"])
    return {
        "ref": ref or "unknown",
        # None when git could not say (a timeout, no repository): not False, which claims a clean tree
        "dirty": bool(dirt) if dirt is not None else None,
        "source": "git",
        # Private to the run in progress (RFC-044 H): what was changed when it started (nothing, when clean) and when,
        # for `_reads.settle` to match against what the run read, and to look at the tree again when the run ends.
        # Never written; `_reads.public` takes it off.
        **(
            {"dirt": _reads.launch_state(_git(project_root(), "rev-parse", "--show-toplevel"), dirt, at_ns)}
            if dirt is not None
            else {}
        ),
    }


def tree_state(build: dict[str, Any]) -> bool | None:
    """Whether a run's build came from a dirty tree: True when it did, None when git was asked and could not say (or a
    record older than `source` holds a null: an unknown build, owner 2026-11-23), False when it was clean or the ref is
    one its owner declared (EVAL_BUILD_REF, an import), whose tree nobody looked at."""
    dirty = build.get("dirty")
    if dirty is None and build.get("source", "git") == "git":
        return None
    return bool(dirty)


def system_files() -> list[Path]:
    """Every system of the project (RFC-032): data/systems, a study's trials, and the globs `systems` in
    <data>/validate.json names (relative to the project root), for a project that keeps its systems elsewhere (this
    repository's are in examples/). Here, not in validate_tree, because measuring code reads it (a hypothesis's
    `against`) and the validator is not part of what a run's code hash covers."""
    from evaluation_harness import _store  # noqa: PLC0415

    p = _paths()
    found = (
        set(_store.glob(p["DATA"] / "systems", "*.yaml")) if _store.is_dir(p["DATA"] / "systems") else set()
    )
    from evaluation_harness.model import studies as model_studies  # noqa: PLC0415

    found |= set(model_studies.system_files(p["DATA"]))
    policy_file = p["DATA"] / "validate.json"
    for pattern in (read_json(policy_file).get("systems") or []) if _store.is_file(policy_file) else []:
        found |= {f for f in _store.glob(p["ROOT"], pattern) if _store.is_file(f)}
    return sorted(found)


#: {goals dir: (each goal file's (name, mtime_ns, size), the goals)}: the inspector asks for the goals on every
#: comparison (a goal's cluster field, ADR-0002), and parsing every goal's YAML each time was 32 ms of each answer
#: (budget-check, 2026-11-06). Read again when a goal file is added, removed or changed.
_GOALS_READ: dict[str, tuple[tuple, dict[str, dict[str, Any]]]] = {}


def load_goals(goals_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """{goal_id: goal} from <data>/goals/*.yaml (policy.yaml is the policy, not a goal), keyed
    by the goal's `goal_id`, the file stem when it names none. The catalog keyed them that way
    and this by stem alone; V14 requires the two to agree."""
    import copy  # noqa: PLC0415

    import yaml  # noqa: PLC0415
    from evaluation_harness import _store  # noqa: PLC0415

    base = goals_dir or _paths()["GOALS"]
    files = (
        [f for f in sorted(_store.glob(base, "*.yaml")) if f.name != "policy.yaml"]
        if _store.is_dir(base)
        else []
    )
    stamps = tuple((f.name, _store.stat(f).st_mtime_ns, _store.stat(f).st_size) for f in files)
    hit = _GOALS_READ.get(str(base))
    if hit is None or hit[0] != stamps:
        out: dict[str, dict[str, Any]] = {}
        for f in files:
            doc = yaml.safe_load(_store.read_text(f, encoding="utf-8"))
            doc = doc if isinstance(doc, dict) else {}
            out[str(doc.get("goal_id") or f.stem)] = doc
        hit = _GOALS_READ[str(base)] = (stamps, out)
    return copy.deepcopy(hit[1])


def goal_policy() -> dict[str, Any]:
    """data/goals/policy.yaml: `required_from: YYYY-MM-DD`, the date from which every run must
    name a goal. Absent, goals stay optional: a project upgrading changes nothing until it
    sets the date."""
    import yaml  # noqa: PLC0415
    from evaluation_harness import _store  # noqa: PLC0415

    f = _paths()["GOALS"] / "policy.yaml"
    doc = yaml.safe_load(_store.read_text(f, encoding="utf-8")) if _store.is_file(f) else None
    return doc if isinstance(doc, dict) else {}


#: A dataset id: a file name under data/, never a path (`../x` or `/etc/x` would read outside it). The rule is `_ids`'s,
#: for every kind of id a person names.
DATASET_ID = _ids.NAME


def dataset_id_ok(dataset_id: str) -> str:
    """The id, or SystemExit when it is not a plain name (a path would leave data/)."""
    why = _ids.NAME.problem(dataset_id)
    if why:
        die(f"not a dataset id: {str(dataset_id)[:60]!r}: {why} ({_ids.NAME.says()})", "bad-argument")
    return dataset_id


def plain_id_ok(value: str, option: str) -> str:
    """The id a writer is given for `option` (a run, a system, a reference's name), or SystemExit when it is not a plain
    name: an id with a path or a space in it would be a folder of its own, and the arm ids that join
    `<label>/<dataset>/<system>` could not be split back (RFC-041 F7)."""
    why = _ids.NAME.problem(value)
    if why:
        die(
            f"{option} {str(value)[:60]!r}: {why}. An id is a plain name ({_ids.NAME.says()}), not a path",
            "bad-argument",
        )
    return value


def load_dataset(dataset_id: str) -> dict[str, Any]:
    """Load a dataset by id from data/datasets, or raise SystemExit."""
    from evaluation_harness import _store  # noqa: PLC0415

    path = _paths()["DATASETS"] / f"{dataset_id_ok(dataset_id)}.json"
    if not _store.is_file(path):
        die(
            f"no such dataset: {dataset_id}\n"
            f"  expected {path}\n"
            f"  create one with: "
            + how(
                f"evh dataset create {dataset_id} --source-dir …",
                f"make dataset-create DATASET_ID={dataset_id}",
            ),
            "not-found",
        )
    return read_json(path)


def goal_cluster(goal: dict, dataset_id: str) -> str | None:
    """The item field a goal clusters this dataset's tests by (`datasets[].cluster`), or None."""
    return next(
        (d.get("cluster") for d in goal.get("datasets") or [] if d.get("dataset_id") == dataset_id), None
    )


def item_clusters(dataset_id: str, field: str) -> dict:
    """{item_id: cluster key}: each item's value of `field`, for the clustered paired test
    (stats.clustered). Refused when no item carries the field: a typo would test item by item."""
    keys = {
        it["item_id"]: (it.get("fields") or {}).get(field)
        for it in load_dataset(dataset_id).get("items") or []
    }
    keys = {i: v for i, v in keys.items() if v not in (None, "")}
    if not keys:
        die(
            f"--cluster {field}: no item of {dataset_id} carries that field (evh dataset profile lists them)",
            "not-found",
        )
    return keys


def dataset_item_ids(dataset_id: str) -> set:
    """The item ids a dataset freezes, read from its dataset file.

    Commands that exclude a pilot slice (`--exclude-dataset`) used to glob
    `data/sources/<id>/*.txt` instead: empty for an item that is not a .txt file, for a
    dataset built from a manifest, and for a project whose sources live elsewhere, and
    "nothing excluded" was then reported as if it were true."""
    return {it["item_id"] for it in load_dataset(dataset_id).get("items") or []}


def read_item_ids(path: Path) -> set[str]:
    """The item ids an `--items` file lists, one per line (blank lines ignored)."""
    from evaluation_harness import _store  # noqa: PLC0415

    return {ln.strip() for ln in _store.read_text(path, encoding="utf-8").splitlines() if ln.strip()}


def item_selection(exclude_dataset: str | None, items_file: Path | None) -> tuple[set[str], set[str] | None]:
    """(drop, keep) for `--exclude-dataset` and `--items`: the ids another dataset contains, and
    the only ids to use (None: no restriction)."""
    drop = dataset_item_ids(exclude_dataset) if exclude_dataset else set()
    return drop, (read_item_ids(items_file) if items_file else None)


#: What a run scored against a label set records as its reference_id: "labels/<dataset>/<set>" (RFC-023), and as its
#: tier, so it is never read as gold or silver.
LABELS_PREFIX = "labels/"
LABELS_TIER = "labels"


def reference_roots() -> list[Path]:
    """The extra folders a project keeps references in, from `references: {roots: [records/references]}` in its
    config.yaml, each relative to the project root and holding `<tier>/<name>` as data/references does. Empty when the
    project declares none: it has not said where its references are, so one the harness cannot find is only noted."""
    from evaluation_harness import _store  # noqa: PLC0415

    cfg = _paths()["ROOT"] / "config.yaml"
    if not _store.is_file(cfg):
        return []
    import yaml  # noqa: PLC0415

    try:
        doc = yaml.safe_load(_store.read_text(cfg, encoding="utf-8")) or {}
    except yaml.YAMLError:
        return []  # store() refuses a config that does not parse, where it matters
    block = doc.get("references") if isinstance(doc, dict) else None
    if block is None:
        return []
    roots = block.get("roots") if isinstance(block, dict) else None
    if not isinstance(roots, list) or not roots or not all(isinstance(r, str) and r.strip() for r in roots):
        die(
            f"{cfg}: references.roots must be a list of folders (relative to the project), e.g. "
            "references: {roots: [records/references]}",
            "invalid-file",
        )
    return [_paths()["ROOT"] / r.strip() for r in roots]


def reference_dir(reference_id: str) -> Path:
    """A reference's folder ("<tier>/<name>"): under data/references, else under the first declared root that holds
    it; data/references's when none does."""
    from evaluation_harness import _store  # noqa: PLC0415

    here = _paths()["REFERENCES"] / reference_id
    if _store.is_dir(here):
        return here
    return next((r / reference_id for r in reference_roots() if _store.is_dir(r / reference_id)), here)


def scored_against_dir(reference_id: str | None) -> Path | None:
    """Where what a run is scored against lives: a label set ("labels/<dataset>/<set>", under data/labels) or a
    reference ("<tier>/<name>", under data/references or a root the project declares); None when it is scored against
    nothing."""
    if not reference_id:
        return None
    if reference_id.startswith(LABELS_PREFIX):
        return _paths()["LABELS"] / reference_id[len(LABELS_PREFIX) :]
    return reference_dir(reference_id)


def refuse_unknown_reference(reference_id: str) -> None:
    """A project that declares where its references are (`references.roots`) has said where to look: a reference id found
    in none of them is refused, naming what was searched, and so is a label-set id (`labels/<dataset>/<set>`) that is not
    among the project's label sets, where a project that declares nothing only gets V16's note."""
    roots = reference_roots()
    if not roots or reference_found(reference_id):
        return
    if reference_id.startswith(LABELS_PREFIX):
        die(
            f"--reference {reference_id}: not found in data/labels (no label set "
            f"{reference_id[len(LABELS_PREFIX) :]}; the project declares references.roots in config.yaml, so an "
            "unknown id is refused). Name a label set that is there (evh label list), or make it first",
            "not-found",
        )
    searched = ["data/references", *(data_rel(r) for r in roots)]
    die(
        f"--reference {reference_id}: not found in {', '.join(searched)} (the project's references.roots in "
        "config.yaml). Name a reference that is there, or add the folder that holds it to references.roots",
        "not-found",
    )


def reference_found(reference_id: str) -> bool:
    """Whether what a run is scored against is under data/: a reference's folder, a label set's labels.json."""
    from evaluation_harness import _store  # noqa: PLC0415

    where = scored_against_dir(reference_id)
    if where is None:
        return False
    return (
        _store.is_file(where / "labels.json")
        if reference_id.startswith(LABELS_PREFIX)
        else _store.is_dir(where)
    )


def missing_reference_note(ref: str, runs: set[str]) -> str:
    """The note for a reference or label set imported runs were scored against and that is not here (V16's wording; validate
    and import-run say it alike). An importer keeps its reference where it likes, so the note says the harness cannot find
    it, not that it is gone (the podcast project keeps them under records/references/). A harness-scored run's is V30's
    failure, said once."""
    shown = sorted(runs)
    where = "data/labels" if ref.startswith(LABELS_PREFIX) else "data/references"
    return (
        f"V16 references: {len(runs)} run(s) scored against {ref}, which is not under {where} "
        f"({', '.join(shown[:3])}{', ...' if len(shown) > 3 else ''}): the harness cannot find it, so it cannot re-check "
        "what they measured; the import named it, and it may be kept elsewhere. To make it checkable here, promote it "
        "(evh reference promote)."
    )


def labels_reference(spec: str, dataset_id: str) -> str:
    """The reference_id a run scored against labels records, from `SET` or `DATASET/SET`; refused when the set is on
    another dataset (its item ids are that dataset's) or does not exist."""
    from evaluation_harness import _store  # noqa: PLC0415

    set_ds, _, name = spec.rpartition("/")
    set_ds = set_ds or dataset_id
    if set_ds != dataset_id:
        die(
            f"--labels {spec}: a set on {set_ds}, not {dataset_id}. Scoring reads labels by this dataset's item ids: "
            f"promote them (evh reference promote {dataset_id} --labels {spec} …) or label this dataset",
            "mismatch",
        )
    rid = f"{LABELS_PREFIX}{dataset_id}/{name}"
    d = scored_against_dir(rid)
    if d is None or not _store.is_file(d / "labels.json"):
        die(
            f"--labels {spec}: no label set at data/labels/{dataset_id}/{name} (evh label list {dataset_id})",
            "not-found",
        )
    return rid


#: Each dataset's items by id ({item_id: its file under materialized/<dataset>/}), kept while its record is unchanged
#: (path, mtime, size): a sheet asks for every item, and reading the record each time was quadratic (S1: 1,002 loads
#: of a 1,000-item record for one sheet). A few datasets at a time.
_ITEM_INDEX: OrderedDict[str, tuple[tuple, dict[str, str]]] = OrderedDict()
_ITEM_INDEX_MAX = 16


def _item_index(dataset_id: str) -> dict[str, str] | None:
    from evaluation_harness import _store  # noqa: PLC0415

    try:
        path = _paths()["DATASETS"] / f"{dataset_id_ok(dataset_id)}.json"
    except SystemExit:
        return None
    if not _store.is_file(path):
        return None
    st = _store.stat(path)
    stamp = (str(path), st.st_mtime_ns, st.st_size)
    hit = _ITEM_INDEX.get(dataset_id)
    if hit is not None and hit[0] == stamp:
        _ITEM_INDEX.move_to_end(dataset_id)
        return hit[1]
    try:
        ds = load_dataset(dataset_id)
    except SystemExit:
        return None
    index: dict[str, str] = {}
    for x in ds.get("items") or []:
        if x.get("item_id"):  # the first item with an id, as the search over the items found it
            index.setdefault(x["item_id"], x.get("source_path") or x["item_id"])
    _ITEM_INDEX[dataset_id] = (stamp, index)
    while len(_ITEM_INDEX) > _ITEM_INDEX_MAX:
        _ITEM_INDEX.popitem(last=False)
    return index


def item_path(dataset_id: str, item_id: str) -> Path | None:
    """Where an item's materialized copy is, or None when it is not materialized here."""
    from evaluation_harness import _store  # noqa: PLC0415

    index = _item_index(dataset_id)
    if index is None or item_id not in index:
        return None
    p = _paths()["MATERIALIZED"] / dataset_id / index[item_id]
    return p if _store.is_file(p) else None


#: The id a run records when it used the adapter bundled with the harness.
BUNDLED_ADAPTER_ID = "scripts/adapter.py"
#: The adapters that are the package's own, named by the id a system writes under `adapter:` and a run records: the
#: bundled one and the judge validation's (`evh scorer validate`). A project that pins the package has no such file
#: under its root, and the package's copy is the one that ran.
CORE_ADAPTER_IDS = (BUNDLED_ADAPTER_ID, "scripts/judge_validation.py")


def in_checkout() -> bool:
    """Whether this is a checkout of the eval-harness repository with its own data, rather
    than the package installed in a project. Only then do `<root>/..` and `<root>/../examples`
    mean anything: in a project, the root's parent is whatever directory the project sits in."""
    return (project_root() / "scripts").resolve() == CODE


def adapter_search_dirs() -> tuple[Path, ...]:
    """Where a recorded adapter id is looked for: the project, and in a checkout the
    repository root (the examples record `examples/<example>/adapter.py`)."""
    root = project_root()
    return (root, root.parent) if in_checkout() else (root,)


def resolve_adapter_path(spec: str | None) -> Path | None:
    """The file a run's recorded adapter id names, or None.

    Looked for under the project, its parent and `examples/` beside it (a checkout's
    layout), and, for the bundled adapter's id, in the package itself: a project that pins
    the package has no `scripts/adapter.py`, and every lookup that stopped at the project
    failed for it (rescore, silver-calibrate, the leaderboard's metric kinds, run-compare,
    the classification report's label parser). An imported run's id (`imported:<scorer id>`) names no file: its
    scorer id is free text, a paragraph long in one project, which a lookup by path refused with ENAMETOOLONG."""
    if not spec or spec.startswith("imported:"):
        return None
    # A core id names the package's own copy wherever a project runs it; a stray `scripts/adapter.py` under the
    # project is not the code that ran.
    core = CODE / spec.rpartition("/")[2] if spec in CORE_ADAPTER_IDS else None
    if core is not None and not in_checkout() and core.is_file():
        return core
    for base in adapter_search_dirs():
        cand = Path(spec) if Path(spec).is_absolute() else base / spec
        if cand.is_file():
            return cand
    if core is not None and core.is_file():
        return core
    return None


class ModuleNotLoadable(ImportError):
    """The file cannot be loaded as a module at all (no import spec for it)."""


def load_module(path: Path, name: str) -> Any:
    """Import the file at `path` as module `name`. It is registered in sys.modules BEFORE it
    runs, because a module-level @dataclass resolves its own module through sys.modules and an
    unregistered one makes that None. ModuleNotLoadable when there is no spec for the file;
    anything the module raises while running propagates."""
    import importlib.machinery  # noqa: PLC0415
    import importlib.util  # noqa: PLC0415
    import sys  # noqa: PLC0415

    class _FromSource(importlib.machinery.SourceFileLoader):
        # Compiled from the source every time, never from __pycache__: a .pyc is trusted while the source's
        # mtime (whole seconds) and size match, so a scorer edited within the second to a same-length value
        # (BONUS = 0.0 -> 0.5) ran its old code while the run recorded the new code's hash (RFC-022).
        def get_code(self, fullname):
            del fullname  # the loader passes it; the path is all this needs
            return compile(self.get_data(self.path), self.path, "exec", dont_inherit=True)

    loader = _FromSource(name, str(path)) if str(path).endswith(".py") else None
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    if spec is None or spec.loader is None:
        raise ModuleNotLoadable(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


#: Exit codes, one meaning each (RUNBOOK "Exit codes"), so a caller branches on the number and never
#: has to read the text: 2 was both a usage error and the cost cap, 1 both a refusal and "validate
#: found problems".
EXIT_OK = 0
EXIT_REFUSED = 1  # refused: `ERROR: <why>` on stderr, nothing done
EXIT_USAGE = 2  # an unknown command or argument; the usage is printed
EXIT_UNVALIDATED = 3  # a judge scorer that is not validated (--unvalidated runs it, labelled)
EXIT_STOPPED = 4  # stopped early (the cost cap, a failing judge call): partial results kept, resumable
EXIT_PARTLY = (
    5  # some of several runs failed (sweep) or were skipped (rescore --skip-refused); the others are kept
)
EXIT_PROBLEMS = 6  # the command's checks ran and some failed (validate, importer-check, arm-smoke, ...)
EXIT_NOTHING = 7  # it ran and measured nothing
EXIT_INTERNAL = 70  # an error nothing caught, in the harness or the project's code: a traceback on stderr
EXIT_TRY_LATER = 75  # try later: a server could not be reached, or a provider kept answering with an error it calls transient; the same command again resumes
EXIT_INTERRUPTED = 130  # Ctrl-C
EXIT_PIPE = (
    141  # the reader of its output closed the pipe (`evh … | head`): as a program ended by SIGPIPE reports
)


#: What kind of refusal it is (RUNBOOK, Refusals): the word in `ERROR (<kind>): ...`, which a script or an
#: agent reads instead of the message, so a message can be reworded without breaking it.
REFUSALS = {
    "not-found": "the dataset, run, arm, goal, file or other thing named does not exist",
    "bad-argument": "an option is missing, malformed, or not allowed with another",
    "would-overwrite": "what it would write is already there; it is never overwritten",
    "mismatch": "two things that must agree do not: datasets, hashes, a run and its system",
    "invalid-file": "a file the project wrote (a system, a scorer, a sheet, records) is malformed",
    "not-materialized": "the data is not on this machine: fetch or materialize it first",
    "not-enough": "too little to work on: too few items, arms or outputs",
    "nothing-measured": "the thing named is there and nothing it reads was measured (exit 7)",
    "not-public": "the text asked for is not shown on a public server or for a hidden dataset",
    "not-allowed": "a rule refuses it: a run that read a changed file, a closed round, a bind beyond this machine",
    "not-configured": "a key, a cost cap, a build ref, an endpoint or the project's store is not set",
    "failed": "something outside the command failed: an importer, a server, a hook, the warm-up",
    "missing-dependency": "a package or a part of the installation is missing",
    "over-budget": "a round's budget is spent (what its runs spent and its running commands reserved)",
    "old-format": "the project's data is in an older format than this release reads: run evh migrate",
}


#: Where a project keeps its data (RFC-025): `files` or `sqlite` (everything under data/ in one database). Two equal
#: choices and no default: a project names one (`evh init --store`, `store:` in config.yaml).
STORES = ("files", "sqlite")
STORE_CHOICE = """\
a project keeps its data in one of two stores, and has to name one:
  files   every run, label and score is a file under data/.
          They are kept in git: review in a pull request, history in git log.
  sqlite  the project's data is in one database file, data/project.sqlite.
          .gitignore leaves it out of git: one file to copy and deploy.
Name it with `evh init --store files|sqlite` for a new project, or `store: files` / `store: sqlite` in the project's
config.yaml. `evh data move` moves a project's data from one to the other later."""
_STORE_SEEN: list[Any] = []


def store() -> str:
    """The project's store: `EVAL_STORE`, else `store` in its config.yaml; a project that names none is refused."""
    env = os.environ.get("EVAL_STORE", "").strip()
    root = _paths()["ROOT"]
    # Asked for every path a reader touches (25,000 times a comparison), so the answer is kept for the process: a
    # stat of config.yaml on each call was 8 ms of every inspector answer (budget-check, 2026-11-06), and building the
    # system's path to compare was most of the 2.4 µs a call still cost (architecture review): the key is the
    # setting and the root object, which _paths keeps until the project moves. A project changes its store with
    # data-migrate, between processes; a test that rewrites config.yaml calls _outputs.reset(), which forgets it.
    if _STORE_SEEN and _STORE_SEEN[0] == env and _STORE_SEEN[1] is root:
        return str(_STORE_SEEN[2])
    cfg = root / "config.yaml"
    try:
        mtime = cfg.stat().st_mtime_ns if not env else None
    except OSError:
        mtime = None
    if env:
        chosen, where = env, "EVAL_STORE"
    else:
        named, where = None, f"store in {cfg}"
        if mtime is not None:
            import yaml  # noqa: PLC0415

            try:
                doc = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                doc = {}
            named = doc.get("store") if isinstance(doc, dict) else None
        if not named:
            die(f"{cfg} names no store.\n{STORE_CHOICE}", "not-configured")
        chosen = str(named)
    if chosen not in STORES:
        said = f"{where}: {chosen!r} is not a store, one of {', '.join(STORES)}"
        if env:
            die(said, "bad-argument")
        die(said, "invalid-file")
    _STORE_SEEN[:] = [env, root, chosen]
    return chosen


class Refusal(SystemExit):
    """A command's refusal as `die` raises it: its `kind` (one of REFUSALS) and `message`, beside the exit's text,
    the `ERROR (<kind>): message` line the command prints."""

    def __init__(self, message: str, kind: str) -> None:
        super().__init__(f"ERROR ({kind}): {message}")
        self.kind = kind
        self.message = message


def die(msg: str, kind: str) -> NoReturn:
    """Refuse: `ERROR (<kind>): msg` on stderr, exit 1, `kind` one of REFUSALS. Every command refuses
    this way; four printed their refusal to stdout instead, where a caller reading stderr saw nothing."""
    if kind not in REFUSALS:
        raise ValueError(f"no refusal kind {kind!r}: one of {', '.join(REFUSALS)}")
    raise Refusal(msg, kind)


def reference_texts(root: Path, dataset_id: str, tier: str = "gold") -> list[Path]:
    """A reference directory's item files, sorted. Refuses when the directory is missing, or holds
    only its manifest.json: a repository may commit a reference's checksums and not its texts
    (V16), which come with the public data. Read as empty, every arm matched nothing and the
    report tools printed zeros as if they were results."""
    from evaluation_harness import _store  # noqa: PLC0415

    if not _store.is_dir(root):
        die(f"no {tier} references at {root}", "not-found")
    files = sorted(_store.glob(root, "*.txt"))
    if not files and _store.is_file(root / "manifest.json"):
        die(
            f"the {tier} references for {dataset_id} are not on this machine: {root} holds their "
            "checksums only (manifest.json). Fetch the dataset first, as the eval's README and "
            "docs/REPRODUCE.md say (`make data EXP=<eval>`, or the example's fetch.py).",
            "not-materialized",
        )
    return files


def evh_prog() -> str | None:
    """`evh <command>` for the script running now, as `--help` should name it (None: argparse's
    own, the script's file name, for a script that is no evh command)."""
    import os  # noqa: PLC0415

    try:
        from evaluation_harness.cli import COMMANDS  # noqa: PLC0415
        from evaluation_harness.ops.grammar import line_of  # noqa: PLC0415
    except ImportError:
        return None
    me = os.path.basename(sys.argv[0] if sys.argv else "")
    typed, command = os.environ.get("EVH_LINE"), os.environ.get("EVH_COMMAND", "")
    if typed and command in COMMANDS and COMMANDS[command][0] == me:  # the line as evh was given it (RFC-043)
        return f"evh {typed}"
    return next((f"evh {line_of(name)}" for name, (script, *_r) in COMMANDS.items() if script == me), None)


def no_options(doc: str | None, *flags: str) -> Any:
    """The command line of a command that takes no arguments but `flags` (each an on/off
    switch): -h/--help prints `doc`, anything else is refused with exit 2. Seven commands
    checked for --help by hand and ignored every other argument, so `validate --strict`
    ran the plain validation and said nothing."""
    import argparse  # noqa: PLC0415

    ap = argparse.ArgumentParser(
        prog=evh_prog(), description=doc, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    for flag in flags:
        ap.add_argument(flag, action="store_true")
    return ap.parse_args()


# ── what a metric MEANS ──────────────────────────────────────────────────────
# These lived in leaderboard.py, which used them to pick a sort key and to warn
# when someone ranked on a descriptive metric. compare_runs.py had no idea they
# existed and judged every metric with one hardcoded direction:
#
#     verdict = "better" if d > 0 else "worse"
#
# So a run that got FASTER was reported "worse", and one that got more EXPENSIVE
# would have been reported "better". Two scripts in the same harness disagreed
# about what a number means, which is worse than either being wrong alone —
# whichever one you read last is the one you believe.

#: Lower is better. Cost and token counts.
COST_KEYS = (
    "total_cost_usd",
    "cost_usd",
    "total_tokens_in",
    "total_tokens_out",
    "tokens_in",
    "tokens_out",
)
#: Lower is better. Wall time.
SPEED_KEYS = ("latency_ms", "latency_s")
#: Lower is better. Error rates: the share of what was got wrong (word, character, diarization). A project's own
#: rate is declared (`METRIC_DIRECTIONS`, a goal's `direction`); these three are named here because the harness's
#: examples and the owner projects record them and a rate going up is worse in every one.
ERROR_RATE_KEYS = ("wer", "cer", "der")
#: Neither better nor worse: they say what the output WAS, not whether it was
#: good. Ranking by one puts the most verbose arm on top — which is how a
#: leaderboard ends up confidently answering the wrong question. Comparing two
#: of them and calling the bigger one "better" is the same error, per-metric.
#: `reasoning_tokens` too, as every committed run that records it declares: how long a model
#: thought, which its cost already counts.
DESCRIPTIVE_KEYS = ("output_words", "output_chars", "lines", "chars", "n_items", "reasoning_tokens")


#: Per-item columns a run records that are bookkeeping, not a measurement: judge_score marks
#: whether each judge shares the judged arm's model family (`self_family_<judge>`), and
#: evh run create whether an item was replayed by --resume (`resumed`, whose mean is the share
#: replayed). They stay in the record; no table, menu or spread lists them as metrics.
BOOKKEEPING_PREFIXES = ("self_family_", "resumed", "failed")


def lower_is_better(metric: str) -> bool:
    """Whether the NAME of ``metric`` says a decrease is an improvement (cost, tokens, latency, an error rate). The
    last resort of `_runs.direction`, which every reader asks: a goal and the runs' own declarations come first."""
    return (
        metric in COST_KEYS
        or metric in SPEED_KEYS
        or metric in ERROR_RATE_KEYS
        or metric.startswith("total_tokens")
    )


def is_descriptive(metric: str) -> bool:
    """Whether ``metric`` describes the output rather than judging it.

    A direction cannot be assigned to these, so callers must say "changed"
    rather than "better" or "worse".
    """
    return metric in DESCRIPTIVE_KEYS


def verdict_for(
    metric: str,
    delta: float,
    kinds: dict[str, str] | None = None,
    *,
    runs: Iterable[tuple[Path, dict]] = (),
    goals: dict | None = None,
    dataset: str | None = None,
) -> str:
    """ "better" / "worse" / "changed" / "identical" for ``delta`` on ``metric``.

    The one place that decides what a movement MEANS, by which way is better (`_runs.direction`: a goal, then what
    the runs record, then the name table). Descriptive metrics get "changed" on purpose: calling a longer output
    "better" is a claim the number cannot support, and it is exactly the claim a reader will take away.
    A caller passes the `runs` the movement is between (and the `kinds` their adapters declare today) so that a
    goal's or an adapter's declaration decides, not the name alone: without them every example metric was judged
    by the sign of the delta alone.
    """
    if delta == 0:
        return "identical"
    from evaluation_harness._runs import direction  # noqa: PLC0415

    which = direction(metric, dataset=dataset, runs=runs, goals=goals, kinds=kinds)
    if which == "neutral":
        return "changed"
    improved = delta < 0 if which == "lower" else delta > 0
    return "better" if improved else "worse"


def classify_metrics(extra_kinds: dict[str, str] | None = None) -> dict[str, str]:
    """metric -> "cost" | "speed" | "descriptive" | "quality", with adapter overrides.

    The built-in tuples only know the metrics the bundled adapter emits. An example that
    brings its own scorer brings its own vocabulary — `compression`, `length_vs_reference`,
    `summary_words` are descriptive; `grounding` and `rouge*` are quality — and the core
    cannot know that.

    It showed up as a wrong answer rather than a missing feature: the first real sweep
    ranked ten models by `compression`, because the sort key defaults to the first metric
    not otherwise classified and `compression` sorts before `grounding` and `rouge1`. The
    leaderboard's own "you are ranking on a descriptive metric" warning stayed silent,
    because by its tuples compression was a quality metric.
    """
    kinds: dict[str, str] = {}
    for k in COST_KEYS:
        kinds[k] = "cost"
    for k in SPEED_KEYS:
        kinds[k] = "speed"
    for k in DESCRIPTIVE_KEYS:
        kinds[k] = "descriptive"
    if extra_kinds:
        kinds.update(extra_kinds)
    return kinds
