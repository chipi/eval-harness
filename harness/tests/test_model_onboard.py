#!/usr/bin/env python3
"""evh model onboard (RFC-020), against a fake OpenAI-shaped server that reasons unless told not to.

python tests/test_model_onboard.py
"""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import yaml  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _runstore  # noqa: E402
from _model_records import deployment, put, view  # noqa: E402
from _schema import answer_problems  # noqa: E402

HITS: list[dict] = []  # the bodies the fake server was sent


class Fake(http.server.BaseHTTPRequestHandler):
    def _send(self, doc):
        data = json.dumps(doc).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send({"models": [{"name": "fake:1b", "model": "fake:1b", "digest": "abc123def456" + "0" * 52}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        HITS.append(body)
        off = body.get("reasoning_effort") == "none"
        msg = {"role": "assistant", "content": '{"answer": "yes", "reason": "17 has no divisors"}'}
        if not off:
            msg["reasoning"] = "Let me think. 17 divided by 2, 3, 5 ... prime."
        self._send(
            {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "fake:1b",
                "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 12 if off else 60, "total_tokens": 52},
            }
        )

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}/v1"

with tempfile.TemporaryDirectory() as td:
    data = Path(td) / "data"
    if not _runstore.sqlite():
        (data / "models").mkdir(parents=True)
    rec: dict[str, Any] = {
        "model_id": "fake-1b",
        "kind": "llm",
        "aliases": ["fake:1b"],
        "deployments": [
            {
                "id": "here",
                "where": "here",
                "tag": "fake:1b",
                "digest": "abc123def456",
                "endpoint": {"provider": "openai", "base_url": base, "model": "fake:1b"},
            }
        ],
        "settings": {"reasoning_effort": "none"},
    }
    put(td, rec)
    env = {**os.environ, "EVAL_HOME": td, "EVAL_DATA_DIR": str(data), "OPENAI_API_KEY": "local"}
    run = subprocess.run(
        [
            sys.executable,
            str(HERE / "scripts" / "cli.py"),
            "model",
            "onboard",
            "fake-1b",
            "--deployment",
            "here",
        ],
        capture_output=True,
        text=True,
        env=env,
        encoding="utf-8",
    )
    out = run.stdout + run.stderr
    check(
        "onboard: a model whose settings turn its reasoning off passes",
        run.returncode == 0 and "ONBOARD PASS" in out,
        out[-600:],
    )
    probes = [json.dumps(b.get("messages")) for b in HITS]
    check(
        "onboard of an LLM sends the fixed probe text and nothing else: no item of any dataset leaves",
        len(probes) == 3 and all("is 17 a prime number" in p for p in probes),
        probes,
    )
    sent = len(HITS)
    bad = subprocess.run(
        [
            sys.executable,
            str(HERE / "scripts" / "cli.py"),
            "model",
            "onboard",
            "fake-1b",
            "--deployment",
            "here",
            "--system",
            "s_v1",
            "--dataset",
            "d_v1",
        ],
        capture_output=True,
        text=True,
        env=env,
        encoding="utf-8",
    )
    text = bad.stdout + bad.stderr
    check(
        "onboard of an LLM with --system or --dataset is refused, not ignored: bad-argument, says they do not apply to a "
        "hosted endpoint and where to check a system on a dataset (arm smoke); nothing is sent",
        bad.returncode != 0
        and "bad-argument" in text
        and "--system" in text
        and "--dataset" in text
        and "arm smoke" in text
        and len(HITS) == sent
        and "ONBOARD PASS" not in text,
        text[-500:],
    )
    got = view(td, "fake-1b")
    caps = got.get("capabilities") or {}
    check(
        "onboard: it reasons by default, and the record's setting turns it off",
        caps.get("reasons") is True and caps.get("reasoning_off") == "reasoning_effort: none",
        caps,
    )
    report = (got["deployments"][0].get("onboarding") or {}).get("report") or {}
    check(
        "onboard: JSON mode is the model's; determinism and speed are the deployment's",
        caps.get("json_mode") is True
        and "deterministic" not in caps
        and "tokens_per_s" not in caps
        and report.get("deterministic") is True
        and isinstance(report.get("tokens_per_s"), float),
        (caps, report),
    )
    check("onboard: a digest the build extends is no change", not got.get("history"), got.get("history"))
    check(
        "onboard: the build's full digest and checked_at are written",
        got["deployments"][0]["digest"].startswith("abc123def456")
        and len(got["deployments"][0]["digest"]) == 64
        and got["deployments"][0].get("checked_at"),
        got["deployments"][0],
    )
    check(
        "onboard: the onboarding is recorded as pass, in the deployment",
        (got["deployments"][0].get("onboarding") or {}).get("status") == "pass" and "onboarding" not in got,
    )
    check("onboard: the settings are never changed", got["settings"] == rec["settings"])
    stored = deployment(td, "fake-1b", "here")
    check(
        "onboard: the onboarding is a dated check of the deployment's own record; the model record holds none",
        [c.get("kind") for c in stored.get("checks") or []] == ["onboarding"]
        and stored["checks"][0].get("at")
        and stored["checks"][0].get("by")
        and "actor" not in stored
        and "deployments" not in yaml.safe_load(_runstore.read_text(td, "models/fake-1b.yaml")),
        stored,
    )

    acc_run = subprocess.run(
        [sys.executable, str(HERE / "scripts" / "cli.py"), "deployment", "accept", "fake-1b", "here",
         "--flag", "determinism", "--reason", "it is checked again on every onboarding"],
        capture_output=True, text=True, env={**env, "EVH_ACTOR": "person:tester"}, encoding="utf-8",
    )  # fmt: skip
    check(
        "a deployment model-onboard wrote is saved again through the model (deployment-accept)",
        acc_run.returncode == 0
        and [c.get("kind") for c in deployment(td, "fake-1b", "here")["checks"]]
        == ["onboarding", "approval"],
        (acc_run.stdout + acc_run.stderr)[-400:],
    )
    rec2 = {**rec, "settings": {}}
    put(td, rec2)
    run = subprocess.run(
        [
            sys.executable,
            str(HERE / "scripts" / "cli.py"),
            "model",
            "onboard",
            "fake-1b",
            "--deployment",
            "here",
        ],
        capture_output=True,
        text=True,
        env=env,
        encoding="utf-8",
    )
    out = run.stdout + run.stderr
    check(
        "onboard: a reasoning model with no reasoning setting is flagged",
        run.returncode == 6
        and "reasoning: it reasons by default and the record sets no reasoning_effort" in out,
        out[-600:],
    )
    put(td, {**rec2, "accepted": {"reasoning": "it cannot stop reasoning; low is the least"}})
    run = subprocess.run(
        [
            sys.executable,
            str(HERE / "scripts" / "cli.py"),
            "model",
            "onboard",
            "fake-1b",
            "--deployment",
            "here",
        ],
        capture_output=True,
        text=True,
        env=env,
        encoding="utf-8",
    )
    acc = view(td, "fake-1b")["deployments"][0].get("onboarding") or {}
    check(
        "onboard: a flag kind the record accepts is reported as accepted, with why, and does not fail it",
        run.returncode == 0
        and "ONBOARD PASS" in run.stdout
        and "accepted: reasoning" in run.stdout
        and "low is the least" in run.stdout
        and acc.get("status") == "pass"
        and acc.get("accepted")
        and not acc.get("flags"),
        run.stdout[-600:],
    )
    rec3 = {**rec, "deployments": [{**rec["deployments"][0], "digest": "ffffffffffff"}]}
    put(td, rec3)
    run = subprocess.run(
        [
            sys.executable,
            str(HERE / "scripts" / "cli.py"),
            "model",
            "onboard",
            "fake-1b",
            "--deployment",
            "here",
        ],
        capture_output=True,
        text=True,
        env=env,
        encoding="utf-8",
    )
    check(
        "onboard: a build the server serves differently is flagged",
        run.returncode == 6 and "build: here serves abc123def456" in run.stdout,
        run.stdout[-600:],
    )
    got3 = view(td, "fake-1b")
    hist = got3.get("history") or []
    check(
        "onboard: the record takes the build it found, and its history keeps the one replaced",
        got3["deployments"][0]["digest"].startswith("abc123def456")
        and len(hist) == 1
        and hist[0]["what"] == "deployment here: digest"
        and hist[0]["from"] == "ffffffffffff"
        and hist[0]["to"].startswith("abc123def456"),
        hist,
    )

    other = {**rec["deployments"][0], "id": "there", "where": "there"}
    put(td, {**rec, "deployments": [rec["deployments"][0], other]})
    run = subprocess.run(
        [sys.executable, str(HERE / "scripts" / "cli.py"), "model", "onboard", "fake-1b"],
        capture_output=True,
        text=True,
        env=env,
        encoding="utf-8",
    )
    check(
        "onboard: with two deployments one must be named",
        run.returncode != 0 and "--deployment: one of here, there" in run.stdout + run.stderr,
        (run.stdout + run.stderr)[-400:],
    )
    run = subprocess.run(
        [
            sys.executable,
            str(HERE / "scripts" / "cli.py"),
            "model",
            "onboard",
            "fake-1b",
            "--deployment",
            "there",
        ],
        capture_output=True,
        text=True,
        env=env,
        encoding="utf-8",
    )
    got = view(td, "fake-1b")
    deps = {d["id"]: d for d in got["deployments"]}
    check(
        "onboard: --deployment writes the onboarding into that deployment only",
        deps["there"].get("onboarding", {}).get("status") in ("pass", "check")
        and "onboarding" not in deps["here"]
        and "checked_at" in deps["there"]
        and "checked_at" not in deps["here"],
        {k: sorted(v) for k, v in deps.items()},
    )

# ── via-arm: a baseline onboarded through an arm, through the generic core worker ──
import shutil  # noqa: E402

import _cli  # noqa: E402
from _model_records import stamp  # noqa: E402

VIA_ADAPTER = """
from types import SimpleNamespace

def call_system(text, params):
    words = text.split()[:5]
    return SimpleNamespace(output=" ".join(words), tokens_in=1, tokens_out=len(words), cost_usd=None,
                           latency_ms=None, extra={}, meta={})

def score(output, reference):
    return {"words": float(len(output.split()))}
"""

with tempfile.TemporaryDirectory() as td2:
    proj = Path(td2)
    venv = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-onboard-via", EVAL_MAX_RETRIES="0")
    for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD"):
        venv.pop(k, None)
    (proj / "data" / "systems").mkdir(parents=True)
    stamp(proj / "data")
    (proj / "data" / "models").mkdir(parents=True)
    shutil.copytree(HERE / "tutorial" / "tickets", proj / "tutorial" / "tickets")
    (proj / "adapter.py").write_text(VIA_ADAPTER, encoding="utf-8")
    _runstore.write_text(
        proj,
        "systems/lead_v1.yaml",
        "system_id: lead_v1\nadapter: adapter.py\nparams:\n  max_tokens: 9\n",
    )
    r = _cli.run(proj, venv, "dataset", "create", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else _cli.run(proj, venv, "dataset", "materialize", "tickets_v1")
    check(
        "via-arm setup: the tutorial dataset is frozen and materialized", r.returncode == 0, r.stderr[-300:]
    )
    put(proj, {"model_id": "lead", "kind": "baseline", "aliases": ["lead-5"]})
    run = _cli.run(proj, venv, "model", "onboard", "lead", "--system", "lead_v1", "--dataset", "tickets_v1")
    dep = (view(proj, "lead").get("deployments") or [{}])[0]
    check(
        "onboard via-arm: a baseline is onboarded through an arm that runs it, end to end through the core worker",
        run.returncode == 0
        and "ONBOARD PASS" in run.stdout
        and dep.get("id") == "local"
        and (dep.get("onboarding") or {}).get("status") == "pass"
        and "SMOKE PASS" in ((dep.get("onboarding") or {}).get("report") or {}).get("smoke", ""),
        (run.stdout + run.stderr)[-600:],
    )
    again = _cli.run(
        proj, venv, "model", "onboard", "lead", "--system", "lead_v1", "--dataset", "tickets_v1", "--json"
    )
    answer = json.loads(again.stdout)["result"] if again.returncode == 0 else {}
    check(
        "model-onboard: its answer is what its schema declares (the API's)",
        again.returncode == 0 and not answer_problems("model-onboard", answer),
        ((again.stdout + again.stderr)[-300:], answer_problems("model-onboard", answer)),
    )
    # A smoke that cannot run must refuse the onboarding, not write a false ONBOARD PASS.
    before_refusal = view(proj, "lead")
    # store-aware (RFC-025): the DB rows under sqlite, the tree under files
    _runstore.rmtree(proj, "materialized")
    run = _cli.run(proj, venv, "model", "onboard", "lead", "--system", "lead_v1", "--dataset", "tickets_v1")
    check(
        "onboard via-arm: a smoke that cannot run refuses the onboarding and writes nothing",
        run.returncode != 0
        and "ONBOARD PASS" not in run.stdout
        and "ERROR (not-materialized)" in run.stdout + run.stderr
        and view(proj, "lead") == before_refusal,
        (run.stdout + run.stderr)[-600:],
    )

srv.shutdown()
sys.exit(summary())
