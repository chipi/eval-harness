"""`evh <command>`: the harness as an installed tool.

Every command runs the same script `make <target>` runs in a checkout, with the same
arguments, so the two cannot drift: this file only maps names to scripts. The scripts
import each other as the package (`from evaluation_harness._common import ...`), so
nothing of theirs goes on sys.path and a project's own `stats.py` stays the project's.

Where the data lives is the PROJECT's business, not the package's:
  EVAL_HOME       the project root (default: the nearest directory up from here with data/)
  EVAL_DATA_DIR   the data root, relative to EVAL_HOME (default: data)
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import contextlib
import os
import runpy
import sys
import traceback
from collections.abc import Callable
from pathlib import Path

from evaluation_harness._console import degrade_unencodable

HERE = Path(__file__).resolve().parent

#: command -> (script, one line of help). Names follow the Makefile targets.
COMMANDS = {
    "init": (
        "init_project.py",
        "start a project: --store files|sqlite (required), data folders, a .gitignore, AGENTS.md; --tutorial adds the GUIDE's kit",
    ),
    "skills": (
        "skills_install.py",
        "copy the agent skills (evaluate, compare, promote) into .claude/skills/ or --target",
    ),
    "check-env": ("env_check.py", "check the Python environment and keys"),
    "docs": (
        "docs.py",
        "the docs that ship with the package (upgrading, runbook, integration): their paths and the docs site; --print shows one",
    ),
    "capture-scrub": (
        "capture_scrub.py",
        "run the project's own scrubber over a capture's records, and record it",
    ),
    "job-start": (
        "jobs_start.py",
        "start an operation as a job: detached, with its locks, log and state (RFC-026)",
    ),
    "job-list": ("jobs_status.py", "the jobs, or one job: its state, what it waits for, how it ended"),
    "job-logs": ("jobs_logs.py", "a job's log, from a byte on, or followed until it ends"),
    "job-stop": ("jobs_stop.py", "stop a job: its process group, cancelled"),
    "job-resume": ("jobs_resume.py", "resume a stopped or lost run job, as a new job"),
    "openapi": ("openapi_doc.py", "the API's OpenAPI 3.1 description, made from the operations, as JSON"),
    "catalog-serve": ("catalog_serve.py", "serve the catalog and the run inspector on 127.0.0.1"),
    "mcp-serve": (
        "mcp_server.py",
        "the project's read commands as MCP tools for an agent (stdio, or --http for a team); a local server also has study-ask and study-tell, which write a study and run its trial: --no-agent-tools leaves them out",
    ),
    "self-test": (
        "self_check.py",
        "does the installed harness work here? (in a checkout: the full test suite)",
    ),
}
# The commands made from the model's operations (RFC-032): one script runs each, told which by EVH_COMMAND. The ops
# package imports no project code, so reading it here loads no .env early.
from evaluation_harness import ops as _ops  # noqa: E402
from evaluation_harness.ops import grammar as _grammar  # noqa: E402
from evaluation_harness.ops import removed as _removed  # noqa: E402

COMMANDS.update({name: ("op_command.py", op.about) for name, op in _ops.OPS.items()})


#: What a newcomer runs first, in order (tutorial 1 and the GUIDE): (command as typed, what it does).
START_HERE = (
    ("evh init --store files", "make a project here: folders, config, an AGENTS.md"),
    ("evh dataset create D --source-dir DIR", "freeze a folder of items as a dataset"),
    ("evh dataset materialize D", "fetch the dataset's items onto this machine"),
    (
        "evh run create --system S --dataset D --dry-run",
        "what a run would do and cost; without --dry-run it runs",
    ),
    ("evh dataset leaderboard D", "which arm leads on the dataset"),
    ("evh catalog serve", "browse the results in a browser on 127.0.0.1"),
    ("evh docs", "where the runbook, the upgrade notes and the integration guide are"),
)


def resolve(argv: list[str]) -> tuple[str, list[str], str] | None:
    """The command a line names, its arguments and the line as typed (RFC-043); None when the words name none.

    A shared verb (`history`) hands its one operation the domain as its first argument. Only a line names a command: an
    id (`dataset-create`) is what the other surfaces call it."""
    lines = _grammar.lines()
    word, rest = argv[0], argv[1:]
    if word == "check" and "--env" in rest:
        rest.remove("--env")
        return lines["check --env"], rest, "check --env"
    if word in _grammar.ROOT and word in lines:
        return lines[word], rest, word
    if word in _grammar.domains() and rest and f"{word} {rest[0]}" in lines:
        line = f"{word} {rest[0]}"
        name = lines[line]
        return name, ([word, *rest[1:]] if name in _grammar.SHARED else rest[1:]), line
    return None


def _unknown(argv: list[str]) -> str:
    import difflib  # noqa: PLC0415

    word = argv[0]
    verb = argv[1] if len(argv) > 1 else ""
    # A 0.8.3 name is refused with its replacement; an old name that is a domain now (`run`, `capture`) is one only
    # when no verb of the domain follows.
    if word in _removed.RENAMED and not (word in _grammar.domains() and verb and not verb.startswith("-")):
        return (
            f"evh: `{word}` was renamed in 0.9.0: use `evh {_removed.RENAMED[word]}` "
            "(harness/docs/UPGRADING.md, 0.8.3 to 0.9.0)"
        )
    if word in _grammar.domains():
        near = difflib.get_close_matches(verb, [v for v, _ in _grammar.verbs(word)], n=1)
        typed, guess = f"{word} {verb}", f"{word} {near[0]}" if near else ""
    else:
        near = difflib.get_close_matches(word, [*_grammar.domains(), *_grammar.ROOT], n=1)
        typed, guess = word, near[0] if near else ""
    hint = f"did you mean `evh {guess}`?" if guess else "`evh --help` lists them"
    return f"evh: no command `{typed}`; {hint}"


def _about(name: str) -> str:
    return COMMANDS[name][1] if name in COMMANDS else ""


def _domain_usage(domain: str) -> str:
    verbs = _grammar.verbs(domain)
    width = max(len(v) for v, _ in verbs)
    rows = "\n".join(f"  {v:<{width}}  {_about(c)}" for v, c in verbs)
    return f"usage: evh {domain} <verb> [args]\n\nverbs:\n{rows}\n\n`evh {domain} <verb> --help` for a verb's own options."


def _usage() -> str:
    from evaluation_harness._version import __version__  # noqa: PLC0415

    width = max(
        len(d) for d in [*_grammar.domains(), *(f"evh {r}" for r in _grammar.ROOT), "evh check --env"]
    )
    contexts = "\n\n".join(
        f"{context}: {about}\n"
        + "\n".join(f"  {d:<{width}}  {', '.join(v for v, _ in _grammar.verbs(d))}" for d in domains)
        for context, about, domains in _grammar.CONTEXTS
    )
    lines = _grammar.lines()
    root = "\n".join(f"  {'evh ' + r:<{width}}  {_about(lines[r])}" for r in _grammar.ROOT)
    root += f"\n  {'evh check --env':<{width}}  {_about(lines['check --env'])}"
    start = "\n".join(f"  {cmd}\n      {what}" for cmd, what in START_HERE)
    return (
        f"evaluation-harness {__version__}\n\nusage: evh <domain> <verb> [args], or evh <root verb> [args]\n\n"
        f"Start here (the first hour, in order; tutorial 1 and the GUIDE walk it):\n{start}\n\n"
        f"The project and the harness:\n{root}\n\n"
        f"{contexts}\n\n"
        f"`evh <domain>` lists its verbs; `evh <domain> <verb> --help` gives a command's own options.\n"
        f"Data: EVAL_HOME (project root, default: the nearest directory up with data/), EVAL_DATA_DIR (default: data), EVAL_GOALS_DIR (default: <data>/goals)."
    )


def main(argv: list[str] | None = None) -> int:
    """Dispatch evh commands to their scripts."""
    degrade_unencodable()
    # No script directory on sys.path: the scripts import the package (evaluation_harness.*), and a
    # bare `stats` or `adapter` in a project is the project's own.
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(_usage())
        return 0
    if argv[0] in ("-V", "--version", "version"):
        from evaluation_harness._version import __version__  # noqa: PLC0415

        print(__version__)
        return 0
    if argv[0] in _grammar.domains() and argv[1:2] in ([], ["-h"], ["--help"]):
        print(_domain_usage(argv[0]))
        return 0
    found = resolve(argv)
    if found is None:
        print(_unknown(argv), file=sys.stderr)
        return 2
    name, rest, line = found
    script = HERE / COMMANDS[name][0]
    # Before anything imports _common: it loads the project's .env at import, only for a harness
    # command, which it tells by argv[0]. Imported first, under the venv's bin/evh, it loaded none.
    sys.argv = [str(script), *rest]
    begin(name, line)

    def run() -> None:
        _current_format(name, rest)
        runpy.run_path(str(script), run_name="__main__")

    return guarded(run, line)


#: Commands that need no project in this release's format: what makes one, what brings one forward, and what reads none.
_ANY_FORMAT = frozenset({"init", "migrate", "docs", "openapi", "self-test", "skills", "check-env"})


def _current_format(name: str, rest: list[str]) -> None:
    """Refuse a project whose data is at another format before the command does anything (its --help is not refused):
    the operations refuse it themselves, and this covers the commands that are not operations (the servers, the job
    commands) and an operation's own text printer."""
    if name in _ANY_FORMAT or any(a in ("-h", "--help") for a in rest):
        return
    from evaluation_harness import _format  # noqa: PLC0415

    _format.require_stamped()


def begin(name: str, line: str) -> None:
    """What a harness command's process sets up once its argv[0] is a script of the package (which makes `_common` load
    the project's .env when it is imported): the command's name and line in the environment, the warning of a stray
    EVAL_HOME, the p-cache. The command line and a job's worker both begin so."""
    os.environ["EVH_LINE"] = line  # the command as typed, which its --help names
    # The scripts' "next, run this" hints read it: `evh …` here, `make …` in a checkout.
    os.environ["EVAL_VIA_EVH"] = "1"
    os.environ["EVH_COMMAND"] = name  # which operation op_command.py runs
    from evaluation_harness._common import stray_home, use_p_cache  # noqa: PLC0415

    if note := stray_home():
        print(note, file=sys.stderr)
    # Every estimated p kept in the project's ignored .cache/, as `evh mcp serve` keeps them: each command is a new
    # process, and without it `goals` right after `catalog` drew every test again (PLAN_0.8.0 S1, 142 s at 1,000
    # items). EVH_P_CACHE names another file; an empty value turns it off.
    use_p_cache()


def guarded(run: Callable[[], object], line: str) -> int:
    """`run()` as a command's process ends: the exit code it exits with, a refusal's message on stderr (exit 1, or 7 when
    it measured nothing), an interrupt's 130, an error nothing caught told apart by its traceback and 70."""
    from evaluation_harness._common import (  # noqa: PLC0415
        EXIT_INTERNAL,
        EXIT_INTERRUPTED,
        EXIT_NOTHING,
        EXIT_PIPE,
        EXIT_REFUSED,
    )

    try:
        run()
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        print(code, file=sys.stderr)
        nothing = getattr(exc, "kind", None) == "nothing-measured" or str(code).startswith(
            "ERROR (nothing-measured)"
        )
        return EXIT_NOTHING if nothing else EXIT_REFUSED
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # The reader took what it wanted and closed the pipe (`evh … | head`): no traceback, and nothing more is written
        # to it. Python flushes stdout once more as it exits, which would raise again: point it at nowhere first.
        with contextlib.suppress(OSError, ValueError):
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_PIPE
    except Exception:  # noqa: BLE001 -- anything uncaught, told apart from a refusal (1) by its number
        traceback.print_exc()
        print(
            f"evh {line}: stopped by an error nothing caught (exit {EXIT_INTERNAL}); the traceback above says "
            "where: the harness, or the project's own code (an adapter, a scorer)",
            file=sys.stderr,
        )
        return EXIT_INTERNAL
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
