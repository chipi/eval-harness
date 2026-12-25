#!/usr/bin/env python3
"""What evh run create reports about a pass, with a project's own adapter.

    python tests/test_run_reports.py

In a throwaway project ($0, offline), with an adapter written the way INTEGRATION shows (it
returns output and tokens, nothing else): the core records each call's latency; outputs that
stop at max_tokens are named in a warning; a pass that crashes says which run stopped, after how
many items, and how to resume or delete it, and the resume finishes the run.
"""

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"  # the core modules (this file is in tests/)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
sys.path.insert(0, str(Path(__file__).resolve().parent))  # its siblings in tests/
KIT = HERE.parent / "tutorial"
from evaluation_harness import _outputs  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _runstore  # noqa: E402
import _runview  # noqa: E402
from evaluation_harness import _format  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-reports-"))
env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-reports", EVAL_MAX_RETRIES="0")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD"):
    env.pop(k, None)

ADAPTER = """
import os, time
from types import SimpleNamespace

def call_system(text, params):
    if params.get("fail_on") and params["fail_on"] in text and not os.path.exists(params["flag"]):
        raise RuntimeError("503 Service Unavailable: the provider is down")
    if params.get("refuse_on") and params["refuse_on"] in text and not os.path.exists(params["flag"]):
        # an adapter that turns failed calls into an answer, as the triage fleet's replay does
        refused = {"error": "URLError: <urlopen error [Errno 111] Connection refused>"}
        return SimpleNamespace(output="no decision", tokens_in=0, tokens_out=0, cost_usd=None,
                               latency_ms=None, extra={}, meta={"calls": [refused, refused]})
    if params.get("model_error"):
        failed = {"error": "RuntimeError: prediction aborted, token repeat limit reached"}
        return SimpleNamespace(output="no decision", tokens_in=0, tokens_out=0, cost_usd=None,
                               latency_ms=None, extra={}, meta={"calls": [failed, failed]})
    time.sleep(0.01)
    if params.get("spend_all"):
        # a reasoning model that spent the whole budget thinking: no answer, tokens_out at the cap
        return SimpleNamespace(output="", tokens_in=len(text.split()), tokens_out=int(params["max_tokens"]),
                               cost_usd=None, latency_ms=None, extra={}, meta={"finish_reason": "length"})
    words = text.split()[: int(params.get("max_tokens", 1000))]
    return SimpleNamespace(output=" ".join(words), tokens_in=len(text.split()), tokens_out=len(words),
                           cost_usd=None, latency_ms=None, extra={}, meta={})

def score(output, reference):
    return {"words": float(len(output.split()))}
"""


import _cli  # noqa: E402


def evh(*args):
    return _cli.run(proj, env, *args)


def system(name, **params):
    body = "".join(f"  {k}: {json.dumps(v)}\n" for k, v in params.items())
    text = f"system_id: {name}_v1\nadapter: adapter.py\nparams:\n{body}"
    _runstore.write_text(proj, f"systems/{name}_v1.yaml", text)
    return ["--system", f"{name}_v1", "--dataset", "tickets_v1"]


def run_dir(system_id):
    """The newest run directory of an arm, or None."""
    names = [n for n in _runstore.listdir(proj, "runs") if n.startswith(system_id + "_")]
    return proj / "data" / "runs" / names[-1] if names else None


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    (proj / "data" / "systems").mkdir(parents=True)
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    (proj / "adapter.py").write_text(ADAPTER, encoding="utf-8")
    r = evh("dataset", "create", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", "tickets_v1")
    check("setup: the tutorial dataset is frozen and materialized", r.returncode == 0, r.stderr[-300:])

    r = evh("run", "create", *system("plain"))
    run = run_dir("plain_v1")
    rows = _runview.rows_of(proj, run.name) if run else []
    rows_plain = rows
    check(
        "the core times every call: latency_ms on each row, from an adapter that reports none",
        r.returncode == 0 and rows and all(row.get("latency_ms", 0) > 0 for row in rows),
        (r.stderr[-300:], rows[:1]),
    )

    r = evh("run", "create", *system("capped", max_tokens=12))
    check(
        "outputs that stop at max_tokens are named in a warning",
        r.returncode == 0 and "stopped at max_tokens=12" in r.stdout,
        r.stdout[-400:],
    )

    r = evh("run", "create", *system("spent", max_tokens=12, spend_all=True))
    flat = " ".join(r.stdout.split())
    check(
        "an EMPTY reply at max_tokens says the budget was spent before any answer, and names the fix",
        r.returncode == 0
        and re.search(r"EMPTY.*token budget was spent before any answer", flat) is not None
        and "Raise max_tokens (a new system_id) and run again" in flat,
        r.stdout[-600:],
    )
    from evaluation_harness.catalog_adapter import HarnessAdapter

    with _runstore._InProject(proj):
        A = HarnessAdapter(proj / "data")
        arm = next(a for a in A.arms() if "spent_v1" in a)
        shown = A.item_view(arm, "t01_login")
        plain = A.item_view(next(a for a in A.arms() if "plain_v1" in a), "t01_login")
    check(
        "inspector item view: an empty reply cut off at max_tokens says so; a whole reply says nothing of it",
        "cut off at max_tokens, empty reply" in (shown.get("info") or {}).values()
        and not any("cut off" in str(v) for v in (plain.get("info") or {}).values()),
        (shown, plain.get("info")),
    )

    flag = proj / "provider-back"
    r = evh("run", "create", *system("flaky", fail_on="export", flag=str(flag)))
    stopped = run_dir("flaky_v1")
    out = r.stdout + r.stderr
    check(
        "a crashed pass names the run, how far it got, and how to resume or delete it",
        r.returncode != 0
        and stopped is not None
        and f"STOPPED: run {stopped.name} stopped after" in out
        and f"--resume {stopped.name}" in out
        and "or delete" in out,
        out[-600:],
    )
    with _runstore._InProject(proj):
        kept = (
            stopped is not None
            and _outputs.count(stopped) >= 1
            and _outputs.rows_text(stopped, partial=True) is not None
            and len(_runstore.rows(stopped, partial=True)) == _outputs.count(stopped)
            and not _outputs.has_rows(stopped)
        )
        done = _outputs.count(stopped) if stopped else None
    check(
        "the stopped run keeps what its pass appended: the outputs done so far and their rows, no predictions.jsonl",
        kept,
        (done, _runstore.listdir(proj, f"runs/{stopped.name}") if stopped else None),
    )
    flag.write_text("1", encoding="utf-8")
    r = evh(
        "run",
        "create",
        "--system",
        "flaky_v1",
        "--dataset",
        "tickets_v1",
        "--resume",
        stopped.name if stopped else "",
    )
    check("resuming it finishes the run", r.returncode == 0, (r.stdout + r.stderr)[-300:])

    # A run that finished with no output (a cap or a stop before its first item) holds no outputs in either store: no
    # empty outputs.jsonl in the files store, and `--resume` refuses it the same way in both (a resume is a run of its
    # own, so there is nothing to carry).
    nothing = proj / "never-back"
    evh("run", "create", *system("nothing", fail_on="Login", flag=str(nothing)))
    zero = run_dir("nothing_v1")
    with _runstore._InProject(proj):
        _outputs.write_all(zero, {}, [])
        zero_own = _outputs.own(zero)
    runs_before = _runstore.listdir(proj, "runs")
    r = evh("run", "create", "--system", "nothing_v1", "--dataset", "tickets_v1", "--resume", zero.name)
    out = r.stdout + r.stderr
    check(
        "a run that wrote no output holds none: no empty outputs.jsonl, and --resume refuses it (not-found), "
        "starting no run",
        not zero_own
        and "outputs.jsonl" not in _runstore.listdir(proj, f"runs/{zero.name}")
        and r.returncode == 1
        and "cannot resume: no outputs in" in out
        and _runstore.listdir(proj, "runs") == runs_before,
        (zero_own, r.returncode, out[-300:], _runstore.listdir(proj, f"runs/{zero.name}")),
    )

    back = proj / "server-back"
    r = evh("run", "create", *system("refused", refuse_on="export", flag=str(back)))
    gone = run_dir("refused_v1")
    out = r.stdout + r.stderr
    with _runstore._InProject(proj):
        said = "".join(_outputs.outputs(gone).values()) if gone is not None else ""
    check(
        "an item whose every model call was refused stops the run, unwritten, not scored as an answer",
        r.returncode != 0
        and gone is not None
        and "STOPPED" in out
        and "every model call failed" in out
        and "Connection refused" in out
        and "Traceback" not in out
        and not _runstore.exists(proj, f"runs/{gone.name}/scores")
        and "no decision" not in said,
        out[-600:],
    )
    back.write_text("1", encoding="utf-8")
    r = evh(
        "run",
        "create",
        "--system",
        "refused_v1",
        "--dataset",
        "tickets_v1",
        "--resume",
        gone.name if gone else "",
    )
    # A resume is a run of its own (config id and the time it started), unless both start in the same second:
    # read the newest run of the arm, never assume it is the stopped one's directory.
    resumed = run_dir("refused_v1")
    rows = _runview.rows_of(proj, resumed.name)
    with _runstore._InProject(proj):
        answers = list(_outputs.outputs(resumed).values())
    check(
        "resumed with the server back, the refused item is called again and every item is an answer",
        r.returncode == 0
        and len(rows) == len(rows_plain)
        and all(a != "no decision" for a in answers)
        and len(answers) == len(rows_plain),
        ((r.stdout + r.stderr)[-300:], len(rows), len(rows_plain)),
    )
    r = evh("run", "create", *system("broken", model_error=True))
    run = run_dir("broken_v1")
    check(
        "a model's own failed calls (not an unreachable server) are a measurement: the run completes",
        r.returncode == 0 and run is not None and _runstore.exists(proj, f"runs/{run.name}/scores"),
        (r.stdout + r.stderr)[-300:],
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)

from evaluation_harness import run as _run  # noqa: E402

check(
    "the STOPPED line's reason: 'e.g.' does not end the sentence (it read '(e.g.).', the newcomer run of 2026-12-25)",
    _run._first_sentence("set it to the proxy's address (e.g. http://127.0.0.1:4001). Then run it again.")
    == "set it to the proxy's address (e.g. http://127.0.0.1:4001).",
    _run._first_sentence("set it to the proxy's address (e.g. http://127.0.0.1:4001). Then run it again."),
)

sys.exit(summary())
