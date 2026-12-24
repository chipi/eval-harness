#!/usr/bin/env python3
"""The inspector pages' three routes (/api/compare, /api/item, /api/sheet), which are no operation's.

    python tests/test_legacy_api.py

In a throwaway project written here, each route asked in process (`catalog_serve.answer`): a successful answer is what
the API's description says it is (`openapi.document()`), and a refusal carries its words, its kind and the status
`REFUSAL_STATUS` gives that kind, whether the handler said it, a command's helper (`die`) did, or something failed.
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

proj = Path(tempfile.mkdtemp(prefix="evh-legacy-"))
os.environ.update(EVAL_HOME=str(proj), EVAL_BUILD_REF="test-legacy-api", EVH_ACTOR="person:tester")
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVH_PUBLIC"):
    os.environ.pop(k, None)

import _catalog_fixture as fx  # noqa: E402
import _runstore  # noqa: E402
import jsonschema  # noqa: E402
from evaluation_harness import _common, _format  # noqa: E402
from evaluation_harness import catalog_serve as cs  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.catalog_adapter import load_catalog_adapter  # noqa: E402
from evaluation_harness.model.entity import Problem  # noqa: E402
from evaluation_harness.ops import openapi  # noqa: E402
from evaluation_harness.ops.refusing import refusing  # noqa: E402

ROUTES = ("/api/compare", "/api/item", "/api/sheet")
A_ = "runs/ds1/arm_a"
B_ = "runs/ds1/arm_b"
BOTH = f"runs={A_},{B_}"


def run(run_id: str, dataset: str, system: str, rows: list[dict]) -> None:
    """A run of 12 items: its rows and an output for each."""
    fx.put(
        proj / "data",
        run_id,
        {
            "run_id": run_id,
            "dataset_id": dataset,
            "system_id": system,
            "primary_metric": "acc",
            "metric_kinds": {"acc": "quality"},
            "fingerprint": {"data": {"reference_id": f"gold/{dataset}"}},
            "created_at": "2026-12-01T00:00:00Z",
        },
        "\n".join(json.dumps(r) for r in rows) + "\n",
        outputs={r["item_id"]: f"output of {system} {r['item_id']}" for r in rows},
    )


def project() -> None:
    """Two arms on ds1 (with a field, a reference and a goal), one on ds2, one that only records latency."""
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        for d in ("systems", "goals", "datasets"):
            (proj / "data" / d).mkdir(parents=True, exist_ok=True)
    ids = [f"i{i:02d}" for i in range(12)]
    run("a_1", "ds1", "arm_a", [{"item_id": i, "acc": 0.5, "latency_ms": 10.0} for i in ids])
    run("b_1", "ds1", "arm_b", [{"item_id": i, "acc": 0.9, "latency_ms": 20.0} for i in ids])
    run("c_1", "ds2", "arm_c", [{"item_id": i, "acc": 0.5} for i in ids])
    run("s_1", "ds3", "arm_s", [{"item_id": i, "latency_ms": 5.0} for i in ids])
    run("t_1", "ds3", "arm_t", [{"item_id": i, "latency_ms": 6.0} for i in ids])
    _runstore.write_text(
        proj,
        "fields/fs.yaml",
        "fieldset_id: fs\nfields:\n  - {name: product, type: choice, values: [x, y], public: true}\n",
    )
    for ds in ("ds1", "ds2", "ds3"):
        items = [
            {"item_id": i, "source_sha256": "0" * 64, "fields": {"product": "x" if n < 6 else "y"}}
            for n, i in enumerate(ids)
        ]
        record = {"dataset_id": ds, "version": "1.0", "created_at": "x", "items": items}
        _runstore.write_text(
            proj, f"datasets/{ds}.json", json.dumps({**record, **({"fieldset": "fs"} if ds == "ds1" else {})})
        )
    for i in ids:
        _runstore.write_text(proj, f"references/gold/ds1/{i}.txt", f"reference {i}")
    _runstore.write_text(proj, "references/gold/ds1/manifest.json", json.dumps({"dataset_id": "ds1"}))
    _runstore.write_text(
        proj,
        "goals/g1.yaml",
        "goal_id: g1\nschema_version: '0.1'\ntitle: The test goal\nsuccess_criteria:\n  primary: {measure: acc, "
        "direction: higher}\n  min_items: 10\noutput_contract: [{format: text}]\ndatasets: [{dataset_id: ds1}]\n",
    )


def asked(path: str, query: str) -> tuple[int, dict]:
    """One question, not from the cache."""
    cs.cache_clear()
    status, data = cs.answer(path, query)
    return status, json.loads(data)


def invalid(path: str, body: dict) -> str:
    """Why `body` is not what the description says the route answers, or ""."""
    schema = openapi.document()["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]
    error = jsonschema.exceptions.best_match(
        jsonschema.Draft202012Validator(schema["schema"]).iter_errors(body)
    )
    return f"{list(error.absolute_path)}: {error.message[:300]}" if error else ""


def answers_as_described() -> None:
    questions = {
        "/api/compare": [
            BOTH,
            f"{BOTH}&by=product&where=product:x",
            f"{BOTH}&disagree=1&metric=latency_ms&cluster=product",
            "runs=runs/ds3/arm_s,runs/ds3/arm_t",
            "runs=runs/ds3/arm_s",
        ],
        "/api/item": [
            f"arms={A_},{B_}&item=i00&ref=gold/ds1",
            f"arms={A_}&item=i00",
            "dataset=ds1&item=i00",
        ],
        "/api/sheet": [
            f"dataset=ds1&{BOTH}",
            "dataset=ds1",
            f"dataset=ds1&{BOTH}&only=disagree&where=product:x",
        ],
    }
    for path, queries in questions.items():
        bad = []
        for q in queries:
            status, body = asked(path, q)
            why = invalid(path, body) if status == 200 else f"status {status}: {body}"
            if why:
                bad.append((q, why))
        check(f"{path}: every answer is what the description says", not bad, bad[:3])
    states = {asked("/api/compare", q)[1].get("state") for q in questions["/api/compare"]}
    check("both shapes of a comparison were answered", {"compared", "not scorable"} <= states, states)
    check(
        "the description refuses a field nobody declared, so the check above means something",
        bool(invalid("/api/sheet", {**asked("/api/sheet", "dataset=ds1")[1], "extra": 1})),
    )


def refused(label: str, path: str, query: str, kind: str, words: str) -> None:
    status, body = asked(path, query)
    check(
        f"{label}: {kind}, {openapi.REFUSAL_STATUS[kind]}, the same words",
        (status, body) == (openapi.REFUSAL_STATUS[kind], {"error": words, "kind": kind}),
        (status, body),
    )


def refusals_of_the_handlers() -> None:
    refused("an unknown arm", "/api/compare", "runs=runs/nope", "bad-argument",
            "no arm known to the catalog: runs/nope")  # fmt: skip
    refused("too long a question", "/api/compare", "x=" + "a" * cs.MAX_QUERY, "bad-argument",
            f"the question is over {cs.MAX_QUERY} characters")  # fmt: skip
    refused("an item id that is a path", "/api/item", f"arms={A_}&item=../x", "bad-argument",
            "not an item id: letters, digits and . _ : @ + = -")  # fmt: skip
    refused("an unknown reference", "/api/item", f"arms={A_}&item=i00&ref=nope", "bad-argument",
            "no reference known to the catalog: nope")  # fmt: skip
    refused(
        "a sheet of no dataset", "/api/sheet", "dataset=nope", "bad-argument", "need dataset=<a dataset id>"
    )
    refused("a field the dataset lacks", "/api/sheet", "dataset=ds1&where=nope:1", "not-found",
            "--where nope:1: no field 'nope' on ds1")  # fmt: skip
    refused("a signal the sheet does not have", "/api/sheet", "dataset=ds2&runs=runs/ds2/arm_c&only=nope", "not-found",
            "no signal 'nope': one of wrong, disagree, split, new, unlabelled, judge")  # fmt: skip
    status, data, ctype = cs.sheet_csv("dataset=ds1&where=nope:1&format=csv")
    check(
        "the sheet's download refuses the same way, as JSON",
        (status, ctype, json.loads(data))
        == (
            404,
            "application/json",
            {"error": "--where nope:1: no field 'nope' on ds1", "kind": "not-found"},
        ),
        (status, ctype, data),
    )
    cs.LIMITS.update(hosts=("public",))
    try:
        refused("a public server's sheet", "/api/sheet", "dataset=ds1", "not-public",
                "the sheet shows outputs and labels: not served publicly")  # fmt: skip
        status, data, _ = cs.sheet_csv("dataset=ds1&format=csv")
        check(
            "and its download",
            (status, json.loads(data).get("kind")) == (403, "not-public"),
            (status, data),
        )
    finally:
        cs.LIMITS.update(hosts=())


def refusals_from_below(adapter) -> None:
    """A `die` or a failure under a handler, as an adapter's or a file's would be."""
    real = adapter.item_view
    cases = {
        "die": lambda: _common.die(f"{proj}/data/x.json: not JSON", "invalid-file"),
        "problem": lambda: _raise(Problem("no such thing", "not-found")),
        "crash": lambda: _raise(RuntimeError("boom")),
    }
    got = {}
    for name, fail in cases.items():
        adapter.item_view = lambda arm, item, _fail=fail: _fail()
        got[name] = asked("/api/item", f"arms={A_}&item=i00")
    check(
        "a die under a handler is answered with its kind and words, not dropped",
        got["die"] == (422, {"error": f"{proj}/data/x.json: not JSON", "kind": "invalid-file"}),
        got["die"],
    )
    check(
        "a model's refusal keeps its kind",
        got["problem"] == (404, {"error": "Problem: no such thing", "kind": "not-found"}),
        got["problem"],
    )
    check(
        "anything else is 500, kind failed",
        got["crash"] == (500, {"error": "RuntimeError: boom", "kind": "failed"}),
        got["crash"],
    )
    cs.LIMITS.update(hosts=("public",), publish=("outputs",))
    try:
        adapter.item_view = lambda arm, item: cases["die"]()
        status, body = asked("/api/item", f"arms={A_}&item=i00")
    finally:
        cs.LIMITS.update(hosts=(), publish=())
        adapter.item_view = real
    check(
        "a public server says a die with no path of this machine",
        status == 422 and str(proj) not in body["error"] and "not JSON" in body["error"],
        (status, body),
    )


def _raise(exc: BaseException):
    raise exc


def kind_travels_as_data() -> None:
    try:
        _common.die("nothing like it", "not-found")
    except _common.Refusal as exc:
        check(
            "die raises a Refusal: its kind and message, and the same line as its text and code",
            (exc.kind, exc.message, str(exc), exc.code)
            == ("not-found", "nothing like it", *["ERROR (not-found): nothing like it"] * 2)
            and isinstance(exc, SystemExit),
            (exc, exc.code),
        )
    got = []
    for raiser in (
        lambda: _common.die("two\nlines", "mismatch"),
        lambda: _raise(SystemExit("ERROR (not-enough): raised by hand")),
    ):
        try:
            with refusing():
                raiser()
        except Problem as problem:
            got.append((problem.kind, str(problem)))
    check(
        "refusing() reads a Refusal's attributes, and still the text of an exit raised by hand",
        got == [("mismatch", "two\nlines"), ("not-enough", "raised by hand")],
        got,
    )


try:
    project()
    adapter = load_catalog_adapter(None)
    cs.set_adapter(adapter)
    described = openapi.document()["paths"]
    check(
        "the three routes are in the API's description", set(ROUTES) <= set(described), sorted(described)[:3]
    )
    kind_travels_as_data()
    if set(ROUTES) <= set(described):
        answers_as_described()
    refusals_of_the_handlers()
    refusals_from_below(adapter)
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
