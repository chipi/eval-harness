#!/usr/bin/env python3
"""What was paid for is kept, recorded as what it is, and counted (review of 2026-12-25).

    python tests/test_resume_and_pay.py

In a throwaway project with an adapter that logs each call and dies where it is told to, $0 and offline: a resume that
dies too keeps what it carried, so the next one calls nothing again, a call-once system's items above all; a resume under
other settings than the run it continues is refused, naming them, and one with a longer time limit is not; two runs of
one system started in the same second are two runs; a round's budget counts every run made for it, a re-timing too, and a
resumed run's carried items once; a run that dies while its score is written is not listed as finished, and resumes; a
download cut off before its length is not taken for the file; a provider's reply that ended in an error is a failed item,
not an empty answer.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _cli, _runstore
proj = Path(tempfile.mkdtemp(prefix="evh-resume-pay-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVH_FOR"):
    os.environ.pop(k, None)
os.environ.setdefault("EVAL_STORE", "files")
os.environ["EVAL_MAX_RETRIES"] = "0"
import _cli  # noqa: E402
import _runstore  # noqa: E402
import yaml  # noqa: E402
from evaluation_harness import _fetch, _format, _outputs  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as model_runs  # noqa: E402

env = dict(os.environ, EVH_ACTOR="person:test", EVAL_BUILD_REF="test-resume-pay", EVAL_MAX_RETRIES="0")

ADAPTER = """
import os, time
from pathlib import Path
from evaluation_harness.adapter import Result

HERE = Path(__file__).resolve().parent


def call_once(params):
    return bool(params.get("once"))


def warmup(params):
    if os.environ.get("GO_AT"):
        time.sleep(max(float(os.environ["GO_AT"]) - time.time(), 0))


def call_system(text, params):
    n = text.split()[0]
    with open(HERE / "calls.log", "a", encoding="utf-8") as f:
        f.write(n + "\\n")
    if os.environ.get("KILL_AT") == n:
        os._exit(9)
    if os.environ.get("GO_AT"):
        time.sleep(0.05)
    return Result(output=f"{params.get('prefix', 'one')} {n}", cost_usd=float(params.get("price", 0)))


def score(output, reference):
    return {"words": float(len(output.split()))}


if os.environ.get("DIE_AT_ROWS"):
    from evaluation_harness import _outputs

    _outputs.write_rows = lambda *a, **k: os._exit(9)
"""


def evh(*args, **more):
    return _cli.run(proj, {**env, **more}, *args)


def system(sid, **params):
    _runstore.write_text(
        proj, f"systems/{sid}.yaml", yaml.safe_dump({"system_id": sid, "adapter": "ad.py", "params": params})
    )


def create(sid, *more, **e):
    return evh("run", "create", "--system", sid, "--dataset", "d", *more, **e)


def calls():
    log = proj / "calls.log"
    got = log.read_text(encoding="utf-8").split() if log.exists() else []
    log.unlink(missing_ok=True)
    return got


def ids(sid):
    return sorted(x for x in _runstore.listdir(proj, "runs") if x.startswith(sid + "_"))


def said(r):
    return (r.stdout + r.stderr)[-700:]


def record(rid):
    """A finished run's record, {} for one that made no score."""
    first = model_runs.first_score(rid)
    return (model_runs.record(first) if first else None) or {}


def texts(rid):
    return _outputs.outputs(model_runs.run_dir(rid))


class Handler(http.server.BaseHTTPRequestHandler):
    """A download that stops short of its length, and a chat endpoint whose first item's reply ends in an error."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("content-length", "1000" if "short" in self.path else "9")
        self.end_headers()
        self.wfile.write(b"only part")
        self.close_connection = True

    def do_POST(self):
        n = json.loads(self.rfile.read(int(self.headers["content-length"])))["messages"][-1]["content"]
        bad = "i1" in n
        body = json.dumps(
            {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
             "choices": [{"index": 0, "finish_reason": "error" if bad else "stop",
                          "message": {"role": "assistant", "content": None if bad else "fine"}}],
             "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        ).encode()  # fmt: skip
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"

try:
    (proj / "data" / "systems").mkdir(parents=True)
    (proj / "ad.py").write_text(ADAPTER, encoding="utf-8")
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    (proj / "src").mkdir()
    for i in range(1, 7):
        (proj / "src" / f"i{i}.txt").write_text(f"i{i} an item\n", encoding="utf-8")
    for r in (evh("dataset", "create", "d", "--source-dir", "src"), evh("dataset", "materialize", "d")):
        if r.returncode:
            raise SystemExit("setup: " + said(r))
    _runstore.write_text(
        proj,
        "goals/g.yaml",
        "goal_id: g\ntitle: t\nstatement: s\ndecision: d\nsuccess_criteria: {primary: {measure: words, direction: higher}}\n"
        "datasets: [{dataset_id: d}]\n",
    )

    # ── a resume that dies too ────────────────────────────────────────────────────────────────────────────────────
    for sid, params in (("plain_v1", {}), ("once_v1", {"once": True})):
        system(sid, **params)
        calls()
        create(sid, KILL_AT="i3")
        create(sid, "--resume", ids(sid)[-1], KILL_AT="i5")
        second = ids(sid)[-1]
        kept = set(texts(second))
        r = create(sid, "--resume", second)
        got = calls()
        twice = sorted({c for c in got if got.count(c) > 1})
        # The item a run died in is called again by a plain system, and held by a call-once one (--recall-failed).
        want = [] if params else ["i3", "i5"]
        check(
            f"{sid}: a resume of a resume calls again only what never came back",
            r.returncode == 0 and twice in (want, ["i5"]) and {"i1", "i2"} <= kept,
            (twice, sorted(kept), said(r)),
        )

    # ── a resume under other settings ─────────────────────────────────────────────────────────────────────────────
    system("edit_v1", prefix="one", call_timeout_s=5)
    create("edit_v1", KILL_AT="i4")
    first = ids("edit_v1")[-1]
    system("edit_v1", prefix="two", call_timeout_s=5)
    calls()
    r = create("edit_v1", "--resume", first)
    check(
        "a resume after the system's settings changed is refused, naming them; nothing is called or written",
        r.returncode == 1 and "ERROR (mismatch)" in r.stderr and "prefix" in r.stderr
        and calls() == [] and ids("edit_v1") == [first],
        said(r),
    )  # fmt: skip
    system("edit_v1", prefix="one", call_timeout_s=60)
    r = create("edit_v1", "--resume", first)
    check(
        "a longer time limit changes no answer: resumed",
        r.returncode == 0 and len(texts(ids("edit_v1")[-1])) == 6,
        said(r),
    )

    # ── two runs in one second ────────────────────────────────────────────────────────────────────────────────────
    system("twin_v1")
    pairs = []
    for _ in range(3):
        before = set(ids("twin_v1"))
        e = {**env, "GO_AT": str(time.time() + 4)}
        ps = [
            subprocess.Popen(
                [sys.executable, str(_cli.CLI), "run", "create", "--system", "twin_v1", "--dataset", "d"],
                cwd=proj, env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            )
            for _ in range(2)
        ]  # fmt: skip
        outs = [p.communicate(timeout=120)[0] for p in ps]
        pairs.append(
            (len(set(ids("twin_v1")) - before), [p.returncode for p in ps], [o[-200:] for o in outs])
        )
    from evaluation_harness import run as runmod

    runs_dir = model_runs.root()
    two = [runmod._claim_run_id(None, "claimed_v1", runs_dir, 1) for _ in range(2)]
    check(
        "an id one command took is not free for the next, though nothing is written under it yet",
        len(set(two)) == 2,
        two,
    )
    check(
        "two runs started together are two runs, each with its own id",
        all(n == 2 and rc == [0, 0] for n, rc, _ in pairs),
        pairs,
    )

    # ── a round's budget ──────────────────────────────────────────────────────────────────────────────────────────
    system("paid_v1", price=1.0, usd_per_mtok_in=1.0, usd_per_mtok_out=1.0)
    r = evh(
        "round",
        "open",
        "g",
        "--dataset",
        "d",
        "--hypothesis",
        "what does it cost to time it again",
        "--budget-usd",
        "10",
    )
    first_run = create("paid_v1", "--goal", "g", "--round", "r1")
    run1 = ids("paid_v1")[-1]
    calls()
    again = [
        create("paid_v1", "--goal", "g", "--round", "r1", "--purpose", "retime", "--of", run1)
        for _ in range(2)
    ]
    n = len(calls())
    check(
        "a round's budget counts its re-timings: $10, $6 spent, $4 left for them all",
        first_run.returncode == 0 and n == 4 and "over-budget" in again[1].stderr,
        (said(r), said(first_run), n, said(again[1])),
    )
    evh("round", "open", "g", "--dataset", "d", "--hypothesis", "what does a crash cost the budget", "--budget-usd", "9",
        "--from", "r1")  # fmt: skip
    rounds = _runstore.listdir(proj, "rounds/g")
    system("crash_v1", price=1.0, usd_per_mtok_in=1.0, usd_per_mtok_out=1.0)
    if "r2.yaml" not in rounds:
        evh("round", "close", "g", "r1", "--conclusion", "timing it again costs as much")
        evh(
            "round",
            "open",
            "g",
            "--dataset",
            "d",
            "--hypothesis",
            "what does a crash cost the budget",
            "--budget-usd",
            "9",
        )
    create("crash_v1", "--goal", "g", "--round", "r2", KILL_AT="i4")
    r = create("crash_v1", "--goal", "g", "--round", "r2", "--resume", ids("crash_v1")[-1])
    calls()
    more = create("paid_v1", "--goal", "g", "--round", "r2")
    check(
        "a resumed run's carried items are charged once: 6 of $9 spent, 3 calls left",
        r.returncode == 0 and len(calls()) == 3,
        (said(r), said(more)),
    )

    # ── a run that dies while its score is written ────────────────────────────────────────────────────────────────
    system("late_v1", price=1.0)
    create("late_v1", DIE_AT_ROWS="1")
    dead = ids("late_v1")[-1]
    calls()
    check(
        "a run whose rows were never written is not a finished run",
        model_runs.first_score(dead) is None,
        [str(x) for x in model_runs.scores_of(dead)],
    )
    r = create("late_v1", "--resume", dead)
    rec = record(ids("late_v1")[-1])
    check(
        "... and resumed, it keeps what its items cost, and calls nothing",
        r.returncode == 0 and calls() == [] and (rec.get("scores") or {}).get("total_cost_usd") == 6.0,
        (said(r), rec.get("scores")),
    )

    # ── a cost or a cap that is no amount ─────────────────────────────────────────────────────────────────────────
    system("nan_v1", price="nan")
    calls()
    r = create("nan_v1", EVAL_MAX_COST_USD="2")
    check(
        "a cost of NaN stops the run: counted, no cap would ever be reached",
        r.returncode != 0 and len(calls()) == 1,
        said(r),
    )
    for bad in ("nan", "inf", "-1"):
        r = create("plain_v1", EVAL_MAX_COST_USD=bad)
        check(
            f"EVAL_MAX_COST_USD={bad} is refused before any call",
            "ERROR (not-configured)" in r.stderr and calls() == [],
            said(r),
        )

    # ── an output torn inside a character ─────────────────────────────────────────────────────────────────────────
    system("torn_v1", prefix="caf\u00e9")
    create("torn_v1", KILL_AT="i4")
    torn = ids("torn_v1")[-1]
    f = model_runs.run_dir(torn) / _outputs.FILE
    if f.is_file():  # the files store; a database's write is whole or absent
        whole_lines = f.read_bytes()
        f.write_bytes(whole_lines + '{"item_id": "i4", "text": "caf\u00e9'.encode()[:-1])
    calls()
    r = create("torn_v1", "--resume", torn)
    check(
        "a last output torn inside a character is an item not done: the run resumes",
        r.returncode == 0 and calls() == ["i4", "i5", "i6"],
        said(r),
    )

    # ── an item that is not what its dataset froze ────────────────────────────────────────────────────────────────
    m = proj / "data" / "materialized" / "d" / "i1.txt"
    kept_text = m.read_text(encoding="utf-8")
    m.write_text("i1 something else\n", encoding="utf-8")
    r = create("plain_v1")
    check("a run on an item edited since it was frozen is refused before any call, naming it",
          "ERROR (mismatch)" in r.stderr and "i1" in r.stderr and calls() == [], said(r))  # fmt: skip
    m.write_text(kept_text, encoding="utf-8")

    # ── what the scorer imports ───────────────────────────────────────────────────────────────────────────────────
    (proj / "helper_words.py").write_text(
        "def count(o):\n    return float(len(o.split()))\n", encoding="utf-8"
    )
    own = ADAPTER.replace(
        "from evaluation_harness.adapter import Result",
        "import sys\nsys.path.insert(0, str(Path(__file__).resolve().parent))\nimport helper_words\nfrom evaluation_harness.adapter import Result",
    )
    (proj / "ad2.py").write_text(own, encoding="utf-8")
    _runstore.write_text(
        proj,
        "systems/imp_v1.yaml",
        yaml.safe_dump({"system_id": "imp_v1", "adapter": "ad2.py", "params": {}}),
    )
    r = create("imp_v1")
    check(
        "a scorer's module that its identity leaves out is named",
        r.returncode == 0 and "helper_words.py" in r.stdout + r.stderr,
        said(r),
    )
    (proj / "ad2.py").write_text(own + '\nSCORER_INPUTS = ["helper_words.py"]\n', encoding="utf-8")
    r = create("imp_v1")
    check(
        "... and declared, it is part of it, and nothing is said",
        r.returncode == 0 and "SCORER_INPUTS" not in r.stdout + r.stderr,
        said(r),
    )

    # ── a run that joins a round while a command changes it ───────────────────────────────────────────────────────
    from evaluation_harness import _rounds
    from evaluation_harness import rounds as rounds_cmd

    os.environ["EVH_ACTOR"] = "person:test"
    late = ids("plain_v1")[-1]
    named = rounds_cmd.require_named

    def joins_meanwhile(what):
        _rounds.join("g", "r2", "plain_v1", late)
        return named(what)

    rounds_cmd.require_named = joins_meanwhile
    try:
        rounds_cmd.retire_body(
            goal="g", round_="r2", arm="crash_v1", label=None, reason="it crashed in the test"
        )
    finally:
        rounds_cmd.require_named = named
    now_in = json.dumps(_rounds.find("g", "r2"), default=str)
    check("a run that joins a round while an arm is retired stays in it", late in now_in, now_in[:600])

    # ── a download cut off; a reply that ended in an error ────────────────────────────────────────────────────────
    try:
        got = _fetch.fetch(f"{base}/short.txt", None)
        why = f"pinned {got[1][:12]}"
    except _fetch.FetchError as exc:
        why = str(exc)
    whole = _fetch.fetch(f"{base}/whole.txt", None)[0].read_bytes()
    check(
        "a download that ends before its length is refused, not pinned; a whole one is taken",
        "9 of the 1000 bytes" in why and whole == b"only part",
        (why, whole),
    )
    _runstore.write_text(
        proj,
        "systems/hosted_v1.yaml",
        f"system_id: hosted_v1\nparams: {{provider: openai, model: m, base_url: {base}/v1, prompt: 'say it', max_tokens: 5}}\n",
    )
    r = create("hosted_v1", OPENAI_API_KEY="none", no_proxy="127.0.0.1")
    rid = ids("hosted_v1")[-1]
    rec = record(rid)
    check(
        "a reply the provider ended in an error is a failed item, called again by --resume, never an empty answer",
        [f["item_id"] for f in rec.get("failed_items") or []] == ["i1"] and "i1" not in texts(rid),
        (said(r), rec.get("failed_items")),
    )
finally:
    srv.shutdown()
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
