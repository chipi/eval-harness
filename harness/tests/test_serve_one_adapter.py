#!/usr/bin/env python3
"""A real `evh catalog serve` reads one adapter, and it is the one a change by another process refreshes.

    EVAL_STORE=files python tests/test_serve_one_adapter.py        (and EVAL_STORE=sqlite)

`evh catalog serve` runs scripts/catalog_serve.py as `__main__`; the views, the charts and the inspector's reads import
it as `evaluation_harness.catalog_serve` to find the adapter the server serves. Those were two modules, each with its own
`A`: the server refreshed the one in `__main__` when the data changed, and an inspector read (a sheet) had set the other
to the adapter it found, which nothing refreshed. From then on the arms, the charts and the goals' screens were read
from the data as it was at that read: a run, a round or a reference made by the command line in another terminal was
never in them (a browser test saw its goal's progression "nothing to draw" for minutes, then, once in ten runs, the
drawing: the same server, the same question).

In a throwaway project ($0, offline, the echo provider): a real server answers a sheet, then the command line (another
process) adds a dataset's reference, two runs and a round on it; the next read of the arms lists them and the goal's
progression is drawn.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/
import _cli  # noqa: E402
import _runstore  # noqa: E402
import _serve  # noqa: E402
import _signin  # noqa: E402
import _tmp  # noqa: E402
from evaluation_harness._check import check, store_under_test, summary  # noqa: E402

proj = Path(_tmp.mkdtemp(prefix="evh-oneadapter-"))
env = dict(os.environ, EVH_ACTOR="person:test", EVAL_HOME=str(proj), EVAL_BUILD_REF="test-one-adapter")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD", "EVAL_GOALS_DIR"):
    env.pop(k, None)
KIT = HARNESS / "tutorial"
GOAL = "rail_b"
#: Past the server's look interval (FRESH_EVERY_S): a read sooner is answered from the last look.
LOOK_S = 0.6


def evh(*args: str):
    return _cli.run(proj, env, *args)


def gold(dataset: str) -> list[tuple[str, ...]]:
    return [
        ("dataset", "materialize", "--dataset-id", dataset),
        ("label", "import", "--sheet", str(KIT / "gold"), "--dataset-id", dataset, "--set", "g", "--by", "t"),
        ("reference", "promote", "--dataset-id", dataset, "--labels", "g", "--tier", "gold", "--reason", "the kit's summaries, for the one-adapter test", "--by", "t"),
    ]  # fmt: skip


try:
    r = evh("init", "--store", store_under_test(), "--tutorial")
    shutil.copytree(KIT / "tickets", proj / "tickets")
    for cid, n in (("one_v1", 1), ("two_v1", 2)):
        _runstore.write_text(
            proj, f"systems/{cid}.yaml", f"system_id: {cid}\nparams:\n  provider: echo\n  sentences: {n}\n"
        )
    for step in (
        ("dataset", "create", "--dataset-id", "tk_v1", "--source-dir", "tickets"),
        *gold("tk_v1"),
        ("run", "create", "--system", "one_v1", "--dataset", "tk_v1"),
        ("dataset", "create", "--dataset-id", "rv1", "--source-dir", "tickets"),
        ("goal", "create", GOAL, "--set", "title=Rail", "--set", "statement=s.", "--set", "decision=d.",
         "--set", "success_criteria.primary.measure=overlap_f1", "--set", "success_criteria.primary.direction=higher",
         "--set", "datasets.0.dataset_id=rv1", "--set", "datasets.0.role=validation"),
    ):  # fmt: skip
        r = r if r.returncode else evh(*step)
    check(
        "setup: a project with one run on tk_v1 and a goal on rv1, which has none",
        r.returncode == 0,
        (r.stdout + r.stderr)[-400:],
    )

    proc, port, lines = _serve.start(proj, env)
    try:
        link = None
        for _ in range(100):
            if link := _signin.link(lines):
                break
            time.sleep(0.1)
        check("setup: the server prints the link that signs in", link is not None, lines[-5:])
        token = str(link).split("token=")[1].split("&")[0]

        def get(path: str) -> tuple[int, dict]:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                headers={"Host": f"127.0.0.1:{port}", "Authorization": f"Bearer {token}", "X-EVH-Data": "1"},
            )
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 - the test's own server  # nosec B310
                    return resp.status, json.loads(resp.read().decode())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read().decode() or "{}")

        def arm_ids(body: dict) -> list[str]:
            return sorted(
                str(a.get("arm") or a.get("arm_id") or a.get("id"))
                for a in (body.get("result") or {}).get("arms", [])
            )

        status, body = get("/api/v1/arms")
        check(
            "the arms before: the one on tk_v1",
            status == 200 and arm_ids(body) == ["runs/tk_v1/one_v1"],
            (status, str(body)[:300]),
        )

        # an inspector read: this is what set the second module's adapter
        status, sheet = get("/api/v1/datasets/tk_v1/sheet?runs=runs/tk_v1/one_v1")
        check("the sheet of tk_v1 is answered", status == 200, (status, str(sheet)[:300]))

        # another process: a reference, two runs and a round on rv1
        for step in (
            *gold("rv1"),
            ("run", "create", "--system", "one_v1", "--dataset", "rv1"),
            ("run", "create", "--system", "two_v1", "--dataset", "rv1"),
            ("round", "open", "--goal", GOAL, "--dataset", "rv1", "--hypothesis", "is two better than one?", "--keep", "one_v1,two_v1"),
        ):  # fmt: skip
            r = r if r.returncode else evh(*step)
        check(
            "setup: the command line made rv1's reference, two runs and a round",
            r.returncode == 0,
            (r.stdout + r.stderr)[-400:],
        )
        time.sleep(LOOK_S)

        status, body = get("/api/v1/arms")
        check(
            "the arms after a change by another process, an inspector read before it: the arms on rv1 are listed",
            status == 200 and {"runs/rv1/one_v1", "runs/rv1/two_v1"} <= set(arm_ids(body)),
            (status, arm_ids(body)),
        )
        status, chart = get(f"/api/v1/charts/progression?goal={GOAL}")
        check(
            "the goal's progression is drawn from the round's two scored arms",
            status == 200 and bool(chart.get("result")),
            (status, str(chart)[:400]),
        )
    finally:
        _serve.stop(proc, proj)
finally:
    pass

sys.exit(summary())
