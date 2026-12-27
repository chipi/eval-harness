#!/usr/bin/env python3
"""evh arm smoke and a hosted model's variation (RFC-044 G).

    python tests/test_smoke_determinism.py

In a throwaway project ($0, offline, a stand-in adapter that answers differently every call): `determinism` (item 1
twice gave different outputs) is a note, not a flag, when the deployment is hosted or the system's temperature is above 0:
the smoke exits 0 and says "repeats will vary". A local model at temperature 0 (or with no temperature set) keeps the
flag and exits 6, as does every other flag; the note reaches the answer's `notes`, the check the deployment keeps and
the onboarding made through the arm; a deployment that accepts `determinism` still accepts it.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
KIT = HERE.parent / "tutorial"
from evaluation_harness import _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _cli  # noqa: E402
import _runstore  # noqa: E402
from _model_records import deployment, put  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-smoke-det-"))
env = dict(
    os.environ,
    EVAL_HOME=str(proj),
    EVAL_BUILD_REF="test-smoke-det",
    EVAL_MAX_RETRIES="0",
    OPENAI_API_KEY="not-a-key",
)
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD", "OPENAI_BASE_URL"):
    env.pop(k, None)

# Every call answers differently (a counter in the reply); `empty` is a second, unrelated flag.
ADAPTER = """
from types import SimpleNamespace

N = [0]

def call_system(text, params):
    N[0] += 1
    out = "" if params.get("empty") else f"answer {N[0]}"
    return SimpleNamespace(output=out, tokens_in=1, tokens_out=2, cost_usd=0.0, latency_ms=None, extra={}, meta={})

def score(output, reference):
    return {"words": float(len(output.split()))}

PRIMARY_METRIC = "words"
"""

FLAG = "  - determinism:"
NOTE = "  note: determinism:"


def evh(*args):
    return _cli.run(proj, env, *args)


def system(name, record, dep=None, **params):
    body = "".join(f"  {k}: {json.dumps(v)}\n" for k, v in params.items())
    head = f"system_id: {name}_v1\nadapter: det_adapter.py\nmodel_record: {record}\n" + (
        f"deployment: {dep}\n" if dep else ""
    )
    _runstore.write_text(proj, f"systems/{name}_v1.yaml", head + "params:\n" + body)
    return f"{name}_v1"


def smoke(name, record, *extra, dep=None, **params):
    return evh(
        "arm", "smoke", "--system", system(name, record, dep, **params), "--dataset", "tickets_v1", *extra
    )


def noted(r):
    return NOTE in r.stdout and FLAG not in r.stdout and "repeats will vary" in r.stdout


try:
    for d in () if _runstore.sqlite() else ("systems", "models"):
        (proj / "data" / d).mkdir(parents=True)
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    (proj / "det_adapter.py").write_text(ADAPTER, encoding="utf-8")
    put(
        proj,
        {
            "model_id": "box",
            "kind": "llm",
            "aliases": ["box:1"],
            "deployments": [{"id": "d", "where": "x3", "digest": "sha256:aa"}],
        },
    )
    put(
        proj,
        {
            "model_id": "gate",
            "kind": "llm",
            "aliases": ["gate:1"],
            "deployments": [{"id": "d", "where": "openrouter", "backend": "hosted", "digest": "sha256:bb"}],
        },
    )
    put(
        proj,
        {
            "model_id": "kept",
            "kind": "llm",
            "aliases": ["kept:1"],
            "deployments": [
                {
                    "id": "d",
                    "where": "x3",
                    "digest": "sha256:aa",
                    "accepted": {"determinism": "greedy, still varies on this GPU"},
                }
            ],
        },
    )
    r = evh("dataset", "create", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", "tickets_v1")
    check("setup: the tutorial dataset is frozen and materialized", r.returncode == 0, r.stderr[-300:])

    r = smoke("hosted_dep", "gate", "--no-record", temperature=0)
    check(
        "hosted deployment (backend hosted), temperature 0, outputs vary: a note, SMOKE PASS, exit 0",
        r.returncode == 0 and "SMOKE PASS" in r.stdout and noted(r),
        (r.returncode, r.stdout[-500:]),
    )
    r = smoke(
        "hosted_prov",
        "box",
        "--no-record",
        provider="openai",
        base_url="https://api.example.com/v1",
        temperature=0,
    )
    check(
        "hosted provider (openai at a non-local base), temperature 0, outputs vary: a note, exit 0",
        r.returncode == 0 and "SMOKE PASS" in r.stdout and noted(r),
        (r.returncode, r.stdout[-500:], r.stderr[-300:]),
    )
    r = smoke("warm", "box", "--no-record", temperature=0.7)
    check(
        "local at temperature 0.7, outputs vary: a note naming the temperature, exit 0",
        r.returncode == 0 and "SMOKE PASS" in r.stdout and noted(r) and "temperature 0.7" in r.stdout,
        (r.returncode, r.stdout[-500:]),
    )
    r = smoke("cold", "box", "--no-record", temperature=0)
    check(
        "local at temperature 0, outputs vary: the determinism flag, SMOKE CHECK, exit 6",
        r.returncode == 6 and "SMOKE CHECK" in r.stdout and FLAG in r.stdout and NOTE not in r.stdout,
        (r.returncode, r.stdout[-500:]),
    )
    r = smoke("unset", "box", "--no-record")
    check(
        "local with no temperature set, outputs vary: the flag and exit 6 (unknown is treated as local)",
        r.returncode == 6 and FLAG in r.stdout,
        (r.returncode, r.stdout[-500:]),
    )
    r = smoke(
        "loopback",
        "box",
        "--no-record",
        provider="openai",
        base_url="http://localhost:8000/v1",
        temperature=0,
    )
    check(
        "openai at a local base, temperature 0, outputs vary: local, so the flag and exit 6",
        r.returncode == 6 and FLAG in r.stdout,
        (r.returncode, r.stdout[-500:], r.stderr[-300:]),
    )
    r = smoke("hosted_empty", "gate", "--no-record", temperature=0, empty=True)
    check(
        "hosted with another flag (no output): the other flag still exits 6, and the determinism flag is not raised",
        r.returncode == 6 and "SMOKE CHECK" in r.stdout and "  - runs:" in r.stdout and FLAG not in r.stdout,
        (r.returncode, r.stdout[-500:]),
    )
    r = smoke("kept_arm", "kept", dep="d", temperature=0)
    check(
        "a deployment that accepts determinism: the local temperature-0 flag is accepted, exit 0",
        r.returncode == 0 and "accepted: determinism" in r.stdout,
        (r.returncode, r.stdout[-500:]),
    )

    r = smoke("json_arm", "gate", "--json", temperature=0)
    j = json.loads(r.stdout)["result"] if r.stdout.strip().startswith("{") else {}
    check(
        "--json: status pass, no flags, and the note in `notes`",
        j.get("status") == "pass"
        and j.get("flags") == []
        and any("repeats will vary" in n for n in j.get("notes", [])),
        (r.stdout[:600], r.stderr[-300:]),
    )
    checks = deployment(proj, "gate", "d").get("checks") or []
    last = checks[-1] if checks else {}
    check(
        "the deployment's check keeps the note beside the passing status",
        last.get("status") == "pass"
        and any("repeats will vary" in n for n in (last.get("report") or {}).get("notes", [])),
        last,
    )

    put(
        proj,
        {
            "model_id": "viagate",
            "kind": "baseline",
            "aliases": ["via:1"],
            "deployments": [{"id": "d", "where": "openrouter", "backend": "hosted", "digest": "sha256:bb"}],
        },
    )
    r = evh(
        "model",
        "onboard",
        "viagate",
        "--system",
        system("via", "viagate", temperature=0),
        "--dataset",
        "tickets_v1",
        "--json",
    )
    ans = json.loads(r.stdout)["result"] if r.stdout.strip().startswith("{") else {}
    check(
        "model onboard through the arm: passes, and the answer carries the smoke's note",
        r.returncode == 0
        and ans.get("status") == "pass"
        and any("repeats will vary" in n for n in ans.get("notes", [])),
        (r.returncode, r.stdout[:600], r.stderr[-300:]),
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
