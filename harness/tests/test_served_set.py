#!/usr/bin/env python3
"""What a run was served by (RFC-042 G; fleet and robotics): the served set is on the run's record, a repeat served
differently is not the same measurement.

    EVAL_STORE=files python tests/test_served_set.py        (and EVAL_STORE=sqlite)

In a throwaway project ($0, offline, the echo provider, an adapter that reports `response_model` and `provider` per
call as the bundled hosted adapter does, from the environment so a repeat can be served by another model with
every setting unchanged): a run records `served: {models: {name: calls}, providers: {name: calls}}` from its rows'
`_meta`; a run whose rows carry neither records none (absent, never empty); the Conditions show it; a repeat served by
another model is named ("served by another model or provider"), stays under `repeats` and out of the arm's numbers, and
`evh run create` says so in its last line.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
proj = Path(tempfile.mkdtemp(prefix="evh-served-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "SERVED_MODEL", "SERVED_PROVIDER"):
    os.environ.pop(k, None)
os.environ.setdefault("EVAL_STORE", "files")
import _cli  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _format, _store  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.catalog_adapter import HarnessAdapter  # noqa: E402
from evaluation_harness.model import runs as R  # noqa: E402

KIT = HARNESS / "tutorial"
env = dict(os.environ, EVAL_BUILD_REF="test-served", EVAL_MAX_RETRIES="0", EVH_ACTOR="person:test")
DS = "tickets_v1"

ADAPTER = """
import os
from types import SimpleNamespace

def call_system(text, params):
    meta = {}
    if os.environ.get("SERVED_MODEL"):
        meta["response_model"] = os.environ["SERVED_MODEL"]
    if os.environ.get("SERVED_PROVIDER"):
        meta["provider"] = os.environ["SERVED_PROVIDER"]
    return SimpleNamespace(output=text[:40], tokens_in=10, tokens_out=5, cost_usd=None, latency_ms=None, extra={}, meta=meta)

def score(output, reference):
    return {"words": float(len(output.split()))}

PRIMARY_METRIC = "words"
"""


def evh(*args, **served):
    """`evh <args>` with SERVED_MODEL / SERVED_PROVIDER set as given (unset otherwise)."""
    _store.close()
    e = {k: v for k, v in env.items() if k not in ("SERVED_MODEL", "SERVED_PROVIDER")}
    e |= {k.upper(): v for k, v in served.items() if v}
    return _cli.run(proj, e, *args)


def out(r):
    return r.stdout + r.stderr


def system(name, adapter="a.py"):
    head = f"system_id: {name}\n" + (f"adapter: {adapter}\n" if adapter else "")
    _runstore.write_text(proj, f"systems/{name}.yaml", head + "params:\n  provider: echo\n")


def run_ids(sid):
    _store.close()
    return sorted(R.run_of(sd).name for sd, _rec in R.scored(DS, system_id=sid, label_is=None))


def arms_of(sid):
    _store.close()
    found: dict[str, list[str]] = {}
    for sd, rec in R.scored(DS, system_id=sid, label_is=None):
        found.setdefault(R.arm_of(sd, rec), []).append(R.run_of(sd).name)
    return {a: sorted(v) for a, v in sorted(found.items())}


def record(rid):
    _store.close()
    return R.run(rid) or {}


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    (proj / "a.py").write_text(ADAPTER, encoding="utf-8")
    _runstore.write_text(proj, "validate.json", json.dumps({"committed": ["runs", "repeats"]}))
    r = evh("dataset", "create", "--dataset-id", DS, "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", "--dataset-id", DS)
    check("setup: a dataset", r.returncode == 0, out(r)[-300:])
    system("served_v1")
    system("plain_v1")
    system("bundled_v1", adapter="")

    # -- a run records the set it was served by, from its rows' _meta ---------------------------------------------------
    r = evh(
        "run", "create", "--system", "served_v1", "--dataset", DS, served_model="m-a", served_provider="p-1"
    )
    (first,) = run_ids("served_v1") or [""]
    rec = record(first)
    n = rec.get("n_items")
    check(
        "a run whose calls report a model and a provider records `served` with a count of calls for each",
        r.returncode == 0
        and rec.get("served") == {"models": {"m-a": n}, "providers": {"p-1": n}}
        and bool(n),
        (rec.get("served"), n, out(r)[-300:]),
    )

    # -- the others record none ------------------------------------------------------------------------------------------
    r = evh("run", "create", "--system", "plain_v1", "--dataset", DS)
    (plain,) = run_ids("plain_v1") or [""]
    r2 = evh("run", "create", "--system", "bundled_v1", "--dataset", DS)
    (bundled,) = run_ids("bundled_v1") or [""]
    check(
        "a run whose rows carry neither a model nor a provider (an adapter that reports none, the bundled echo) "
        "records no `served`: the key is absent, not empty",
        r.returncode == 0
        and r2.returncode == 0
        and "served" not in record(plain)
        and "served" not in record(bundled),
        (record(plain).get("served", "absent"), record(bundled).get("served", "absent")),
    )
    r = evh(
        "run",
        "create",
        "--system",
        "plain_v1",
        "--dataset",
        DS,
        "--purpose",
        "repeat",
        "--of",
        plain,
        served_model="m-a",
    )
    models_only = next(x for x in run_ids("plain_v1") if x != plain)
    check(
        "a model with no provider records the models only",
        r.returncode == 0
        and record(models_only).get("served") == {"models": {"m-a": record(models_only)["n_items"]}},
        record(models_only).get("served", "absent"),
    )

    # -- the Conditions show it beside the declared upstream -----------------------------------------------------------
    cond = HarnessAdapter(proj / "data").conditions("runs/tickets_v1/served_v1")
    check(
        "the catalog's conditions show the served models and providers",
        cond.get("served.models") == "m-a" and cond.get("served.providers") == "p-1",
        {k: v for k, v in cond.items() if k.startswith("served")},
    )

    # -- a repeat served by the same set joins; one served by another model does not -------------------------------------------
    same = evh("run", "create", "--system", "served_v1", "--dataset", DS, "--purpose", "repeat", "--of", first,
               served_model="m-a", served_provider="p-1")  # fmt: skip
    other = evh("run", "create", "--system", "served_v1", "--dataset", DS, "--purpose", "repeat", "--of", first,
                served_model="m-b", served_provider="p-1")  # fmt: skip
    ids = run_ids("served_v1")
    g_same = next(
        (x for x in ids if x != first and record(x).get("served", {}).get("models") == {"m-a": n}), ""
    )
    g_other = next((x for x in ids if x not in (first, g_same)), "")
    arms = arms_of("served_v1")
    last = [ln for ln in out(other).splitlines() if ln.strip().startswith("repeat of")][-1:]
    check(
        "a repeat served by the same model and provider joins its arm; one served by another model stays under "
        "`repeats`, and `evh run create` says why in its last line",
        same.returncode == 0
        and other.returncode == 0
        and arms
        == {"repeats/tickets_v1/served_v1": [g_other], "runs/tickets_v1/served_v1": sorted([first, g_same])}
        and bool(last)
        and "served by another model or provider" in last[0]
        and "read under `repeats`" in last[0],
        (arms, last),
    )
    check(
        "...and the line names what differed, as the other repeat lines do",
        bool(last) and "served" in last[0] and "m-a" in last[0] and "m-b" in last[0],
        last,
    )
    ok, why = R.same_measurement(record(first), record(g_other))
    ok_same, why_same = R.same_measurement(record(first), record(g_same))
    check(
        "same_measurement names a differing served set, and takes the same one as the same measurement",
        (ok, why) == (False, ["served by another model or provider"]) and (ok_same, why_same) == (True, []),
        ((ok, why), (ok_same, why_same)),
    )
    then = record(first)
    now_ = {**then, "served": {"models": {"m-a": n, "m-c": 1}, "providers": {"p-1": n}}}
    check(
        "a repeat served by the same names in other counts is the same; a model more in the set is not",
        R.same_measurement(then, {**then, "served": {"models": {"m-a": n - 1}, "providers": {"p-1": n - 1}}})
        == (True, [])
        and R.same_measurement(then, now_)[1] == ["served by another model or provider"],
        (R.same_measurement(then, now_),),
    )
    check(
        "a run with no served set (an import, an older run) is not told apart by it, either way round",
        R.same_measurement(then, {k: v for k, v in then.items() if k != "served"}) == (True, [])
        and R.same_measurement({k: v for k, v in then.items() if k != "served"}, then) == (True, []),
    )
    check(
        "differences: the served set that differs is named with its value then and now",
        any(
            d.startswith("served") and "m-a" in d and "m-b" in d
            for d in R.differences(record(first), record(g_other))
        ),
        R.differences(record(first), record(g_other)),
    )
    lb = json.loads(evh("dataset", "leaderboard", DS, "--json").stdout or "{}")
    arm_runs = {
        a["arm"]: a["n_runs"]
        for res in [(lb.get("result") or {}).get("values") or {}]
        for g in res.get("groups") or []
        for a in g["arms"]
        if a["system_id"] == "served_v1"
    }
    check(
        "leaderboard: the repeat served by another model is not in the arm's n_runs",
        arm_runs.get("runs/tickets_v1/served_v1") == 2
        and all(v == 1 for k, v in arm_runs.items() if k.startswith("repeats/")),
        arm_runs,
    )
finally:
    _store.close()
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
