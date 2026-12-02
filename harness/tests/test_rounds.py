#!/usr/bin/env python3
"""Eval rounds (ADR-0004): open, run, the evidence and its suggestions, retire, close, the next.

    python tests/test_rounds.py

In a throwaway project built from the tutorial ($0, offline, the echo provider): a round of a goal
is opened carrying two arms in, a third runs naming it; `evh round list` suggests retiring the arm the
test finds significantly worse, with the command; the retirement and the close (promoting the leader) are
recorded; a closed round refuses new runs; the next round continues it; validate checks the
records; the leaderboard scopes to a round; the goal page shows the rounds. Rounds are optional:
a project without them is unchanged (every other test).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1] / "scripts"  # the core modules (this file is in tests/)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
sys.path.insert(0, str(Path(__file__).resolve().parent))  # its siblings in tests/
import _serve  # noqa: E402

KIT = HERE.parent / "tutorial"
import yaml  # noqa: E402
from evaluation_harness import _common, _format, _rounds  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _runstore  # noqa: E402

proj = Path(tempfile.mkdtemp(prefix="evh-rounds-"))
env = dict(os.environ, EVH_ACTOR="person:test", EVAL_HOME=str(proj), EVAL_BUILD_REF="test-rounds")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD", "EVAL_GOALS_DIR"):
    env.pop(k, None)


import _cli  # noqa: E402


def evh(*args):
    return _cli.run(proj, env, *args)


def out(r):
    return r.stdout + r.stderr


def serve():
    """catalog-serve on a free port, once it answers: (the process, the port, its bearer token)."""
    p, port, _out = _serve.start(proj, env)
    return p, port, (proj / ".build" / "api-token").read_text(encoding="utf-8").strip()


def api(port, token, path):
    """One GET of the API: (status, the JSON body)."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/v1{path}", headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 - the test's own server  # nosec B310
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def result(*args):
    """A --json command's result."""
    return json.loads(evh(*args, "--json").stdout)["result"]


def allow(pairs):
    """Allow these (dataset, system) pairs a second measurement (validate.json's `duplicate_ok`)."""
    policy = (
        json.loads(_runstore.read_text(proj, "validate.json"))
        if _runstore.exists(proj, "validate.json")
        else {}
    )
    policy["duplicate_ok"] = [*(policy.get("duplicate_ok") or []), *pairs]
    _runstore.write_text(proj, "validate.json", json.dumps(policy))


try:
    data = proj / "data"
    (data / "systems").mkdir(parents=True)
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    (data / "goals").mkdir()
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    _runstore.write_text(
        proj,
        "goals/tickets_summary.yaml",
        (KIT / "goals" / "tickets_summary.yaml").read_text(encoding="utf-8"),
    )
    r = evh("dataset", "create", "--dataset-id", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", "--dataset-id", "tickets_v1")
    check("setup: the tutorial dataset", r.returncode == 0, r.stderr[-300:])
    r = evh(
        "label",
        "import",
        "--sheet",
        str(KIT / "gold"),
        "--dataset-id",
        "tickets_v1",
        "--set",
        "owner_gold",
        "--by",
        "owner",
    )
    r = (
        r
        if r.returncode
        else evh(
            "reference",
            "promote",
            "--dataset-id",
            "tickets_v1",
            "--labels",
            "owner_gold",
            "--tier",
            "gold",
            "--reason",
            "The kit's hand-written summaries decide.",
            "--by",
            "owner",
        )
    )
    check("setup: the kit's gold, imported and promoted", r.returncode == 0, (r.stdout + r.stderr)[-300:])
    for arm in ("lead1", "lead2"):
        _runstore.write_text(
            proj,
            f"systems/tickets_{arm}_v1.yaml",
            (KIT / "systems" / f"tickets_{arm}_v1.yaml").read_text(encoding="utf-8"),
        )
        evh("run", "create", "--system", f"tickets_{arm}_v1", "--dataset", "tickets_v1")

    r = evh("round", "list", "tickets_summary")
    check(
        "rounds are optional: a goal without any says so, and how to start",
        "has no rounds" in r.stdout,
        out(r),
    )

    r = evh(
        "round", "open", "--goal", "tickets_summary", "--dataset", "tickets_v1",
        "--hypothesis", "how many leading sentences summarise a ticket best",
        "--keep", "tickets_lead1_v1,tickets_lead2_v1",
    )  # fmt: skip
    doc = _runstore.read_text(proj, "rounds/tickets_summary/r1.yaml") if r.returncode == 0 else ""
    check(
        "round-open: writes r1, open, with the arms carried in",
        "status: open" in doc and "tickets_lead1_v1" in doc,
        out(r),
    )

    cfg = (KIT / "systems" / "tickets_author_v1.yaml").read_text(encoding="utf-8")
    _runstore.write_text(proj, "systems/tickets_author_v1.yaml", cfg)
    r = evh(
        "run",
        "create",
        "--system",
        "tickets_author_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
        "--round",
        "r1",
    )
    run = next(
        (data / "runs" / n for n in _runstore.listdir(proj, "runs") if n.startswith("tickets_author_v1_")),
        None,
    )
    check(
        "a run naming the round runs in it, and the run records the round",
        r.returncode == 0
        and run is not None
        and _runstore.read_json(proj, f"runs/{run.name}/run.json").get("round") == "r1",
        out(r)[-300:],
    )

    arms1 = (yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r1.yaml")) or {}).get(
        "arms"
    ) or []
    ran: dict[str, Any] = next((a for a in arms1 if a["system"] == "tickets_author_v1"), {})
    kept: dict[str, Any] = next((a for a in arms1 if a["system"] == "tickets_lead1_v1"), {})
    check(
        "a run made with --round joins its system's arm: ran in the round, read through the run; --keep's arms carried",
        ran.get("runs") == [run.name if run else None]
        and ran.get("entered", {}).get("how") == "ran"
        and "label" not in ran
        and kept.get("entered", {}).get("how") == "carried"
        and len(kept.get("runs") or []) == 1,
        json.dumps(arms1)[:600],
    )
    r = evh("round", "evidence", "tickets_summary", "r1")
    # On gold over six tickets lead2 leads and no arm differs significantly: more items, the evidence says.
    check(
        "rounds: the evidence and its suggestions, each as the command that does it",
        "leader tickets_lead2_v1" in r.stdout
        and "not significantly different from the leader" in r.stdout
        and "evh stats rank-stability tickets_v1" in r.stdout
        and "evh round close --goal tickets_summary --round r1" in r.stdout,
        r.stdout[-900:],
    )
    r = evh("dataset", "leaderboard", "tickets_v1", "--round", "r1")
    check(
        "leaderboard --round: the round's arms",
        r.returncode == 0 and "tickets_author_v1" in r.stdout,
        out(r)[-300:],
    )
    r = evh("comparison", "show", "--round", "r1", "--goal", "tickets_summary")
    check(
        "evh comparison show --round: the round's arms, tested against one of them",
        r.returncode == 0 and "run vs baseline" in r.stdout and "tickets_author_v1" in r.stdout,
        out(r)[-300:],
    )
    check(
        "evh comparison show --round: on the goal's measure, against the round's leader (as evh round evidence reads it)",
        "overlap_f1 (higher is better) · baseline tickets_lead2_v1" in r.stdout,
        out(r)[-400:],
    )

    r = evh(
        "stats",
        "pair",
        "tickets_v1",
        "--round",
        "r1",
        "--goal",
        "tickets_summary",
        "--b",
        "tickets_lead1_v1",
    )
    check(
        "pair-test --round: the round's leader by default, on the goal's measure",
        r.returncode == 0
        and "tickets_lead2_v1 (its leader) against tickets_lead1_v1" in r.stdout
        and "metric=overlap_f1" in r.stdout,
        out(r)[-400:],
    )
    r = evh(
        "stats",
        "pair",
        "tickets_v1",
        "--round",
        "r1",
        "--goal",
        "tickets_summary",
        "--a",
        "tickets_nope_v1",
    )
    check(
        "pair-test --round: an arm not in play is refused",
        r.returncode != 0 and "not in play" in out(r),
        out(r)[-300:],
    )
    # CLI parity: the inspector's sheet and analysis charts, and the catalog's search.
    r = evh("sheet", "show", "tickets_v1", "--runs", "tickets_lead1_v1,tickets_lead2_v1")
    check(
        "evh sheet show: every item's score per arm, the winner per row and each arm's win rate",
        r.returncode == 0 and "overlap_f1" in r.stdout and "win rate" in r.stdout,
        out(r)[-500:],
    )
    r = evh("comparison", "show", "--round", "r1", "--goal", "tickets_summary", "--analysis")
    check(
        "evh comparison show --analysis: the charts' numbers (spread per run, difference from the baseline)",
        "spread per run (overlap_f1" in r.stdout and "difference from the baseline" in r.stdout,
        out(r)[-500:],
    )
    r = evh("search", "lead2")
    check(
        "evh search: the catalog's search, each hit with the command that shows it",
        r.returncode == 0 and "evh comparison show --runs runs/tickets_v1/tickets_lead2_v1" in r.stdout,
        out(r)[-500:],
    )
    # The author arm's outputs become a silver reference: the round's leader is then read against
    # the arm that wrote it, and that arm is never suggested for retirement (it is the yardstick).
    r = evh("label", "from-run", "--run", run.name if run else "", "--set", "author_labels")
    r = (
        r
        if r.returncode
        else evh(
            "reference",
            "promote",
            "--dataset-id",
            "tickets_v1",
            "--labels",
            "author_labels",
            "--tier",
            "silver",
            "--reason",
            "The author's outputs rank the others.",
            "--by",
            "test",
        )
    )
    rs = evh("round", "evidence", "tickets_summary", "r1")
    check(
        "rounds: the leader against the arm that wrote a silver reference",
        r.returncode == 0 and "against the arm that wrote silver/tickets_v1 (tickets_author_v1)" in rs.stdout,
        out(r)[-300:] + rs.stdout[-600:],
    )
    check(
        "rounds: the silver author is not suggested for retirement",
        "retire tickets_author_v1" not in rs.stdout,
        rs.stdout[-600:],
    )
    r = evh(
        "round",
        "retire",
        "--goal",
        "tickets_summary",
        "--round",
        "r1",
        "--arm",
        "tickets_lead1_v1",
        "--reason",
        "one sentence drops what the ticket asks",
    )
    check(
        "round-retire: recorded with its reason",
        r.returncode == 0
        and "one sentence drops" in _runstore.read_text(proj, "rounds/tickets_summary/r1.yaml"),
        out(r),
    )
    arms1 = (yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r1.yaml")) or {}).get(
        "arms"
    ) or []
    gone: dict[str, Any] = next((a for a in arms1 if a["system"] == "tickets_lead1_v1"), {})
    check(
        "round-retire: the arm stays, retired with when, why and who; no longer in play",
        gone.get("retired", {}).get("reason") == "one sentence drops what the ticket asks"
        and gone["retired"].get("actor", {}).get("name") == "test"
        and gone["retired"].get("at")
        and "retired" not in next(a for a in arms1 if a["system"] == "tickets_lead2_v1"),
        json.dumps(gone),
    )
    r = evh(
        "round",
        "retire",
        "--goal",
        "tickets_summary",
        "--round",
        "r1",
        "--arm",
        "tickets_lead1_v1",
        "--reason",
        "once more drops it",
    )
    check(
        "round-retire: an arm already retired is not in play",
        r.returncode != 0 and "not in play" in out(r),
        out(r),
    )
    r = evh(
        "round",
        "retire",
        "--goal",
        "tickets_summary",
        "--round",
        "r1",
        "--arm",
        "tickets_lead2_v1",
        "--runs",
        "x",
        "--reason",
        "a reason of words",
    )
    check(
        "round-retire --runs is gone: an arm is retired whole",
        r.returncode != 0 and "unrecognized arguments: --runs" in out(r),
        out(r),
    )
    r = evh("dataset", "leaderboard", "tickets_v1", "--round", "r1")
    check(
        "leaderboard --round: a retired arm is out of it", "tickets_lead1_v1" not in r.stdout, r.stdout[-400:]
    )

    r = evh("round", "close", "--goal", "tickets_summary", "--round", "r1", "--conclusion", "too short")
    check(
        "round-close: a conclusion must be a sentence",
        r.returncode != 0 and "must be a sentence" in out(r),
        out(r),
    )
    r = evh(
        "round", "close", "--goal", "tickets_summary", "--round", "r1",
        "--conclusion", "three sentences lead on the tutorial's six tickets", "--promote", run.name if run else "",
    )  # fmt: skip
    doc = _runstore.read_text(proj, "rounds/tickets_summary/r1.yaml")
    base = "baselines/tickets_summary/tickets_v1/1.json"
    check(
        "round-close: closed with its conclusion, and the run promoted with it as the reason",
        r.returncode == 0
        and "status: closed" in doc
        and _runstore.is_file(proj, base)
        and _runstore.read_json(proj, base)["reason"].startswith("three sentences lead"),
        out(r)[-300:],
    )
    r = evh(
        "run",
        "create",
        "--system",
        "tickets_author_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
        "--round",
        "r1",
        "--dry-run",
    )
    check("a closed round refuses new runs", r.returncode != 0 and "is closed" in out(r), out(r)[-300:])

    r = evh(
        "round",
        "open",
        "--goal",
        "tickets_summary",
        "--dataset",
        "tickets_v1",
        "--from",
        "r1",
        "--keep",
        "tickets_author_v1",
    )
    doc2 = _runstore.read_text(proj, "rounds/tickets_summary/r2.yaml") if r.returncode == 0 else ""
    check(
        "the next round continues the last, from its baseline",
        "from: r1" in doc2 and f"baseline: {run.name if run else None}" in doc2,
        out(r) + doc2,
    )
    carry = ("round", "carry", "--goal", "tickets_summary")
    r = evh(*carry, "--round", "r2", "--arm", "tickets_lead2_v1")
    arms2 = (yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r2.yaml")) or {}).get(
        "arms"
    ) or []
    got: dict[str, Any] = next((a for a in arms2 if a["system"] == "tickets_lead2_v1"), {})
    src = next(a for a in arms1 if a["system"] == "tickets_lead2_v1")
    check(
        "round-carry: an arm of an earlier round joins the open one unchanged, with who and from where",
        r.returncode == 0
        and got.get("runs") == src["runs"]
        and got.get("label") == src.get("label")
        and got["entered"]["how"] == "carried"
        and got["entered"].get("from") == "r1"
        and got["entered"].get("actor", {}).get("name") == "test",
        out(r) + json.dumps(got),
    )
    r = evh(*carry, "--round", "r2", "--arm", "tickets_lead2_v1")
    check(
        "round-carry: a system already in play is refused",
        r.returncode != 0 and "in play in r2 already" in out(r),
        out(r),
    )
    r = evh(*carry, "--round", "r2", "--arm", "tickets_nope_v1")
    check(
        "round-carry: an arm no earlier round has is refused, naming what they have",
        r.returncode != 0 and "has no arm 'tickets_nope_v1'" in out(r) and "tickets_lead2_v1" in out(r),
        out(r),
    )
    r = evh(*carry, "--round", "r2", "--arm", "tickets_lead1_v1", "--from", "r2")
    check(
        "round-carry: --from must be an earlier round",
        r.returncode != 0 and "not an earlier round" in out(r),
        out(r),
    )
    r = evh(*carry, "--round", "r1", "--arm", "tickets_lead1_v1")
    check("round-carry: a closed round is refused", r.returncode != 0 and "is closed" in out(r), out(r))
    r = evh(*carry, "--round", "r9", "--arm", "tickets_lead1_v1")
    check(
        "round-carry: a round that does not exist is refused",
        r.returncode != 0 and "no round 'r9'" in out(r),
        out(r),
    )
    r = subprocess.run(
        [sys.executable, str(HERE / "cli.py"), *carry, "--round", "r2", "--arm", "tickets_lead1_v1"],
        cwd=proj,
        env={k: v for k, v in env.items() if k != "EVH_ACTOR"},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        encoding="utf-8",
    )
    check(
        "round-carry is a decision: it needs who made it",
        r.returncode != 0 and "needs who made it" in out(r),
        out(r),
    )
    r = subprocess.run(
        [sys.executable, str(HERE / "cli.py"), "round", "retire", "--goal", "tickets_summary", "--round", "r2",
         "--arm", "tickets_lead1_v1", "--reason", "one sentence drops what the ticket asks"],
        cwd=proj,
        env={k: v for k, v in env.items() if k != "EVH_ACTOR"},
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL, encoding="utf-8",
    )  # fmt: skip
    check(
        "round-retire is a decision (RFC-027): it needs who made it, as round-close and round-carry do",
        r.returncode != 0 and "round-retire is a decision and needs who made it" in out(r),
        out(r),
    )
    r = evh("round", "open", "--goal", "tickets_summary", "--dataset", "tickets_v1")
    check("only one round of a goal is open at a time", r.returncode != 0 and "still open" in out(r), out(r))

    r = evh("check")
    check(
        "validate: V14 counts the rounds and passes",
        "2 round(s)" in r.stdout and "FAIL V14" not in r.stdout,
        r.stdout[-600:],
    )
    _runstore.write_text(
        proj,
        "rounds/tickets_summary/r3.yaml",
        "round_id: r3\ngoal: tickets_summary\ndataset_id: nope\nstatus: closed\nopened_at: x\n",
    )
    r = evh("check")
    check(
        "validate: V14 fails a round on a missing dataset, closed without a conclusion",
        "FAIL V14" in r.stdout
        and "dataset 'nope' does not exist" in r.stdout
        and "closed without a conclusion" in r.stdout,
        r.stdout[-600:],
    )
    _runstore.unlink(proj, "rounds/tickets_summary/r3.yaml")
    # An arm's runs are runs of its system on the round's dataset, scored under its label (V14).
    good = _runstore.read_text(proj, "rounds/tickets_summary/r2.yaml")
    doc_r2 = yaml.safe_load(good)
    first = doc_r2["arms"][0]
    other = next(
        a
        for a in yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r1.yaml"))["arms"]
        if a["system"] != first["system"]
    )
    for what, edit, says in (
        (
            "a run that does not exist",
            lambda a: a["runs"].append("no_such_run"),
            f"{first['system']}: no_such_run is not a run of {first['system']}",
        ),
        (
            "a run of another system",
            lambda a: a["runs"].append(other["runs"][0]),
            f"{other['runs'][0]} is not a run of {first['system']}",
        ),
        (
            "a label its runs were not scored under",
            lambda a: a.update(label="silver"),
            "is not scored under 'silver'",
        ),
    ):
        bad = yaml.safe_load(good)
        edit(bad["arms"][0])
        _runstore.write_text(proj, "rounds/tickets_summary/r2.yaml", yaml.safe_dump(bad, sort_keys=False))
        v = evh("check")
        check(
            f"validate: V14 names the arm of {what}",
            "FAIL V14" in v.stdout and says in v.stdout and "arm " in v.stdout,
            "\n".join(ln for ln in v.stdout.splitlines() if "V14" in ln or "arm " in ln)[:600],
        )
    _runstore.write_text(proj, "rounds/tickets_summary/r2.yaml", good)

    # A re-timing of the same system on another machine (purpose retime, machine linux) is its own arm in the
    # catalog, and joins the round as the arm of its system read under "linux"; a round retires a system whole.
    assert run is not None, "a run of round r1 is needed to copy"
    linux_id = f"{run.name}_linux"
    with _runstore._InProject(proj):
        _runstore.copy_run(run, data / "runs" / linux_id)
    m = _runstore.read_json(proj, f"runs/{linux_id}/run.json")
    m.update(run_id=linux_id, round="r2", purpose="retime", machine="linux", of=run.name)
    _runstore.write_text(proj, f"runs/{linux_id}/run.json", json.dumps(m))
    cfg_id = m["system_id"]
    with _runstore._InProject(proj):
        _rounds.join("tickets_summary", "r2", cfg_id, linux_id, "linux", {"type": "person", "name": "test"})
    arms2 = (yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r2.yaml")) or {}).get(
        "arms"
    ) or []
    timed = [a for a in arms2 if a["system"] == cfg_id and a.get("label") == "linux"]
    check(
        "a re-timing joins the round as its own arm, read under its label, beside the system's plain arm",
        len(timed) == 1
        and timed[0]["runs"] == [linux_id]
        and timed[0]["entered"]["how"] == "ran"
        and any(a["system"] == cfg_id and not a.get("label") for a in arms2)
        and "runs_dir" not in json.dumps(arms2),
        json.dumps(arms2)[:800],
    )
    check(
        "validate: V14 reads the arms' runs against their system, dataset and label",
        "FAIL V14" not in evh("check").stdout,
        evh("check").stdout[-600:],
    )
    r = evh("dataset", "leaderboard", "tickets_v1", "--round", "r2")
    lines = [ln for ln in r.stdout.splitlines() if cfg_id in ln]
    check(
        "leaderboard --round: the arms the round compared, under their labels (the re-timing is a row of its own)",
        r.returncode == 0
        and any(ln.lstrip().startswith(f"{cfg_id} · linux ") for ln in lines)
        and any(re.match(rf"\s+{cfg_id}\s+\d", ln) for ln in lines),
        out(r)[-700:],
    )
    r = evh(
        "round", "retire", "--goal", "tickets_summary", "--round", "r2", "--arm", cfg_id, "--label", "linux",
        "--reason", "a re-timing of the same config on another machine",
    )  # fmt: skip
    arms2 = (yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r2.yaml")) or {}).get(
        "arms"
    ) or []
    check(
        "round-retire --label: only the arm read under that label goes; the system's plain arm stays in play",
        r.returncode == 0
        and any(a["system"] == cfg_id and a.get("label") == "linux" and a.get("retired") for a in arms2)
        and any(a["system"] == cfg_id and not a.get("label") and not a.get("retired") for a in arms2),
        out(r) + json.dumps(arms2)[:800],
    )
    # A plain run does not join an arm the round reads under a re-score: it is read once re-scored.
    from evaluation_harness.model import rounds as model_rounds

    held = {"round_id": "r9", "dataset_id": "d", "arms": [{"system": "s", "label": "rescored aaaaaaaa", "runs": ["r1"],
                                                            "entered": {"how": "ran", "at": None}}]}  # fmt: skip
    before = json.dumps(held)
    check(
        "a plain run does not join an arm read under a re-score (nothing changes); a re-timing still adds its own",
        model_rounds.add_run(held, "s", "r2") is None
        and json.dumps(held) == before
        and (model_rounds.add_run(held, "s", "r3", label="linux") or {}).get("runs") == ["r3"],
        json.dumps(held),
    )
    r = evh(
        "round", "retire", "--goal", "tickets_summary", "--round", "r2", "--arm", cfg_id,
        "--reason", "a re-timing of the same config on another machine",
    )  # fmt: skip
    arms2 = (yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r2.yaml")) or {}).get(
        "arms"
    ) or []
    check(
        "round-retire: every arm of the system in play goes, each with the reason (an arm is retired whole)",
        r.returncode == 0
        and len([a for a in arms2 if a["system"] == cfg_id and a.get("retired")]) == 2
        and not any(a["system"] == cfg_id and not a.get("retired") for a in arms2),
        out(r) + json.dumps(arms2)[:800],
    )
    r = evh("goal", "leaderboard", "tickets_summary")
    rows = [ln for ln in r.stdout.splitlines() if cfg_id in ln]
    check(
        "the retired arms read retired on the goal's page: the plain one and the re-timing",
        any("linux" in ln and "[retired in r2]" in ln for ln in rows)
        and any("linux" not in ln and "[retired in r2]" in ln for ln in rows),
        "\n".join(rows) or r.stdout[-800:],
    )

    # Fleet feedback 22: a round opened with --keep carried its baseline arm in but recorded no baseline, and
    # `pair-test --round` refused. --baseline names it, by config id or run id.
    r = evh(
        "round",
        "close",
        "--goal",
        "tickets_summary",
        "--round",
        "r2",
        "--conclusion",
        "closed to open r3 in the test",
    )
    r = evh(
        "round", "open", "--goal", "tickets_summary", "--dataset", "tickets_v1",
        "--keep", "tickets_lead1_v1", "--baseline", "nope_v1",
    )  # fmt: skip
    check(
        "round-open --baseline: a config with no measured run on the dataset is refused, nothing written",
        r.returncode != 0
        and "no measured run" in out(r)
        and not _runstore.exists(proj, "rounds/tickets_summary/r3.yaml"),
        out(r),
    )
    lead1 = sorted(n for n in _runstore.listdir(proj, "runs") if n.startswith("tickets_lead1_v1_"))
    r = evh(
        "round", "open", "--goal", "tickets_summary", "--dataset", "tickets_v1",
        "--keep", "tickets_lead1_v1,tickets_lead2_v1", "--baseline", "tickets_lead1_v1",
    )  # fmt: skip
    doc3 = _runstore.read_text(proj, "rounds/tickets_summary/r3.yaml") if r.returncode == 0 else ""
    check(
        "round-open --baseline <config>: the round records that config's latest run, and says so",
        bool(lead1) and f"baseline: {lead1[-1]}" in doc3 and f"It starts from {lead1[-1]}" in r.stdout,
        out(r) + doc3,
    )
    check(
        "round-open records the harness code it opened on, and says so (the fleet's feedback 17)",
        "harness:" in doc3 and "code_sha256:" in doc3 and "On harness " in r.stdout,
        out(r) + doc3,
    )
    flat_open = " ".join(r.stdout.split())
    check(
        "round-open says what `code` is: a hash of the harness code, not the project's commit",
        "(code " in flat_open
        and "a hash of the harness code that can change a measurement" in flat_open
        and "not your project's commit" in flat_open,
        flat_open[-500:],
    )
    # lead1 is measured again below as a repeat set beside its plain run, on purpose: refused unless the project allows
    # the pair, as the fleet's own projects do (`duplicate_ok`).
    allow([["tickets_v1", "tickets_lead1_v1"]])
    evh(
        "run",
        "create",
        "--system",
        "tickets_author_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
        "--round",
        "r3",
    )
    r3run = next(
        (n for n in _runstore.listdir(proj, "runs") if n.startswith("tickets_author_v1_")
         and _runstore.read_json(proj, f"runs/{n}/run.json").get("round") == "r3"),
        None,
    )  # fmt: skip
    r = evh("round", "evidence", "tickets_summary", "r3")
    check(
        "rounds: a run on the round's own harness code gets no split note",
        r3run is not None
        and "other harness code" not in r.stdout
        and "harness: " in evh("round", "show", "tickets_summary", "r3").stdout,
        out(r)[-600:],
    )
    if r3run:
        m = _runstore.read_json(proj, f"runs/{r3run}/run.json")
        m["fingerprint"]["instrument"]["harness"]["code_sha256"] = "0" * 64
        m["fingerprint"]["instrument"]["harness"]["version"] = "9.9.9"
        _runstore.write_text(proj, f"runs/{r3run}/run.json", json.dumps(m))
    r = evh("round", "evidence", "tickets_summary", "r3")
    check(
        "rounds: a run on other harness code than the round opened on is named, with how to run it on the round's",
        "1 run(s) ran on other harness code" in r.stdout
        and f"{r3run} (9.9.9, code 000000000000)" in r.stdout
        and ("git worktree add ../r3-harness" in r.stdout or "pip install evaluation-harness==" in r.stdout),
        out(r)[-800:],
    )
    r = evh("stats", "pair", "tickets_v1", "--goal", "tickets_summary", "--round", "r3")
    check(
        "pair-test --round on that round: its leader against the named baseline, no --b needed",
        r.returncode == 0
        and "records no other baseline" not in out(r)
        and "against tickets_lead1_v1" in out(r),
        out(r)[-400:],
    )
    r = evh(
        "stats", "pair", "tickets_v1", "--goal", "tickets_summary", "--round", "r3",
        "--a", "tickets_lead1_v1",
    )  # fmt: skip
    check(
        "pair-test --round with --a its baseline: says the arm is the baseline, not that none is recorded",
        r.returncode != 0
        and "tickets_lead1_v1 is round r3's baseline" in out(r)
        and "records no baseline" not in out(r),
        out(r)[-400:],
    )

    # The rounds' reads (RFC-032 step 5): round-list, round-show, round-evidence and the API give the same answer for
    # the same thing. r1 is closed, r3 open (its suggestions are given).
    for rid in ("r1", "r3"):
        lst = result("round", "list", "tickets_summary")
        shown = result("round", "show", "tickets_summary", rid)
        evd = result("round", "evidence", "tickets_summary", rid)
        goal_part = {"goal": "tickets_summary"}
        check(
            f"round-list: each round with its arms in play and retired ({rid})",
            lst["goal"] == "tickets_summary"
            and len(lst["rounds"]) == 3
            and all({"round_id", "status", "dataset_id", "arms", "retired"} <= set(x) for x in lst["rounds"]),
            json.dumps(lst)[:500],
        )
        check(
            f"round-show: the round with its arms ({rid})",
            shown["goal"] == "tickets_summary"
            and shown["round"]["round_id"] == rid
            and all(
                a["arm"].count("/") == 2 and a["entered"]["how"] in ("ran", "carried")
                for a in shown["round"]["arms"]
            ),
            json.dumps(shown)[:500],
        )
        check(
            f"round-evidence: model.rounds.evidence as JSON ({rid})",
            {"goal": evd["goal"], "round": evd["round"]} == goal_part | {"round": rid}
            and bool(evd["arms"])
            and bool(evd["rows"])
            and (rid == "r3") == bool(evd["suggest"]),
            json.dumps(evd)[:500],
        )
    r1 = result("round", "show", "tickets_summary", "r1")["round"]
    check(
        "round-show: a retired arm stays in the round with its reason; the counts of round-list agree",
        [a["system"] for a in r1["arms"] if a.get("retired")] == ["tickets_lead1_v1"]
        and next(x for x in result("round", "list", "tickets_summary")["rounds"] if x["round_id"] == "r1")[
            "retired"
        ]
        == 1,
        json.dumps(r1["arms"])[:500],
    )
    for what, args in (
        ("a goal that does not exist", ("round", "list", "no_such_goal")),
        ("a round that does not exist", ("round", "show", "tickets_summary", "r99")),
        ("a round that does not exist", ("round", "evidence", "tickets_summary", "r99")),
    ):
        r = evh(*args)
        check(f"{args[0]}: {what} is refused", r.returncode != 0 and "no " in out(r), out(r)[-300:])
    evh("catalog", "build")
    srv, port, token = serve()
    try:
        got_list = api(port, token, "/goals/tickets_summary/rounds")
        got_show = api(port, token, "/goals/tickets_summary/rounds/r1")
        got_ev = api(port, token, "/goals/tickets_summary/rounds/r3/evidence")
        got_none = api(port, token, "/goals/tickets_summary/rounds/r99")
        check(
            "the API's /goals/{goal}/rounds, /rounds/{round} and /rounds/{round}/evidence answer what the commands answer",
            got_list[0] == got_show[0] == got_ev[0] == 200
            and got_list[1]["result"] == result("round", "list", "tickets_summary")
            and got_show[1]["result"] == result("round", "show", "tickets_summary", "r1")
            and got_ev[1]["result"] == result("round", "evidence", "tickets_summary", "r3")
            and got_none[0] == 404,
            json.dumps([got_list, got_none])[:600],
        )
    finally:
        _serve.stop(srv, proj)

    evh("catalog", "build")
    page = (proj / ".build/catalog/g/tickets_summary.html").read_text(encoding="utf-8")
    check(
        "catalog: the goal page shows its rounds, the open one's suggestions as commands",
        'id="rounds"' in page
        and "r1" in page
        and "r2" in page
        and "suggested next" in page
        # lead1 was retired in r1 and r3 keeps it: in play there, so no table calls it retired (a retirement is a round's)
        and "retired in r1" not in page,
    )
    check(
        "catalog: each round is one folded section headed by its row (no rounds table), retirements grouped by reason",
        '<table id="rounds"' not in page
        and page.count('<details class="roundcard') >= 2
        and 'id="round-r1"' in page
        and '<details class="roundcard' in page
        and " open>" not in page[page.find('<details class="roundcard') :][:200]
        and bool(__import__("re").search(r"retired \d+</b>: ", page))
        and '<h4 class="rc-h">arms</h4>' in page
        and '<h4 class="rc-h">suggested next</h4>' in page,
        page[page.find('<details class="roundcard') :][:600],
    )

    # The fleet's feedback 33: k runs of a deterministic arm are near-copies, not k samples.
    r = evh("run", "create", "--system", "tickets_lead1_v1", "--dataset", "tickets_v1", "--repeat", "2")
    check(
        "run --repeat: the summary says how many items every repeat scored the same, and items, not item-runs",
        r.returncode == 0
        and "the same score on 6 of 6 items (near-copies, not independent samples)" in r.stdout
        and "read 6 items, not 12 item-runs" in r.stdout,
        out(r)[-600:],
    )
    r = evh(
        "stats", "pair", "tickets_v1", "--a", "tickets_lead1_v1", "--b", "tickets_lead2_v1",
        "--metric", "overlap_f1", "--json",
    )  # fmt: skip
    pj = json.loads(r.stdout) if r.returncode == 0 else {}
    rep = ((pj.get("result") or {}).get("values") or pj).get("repeats") or {}
    check(
        "pair-test: an arm's repeats are named with their agreement, each item counted once",
        r.returncode == 0
        and (rep.get("tickets_lead1_v1") or {}).get("same") == 6
        and "tickets_lead2_v1" not in rep,
        r.stdout[-800:] + r.stderr[-300:],
    )

    # The fleet's beta (F3): a new round whose only arm is its baseline was said to "record no other baseline run".
    evh(
        "round",
        "close",
        "--goal",
        "tickets_summary",
        "--round",
        "r3",
        "--conclusion",
        "closed to open r4 in the test",
    )
    r = evh(
        "round", "open", "--goal", "tickets_summary", "--dataset", "tickets_v1",
        "--keep", "tickets_lead1_v1", "--baseline", "tickets_lead1_v1",
    )  # fmt: skip
    r4 = evh("stats", "pair", "tickets_v1", "--goal", "tickets_summary", "--round", "r4")
    check(
        "pair-test --round on a round whose only arm is its baseline: says so, not that no baseline is recorded",
        r.returncode == 0
        and r4.returncode != 0
        and "round r4 has no arm besides its baseline tickets_lead1_v1" in out(r4)
        and "records no baseline" not in out(r4),
        out(r)[-300:] + out(r4)[-400:],
    )
    # The fleet's retest (F3b): --a naming the baseline, in that same round, was told there is no other arm.
    r4a = evh(
        "stats", "pair", "tickets_v1", "--goal", "tickets_summary", "--round", "r4",
        "--a", "tickets_lead1_v1",
    )  # fmt: skip
    check(
        "pair-test --round --a the baseline, in a round of only the baseline: says --a is the baseline",
        r4a.returncode != 0
        and "tickets_lead1_v1 is round r4's baseline" in out(r4a)
        and "no arm besides" not in out(r4a),
        out(r4a)[-400:],
    )
    # The 0.8.0 newcomer run: a round opened on another dataset --from a round kept that round's runs for each arm it
    # carried, so it read a run on the old dataset beside the new one's (validate V14 then failed). An arm carried
    # across datasets is read through its runs on the new one, and refused when it has none there.
    evh(
        "round",
        "close",
        "--goal",
        "tickets_summary",
        "--round",
        "r4",
        "--conclusion",
        "closed to open r5 in the test",
    )
    evh("dataset", "create", "--dataset-id", "tickets_twin", "--source-dir", "tutorial/tickets")
    evh("dataset", "materialize", "--dataset-id", "tickets_twin")
    opening = ("round", "open", "--goal", "tickets_summary", "--dataset", "tickets_twin", "--from", "r4")
    refused = evh(*opening, "--keep", "tickets_lead1_v1")
    evh("run", "create", "--system", "tickets_lead1_v1", "--dataset", "tickets_twin")
    on_twin = sorted(
        m["run_id"] for m in result("run", "list")["runs"] if m.get("dataset_id") == "tickets_twin"
    )
    r5 = evh(*opening, "--keep", "tickets_lead1_v1")
    arms5 = (
        (yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r5.yaml")) or {}).get("arms") or []
        if r5.returncode == 0
        else []
    )
    check(
        "round-open --from a round on another dataset: an arm with no run on the new one is refused, and one with runs "
        "there is read through them, never the earlier round's",
        refused.returncode != 0
        and "no run of it on tickets_twin" in out(refused)
        and r5.returncode == 0
        and [a.get("runs") for a in arms5] == [on_twin]
        and bool(on_twin),
        (out(refused)[-300:], out(r5)[-300:], arms5, on_twin),
    )
    # The 0.8.0 newcomer run: a plain run and then --repeat 3 of the same arm were paid for, then failed validate's V8
    # once committed. A --repeat set beside a system's plain run is refused before any call, its dry run too.
    r1doc = yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r1.yaml")) or {}
    sys1 = "tickets_lead2_v1"  # in play in r1, and not in duplicate_ok (allow() above)
    arm1 = next(a for a in r1doc["arms"] if a["system"] == sys1 and not a.get("retired"))
    runs_of_sys = lambda: sorted(  # noqa: E731
        m["run_id"]
        for m in result("run", "list")["runs"]
        if m.get("system_id") == sys1 and m.get("dataset_id") == "tickets_v1"
    )
    had = runs_of_sys()
    again = evh("run", "create", "--system", sys1, "--dataset", "tickets_v1", "--repeat", "3")
    dry = evh("run", "create", "--system", sys1, "--dataset", "tickets_v1", "--repeat", "3", "--dry-run")
    check(
        "a --repeat set beside a system's plain run is refused before any call (its dry run too), naming the repeat "
        "of the run it has; nothing written",
        again.returncode != 0
        and dry.returncode != 0
        and "already has a measured run on tickets_v1" in out(again)
        and f"--purpose repeat --of {had[-1]}" in out(again)
        and runs_of_sys() == had,
        (out(again)[-500:], out(dry)[-200:]),
    )
    # A closed round reads the runs it recorded: a later run of one of its systems is named beside it, never read into it.
    pair_args = (
        "stats",
        "pair",
        "tickets_v1",
        "--round",
        "r1",
        "--goal",
        "tickets_summary",
        "--a",
        sys1,
        "--b",
        "tickets_author_v1",
        "--json",
    )
    pair_before = evh(*pair_args)
    later = evh("run", "create", "--system", sys1, "--dataset", "tickets_v1")
    pair_after = evh(*pair_args)
    shown = evh("comparison", "show", "--round", "r1", "--goal", "tickets_summary")
    ev = evh("round", "evidence", "tickets_summary", "r1")
    n = len(arm1["runs"])
    arm_row = next((ln for ln in out(shown).splitlines() if sys1 in ln), "")
    check(
        "a closed round reads only the runs it recorded, and names a later run of one of its systems",
        later.returncode == 0
        and len(runs_of_sys()) == len(had) + 1
        and (f"{sys1} ×{n}" in out(shown) if n > 1 else f"{sys1} ×" not in out(shown))
        and f"{sys1}: 1 run(s) since then not read here" in out(ev),
        (out(later)[-200:], arm_row, out(ev)[-400:], n),
    )
    # The printed warning about two runs of one system names the later run on purpose; the values are what is tested.
    pair_values = lambda r: (json.loads(r.stdout).get("result") or {}).get("values")  # noqa: E731
    check(
        "pair-test --round reads the runs the round recorded too: a later run of one of its systems changes nothing",
        pair_before.returncode == 0
        and pair_after.returncode == 0
        and bool(pair_values(pair_before))
        and pair_values(pair_before) == pair_values(pair_after),
        (out(pair_before)[-500:], out(pair_after)[-500:]),
    )
    # A round that records, for an arm, only runs of another dataset (the newcomer run's r4 carried a run made on the
    # study's dataset): the arm has no recorded run here, so every view of the round says so and none stops.
    r5doc = yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r5.yaml"))
    r6doc = {**r5doc, "round_id": "r6", "dataset_id": "tickets_v1", "status": "closed", "closed_at": "2026-11-09T00:00:00Z",
             "conclusion": {"text": "an arm whose recorded run is on another dataset"}}  # fmt: skip
    r6doc.pop("from", None)
    r6doc.pop("baseline", None)
    _runstore.write_text(proj, "rounds/tickets_summary/r6.yaml", yaml.safe_dump(r6doc, sort_keys=False))
    off_views = [
        evh("round", "evidence", "tickets_summary", "r6"),
        evh("comparison", "show", "--round", "r6", "--goal", "tickets_summary"),
        evh("catalog", "build", "--out", str(proj / "catalog_r6")),
    ]
    check(
        "a round whose arm records only runs of another dataset: round-evidence, comparison-show --round and catalog "
        "read it as having none, and none stops (comparison-show refuses a round with no arm in play, by name)",
        off_views[0].returncode == 0
        and "no arm in r6 records" in out(off_views[0])
        and "since then not read here" in out(off_views[0])
        and off_views[1].returncode != 0
        and "round r6 has no arms in play yet" in out(off_views[1])
        and off_views[2].returncode == 0
        and not any("nothing caught" in out(v) for v in off_views),
        [out(v)[-400:] for v in off_views],
    )
    # Arms that DO record the measure, every one held back from leading (fewer items than the goal's min_items): the
    # evidence says that and why, not "no arm records it yet: run them" (review 080d #2: that line sat above charts that
    # drew those very arms).
    held = evh("goal", "set", "tickets_summary", "--set", "success_criteria.min_items=1000")
    held_ev = evh("round", "evidence", "tickets_summary", "r1", "--json")
    held_notes = (json.loads(held_ev.stdout.splitlines()[-1]).get("result") or {}).get("notes") or []
    check(
        "round-evidence, arms that record the measure but are all held back by min_items: says which and why, never "
        "that no arm records it",
        held.returncode == 0
        and held_ev.returncode == 0
        and any("held back" in n and "min_items 1000" in n for n in held_notes)
        and not any("records" in n and "yet" in n for n in held_notes),
        held_notes,
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
    # _runstore aimed this process at the test project; the checks below read this repository's committed data,
    # which is files.
    _common.project_root.cache_clear()
    os.environ["EVAL_STORE"] = "files"

# Promote only a leader the evidence puts ahead (the 2026-10-25 newcomer run: r2 suggested
# promoting an arm not significantly different from the baseline, and r1's best was ahead of it).
from evaluation_harness.rounds import _promote_hold  # noqa: E402


def row(label, verdict, delta=0.01, p=0.5):
    return {"label": label, "verdict": verdict, "delta": delta, "p": p}


BASE, PREV = "the baseline it started from", "r1's best"
check(
    "promote: a leader significantly better than the baseline, not behind r1's best, is promoted",
    _promote_hold([row(BASE, "significant: better", p=0.01), row(PREV, "not significant")], "r1") == "",
)
check(
    "promote: a leader not significantly different from the baseline is not, and the reason says so with its p",
    _promote_hold([row(BASE, "not significant", 0.001, 0.9661)], "r1").startswith(
        "not ahead of the baseline it started from (not significant, Δ +0.0010, p 0.9661"
    ),
)
check(
    "promote: a leader significantly worse than the previous round's best is not",
    _promote_hold(
        [row(BASE, "significant: better", p=0.01), row(PREV, "significant: worse", -0.06, 0.03)], "r1"
    ).startswith("behind r1's best (significant: worse"),
)
check(
    "promote: a round with no baseline and no previous round, its leader separated from the others, promotes it",
    _promote_hold([], None) == "",
)
# Review 2026-11-04 (M3): with no baseline row, a leader tied with other arms, or a round whose own note
# says its arms were scored differently, was still handed a --promote command.
check(
    "promote: a leader not separated from other arms after Holm is not promoted; the reason names them",
    _promote_hold([], None, ["mini", "fy"]).startswith("not separated from mini, fy"),
)
check(
    "promote: arms measured by different scorers are not promoted from, whatever the test says",
    _promote_hold([row(BASE, "significant: better", p=0.01)], None, [], True).startswith(
        "measured by different scorers"
    ),
)
check(
    "promote: the reason carries the family the baseline test was corrected for",
    "Bonferroni over 4 arms: 0.8000"
    in _promote_hold([{**row(BASE, "not significant", 0.01, 0.2), "family": 4, "p_adjusted": 0.8}], None),
)

# Review 2026-11-04 (L2): --goal reached files outside data/rounds through `..` and glob characters.

check(
    "rounds: a goal that is not a plain name has no rounds (no `..`, separator or glob reaches outside)",
    all(_rounds.load_rounds(g) == [] for g in ("../x", "a/b", "*", "x?", "[a]", ".hidden", ".."))
    # and the check is not vacuous: a real goal of this repository still has its rounds
    and bool(_rounds.load_rounds("news_topic_ag")),
)

sys.exit(summary())
