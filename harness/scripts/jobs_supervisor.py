"""A job's supervisor (RFC-026 step 3): `python -m evaluation_harness.jobs_supervisor <job id>`, started detached.

It holds the job's supervisor.lock for its life, takes the job's locks (waiting, `queued`, while another job holds
one, and saying which), starts the command in a process group of its own with the lock descriptors passed to it (so
the command holds its locks for as long as it lives, whatever happens to the supervisor), writes `running` with that
group, waits, and writes how it ended: `succeeded`, `failed` (the exit code and the refusal kind), or `cancelled` when
it was stopped. The command's envelope goes to result.json.

The command of a job is one of two. A converted operation (`Op.converted`) runs as its worker, `python -m
evaluation_harness.job_run <job id>`: the core code in its own process, its events on stderr, its envelope on stdout,
its refusal in the folder's refusal.json. Every other is `cli.py <its line> --json --inputs-file <job
folder>/inputs.json` (RFC-032 P3): the command line's own prelude (.env, EVAL_VIA_EVH, the p-cache, the exit codes),
its log live, its inputs read from the file the job was given: no command line to build. Both end by the same exit
codes, so the state written below is read from either alike; the refusal kind comes from refusal.json where it exists,
and from the log's `ERROR (<kind>)` line where it does not.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import contextlib
import fcntl
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _jobs, ops
from evaluation_harness.ops import grammar


def _job_env(job: dict[str, Any], d: Path, job_id: str, converted: bool) -> dict[str, str]:
    """The environment a job's command runs in: who acted from the job alone, its locks, its live spend and progress."""
    # Who acted comes from the job alone (RFC-027): the server's or terminal's own EVH_ACTOR / EVH_FOR never reach it,
    # or every agent job would be recorded for whoever the server ran as.
    inherited = {k: v for k, v in os.environ.items() if k not in ("EVH_ACTOR", "EVH_FOR", "EVH_ACTOR_FROM")}
    env = {**inherited, **{k: str(v) for k, v in (job.get("env") or {}).items()}}
    # The command knows it runs as a job (data-migrate waits for the server to let go of the database).
    env["EVH_JOB"] = job_id
    # The locks it holds (passed to it), so a command that takes one for a moment does not wait on itself.
    env["EVH_LOCKS"] = ",".join(k for k, _ex in job["locks"])
    # What it has spent so far, kept as it goes: a resumed job is given what this one left.
    env["EVH_SPENT_LIVE"] = str(d / "spent.json")
    # How far it has got (items done of how many), kept as it goes, for the job's record (RFC-032: a job reports progress).
    env["EVH_PROGRESS_LIVE"] = str(d / "progress.json")
    by = job["by"]  # who acted (RFC-027): a job has no terminal, so the actor comes from the call
    env["EVH_ACTOR"] = by if ":" in by else f"person:{by}"
    # `-m` finds the package where this one is, whatever the project's own path holds (as _jobs.start).
    if converted:
        here = str(Path(__file__).resolve().parents[1])
        env["PYTHONPATH"] = os.pathsep.join(x for x in (here, env.get("PYTHONPATH", "")) if x)
    return env


def _refusal(d: Path, code: int, log_tail: str) -> str | None:
    """The kind a failed job refused with, or None for one that ended any other way.

    It travels by the job's own file (refusal.json, what a converted worker writes): the log's `ERROR (<kind>)` line is
    the fallback for an unconverted job, whose refusal exists only as what its command printed.
    """
    if code == 0:
        return None
    return _jobs._read_json(d / "refusal.json").get("kind") or _jobs.refusal_kind(log_tail)


def main(job_id: str) -> int:
    """Run one job to its end."""
    d = _jobs.job_dir(job_id)
    job = json.loads((d / "job.json").read_text(encoding="utf-8"))
    sup = os.open(str(d / "supervisor.lock"), os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(sup, fcntl.LOCK_EX)  # held for the supervisor's life; never passed to the command
    state: dict[str, Any] = {"state": "queued", "waiting_for": None, "supervisor_pid": os.getpid()}
    _jobs._write_json(d / "state.json", state)

    def waiting(key: str, holder: str) -> None:
        state.update(waiting_for={"lock": key, "job": holder or None})
        _jobs._write_json(d / "state.json", state)

    if (d / "stop").exists():
        _jobs._write_json(d / "state.json", {**state, "state": "cancelled", "ended_at": _common.now()})
        return 0
    fds = _jobs.take_locks([(k, bool(ex)) for k, ex in job["locks"]], job_id, waiting)
    if (d / "stop").exists():  # stopped while it waited
        _jobs._write_json(d / "state.json", {**state, "state": "cancelled", "ended_at": _common.now()})
        return 0
    op = ops.get(job["operation"])
    converted = op is not None and op.converted()
    if converted:
        cmd = [sys.executable, "-m", "evaluation_harness.job_run", job_id]
    else:
        cli = str(Path(__file__).resolve().parent / "cli.py")
        cmd = [
            sys.executable,
            cli,
            *grammar.argv_for(job["operation"], ["--json", "--inputs-file", str(d / "inputs.json")]),
        ]
    env = _job_env(job, d, job_id, converted)
    # A stop ends the supervisor with SIGTERM while no group is recorded (a queued job's way). One that lands between
    # the command's start and the write of its group would leave the command running under a `cancelled` job, its
    # locks held: until the group is recorded the signal is only noted, and the command stopped then.
    asked: list[bool] = []
    signal.signal(signal.SIGTERM, lambda *_a: asked.append(True))
    if asked or (d / "stop").exists():
        _jobs._write_json(d / "state.json", {**state, "state": "cancelled", "ended_at": _common.now()})
        return 0
    with open(d / "log", "ab") as log, open(d / "stdout", "wb") as out:
        p = subprocess.Popen(
            cmd,
            cwd=_common.project_root(),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=log,
            start_new_session=True,
            pass_fds=tuple(fds),
            env=env,
        )
        for fd in fds:  # the command holds them now; the supervisor's copies go
            os.close(fd)
        state.update(state="running", pgid=p.pid, waiting_for=None, started_at=_common.now())
        _jobs._write_json(d / "state.json", state)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        if asked or (d / "stop").exists():
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGTERM)
        code = p.wait()
    text = (d / "stdout").read_text(encoding="utf-8", errors="replace")
    if text.strip():
        try:
            _jobs._write_json(d / "result.json", json.loads(text))
        except ValueError:
            with open(d / "log", "a", encoding="utf-8") as log_text:
                log_text.write(text)
    from evaluation_harness import _spend  # noqa: PLC0415

    # A round's reservation the command could not close (stopped, killed): closed with what its runs' items say it
    # paid, so the round's budget counts the items a stopped run paid for (RFC-026 step 5).
    _spend.close_for_job(job_id)
    stopped = (d / "stop").exists()
    end = "cancelled" if stopped else ("succeeded" if code == 0 else "failed")
    log_tail = (d / "log").read_text(encoding="utf-8", errors="replace")[-20000:]
    state.update(state=end, exit=code, ended_at=_common.now(), refusal=_refusal(d, code, log_tail))
    _jobs._write_json(d / "state.json", state)
    return 0


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    raise SystemExit(main(sys.argv[1]))
