#!/usr/bin/env python3
"""The deploy sheet (RFC-023 step 7, PRD-005 FR3): what production must match, and whether a capture says it did.

    python tests/test_deploy_sheet.py

In a throwaway project ($0, offline): a project adapter that reports its model and prompt hash per item and says,
from a capture's record, what production ran; a model record with an alias, a deployment and a setting the arm does
not send; one arm promoted, one not. The sheet names the promoted run, the record and deployment, what was sent (and
the bookkeeping that was not), the record's setting left out, what the items reported, the adapter; the capture
check counts matches (the model by its record id or alias), what differs and what is not recorded, and exits 1
unless every record matches. Nothing is written.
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
from evaluation_harness._check import check, summary  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _runstore  # noqa: E402
from _model_records import put  # noqa: E402
from evaluation_harness import _format  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-deploy-"))
env = dict(
    os.environ,
    EVH_ACTOR="person:test",
    EVAL_HOME=str(proj),
    EVAL_BUILD_REF="test-deploy",
    PYTHONPATH=str(HERE),
)
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD"):
    env.pop(k, None)


import _cli  # noqa: E402


def evh(*args):
    return _cli.run(proj, env, *args)


def out(r):
    return r.stdout + r.stderr


def refused(r, text):
    return r.returncode != 0 and "Traceback" not in out(r) and text in out(r)


def snapshot():
    # SQLite's -shm is the readers' shared index, written by every read; macOS keeps it after the last close
    # (_store.py), Linux removes it, so only on macOS would a read show as a write.
    return {
        str(p.relative_to(proj)): p.stat().st_mtime_ns
        for p in proj.rglob("*")
        if p.is_file() and not p.name.endswith(".sqlite-shm")
    }


try:
    data = proj / "data"
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    for d in ("systems", "models"):
        (data / d).mkdir(parents=True)
    shutil.copytree(KIT / "tickets", proj / "tickets")
    r = evh("dataset", "create", "tickets_v1", "--source-dir", "tickets")
    r = r if r.returncode else evh("dataset", "materialize", "tickets_v1")
    check("setup: a dataset", r.returncode == 0, out(r)[-300:])
    (proj / "adapter.py").write_text(
        "from evaluation_harness.adapter import Result, score  # noqa: F401\n"
        "def call_system(text, params):\n"
        '    return Result(output=text.split(".")[0] + ".", cost_usd=0.0,\n'
        '                  meta={"model": params.get("model"), "prompt_sha": "p1", "gates": text[:12]})\n'
        "def production_ran(record):\n"
        '    f = record.get("fields") or {}\n'
        '    return {"model": f.get("model"), "prompt_sha": f.get("prompt_sha")}\n',
        encoding="utf-8",
    )
    (proj / "plain.py").write_text(
        "from evaluation_harness.adapter import Result, score  # noqa: F401\n"
        "def call_system(text, params):\n"
        '    return Result(output=text.split(".")[0] + ".", cost_usd=0.0)\n',
        encoding="utf-8",
    )
    put(
        proj,
        {
            "model_id": "m-one",
            "kind": "llm",
            "name": "Model one",
            "aliases": ["m-one-alias"],
            "deployments": [{"id": "hosted", "where": "a gateway", "tag": "m-one-alias"}],
            "settings": {"temperature": 0},
        },
    )
    for cid, adapter in (("own_v1", "adapter.py"), ("own2_v1", "adapter.py"), ("plain_v1", "plain.py")):
        _runstore.write_text(
            proj,
            f"systems/{cid}.yaml",
            f"system_id: {cid}\nadapter: {adapter}\n"
            "params:\n  provider: echo\n  model: m-one-alias\n  usd_per_mtok_in: 1.0\n",
        )
        r = evh("run", "create", cid.replace("_v1", ""), "--system", cid, "--dataset", "tickets_v1")
        check(f"setup: {cid} runs", r.returncode == 0, out(r)[-300:])
    r = evh("run", "promote", "own", "--reason", "The arm we deploy, for the deploy sheet's test.")
    check("setup: own_v1 is promoted", r.returncode == 0, out(r)[-300:])
    rows = [
        {"id": "d1", "body": "x", "created_at": "2026-11-01T00:00:00Z", "model": "m-one", "prompt_sha": "p1"},
        {
            "id": "d2",
            "body": "y",
            "created_at": "2026-11-01T01:00:00Z",
            "model": "m-one-alias",
            "prompt_sha": "p1",
        },
        {"id": "d3", "body": "z", "created_at": "2026-11-01T02:00:00Z", "model": "m-two", "prompt_sha": "p2"},
        {"id": "d4", "body": "w", "created_at": "2026-11-01T03:00:00Z", "model": "m-one"},
    ]
    (proj / "prod.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows), encoding="utf-8")
    r = evh(
        "capture",
        "create",
        "prod",
        "--importer",
        "jsonl",
        "--query",
        json.dumps({"path": "prod.jsonl"}),
    )
    check("setup: a capture of what production ran", r.returncode == 0, out(r)[-300:])
    (proj / "good.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows[:2]), encoding="utf-8")
    r = evh(
        "capture",
        "create",
        "good",
        "--importer",
        "jsonl",
        "--query",
        json.dumps({"path": "good.jsonl"}),
    )
    check("setup: a capture where production ran the promoted arm", r.returncode == 0, out(r)[-300:])
    (proj / "partial.jsonl").write_text(
        "".join(json.dumps(x) + "\n" for x in (rows[0], rows[3])), encoding="utf-8"
    )
    r = evh(
        "capture",
        "create",
        "partial",
        "--importer",
        "jsonl",
        "--query",
        json.dumps({"path": "partial.jsonl"}),
    )
    check(
        "setup: a capture that matches where it says, and does not say the prompt once",
        r.returncode == 0,
        out(r)[-300:],
    )
    before = snapshot()

    # ── the sheet ────────────────────────────────────────────────────────────────────────────
    r = evh("system", "deploy-sheet", "own_v1")
    check(
        "the sheet: the promoted run, the model record and its deployment, the dataset and reference",
        r.returncode == 0
        and "measured by   own on tickets_v1, against no reference" in r.stdout
        and "None" not in r.stdout
        and "promoted      as the dataset's baseline on tickets_v1, version 1," in r.stdout
        and "record        m-one" in r.stdout
        and "tag           m-one-alias" in r.stdout,
        out(r)[-900:],
    )
    check(
        "what was sent, the bookkeeping that was not, and a record setting the arm left out",
        "model                  m-one-alias" in r.stdout
        and "(bookkeeping, not sent: usd_per_mtok_in)" in r.stdout
        and "NOTE: the record sets temperature: 0; this arm did not send it" in r.stdout,
        out(r)[-900:],
    )
    check(
        "what the items reported (a key with few values; a per-item account is left out), the adapter",
        "prompt_sha             p1" in r.stdout
        and "gates" not in r.stdout
        and "adapter         adapter.py" in r.stdout,
        out(r)[-900:],
    )
    r = evh("system", "deploy-sheet", "own2_v1")
    check(
        "an arm not promoted: its latest run, said so",
        r.returncode == 0 and "promoted      no: this is the arm's latest run" in r.stdout,
        out(r)[-400:],
    )
    r = evh("system", "deploy-sheet", "own_v1", "--json")
    j = json.loads(r.stdout)["result"] if r.returncode == 0 else {}
    check(
        "--json: the same sheet as data",
        j.get("run_id") == "own"
        and j["model"]["record"] == "m-one"
        and j["record_settings_not_sent"] == {"temperature": 0}
        and "usd_per_mtok_in" not in j["sent"]
        and j["sent"].get("model") == "m-one-alias"
        and j["reported"].get("prompt_sha") == ["p1"],
        out(r)[-400:],
    )

    # ── the capture check ────────────────────────────────────────────────────────────────────
    r = evh("system", "deploy-sheet", "own_v1", "--capture", "prod")
    check(
        "--capture: the model matched by record id or alias, what differs and what is not recorded; exit 6",
        r.returncode == 6
        and "model        3 match; differ: m-two (1)" in r.stdout
        and "prompt_sha   2 match; differ: p2 (1); not recorded: 1" in r.stdout
        and "NOT every captured decision was made by the promoted model and prompt" in r.stdout,
        out(r)[-600:],
    )
    r = evh("system", "deploy-sheet", "own_v1", "--capture", "prod", "--json")
    j = json.loads(r.stdout).get("result", {}) if r.stdout.strip().startswith("{") else {}
    check(
        "--capture --json: the check as data, exit 6 when it differs",
        r.returncode == 6
        and j["capture_check"]["ok"] is False
        and j["capture_check"]["keys"]["model"]["differ"] == {"m-two": 1},
        out(r)[-400:],
    )
    r = evh("system", "deploy-sheet", "own_v1", "--capture", "partial")
    check(
        "--capture: a record that does not say is not a match (all that say match, still exit 1)",
        r.returncode == 6
        and "prompt_sha   1 match; not recorded: 1" in r.stdout
        and "NOT every captured decision" in r.stdout,
        out(r)[-400:],
    )
    r = evh("system", "deploy-sheet", "own_v1", "--capture", "good", "--json")
    j = json.loads(r.stdout).get("result", {}) if r.stdout.strip().startswith("{") else {}
    check(
        "--capture where every record matches: said so, exit 0",
        r.returncode == 0
        and j.get("capture_check", {}).get("ok") is True
        and "every captured decision was made by the promoted model and prompt"
        in evh("system", "deploy-sheet", "own_v1", "--capture", "good").stdout,
        out(r)[-400:],
    )
    check("the sheet writes nothing", snapshot() == before, "files changed")

    # ── refusals ─────────────────────────────────────────────────────────────────────────────
    r = evh("system", "deploy-sheet", "no_such_v1")
    check("refused: a system with no run", refused(r, "no run of that system"), out(r)[-200:])
    r = evh("system", "deploy-sheet", "plain_v1", "--capture", "prod")
    check(
        "refused: --capture with an adapter that cannot say what production ran",
        refused(r, "has no production_ran(record)"),
        out(r)[-200:],
    )
    r = evh("system", "deploy-sheet", "own_v1", "--capture", "no_such")
    check("refused: an unknown capture", refused(r, "no capture"), out(r)[-200:])
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
