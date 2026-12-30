#!/usr/bin/env python3
"""evh mcp serve: the harness's reads as MCP tools, for an agent (RFC-018, RFC-032 step 9).

    evh mcp serve                       # stdio, the project the working directory is in
    evh mcp serve --project path/to/project

An MCP client (Claude Code, Claude Desktop, any agent) starts this as a stdio server. Its tools are the read operations of
the harness (the `evh` commands that read; the same names as the command line and the API's resources): the catalog's views, the rounds,
the runs, the statistics. Each call is answered in the server's own process, from the data the project holds, and the answer
is the operation's result, structured: `{"command", "version", "result"}`. Every tool but two only reads. A local server
(never --public) also offers the agent sampler's `study-ask` and `study-tell`, which write the study, and `study-tell` runs
its next trial (and spends); `--no-agent-tools` leaves them out, and --public never has them. The server keeps what it
computed in memory, for as long as the data is what it was computed from, and the paired tests of the goals in the
project's ignored .cache/.

For Claude Code, in the project:  claude mcp add evh -- evh mcp serve
"""

import contextlib
import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import argparse
import contextvars
import functools
import json
import os
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evaluation_harness import ops as _ops  # the model's operations (RFC-032), no project code
from evaluation_harness._cmdline import (
    MAX_VALUE,
    MAX_VALUES,
    PATH_VARS,
    TIMEOUT_S,
    kill_group,
    public_error,
    run_operation,
)

HERE = Path(__file__).resolve().parent
MAX_OUT = 1_000_000

#: Tools that write, for the agent sampler of a study alone (owner, 2026-11-09, RFC-029): offered by a local server
#: only, never a public one, and named as not read-only. They are work operations, each run as its own process
#: (_cmdline.run_operation), as a job's is: never its body in the server's. Every other write is the command line's or a
#: job's.
AGENT_TOOLS = ("study-ask", "study-tell")

NOT_TOOLS = {
    "job-start": "starts a job: the agents act through the command line or the API (RFC-026)",
    "job-list": "the jobs of this machine's project, not its data",
    "job-logs": "a job's log, which can hold anything its command printed",
    "job-stop": "stops a job",
    "job-resume": "starts a job",
    "init": "writes a project",
    "skills": "writes the skills into a project",
    "check-env": "reads the environment and keys, not the project",
    "docs": "points at the package's own docs, not the project",
    "capture-scrub": "runs a project's command and writes",
    "catalog-serve": "never returns",
    "self-test": "runs the test suite",
    "mcp-serve": "this server",
    "openapi": "the API's own description, made from the operations (RFC-032)",
}
NOT_TOOLS.update(
    dict.fromkeys(
        (op.name for op in _ops.of_kind("edit", "decision", "work") if op.name not in AGENT_TOOLS),
        "a write of the model: the command line, or its API resource (RFC-032)",
    )
)

#: The request body the HTTP endpoint reads (--max-body): a tool call is a few hundred bytes, and
#: the SDK's 4 MiB default let a few parallel bodies take the container past its memory limit.
MAX_BODY = 64 * 1024
#: --public: the answers kept, by their total size (least recently used out first).
#: Counted as the answers' text; resident memory measured ~5x that (the parsed structured content
#: beside it), so 16 MB here is ~80 MB of the container's 384 (an independent review, 2026-10-29).
ANSWERS_BYTES = 16 * 1024 * 1024
#: An answer kept is dropped after an hour: a view's default period (the last 14 days) moves with
#: the date, and a server runs for days.
ANSWERS_TTL = 3600


#: What the log line leaves out of a call: who made it (its address, its user agent). The hooks
#: get both (analytics count a visitor by them); a log is kept and read by more hands.
PRIVATE = ("client", "agent")


def _log(**fields) -> None:
    """One JSON line per call on stderr (the deployment's log collector reads it)."""
    print(
        json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}),
        file=sys.stderr,
        flush=True,
    )


class Hooks:
    """A deployment's observability (`--hooks`, the inspector's shape: catalog_serve.load_hooks):
    `start(info)`, `request(info)` after each call, `error(exc, info)`, and `routes` ({path:
    fn(query) -> (status, content_type, body)}, served beside the endpoint, not under it). A hook
    that raises is reported on stderr and never breaks the call it observes."""

    def __init__(self, obj=None):
        self.obj = obj

    def __call__(self, name: str, *args) -> None:
        fn = getattr(self.obj, name, None) if self.obj is not None else None
        if callable(fn):
            try:
                fn(*args)
            except Exception as exc:  # noqa: BLE001 -- a hook never breaks the call it observes
                print(f"hooks.{name} failed: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    def routes(self) -> dict:
        """The hooks' own routes, {path: fn(query) -> (status, content_type, body)}."""
        r = getattr(self.obj, "routes", None) if self.obj is not None else None
        r = r() if callable(r) else r
        return r if isinstance(r, dict) else {}


def _client(ctx, header: str | None) -> tuple[str, str]:
    """(the caller's address, its user agent) from the HTTP request; ("", "") over stdio. A header
    names the caller only when the deployment says so (--client-header), behind a proxy that sets it."""
    req = getattr(ctx, "request", None)
    if req is None:
        return "", ""
    peer = req.client.host if req.client else ""
    addr = ip_or_none(req.headers.get(header) if header else None) or peer
    return addr[:64], req.headers.get("user-agent", "")[:120]


def ip_or_none(value: str | None) -> str | None:
    """The value when it is an IP address, else None: a header that holds anything else (text,
    a value made up per request) never names a caller."""
    import ipaddress  # noqa: PLC0415

    try:
        return str(ipaddress.ip_address((value or "").strip()[:64]))
    except ValueError:
        return None


def caller_key(addr: str) -> str:
    """Whom the rate counts: an IPv4 address, or an IPv6 address's /64 (one host holds a whole
    /64, and rotating within it must not reset the count)."""
    import ipaddress  # noqa: PLC0415

    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return addr
    if ip.version == 6 and ip.ipv4_mapped:  # ::ffff:a.b.c.d is that IPv4 caller, not a /64 they share
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 else str(ip)


def read_ops(public: bool) -> list[Any]:
    """The registry's reads this server offers: every read, but those a public server does not offer (`public_dropped`)."""
    return [op for op in _ops.of_kind("read") if not (public and op.public_dropped)]


def tools_for(public: bool, agent_tools: bool = True) -> tuple:
    """The tools this server offers: a read operation each, named as the operation (the name the command line and the API
    use), and for a local server the agent sampler's two (unless `agent_tools` is off)."""
    return tuple(op.name for op in read_ops(public)) + (() if public or not agent_tools else AGENT_TOOLS)


def tool_schema(op: Any, public: bool) -> dict:
    """An operation's input as the tool's JSON Schema: the parts of its route, then its own inputs (and the inputs of which
    a call names one, `anyOf`). An input the command line names otherwise (RFC-043 section 2) has that name here."""
    own = op.schema(public)
    parts = op.path_params()
    named = _argument_names(op)
    return {
        "type": "object",
        "properties": {
            **{p: {"type": "string", "description": f"the {p.replace('_', ' ')}'s id"} for p in parts},
            **{named.get(k, k): v for k, v in own["properties"].items()},
        },
        "required": [*parts, *(named.get(k, k) for k in own["required"])],
        **(
            {"anyOf": [{"required": [named.get(k, k) for k in s["required"]]} for s in own["anyOf"]]}
            if "anyOf" in own
            else {}
        ),
        "additionalProperties": False,
    }


def _argument_names(op: Any) -> dict[str, str]:
    """{input: the tool's argument} for the inputs whose option RFC-043 renamed (goal-leaderboard's `top` is `limit`)."""
    from evaluation_harness.ops import grammar  # noqa: PLC0415

    return {n: grammar.option(op.name, n)[2:].replace("-", "_") for n in op.inputs if n in grammar.OPTION}


def inputs_of(op: Any, arguments: dict) -> tuple[dict, dict]:
    """A call's arguments as the operation takes them: (the route's parts, its inputs by their own names)."""
    back = {v: k for k, v in _argument_names(op).items()}
    parts = {p: arguments[p] for p in op.path_params()}
    return parts, {back.get(k, k): v for k, v in arguments.items() if k not in parts}


def check_arguments(op: Any, arguments: dict, public: bool) -> None:
    """A call's arguments against the tool's schema: a name the schema does not have, a missing one, a wrong type, a value
    longer than any input takes, are refused before anything runs. ValueError says which."""
    import jsonschema  # noqa: PLC0415

    schema = tool_schema(op, public)
    try:
        jsonschema.validate(arguments, schema)
    except jsonschema.ValidationError as exc:
        unknown = sorted(set(arguments) - set(schema["properties"]))
        if unknown:
            raise ValueError(
                f"unknown argument(s): {', '.join(unknown)}; this tool takes {', '.join(sorted(schema['properties'])) or 'none'}"
            ) from None
        from evaluation_harness.ops.registry import input_problem  # noqa: PLC0415

        raise ValueError(input_problem(exc)) from None

    def strings(v: Any) -> list[str]:
        return [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str)]

    for k, v in arguments.items():
        vals = strings(v)
        if any("\0" in x for x in vals):
            raise ValueError(f"{k}: a value may not hold a NUL byte")
        if len(vals) > MAX_VALUES or any(len(x) > MAX_VALUE for x in vals):
            raise ValueError(f"{k}: at most {MAX_VALUES} values of {MAX_VALUE} characters")


def check_agent_arguments(op: Any, arguments: dict) -> None:
    """An agent tool's arguments (a work operation, a local server's only) against the operation's schema, which leaves
    out what only the command line takes (study-tell's --proposal: a path of the server's; a call sends proposal_json):
    refused before anything runs, ValueError saying which."""
    import jsonschema  # noqa: PLC0415
    from evaluation_harness.ops.registry import input_problem  # noqa: PLC0415

    try:
        jsonschema.validate(arguments, op.job_schema())
    except jsonschema.ValidationError as exc:
        raise ValueError(input_problem(exc)) from None


def run_op(op: Any, arguments: dict, public: bool) -> dict:
    """An operation answered in this process, as the public flag of the server says: its result, as the envelope every
    surface gives it (`command`, `version`, `result`), as JSON holds it (NaN and infinities as null)."""
    from evaluation_harness import _visibility  # noqa: PLC0415
    from evaluation_harness.ops.notes import envelope  # noqa: PLC0415

    parts, inputs = inputs_of(op, arguments)
    try:
        with _visibility.public_call(public):
            result = op.call(**parts, **inputs)
    except SystemExit as exc:  # a command's exit that is not a refusal: a crash, not the server's end
        raise RuntimeError(f"{op.name} exited: {exc.code}") from None
    return envelope(op.name, result)


def _answer(types, envelope: dict | None, text: str):
    """An answer as the tool gives it: its text, and the envelope as structured content."""
    return types.CallToolResult(content=[types.TextContent(text=text)], structured_content=envelope)


def _add_pictures(types, res, envelope: dict | None, arguments: dict) -> None:
    """An image content block for each picture a local `dataset-items --item` answer is about (RFC-044 B): its bytes, base64,
    with the media type its suffix gives, up to 10 MB in all; a larger picture, and any other byte item, is only in the text
    block's description. A public server never has one: it has no item input."""
    import base64  # noqa: PLC0415

    from evaluation_harness import _items, _store  # noqa: PLC0415
    from evaluation_harness._adapter import media_type_of  # noqa: PLC0415
    from evaluation_harness._common import item_path  # noqa: PLC0415

    dataset = arguments.get("dataset")
    rows = ((envelope or {}).get("result") or {}).get("rows") or []
    if not arguments.get("item") or not isinstance(dataset, str):
        return
    total = 0
    for r in rows:
        if (
            _items.picture_of(dataset, r["item_id"]) is None
            or (path := item_path(dataset, r["item_id"])) is None
        ):
            continue
        total += _items.item_size(path)
        if total > _items.MAX_PICTURE:
            break
        data = base64.b64encode(_store.read_bytes(path)).decode("ascii")
        res.content.append(types.ImageContent(type="image", data=data, mime_type=media_type_of(path)))


def use_project(project: Path) -> None:
    """Make this process the project's: its working directory, EVAL_HOME, the paired tests' cache and its .env, as a command
    run in the project had them. A relative path the caller set is made absolute from where the caller stands first."""
    for k in PATH_VARS:
        if os.environ.get(k) and not os.path.isabs(os.environ[k]):
            os.environ[k] = os.path.abspath(os.environ[k])
    os.chdir(project)
    os.environ["EVAL_HOME"] = str(project)
    os.environ["EVAL_VIA_EVH"] = (
        "1"  # the hints an answer gives name `evh <command>`: an agent has no Makefile
    )
    from evaluation_harness import _common  # noqa: PLC0415

    _common.project_root.cache_clear()
    _common._paths.cache_clear()
    _common.load_dotenv()
    _common.use_p_cache()


def _tool_list(types, ops: dict, agent: dict, public: bool) -> list:
    """What tools/list gives: a tool per read operation, then the agent sampler's."""
    tools = [
        types.Tool(
            name=op.name,
            description=op.about,
            input_schema=tool_schema(op, public),
            annotations=types.ToolAnnotations(
                read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
            ),
        )
        for op in ops.values()
    ] + [
        types.Tool(
            name=c,
            description=agent[c].about,
            input_schema=agent[c].job_schema(),
            annotations=types.ToolAnnotations(
                read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
            ),
        )
        for c in agent
    ]
    return tools


@dataclass
class _Calls:
    """What one server's calls share: its settings, its counts and kept answers, and build_server's functions."""

    types: Any
    project: Path
    public: bool
    timeout: float
    rate: int
    rate_total: int
    client_header: str | None
    hooks: Hooks
    ops: dict
    agent: dict
    known_tools: set
    recent: dict[str, list[float]]
    everyone: list[float]
    answers: OrderedDict
    answers_size: list[int]
    inflight: dict[str, int]
    slots: threading.BoundedSemaphore
    tally: Any
    key_of: Callable
    refuse: Callable
    remember: Callable


def _call_info(ctx, client_header: str | None, known_tools: set, name: str, arguments: dict) -> tuple:
    """(the caller, the key its rate counts, whether the tool is one of the server's, what is recorded of the call)."""
    client, agent_name = _client(ctx, client_header)
    key = caller_key(client)
    # What is recorded of a call: the tool (a name the server does not have is "unknown": a
    # client's string never becomes a metric label, an event or a log key), the names of its
    # arguments (at most 16, never their values), how it ended. The caller's address goes to
    # the hooks (analytics derive a visitor from it), and neither it nor the user agent into the log line.
    known = name in known_tools
    args = [str(k)[:40] for k in sorted(arguments)[:16]] if known else []
    info: dict = {
        "tool": name if known else "unknown",
        "args": args,
        "agent": agent_name,
        "client": client,
    }
    return client, key, known, info


def _rate_refusal(rate: int, recent: dict, key: str, refuse: Callable, info: dict):
    """The refusal of a caller over its calls a minute, else None with the call counted."""
    # The rate counts every call, refused ones too: refusals are the cheap way to flood.
    if rate:
        now = time.monotonic()
        seen = [t for t in recent.get(key, []) if now - t < 60]
        if len(seen) >= rate:
            return refuse(f"more than {rate} calls a minute; wait a moment", {**info, "refused": "rate"})
        recent[key] = [*seen, now]
        if len(recent) > 4096:  # forget callers quiet for a minute
            for k in [k for k, ts in recent.items() if not ts or now - ts[-1] >= 60]:
                del recent[k]
    return None


def _argument_refusal(
    known: bool,
    name: str,
    arguments: dict,
    agent: dict,
    ops: dict,
    public: bool,
    refuse: Callable,
    info: dict,
):
    """The refusal of a tool the server does not have, or of arguments its schema does not take, else None."""
    if not known:
        return refuse(f"no tool {name[:60]!r}", {**info, "refused": "tool"})
    try:
        if name in agent:
            check_agent_arguments(agent[name], arguments)
        else:
            check_arguments(ops[name], arguments, public)
    except ValueError as exc:
        return refuse(str(exc), {**info, "refused": "arguments"})
    return None


def _kept_answer(
    answers: OrderedDict,
    answers_size: list,
    answer_key: tuple,
    public: bool,
    name: str,
    ops: dict,
    hooks: Hooks,
    info: dict,
):
    """The answer kept for this question, logged and told to the hooks, else None."""
    kept = answers.get(answer_key) if public and name in ops else None
    if kept is not None and time.monotonic() - kept[0] > ANSWERS_TTL:
        answers.pop(answer_key, None)
        answers_size[0] -= len(kept[1].content[0].text)
        kept = None
    hit = kept[1] if kept is not None else None
    if hit is not None:
        answers.move_to_end(answer_key)
        _log(**{k2: v for k2, v in info.items() if k2 not in PRIVATE}, exit=0, cached=True)
        hooks("request", {**info, "exit": 0, "ms": 0, "bytes": len(hit.content[0].text), "cached": True})
        return hit
    return None


def _total_refusal(rate_total: int, everyone: list, refuse: Callable, info: dict):
    """The refusal of a call past all callers' total a minute, else None with the call counted."""
    # The total counts the calls that are answered: a flood of refusals (which costs
    # nothing) is held by the caller's own rate and never locks everyone else out.
    if rate_total:
        now = time.monotonic()
        everyone[:] = [t for t in everyone if now - t < 60]
        if len(everyone) >= rate_total:
            return refuse(
                "the server is answering as many calls as it takes a minute; try again shortly",
                {**info, "refused": "rate_total"},
            )
        everyone.append(now)
    return None


def _claim_caller(tally, inflight: dict, client: str, key: str) -> bool:
    """Whether the caller already has a call running; when not, this one is counted as it."""
    with tally:  # over HTTP: a local stdio client may run tools in parallel
        busy = bool(client) and inflight.get(key, 0) >= 1
        if not busy:
            inflight[key] = inflight.get(key, 0) + 1
    return busy


def _caller_done(tally, inflight: dict, key: str) -> None:
    """The caller's call is over: another may start (one at a time per caller)."""
    with tally:
        inflight[key] -= 1
        if not inflight[key]:
            del inflight[key]


def _start_work(
    project: Path,
    name: str,
    arguments: dict,
    timeout: float,
    public: bool,
    agent: dict,
    ops: dict,
    slots: threading.BoundedSemaphore,
    caller_done: Callable,
) -> tuple[list, dict, threading.Event]:
    """Starts the call's thread: (the processes it starts, its value or error, the event set when it ends)."""
    started: list[subprocess.Popen] = []
    result: dict[str, Any] = {}
    finished = threading.Event()

    def work() -> None:
        """The call's work, in its own thread: the slot and the caller's count are given back when it ends."""
        try:
            if name in agent:
                result["value"] = run_operation(project, name, arguments, timeout, started)
            else:
                result["value"] = run_op(ops[name], arguments, public)
        except Exception as exc:  # noqa: BLE001 - handed to the call waiting for it, raised there
            result["error"] = exc
        finally:
            slots.release()
            caller_done()
            finished.set()

    # The call's own thread, in a copy of this context: from here the slot and the caller's count are the
    # work's, given back when it ends.
    worker = threading.Thread(target=contextvars.copy_context().run, args=(work,), daemon=True)
    worker.start()
    return started, result, finished


async def _wait_for_work(
    name: str,
    agent: dict,
    timeout: float,
    started: list,
    result: dict,
    finished: threading.Event,
    hooks: Hooks,
    info: dict,
) -> tuple:
    """How the call ended: (exit code, error text, output, envelope), once waited for or given up on."""
    import anyio  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    code, err, out, envelope = 0, "", "", None
    try:
        # A cancelled call (notifications/cancelled, or the client gone) stops being waited for, as does one
        # past --timeout; what has begun in this process runs to its end, holding its slot.
        with anyio.fail_after(None if name in agent else timeout):
            while not finished.is_set():
                await anyio.sleep(0.02)
        if "error" in result:
            raise result["error"]
        if name in agent:
            code, out, err = result["value"]
        else:
            envelope = result["value"]
    except TimeoutError:
        code, err = 124, f"(stopped waiting after {timeout:g} s)"
    except Problem as exc:  # the operation's own refusal: a thing that is not there, an input that is wrong
        code, err = 1, f"ERROR ({exc.kind}): {exc}"
    except anyio.get_cancelled_exc_class():
        for p in started:
            kill_group(p)
        _log(**{k2: v for k2, v in info.items() if k2 not in PRIVATE}, cancelled=True)
        raise
    except Exception as exc:  # noqa: BLE001 -- a crash is the server's: told to the hooks, "internal error" to a public caller
        hooks("error", exc, info)
        code, err = 70, f"{type(exc).__name__}: {exc}"
    return code, err, out, envelope


async def _run_call(
    project: Path,
    name: str,
    arguments: dict,
    timeout: float,
    public: bool,
    agent: dict,
    ops: dict,
    slots: threading.BoundedSemaphore,
    refuse: Callable,
    hooks: Hooks,
    info: dict,
    caller_done: Callable,
):
    """The call run in a slot: (when it began, exit code, error text, output, envelope), or the refusal when none was free."""
    import anyio  # noqa: PLC0415

    acquired = handed = False
    try:
        t0 = time.monotonic()
        with anyio.move_on_after(30):
            while not (acquired := slots.acquire(blocking=False)):
                await anyio.sleep(0.05)
        if not acquired:
            return refuse("the server is busy: try again in a minute", {**info, "refused": "busy"})
        started, result, finished = _start_work(
            project, name, arguments, timeout, public, agent, ops, slots, caller_done
        )
        handed = True
        ended = await _wait_for_work(name, agent, timeout, started, result, finished, hooks, info)
        return (t0, *ended)
    finally:
        if not handed:
            if acquired:
                slots.release()
            caller_done()


def _log_done(hooks: Hooks, info: dict, t0: float, code: int, err: str, out: str) -> None:
    """Records how a call that ran ended: its log line, and the hooks."""
    done = {**info, "exit": code, "ms": round((time.monotonic() - t0) * 1000), "bytes": len(out)}
    # An operation that refuses (exit 1, its ERROR: line: a dataset id that is a path, a goal that does not exist)
    # answered as designed; a crash is the error.
    if code == 1 and "ERROR" in err:
        done["refused"] = "command"
    _log(**{k2: v for k2, v in done.items() if k2 not in PRIVATE})
    hooks("request", done)


def _failed_result(types, public: bool, project: Path, code: int, err: str, out: str):
    """The error result of a call that failed or whose answer is too large, else None."""
    if code != 0:
        text = (err.strip() or out.strip() or f"exit {code}")[-65536:]
        if public:
            text = (
                public_error(text, project)
                if code != 70
                else "internal error: the call failed; it is reported to the server's maintainers"
            )
        return types.CallToolResult(content=[types.TextContent(text=text)], is_error=True)
    if len(out) > MAX_OUT:
        return types.CallToolResult(
            content=[
                types.TextContent(
                    text=f"the answer is {len(out):,} bytes, over {MAX_OUT:,}: narrow it with the tool's filters"
                )
            ],
            is_error=True,
        )
    return None


async def _call_tool(calls: _Calls, ctx, params):
    """A tool call's result: gated, run and recorded, or the refusal that stopped it."""
    types, refuse = calls.types, calls.refuse
    name, arguments = params.name, params.arguments or {}
    client, key, known, info = _call_info(ctx, calls.client_header, calls.known_tools, name, arguments)
    try:
        refusal = _rate_refusal(calls.rate, calls.recent, key, refuse, info)
        if refusal is None:
            refusal = _argument_refusal(
                known, name, arguments, calls.agent, calls.ops, calls.public, refuse, info
            )
        if refusal is not None:
            return refusal
        # M2: a public server reads a release that never changes under it, so an answer is kept by what was asked: a
        # repeated heavy view costs nothing the second time.
        answer_key = calls.key_of(name, arguments)
        hit = _kept_answer(
            calls.answers,
            calls.answers_size,
            answer_key,
            calls.public,
            name,
            calls.ops,
            calls.hooks,
            info,
        )
        if hit is not None:
            return hit
        refusal = _total_refusal(calls.rate_total, calls.everyone, refuse, info)
        if refusal is not None:
            return refusal
        busy = _claim_caller(calls.tally, calls.inflight, client, key)
        if busy:
            return refuse(
                "one call at a time per caller: wait for the last to answer", {**info, "refused": "busy"}
            )
        ran = await _run_call(
            calls.project,
            name,
            arguments,
            calls.timeout,
            calls.public,
            calls.agent,
            calls.ops,
            calls.slots,
            refuse,
            calls.hooks,
            info,
            functools.partial(_caller_done, calls.tally, calls.inflight, key),
        )
        if not isinstance(ran, tuple):
            return ran
        t0, code, err, out, envelope = ran
        if envelope is not None:
            out = json.dumps(envelope, ensure_ascii=False)
        _log_done(calls.hooks, info, t0, code, err, out)
    except Exception as exc:
        calls.hooks("error", exc, info)
        raise
    failed = _failed_result(types, calls.public, calls.project, code, err, out)
    if failed is not None:
        return failed
    if name in calls.agent:
        try:
            envelope = json.loads(out)
        except ValueError:
            envelope = None
    res = _answer(types, envelope, out)
    if not calls.public and name == "dataset-items":
        _add_pictures(types, res, envelope, arguments)
    if calls.public and name in calls.ops:
        calls.remember(answer_key, res)
    return res


def build_server(
    project: Path,
    *,
    public: bool = False,
    timeout: float = TIMEOUT_S,
    concurrent: int = 4,
    rate: int = 0,
    rate_total: int = 0,
    client_header: str | None = None,
    hooks: Hooks | None = None,
    agent_tools: bool = True,
):
    """The MCP server: its tools, and how a call is answered. Every read operation of the registry is a tool, answered in this
    process (`public`: the call is a public server's, so what a public server must not show stays hidden, and the operations
    that show it are not offered; `agent_tools`: a local server also offers AGENT_TOOLS, which write, and a call to one a
    server without them gets is refused as an unknown tool); `concurrent`: how many calls are answered at once (a call that waits 30 s for a slot is
    refused); `rate`: calls a minute per caller, `rate_total`: from all callers together (0: no limit; nothing in front of a
    public server throttles for it, and a caller who can rotate its address is still held by the total)."""
    hooks = hooks or Hooks()
    recent: dict[str, list[float]] = {}
    everyone: list[float] = []
    answers: OrderedDict = OrderedDict()  # (tool, args as JSON) -> its result, --public only
    answers_size = [0]
    inflight: dict[str, int] = {}
    import mcp.types as types  # noqa: PLC0415
    from evaluation_harness._version import __version__  # noqa: PLC0415
    from mcp.server import Server  # noqa: PLC0415

    ops = {op.name: op for op in read_ops(public)}
    agent = {c: _ops.OPS[c] for c in AGENT_TOOLS} if agent_tools and not public else {}
    known_tools = {*ops, *agent}

    def key_of(name: str, arguments: dict) -> tuple:
        return (name, json.dumps(arguments, sort_keys=True, ensure_ascii=False))

    # Held by a call's work, released by that work when it ends, not when its caller stops waiting: a call answered in this
    # process cannot be stopped, so a slot freed at the timeout let repeated slow calls run past --concurrent (and the
    # callers' one-at-a-time with them), unbounded, on a server with half a CPU.
    slots = threading.BoundedSemaphore(concurrent)
    tally = threading.Lock()  # inflight, which a call's work changes from its own thread
    tools = _tool_list(types, ops, agent, public)

    async def list_tools(_ctx, _params) -> types.ListToolsResult:
        """tools/list: the read operations."""
        return types.ListToolsResult(tools=tools)

    def refuse(text: str, info: dict) -> types.CallToolResult:
        """A call refused before it ran: logged (without the caller) and told to the hooks."""
        _log(**{k: v for k, v in info.items() if k not in PRIVATE})
        hooks("request", info)
        return types.CallToolResult(content=[types.TextContent(text=text)], is_error=True)

    def remember(k: tuple, res) -> None:
        if k not in answers:
            answers[k] = (time.monotonic(), res)
            answers_size[0] += len(res.content[0].text)
        while answers and answers_size[0] > ANSWERS_BYTES:
            _, (_t, old) = answers.popitem(last=False)
            answers_size[0] -= len(old.content[0].text)

    calls = _Calls(
        types=types,
        project=project,
        public=public,
        timeout=timeout,
        rate=rate,
        rate_total=rate_total,
        client_header=client_header,
        hooks=hooks,
        ops=ops,
        agent=agent,
        known_tools=known_tools,
        recent=recent,
        everyone=everyone,
        answers=answers,
        answers_size=answers_size,
        inflight=inflight,
        slots=slots,
        tally=tally,
        key_of=key_of,
        refuse=refuse,
        remember=remember,
    )

    async def call_tool(ctx, params) -> types.CallToolResult:
        """tools/call: the operation, answered in this process."""
        return await _call_tool(calls, ctx, params)

    return Server(
        "evaluation-harness",
        version=__version__,
        instructions="The evaluation harness's reads for this project: its datasets, goals, arms, runs and comparisons. "
        "Each tool is an operation of the harness, named as `evh <operation>` and its API resource; "
        + (
            f"{' and '.join(agent)} write the study, and the second runs its next trial; the others only read."
            if agent
            else "none writes or spends."
        ),
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def main(argv: list[str] | None = None) -> int:
    """evh mcp serve."""
    ap = argparse.ArgumentParser(
        prog="evh mcp serve",
        description=__doc__.split("\n\n")[0],
        epilog=f"Every tool only reads, but {' and '.join(AGENT_TOOLS)}: a local server (never --public) offers those two, "
        "which write a study, and the second runs its next trial. --no-agent-tools leaves them out.",
    )
    ap.add_argument(
        "--project", type=Path, default=Path.cwd(), help="the project (default: the working directory)"
    )
    ap.add_argument(
        "--http", action="store_true", help="serve Streamable HTTP instead of stdio (a shared server)"
    )
    ap.add_argument("--bind", default="127.0.0.1", help="--http: the address (default: 127.0.0.1)")
    ap.add_argument(
        "--port", type=int, help="--http: the port (default: the project's own, the same every time)"
    )
    ap.add_argument("--path", default="/mcp", help="--http: the endpoint's path (default: /mcp)")
    ap.add_argument(
        "--allowed-host",
        action="append",
        default=[],
        help="--http: a Host header the server answers (repeat); required to bind beyond the loopback",
    )
    ap.add_argument(
        "--allowed-origin",
        action="append",
        default=[],
        help="--http: a browser Origin the server accepts (repeat)",
    )
    ap.add_argument(
        "--public",
        action="store_true",
        help="no tool that answers with an item's text, an arm's output or a label, none that reads the project's files, "
        "and no input that would (for a server anyone can reach)",
    )
    ap.add_argument(
        "--no-agent-tools",
        action="store_true",
        help=f"serve every read a local server does (item text and outputs too, unlike --public) and no tool that writes or "
        f"runs a trial: leaves out {', '.join(AGENT_TOOLS)}; works with --http as with stdio",
    )
    ap.add_argument(
        "--timeout", type=float, default=TIMEOUT_S, help=f"seconds per call (default: {TIMEOUT_S})"
    )
    ap.add_argument("--concurrent", type=int, default=4, help="calls answered at once (default: 4)")
    ap.add_argument(
        "--rate", type=int, default=0, help="--http: calls a minute per caller (default: no limit)"
    )
    ap.add_argument(
        "--rate-total",
        type=int,
        default=0,
        help="--http: calls a minute from all callers together (default: no limit)",
    )
    ap.add_argument(
        "--max-body",
        type=int,
        default=MAX_BODY,
        help=f"--http: the largest request body read, in bytes (default: {MAX_BODY}); larger is answered 413",
    )
    ap.add_argument(
        "--max-connections",
        type=int,
        default=64,
        help="--http: connections served at once; more are answered 503 (default: 64)",
    )
    ap.add_argument(
        "--request-rate",
        type=int,
        default=0,
        help="--http: HTTP requests a minute per caller to the endpoint, every method (default: no limit); "
        "a tool call is about three",
    )
    ap.add_argument(
        "--client-header",
        help="--http: the header that names the caller, set by the proxy in front (e.g. CF-Connecting-IP)",
    )
    ap.add_argument(
        "--hooks",
        help="a deployment's observability: path/to/file.py[:NAME] or module[:NAME] (start, request, error, routes)",
    )
    args = ap.parse_args(argv)
    # The project and a file the caller names are where the caller stands, read before use_project moves this process
    # into the project (a deployment passes them relative to its own folder).
    args.project = args.project.resolve()
    if args.hooks:
        where, sep, name = args.hooks.partition(":")
        if where.endswith(".py"):
            args.hooks = os.path.abspath(where) + sep + name
    use_project(args.project.resolve())
    if args.http and args.port is None:
        from evaluation_harness._common import project_port  # noqa: PLC0415

        args.port = project_port("mcp", args.project)

    project = args.project.resolve()
    if args.http and args.bind not in LOOPBACK and not args.allowed_host:
        from evaluation_harness._common import die  # noqa: PLC0415

        die(
            f"--bind {args.bind} reaches beyond this machine: name the Host it answers with --allowed-host "
            "(the server checks it against DNS rebinding)",
            "not-allowed",
        )
    hooks = Hooks()
    if args.hooks:
        from evaluation_harness.catalog_serve import load_hooks  # noqa: PLC0415

        hooks = Hooks(load_hooks(args.hooks))
    server = build_server(
        project,
        public=args.public,
        timeout=args.timeout,
        concurrent=args.concurrent,
        rate=args.rate,
        rate_total=args.rate_total,
        client_header=args.client_header,
        hooks=hooks,
        agent_tools=not args.no_agent_tools,
    )
    from evaluation_harness._version import __version__  # noqa: PLC0415

    hooks(
        "start",
        {
            "version": __version__,
            "tools": list(tools_for(args.public, not args.no_agent_tools)),
            "public": args.public,
            "transport": "http" if args.http else "stdio",
        },
    )
    args.hook_obj = hooks
    if not args.http:
        return serve_stdio(server)
    return serve_http(server, args)


def serve_stdio(server) -> int:
    """The stdio transport, until the client closes it."""
    import asyncio  # noqa: PLC0415

    from mcp.server.stdio import stdio_server  # noqa: PLC0415

    async def serve() -> None:
        """Serve until the client closes its end."""
        # The SDK points descriptor 1 at stderr while it serves, but a print still sits in Python's own buffer for
        # stdout and is written to the client's pipe when the process ends. Stdout is the wire for this whole
        # process (one client, until it closes), so for as long as it serves, a print is stderr's.
        async with stdio_server() as (read, write):
            with contextlib.redirect_stdout(sys.stderr):
                await server.run(read, write, server.create_initialization_options())

    asyncio.run(serve())
    return 0


def serve_http(server, args) -> int:
    """Streamable HTTP, stateless, JSON responses: every request stands alone, so any client and any
    number of replicas serve it. `<path>/health` answers {"ok": true} for a load balancer."""
    import uvicorn  # noqa: PLC0415
    from evaluation_harness._version import __version__  # noqa: PLC0415
    from mcp.server.transport_security import TransportSecuritySettings  # noqa: PLC0415
    from starlette.requests import Request  # noqa: PLC0415
    from starlette.responses import JSONResponse, Response  # noqa: PLC0415
    from starlette.routing import Route  # noqa: PLC0415

    security = None
    if args.allowed_host:
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[*args.allowed_host, "127.0.0.1:*", "localhost:*"],
            allowed_origins=args.allowed_origin,
        )

    async def health(_request: Request) -> JSONResponse:
        """GET <path>/health."""
        return JSONResponse(
            {
                "ok": True,
                "version": __version__,
                "tools": len(tools_for(args.public, not args.no_agent_tools)),
                "public": args.public,
            }
        )

    def hook_route(fn):
        async def handle(request: Request) -> Response:
            """A route the hooks serve (e.g. /metrics), outside the MCP endpoint's path."""
            status, ctype, body = fn(request.url.query)
            return Response(body, status_code=status, media_type=ctype)

        return handle

    extra = [Route(f"{args.path.rstrip('/')}/health", health, methods=["GET"])]
    extra += [Route(p, hook_route(fn), methods=["GET"]) for p, fn in args.hook_obj.routes().items()]
    app = server.streamable_http_app(
        streamable_http_path=args.path,
        stateless_http=True,
        json_response=True,
        transport_security=security,
        host=args.bind,
        custom_starlette_routes=extra,
        max_request_body_size=args.max_body,
    )
    app = Gate(app, args.path, args.request_rate, args.client_header, args.max_body)
    print(f"evh mcp serve: http://{args.bind}:{args.port}{args.path}", file=sys.stderr, flush=True)
    uvicorn.run(
        app,
        host=args.bind,
        port=args.port,
        log_level="warning",
        proxy_headers=True,
        limit_concurrency=args.max_connections,
        timeout_keep_alive=5,
    )
    return 0


class Gate:
    """In front of the endpoint (ASGI): a GET on it is 405, since a stateless JSON server has no
    stream to open and every held GET cost ~85 KB; and with --request-rate, each caller's
    requests to it are counted, every method, before the SDK reads a byte of the body (ping and
    tools/list floods never reach call_tool's rate). A caller has at most OPEN_PER_CALLER requests
    open at once: --max-connections bounds them all, and without this one address holding slow
    requests could take every connection."""

    OPEN_PER_CALLER = 8
    #: Seconds a request's body may take to arrive: a request held open mid-body is never timed
    #: out by uvicorn's keep-alive, and eight callers holding eight each took every connection.
    BODY_DEADLINE = 10.0

    def __init__(self, app, path: str, rate: int, header: str | None, max_body: int = MAX_BODY):
        self.app, self.path, self.rate, self.header = app, path.rstrip("/") or "/", rate, header
        self.max_body = max_body
        self.seen: dict[str, list[float]] = {}
        self.open: dict[str, int] = {}

    def _caller(self, scope) -> str:
        peer = (scope.get("client") or ("", 0))[0]
        if self.header:
            want = self.header.lower().encode()
            for k, v in scope.get("headers") or []:
                if k == want:
                    return caller_key(ip_or_none(v.decode("latin-1")) or peer)
        return caller_key(peer)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == self.path:
            # `/mcp/` is `/mcp`: the SDK's own answer was a 307 to an http:// address behind the proxy.
            scope = dict(scope, path=self.path, raw_path=self.path.encode())
            if scope["method"] == "GET":
                return await _plain(send, 405, b"this server answers POST only (stateless, JSON)")
            key = self._caller(scope)
            if self.open.get(key, 0) >= self.OPEN_PER_CALLER:
                return await _plain(send, 429, b"too many requests open at once; wait for an answer")
            if self.rate:
                now = time.monotonic()
                hits = [t for t in self.seen.get(key, []) if now - t < 60]
                if len(hits) >= self.rate:
                    return await _plain(send, 429, b"too many requests a minute; wait a moment")
                self.seen[key] = [*hits, now]
                if len(self.seen) > 4096:
                    for k in [k for k, ts in self.seen.items() if now - ts[-1] >= 60]:
                        del self.seen[k]
            self.open[key] = self.open.get(key, 0) + 1
            try:
                # The body is read here, whole, within the deadline and the size bound, and handed
                # to the SDK in one piece: a stall is 408 and an oversize 413 from us, not a 500 from
                # inside the SDK, and the SDK never waits on a slow client.
                try:
                    body = await _read_body(receive, self.BODY_DEADLINE, self.max_body)
                except TimeoutError:
                    return await _plain(send, 408, b"the request's body did not arrive in time")
                if body is None:
                    return await _plain(send, 413, b"the request's body is too large")
                return await self.app(scope, _replay(body, receive), send)
            finally:
                self.open[key] -= 1
                if not self.open[key]:
                    del self.open[key]
        return await self.app(scope, receive, send)


async def _read_body(receive, seconds: float, limit: int) -> bytes | None:
    """The whole request body within `seconds` (TimeoutError past it); None when it is over `limit`."""
    import anyio  # noqa: PLC0415

    chunks, size = [], 0
    with anyio.fail_after(seconds):
        while True:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                raise TimeoutError
            part = msg.get("body", b"")
            size += len(part)
            if size > limit:
                return None
            chunks.append(part)
            if not msg.get("more_body"):
                return b"".join(chunks)


def _replay(body: bytes, receive):
    """`receive` that first gives the body read, whole, then the client's own messages (a disconnect)."""
    sent = [False]

    async def wrapped():
        if not sent[0]:
            sent[0] = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return wrapped


async def _plain(send, status: int, body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"text/plain"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    sys.exit(main())
