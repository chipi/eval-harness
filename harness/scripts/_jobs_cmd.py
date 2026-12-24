"""The jobs from the terminal (RFC-026 step 6): the same jobs the API starts, in the project's .build/jobs/.

    evh job start OPERATION [--arg NAME=VALUE ...] [--max-cost-usd N] [--by WHO]
    evh job list [JOB_ID] [--state STATE] [--json]
    evh job logs JOB_ID [--follow] [--from BYTE]
    evh job stop JOB_ID
    evh job resume JOB_ID

Each but `logs` takes `--json`: one envelope, `{"command", "version", "result"}`, its result the job's record as the
API's /jobs answers it (`list` without a job: `{jobs, total}`; `start`: the record and its `warnings`); the text is the
job's line. They are commands of the job system, not operations (ADR-0033, corrected 2026-12-24).

`--arg` names an input as the API does: the operation's input name (`evh OPERATION --help` shows it as the option, its
dashes underscores: `--max-cost-usd` is `max_cost_usd`); a system by its id, `--arg repeat=3`, a flag as `--arg NAME=true`;
repeated, it makes a list; `@FILE` uploads a file. A decision's reason is one of its inputs. A job started here is listed
by the API and stopped by it, and one the Workbench started is followed here. No server is needed.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from typing import Any

from evaluation_harness import _store
from evaluation_harness._common import die, evh_prog

TERMINAL = ("succeeded", "failed", "cancelled", "lost")


def _value(raw: str) -> Any:
    """A value as JSON when it reads as JSON (3, true, 0.5), else the text; `@FILE` is the file, uploaded."""
    if raw.startswith("@"):
        p = Path(raw[1:])
        if not _store.is_file(p):
            die(f"--arg ...=@{p}: no such file", "not-found")
        return {"name": p.name, "content_base64": base64.b64encode(_store.read_bytes(p)).decode()}
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def args_of(pairs: list[str]) -> dict[str, Any]:
    """`--arg NAME=VALUE` pairs as the API's inputs: a name given twice is a list."""
    out: dict[str, Any] = {}
    for pair in pairs:
        name, sep, raw = pair.partition("=")
        if not sep or not name:
            die(
                f"--arg {pair!r}: expected NAME=VALUE (the input as `evh OPERATION --help` shows it, its dashes "
                "underscores)",
                "bad-argument",
            )
        v = _value(raw)
        if name in out:
            out[name] = [*(out[name] if isinstance(out[name], list) else [out[name]]), v]
        else:
            out[name] = v
    return out


def _who() -> str:
    """Who asks for the job: --by (which sets EVH_ACTOR), else this process's actor (RFC-027)."""
    from evaluation_harness import _actor  # noqa: PLC0415

    a = _actor.actor()
    return f"{a['type']}:{a['name']}" if a["type"] != "unknown" else ""


def _for() -> str:
    """The person an agent acts for (EVH_FOR, RFC-027), as this process's actor carries it; "" for a person."""
    from evaluation_harness import _actor  # noqa: PLC0415

    whom = _actor.actor().get("for")
    return f"person:{whom}" if whom else ""


def _refused(exc: Exception) -> None:
    """An API refusal as the command line's: its status as the refusal kind."""
    status = getattr(exc, "status", 400)
    if status == 404:
        die(str(exc), "not-found")
    if status == 409:
        die(str(exc), "not-allowed")
    die(str(exc), "bad-argument")


def _answer(command: str, result: dict[str, Any], text: list[str], as_json: bool) -> int:
    """A job command's answer: its envelope under --json (the shape every command prints), else its text."""
    if as_json:
        from evaluation_harness._console import dump_json  # noqa: PLC0415
        from evaluation_harness._version import __version__  # noqa: PLC0415
        from evaluation_harness.ops.notes import plain  # noqa: PLC0415

        print(dump_json({"command": command, "version": __version__, "result": plain(result)}))
    else:
        print("\n".join(text))
    return 0


def _line(j: dict[str, Any]) -> str:
    wait = j.get("waiting_for") or {}
    extra = f"  waiting for {wait.get('lock')} ({wait.get('job') or 'another process'})" if wait else ""
    if j.get("refusal"):
        extra += f"  refused: {j['refusal']}"

    return f"{j['id']}  {j.get('state_label') or j['state']:<22} {j['operation']:<18} by {j.get('by') or '-'}{extra}"


def start_warnings(operation: str, inputs: dict[str, Any]) -> list[str]:
    """What a `run` job started with these inputs cannot do, said as it starts: the run's own log
    says so only once the job is under way. A warning, not a refusal: a free arm run for its outputs, or by a script
    that names no goal, is a use the job allows."""
    if operation != "run-create" or inputs.get("dry_run") or inputs.get("labels") or inputs.get("scratch"):
        return []
    out = []
    dataset = str(inputs.get("dataset") or "")
    from evaluation_harness.run import _reference_for  # noqa: PLC0415

    if dataset and _reference_for(dataset)[1] is None:
        out.append(
            f"WARNING: no reference set for {dataset}: nothing will be scored, only the outputs kept. A reference set is "
            f"labels you promote: evh label from-run <name> --run <run_id>, then evh reference promote "
            f'{dataset} --labels <name> --tier gold|silver --reason "..." --by <you>'
        )
    if not inputs.get("goal"):
        out.append(
            "WARNING: no goal: the run is measured for none, so no goal's page or round reads it. "
            "Add --arg goal=<goal> (evh goal list)"
        )
    return out


def start(argv: list[str]) -> int:
    """evh job start: an operation started as a job, checked as the API checks it."""
    ap = argparse.ArgumentParser(prog=evh_prog(), description="start an operation as a job (RFC-026)")
    ap.add_argument(
        "operation",
        help="the operation, as `evh --help` names it (a decision or a work operation, not a read)",
    )
    ap.add_argument("--arg", action="append", default=[], metavar="NAME=VALUE", help="an input (repeatable)")
    ap.add_argument("--max-cost-usd", type=float, help="an operation that spends: the most the job may spend")
    ap.add_argument("--json", action="store_true", help="the job's record as JSON")
    from evaluation_harness._actor import add_by  # noqa: PLC0415

    add_by(ap)
    a = ap.parse_args(argv)
    from evaluation_harness import _actor, _api  # noqa: PLC0415

    try:
        op = _api.job_operation(a.operation)
        inputs = args_of(a.arg)
        # `--arg item=i1` given once is still a list for an input that takes one (the API's caller sends [..]).
        for name, value in inputs.items():
            if (op.inputs.get(name) or {}).get("type") == "array" and not isinstance(value, list):
                inputs[name] = [value]
        if not _who():
            die(
                f"{op.name}: name who asked: evh job start --by person:NAME {op.name} ... (the flag goes before "
                "the operation), or set EVH_ACTOR=person:NAME; an agent: agent:NAME with EVH_FOR=person:NAME "
                "(RFC-027)",
                "bad-argument",
            )
        warnings = start_warnings(op.name, inputs)
        for line in warnings:
            print(line, file=sys.stderr if a.json else sys.stdout)
        j = _api.start_operation(
            op, inputs, _who() or None, a.max_cost_usd, _for() or None, origin=_actor.actor()["from"]
        )
    except _api.Refused as exc:
        _refused(exc)
    return _answer(
        "job-start",
        {**j, "warnings": warnings},
        [_line(j), f"follow it: evh job logs {j['id']} --follow"],
        a.json,
    )


def status(argv: list[str]) -> int:
    """evh job list: every job, newest first, or one."""
    ap = argparse.ArgumentParser(prog=evh_prog(), description="the jobs, or one job (RFC-026)")
    ap.add_argument("job_id", nargs="?", help="one job (default: every job, newest first)")
    ap.add_argument(
        "--state",
        action="append",
        help="only jobs in this state (repeatable, or comma-separated): queued, running, running (unsupervised), lost, "
        "succeeded, failed, cancelled",
    )
    ap.add_argument("--operation", help="only the jobs of this operation")
    ap.add_argument("--goal", help="only the jobs whose inputs name this goal")
    ap.add_argument("--json", action="store_true", help="the jobs' records as JSON")
    a = ap.parse_args(argv)
    from evaluation_harness import _jobs  # noqa: PLC0415

    if a.job_id:
        try:
            j = _jobs.read(a.job_id)
        except (FileNotFoundError, ValueError):
            die(f"no job {a.job_id!r} in {_jobs.jobs_dir()}", "not-found")
        text = [_line(j)]
        for k in ("inputs", "created_at", "started_at", "ended_at", "exit", "run_id"):
            if j.get(k) not in (None, "", [], {}):
                shown = json.dumps(j[k]) if k == "inputs" else j[k]
                text.append(f"  {k}: {shown}")
        if j.get("files"):
            text.append(f"  files: {', '.join(j['files'])}  (in {_jobs.job_dir(a.job_id)})")
        return _answer("job-list", j, text, a.json)
    try:
        js = _jobs.list_jobs(a.state, a.operation, a.goal)
    except ValueError as exc:
        die(str(exc), "bad-argument")
    text = [_line(j) for j in js] or ["no jobs" + (f" {', '.join(a.state)}" if a.state else "")]
    return _answer("job-list", {"jobs": js, "total": len(js)}, text, a.json)


def logs(argv: list[str]) -> int:
    """evh job logs: a job's log, from a byte on, or followed until the job ends."""
    ap = argparse.ArgumentParser(prog=evh_prog(), description="a job's log (RFC-026)")
    ap.add_argument("job_id")
    ap.add_argument("--from", dest="offset", type=int, default=0, metavar="BYTE", help="from this byte on")
    ap.add_argument("--follow", action="store_true", help="keep printing until the job ends")
    a = ap.parse_args(argv)
    from evaluation_harness import _jobs  # noqa: PLC0415

    try:
        _jobs.read(a.job_id)
    except (FileNotFoundError, ValueError):
        die(f"no job {a.job_id!r} in {_jobs.jobs_dir()}", "not-found")
    offset = a.offset
    while True:
        data, offset = _jobs.log_from(a.job_id, offset)
        if data:
            sys.stdout.write(data.decode("utf-8", "replace"))
            sys.stdout.flush()
        if not a.follow:
            return 0
        job = _jobs.read(a.job_id)
        if job["state"] in TERMINAL:
            data, offset = _jobs.log_from(a.job_id, offset)
            sys.stdout.write(data.decode("utf-8", "replace"))
            print(f"[{a.job_id} {job['state_label']}]")
            return 0
        time.sleep(0.5)


def stop(argv: list[str]) -> int:
    """evh job stop: the job's process group stopped; it ends cancelled."""
    ap = argparse.ArgumentParser(
        prog=evh_prog(), description="stop a job (RFC-026): its process group, cancelled"
    )
    ap.add_argument("job_id")
    ap.add_argument("--json", action="store_true", help="the job's record as JSON")
    a = ap.parse_args(argv)
    from evaluation_harness import _jobs  # noqa: PLC0415

    try:
        j = _jobs.stop(a.job_id)
    except (FileNotFoundError, ValueError):
        die(f"no job {a.job_id!r} in {_jobs.jobs_dir()}", "not-found")
    return _answer("job-stop", j, [_line(j)], a.json)


def resume(argv: list[str]) -> int:
    """evh job resume: a stopped or lost run continued by a new job."""
    ap = argparse.ArgumentParser(
        prog=evh_prog(), description="resume a stopped or lost run job, as a new job"
    )
    ap.add_argument("job_id")
    ap.add_argument("--json", action="store_true", help="the new job's record as JSON")
    a = ap.parse_args(argv)
    from evaluation_harness import _api, _jobs  # noqa: PLC0415

    try:
        j = _api.resume_job(a.job_id)
    except (FileNotFoundError, ValueError):
        die(f"no job {a.job_id!r} in {_jobs.jobs_dir()}", "not-found")
    except _api.Refused as exc:
        _refused(exc)
    return _answer("job-resume", j, [_line(j)], a.json)


def run(sub: str) -> int:
    """One of the jobs commands, by name."""
    return {"start": start, "status": status, "logs": logs, "stop": stop, "resume": resume}[sub](sys.argv[1:])
