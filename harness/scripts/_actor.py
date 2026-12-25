"""Who acted (RFC-027 D1): a person, or an agent and the person it acted for, on every record a command writes.

    evh run promote R --reason "..." --by person:ana
    EVH_ACTOR=agent:fleet EVH_FOR=person:ana evh run create --system c --dataset d

The actor is a recorded claim, not an identity: `from` says where it came from (`flag`, `environment`, `terminal`,
`api`). In order: a command's `--by` (`person:NAME`, `agent:NAME`, or a bare name, a person); else `EVH_ACTOR`,
with `EVH_FOR` required for an agent; else the operating-system user, a `person` when stdin is a terminal and
`unknown` when it is not (an agent's shell, a script, CI, a job: a job carries `EVH_ACTOR_FROM`, where its starter got the name). A decision (promote, roll back, close a round,
unseal) refuses an `unknown` actor.
"""

from __future__ import annotations

import argparse
import contextlib
import contextvars
import getpass
import os
import sys
from collections.abc import Iterator
from typing import Any

from evaluation_harness._common import die

TYPES = ("person", "agent")
ORIGINS = ("api", "flag", "environment", "terminal")  # what a job's EVH_ACTOR_FROM may say
_FLAG: list[str] = []  # the value of this process's --by, set by the option's action
# An API call's actor, for the thread that serves it: the server's own process has no --by and no EVH_ACTOR of the
# caller's, and its terminal user is not who sent the call.
_CALL: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("evh_api_actor", default=None)


class _By(argparse.Action):
    """`--by`: kept as the command's own value and as this process's actor."""

    def __call__(self, parser: Any, namespace: Any, values: Any, _option: Any = None) -> None:
        setattr(namespace, self.dest, values)
        _FLAG[:] = [str(values)]
        # The commands this one starts (sweep's runs, round-close's promotion) act for the same actor.
        if str(values).strip():
            kind, name = _parse(str(values), "--by")
            os.environ["EVH_ACTOR"] = f"{kind}:{name}"


def add_by(
    ap: argparse.ArgumentParser, help: str | None = None, required: bool = False, default: Any = None
) -> None:
    """Give a writing command `--by` (who acted): `person:NAME`, `agent:NAME` (with EVH_FOR), or a bare name."""
    ap.add_argument(
        "--by",
        action=_By,
        required=required,
        default=default,
        help=help
        or "who acted: person:NAME, or agent:NAME with EVH_FOR=person:NAME (default: EVH_ACTOR, else this "
        "terminal's user; with no terminal, unknown)",
    )


def _parse(text: str, where: str) -> tuple[str, str]:
    kind, sep, name = text.strip().partition(":")
    if not sep:
        return "person", text.strip()
    if kind not in TYPES or not name.strip():
        die(f"{where} {text!r}: person:NAME or agent:NAME", "bad-argument")
    return kind, name.strip()


def _os_user() -> str:
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return "unknown"


@contextlib.contextmanager
def calling(by: str, for_: str | None = None) -> Iterator[None]:
    """An API call's actor while it is served: `by` (person:NAME or agent:NAME) and, for an agent, `for_`
    (person:NAME), both checked by the server; recorded as `from: api`."""
    kind, name = _parse(by, "by")
    who: dict[str, Any] = {"type": kind, "name": name, "from": "api"}
    if kind == "agent":
        k, n = _parse(for_ or "", "for")
        if k != "person":
            die(f"for {for_!r}: an agent acts for a person (person:NAME)", "bad-argument")
        who["for"] = n
    token = _CALL.set(who)
    try:
        yield
    finally:
        _CALL.reset(token)


def actor() -> dict[str, Any]:
    """This process's actor: {"type", "name", "for", "from"} (`for` only for an agent); an API call's, while one is
    served (`calling`)."""
    if (served := _CALL.get()) is not None:
        return dict(served)
    flag = _FLAG[0] if _FLAG else None
    env = os.environ.get("EVH_ACTOR", "").strip()
    if flag:
        kind, name = _parse(flag, "--by")
        source = "flag"
    elif env:
        kind, name = _parse(env, "EVH_ACTOR")
        # A job is started with where its name came from (an API call, or the starting command's own flag, environment or
        # terminal), recorded as that and not as the environment of the process that runs the job.
        origin = os.environ.get("EVH_ACTOR_FROM", "").strip()
        source = origin if origin in ORIGINS else "environment"
    else:
        terminal = sys.stdin is not None and sys.stdin.isatty()
        return {"type": "person" if terminal else "unknown", "name": _os_user(), "from": "terminal"}
    out: dict[str, Any] = {"type": kind, "name": name, "from": source}
    if kind == "agent":
        whom = os.environ.get("EVH_FOR", "").strip()
        if not whom:
            die(
                f"an agent ({name}) acts for a person: set EVH_FOR=person:NAME (the operator who asked for this task)",
                "bad-argument",
            )
        k, n = _parse(whom, "EVH_FOR")
        if k != "person":
            die(f"EVH_FOR {whom!r}: an agent acts for a person (person:NAME)", "bad-argument")
        out["for"] = n
    return out


def persons_own(flag: str) -> None:
    """Refuse an agent a flag that is a person's own call (RFC-029: reading a test side that can show nothing)."""
    if actor().get("type") == "agent":
        die(f"{flag} is the person's own call: an agent cannot make it (RFC-029)", "not-allowed")


def said(who: dict[str, Any] | None) -> str:
    """A recorded actor in words, after "by": its name (and whom an agent acted for)."""
    if not isinstance(who, dict) or not who.get("name"):
        return "?"
    return f"{who['name']}" + (f" for {who['for']}" if who.get("for") else "")


def require_named(what: str) -> dict[str, Any]:
    """The actor of a decision: refused when unknown (owner, 2026-11-09), saying how to name one."""
    a = actor()
    if a["type"] == "unknown":
        die(
            f"{what} is a decision and needs who made it: pass --by person:NAME, or set EVH_ACTOR=person:NAME (an "
            "agent: EVH_ACTOR=agent:NAME with EVH_FOR=person:NAME, the operator who asked). With no terminal the "
            f"harness cannot tell who you are (it saw {a['name']!r}).",
            "not-allowed",
        )
    return a


def stated(who_needed: str = "") -> str | None:
    """The actor as it was said, in the words it was said in: this process's `--by`, else EVH_ACTOR (a job's `by` is set
    there), else None: the terminal's user is no statement. A command that records who labelled or promoted passes
    `who_needed` (its name), and nobody having said is refused."""
    raw = _FLAG[0] if _FLAG else os.environ.get("EVH_ACTOR", "").strip()
    if not raw and who_needed:
        die(f"{who_needed} records who acted: pass --by person:NAME (or a bare name)", "bad-argument")
    return raw or None
