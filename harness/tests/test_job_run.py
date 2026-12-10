#!/usr/bin/env python3
"""The runtime of a converted job: its events, its command line and its worker (the core-not-cli plan, P1).

    python tests/test_job_run.py

$0, offline, no server. A synthetic converted operation (tests/_job_ops.py `CORE`), run:

  - `_events.say`: with no sink it prints to the current stdout; inside `to(stream)` to the stream; the sink is restored.
  - as a command (`ops.cli.main`): the text mode prints the events, then the renderer's text; --json prints the events on
    stderr and the envelope alone on stdout; a refusal is `ERROR (kind)` and exit 1; the exit code the operation asks for.
  - as a worker (`job_run.main`, over a job folder as the supervisor leaves it): one envelope on stdout, the events on
    stderr; a refusal prints the ERROR line, no envelope, exit 1; an uncaught error a traceback and 70; exit 6 as asked;
    the command's environment (EVAL_VIA_EVH, EVH_COMMAND, EVH_LINE) set as the command line sets it.
  - the real `data-delete`, through `python -m evaluation_harness.job_run` in its own process: the envelope on stdout.

The real supervisor running the worker is tests/test_job_operations.py.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _job_ops, _runstore
os.environ.setdefault("EVAL_STORE", "files")
import _job_ops  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _common, _events, _format, _jobs, job_run  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.ops import cli, registry  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-jobrun-"))
(proj / "data").mkdir()
_runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
os.environ["EVAL_HOME"] = str(proj)
_common.project_root.cache_clear()
registry.OPS[_job_ops.CORE.name] = _job_ops.CORE
CORE = _job_ops.CORE


def captured(fn):
    """(what fn returned or raised as an exit code, its stdout, its stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = fn()
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


try:
    # ── _events ───────────────────────────────────────────────────────────────────────────────────────────────────
    code, out, err = captured(lambda: _events.say("loose"))
    check("say with no sink prints to the current stdout", (out, err) == ("loose\n", ""), (out, err))
    sink = io.StringIO()

    def sunk() -> None:
        _events.say("a")
        with _events.to(sink):
            _events.say("b")
        _events.say("c")

    code, out, err = captured(sunk)
    check(
        "to(stream) sends the lines to the stream and only inside the block: `say` before and after it is as it was",
        (out, sink.getvalue(), err) == ("a\nc\n", "b\n", ""),
        (out, sink.getvalue(), err),
    )

    seen: list[tuple[str, str]] = []

    def nested() -> None:
        inner, outer = io.StringIO(), io.StringIO()
        with _events.to(outer):
            with _events.to(inner):
                _events.say("in")
            _events.say("out")
        _events.say("after")
        seen.append((inner.getvalue(), outer.getvalue()))

    code, out, err = captured(nested)
    check(
        "a sink inside a sink: its lines to it, the outer's back after it, none left after both",
        seen == [("in\n", "out\n")] and out == "after\n" and err == "",
        (seen, out, err),
    )

    # ── the command ───────────────────────────────────────────────────────────────────────────────────────────────
    code, out, err = captured(lambda: cli.main(CORE, ["--note", "hi"]))
    check(
        "a converted job as a command: text mode prints its events, then the renderer's text",
        code == 0 and out == "working\ndone\necho: hi\n" and err == "",
        (code, out, err),
    )
    code, out, err = captured(lambda: cli.main(CORE, ["--note", "hi", "--json"]))
    env_doc = json.loads(out) if out.strip().startswith("{") else {}
    check(
        "--json: the events on stderr, stdout the one typed envelope (its result, its notes)",
        code == 0
        and err == "working\ndone\n"
        and out.count("\n") == 1
        and env_doc.get("command") == "t-core"
        and env_doc.get("result") == {"echo": "hi", "mode": None, "notes": []},
        (code, out, err),
    )
    code, out, err = captured(lambda: cli.main(CORE, ["--mode", "refuse"]))
    check(
        "a refusal in the core (die): the command exits with ERROR (kind): message and nothing on stdout",
        code == "ERROR (not-found): nothing like it" and out == "working\n",
        (code, out, err),
    )
    code, out, err = captured(lambda: cli.main(CORE, ["--mode", "flag"]))
    check("the exit code the operation asks for is the command's", code == 6, (code, out, err))

    # ── the worker ────────────────────────────────────────────────────────────────────────────────────────────────
    def make_job(**inputs) -> str:
        jid = _jobs.create("t-core", inputs, "person:t", [])
        return jid

    def work(**inputs):
        jid = make_job(**inputs)
        argv = list(sys.argv)
        cwd = Path.cwd()
        try:
            # the supervisor runs the worker at cwd=project_root(); from elsewhere cli.begin prints the stray-home note
            os.chdir(proj)
            with mock.patch.dict(os.environ):
                got = captured(lambda: job_run.main(jid))
                set_by_worker = {k: os.environ.get(k) for k in ("EVAL_VIA_EVH", "EVH_COMMAND", "EVH_LINE")}
        finally:
            os.chdir(cwd)
            sys.argv = argv
        return (*got, set_by_worker)

    code, out, err, set_by = work(note="hi", mode=None)
    envelope = json.loads(out) if out.strip().startswith("{") else {}
    check(
        "the worker: one envelope on stdout (typed, with the version), the events on stderr, exit 0",
        code == 0
        and out.count("\n") == 1
        and envelope.get("command") == "t-core"
        and envelope.get("version")
        and envelope["result"] == {"echo": "hi", "mode": None, "notes": []}
        and err == "working\ndone\n",
        (code, out, err),
    )
    check(
        "the worker sets what the command line sets: EVAL_VIA_EVH, EVH_COMMAND (the operation), EVH_LINE (its line)",
        set_by == {"EVAL_VIA_EVH": "1", "EVH_COMMAND": "t-core", "EVH_LINE": "t-core"},
        set_by,
    )
    code, out, err, _ = work(mode="refuse")
    check(
        "a refusal in the worker: ERROR (kind): message on stderr (the job's refusal is read from it), no envelope, exit 1",
        code == 1
        and out == ""
        and err.endswith("ERROR (not-found): nothing like it\n")
        and _jobs.refusal_kind(err) == "not-found",
        (code, out, err),
    )
    code, out, err, _ = work(mode="crash")
    check(
        "an uncaught error in the worker: a traceback and the line that names it on stderr, no envelope, exit 70",
        code == 70
        and out == ""
        and "RuntimeError: boom" in err
        and "stopped by an error nothing caught" in err,
        (code, out, err[-300:]),
    )
    code, out, err, _ = work(mode="flag")
    check(
        "the worker's exit code is the operation's (6), its envelope still written",
        code == 6 and json.loads(out)["result"]["mode"] == "flag",
        (code, out),
    )
    jid = _jobs.create("run-cost", {}, "person:t", [])
    code, out, err = captured(lambda: job_run.main(jid))
    check(
        "a job that is not converted is not the worker's: refused, nothing run",
        isinstance(code, str) and "not a converted job" in code and out == "",
        (code, out),
    )

    # ── the real operation in its own process ─────────────────────────────────────────────────────────────────────
    _runstore.write_text(proj, "systems/scratch_v1.yaml", "id: scratch_v1\n")
    jid = _jobs.create("data-delete", {"path": "systems/scratch_v1.yaml", "dry_run": True}, "person:t", [])
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(x for x in (str(HARNESS), os.environ.get("PYTHONPATH", "")) if x),
        "EVH_ACTOR": "person:test",
    }
    p = subprocess.run(
        [sys.executable, "-m", "evaluation_harness.job_run", jid],
        cwd=proj, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120, check=False,
    )  # fmt: skip
    check(
        "python -m evaluation_harness.job_run <id> on data-delete: exit 0, the typed envelope on stdout, a quiet stderr",
        p.returncode == 0
        and json.loads(p.stdout)["result"]
        == {
            "path": "systems/scratch_v1.yaml",
            "kind": "setting",
            "dry_run": True,
            "deleted": False,
            "notes": [],
        }
        and p.stderr == "",
        (p.returncode, p.stdout, p.stderr),
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
