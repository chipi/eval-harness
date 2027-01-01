#!/usr/bin/env python3
"""A dataset names who may be called on it (RFC-044 C): $0 and offline.

    python tests/test_dataset_readers.py

In a throwaway project whose adapter writes a line each time a system is called, and with a scripted judge that
counts its calls: a dataset with `readers: [a_v1, b_*]` (and a judge as `judge:<scorer>/<judge>`) is refused, before any
call and before anything is written, on every route by which an item's content reaches a model or leaves the machine:
`run create` (and so a sweep's arms, a study's trials and the jobs of the API and MCP, which are that command),
`arm smoke` (and `model onboard --system`), a faithfulness replay, `scorer judge` and `scorer validate` (each judge), a
study's sampler (ids and scores, never text; the study's log says why) and `dataset publish`. A route that makes no call
(`run rescore`) is not refused. A dataset made from another keeps its `readers` and `text`, and may narrow the readers,
never widen them: a split, `dataset create --from`, `dataset extend` (the readers every source admits), and
`dataset set --readers` on any of them.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
KIT = HARNESS / "tutorial"
EXAMPLE = HARNESS.parent / "examples" / "replay-filing"
proj = Path(tempfile.mkdtemp(prefix="evh-readers-"))
CALLS = proj / "calls.log"
os.environ.setdefault("EVAL_STORE", "files")
os.environ.update(
    EVAL_HOME=str(proj),
    EVAL_BUILD_REF="test-readers",
    EVH_ACTOR="person:tester",
    EVH_TEST_CALLS=str(CALLS),
    OPENAI_API_KEY="test-not-a-key",
    OPENROUTER_API_KEY="test-not-a-key",
    PYTHONPATH=str(HARNESS) + os.pathsep + os.environ.get("PYTHONPATH", ""),
)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD", "EVAL_JUDGE_MAX_COST_USD", "EVH_FOR"):
    os.environ.pop(k, None)

import _cli  # noqa: E402
import _runstore  # noqa: E402
import yaml  # noqa: E402
from evaluation_harness import _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import datasets as _datasets  # noqa: E402

ENV = dict(os.environ)
ADAPTER = """
import os

from evaluation_harness import adapter as _bundled

PRIMARY_METRIC = _bundled.PRIMARY_METRIC


def call_system(text, params):
    with open(os.environ["EVH_TEST_CALLS"], "a", encoding="utf-8") as f:
        f.write("call\\n")
    return _bundled.call_system(text, params)


def score(output, reference):
    return _bundled.score(output, reference)
"""
READERS = ["a_v1", "b_*"]


def evh(*args, extra=None):
    return _cli.run(proj, {**ENV, **(extra or {})}, *args, timeout=900)


def out(r):
    return r.stdout + r.stderr


def calls():
    """How many times a system was called since the project began."""
    return len(CALLS.read_text(encoding="utf-8").splitlines()) if CALLS.exists() else 0


def record(ds):
    return _runstore.read_json(proj, f"datasets/{ds}.json")


def runs_of(system):
    return [n for n in _runstore.listdir(proj, "runs") if n.startswith(system + "_")]


def system(name, sentences):
    _runstore.write_text(
        proj,
        f"systems/{name}.yaml",
        f"system_id: {name}\nparams:\n  provider: echo\n  sentences: {sentences}\n",
    )


def refused(r, who, ds="tk_v1", names="a_v1, b_*"):
    """A route's refusal: it exits non-zero, `not-allowed`, and says which dataset, whose readers and who is not one."""
    return (
        r.returncode != 0
        and "Traceback" not in out(r)
        and "not-allowed" in out(r)
        and f"{ds} may be read only by {names}; {who} is not one" in out(r)
    )


def hide(ds):
    """The dataset's text hidden (RFC-019), written as a person edits its record."""
    doc = record(ds)
    _runstore.write_text(proj, f"datasets/{ds}.json", json.dumps({**doc, "text": "hidden"}, indent=2) + "\n")


TASK = {
    "source_label": "TICKET",
    "output_label": "REPLIES",
    "dimensions": ["accuracy", "usefulness"],
    "scale": [1, 5],
}
PROMPT = (
    "You are checking replies to a customer ticket. Read the ticket, then rate each of the {n} numbered replies on\n"
    'accuracy and usefulness, from 1 to 5. Reply with JSON only: {"accuracy": [...], "usefulness": [...]}'
)
PA = {"provider": "openai", "model": "m-good", "family": "a", "temperature": 0.0, "usd_per_mtok_in": 1.0,
      "usd_per_mtok_out": 1.0, "max_tokens": 400}  # fmt: skip
PB = {"provider": "openrouter", "model": "m-bad", "family": "b", "temperature": 0.0, "usd_per_mtok_in": 1.0,
      "usd_per_mtok_out": 1.0, "max_tokens": 400}  # fmt: skip
LENGTHS = [[1, 2, 3, 4], [4, 1, 3, 2], [2, 4, 1, 3], [3, 1, 4, 2], [1, 3, 2, 4]]
RATED_SOURCE = f"""
import json

LENGTHS = {LENGTHS!r}


class Source:
    def __init__(self, options):
        self.options = options

    def describe(self, query):
        return {{"source": {{"provider": "test"}}}}

    def items(self, query):
        for i, lengths in enumerate(LENGTHS):
            outs = [" ".join(f"w{{i}}{{k}}" for k in range(n)) for k, n in enumerate(lengths)]
            by_len = [float(n) for n in lengths]
            ans = {{"ratings": {{"accuracy": by_len, "usefulness": by_len}}, "raters": [{{"accuracy": by_len, "usefulness": by_len}}]}}
            yield {{"item_id": f"r{{i}}", "text": json.dumps({{"source": f"Ticket {{i}}a: the customer cannot export.", "outputs": outs}}),
                   "answer": json.dumps(ans)}}
"""
JUDGE_CALLS: list[str] = []


def scripted(message, params):
    """A judge that counts its calls: it grades each reply by its length in words."""
    from evaluation_harness.judging import JudgeResult  # noqa: PLC0415

    JUDGE_CALLS.append(params["model"])
    shown = [
        ln.split(". ", 1)[1]
        for ln in message.rsplit("REPLIES:\n", 1)[1].split("\n\n")[0].split("\n")
        if ". " in ln
    ]
    score = [max(1, min(5, len(x.split()))) for x in shown]
    return JudgeResult(output=json.dumps({"accuracy": score, "usefulness": score}), tokens_in=100, tokens_out=20,
                       cost_usd=0.001, extra={"truncated": 0.0},
                       meta={"finish_reason": "stop", "provider": params["provider"], "response_model": params["model"]})  # fmt: skip


def run_op(name, **inputs):
    """An operation's core in this process, a typed job: (its exit code, what it said, the ERROR line of a refusal)."""
    from evaluation_harness import _events  # noqa: PLC0415
    from evaluation_harness import ops as o  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    buf = io.StringIO()
    code, why = 0, ""
    with _events.to(buf), contextlib.redirect_stdout(buf):
        try:
            code = o.OPS[name].run_job(inputs)["exit"]
        except Problem as exc:
            code, why = 1, f"ERROR ({exc.kind}): {exc}"
    return code, buf.getvalue(), why


def scorer_file(sid, judges, dataset="tk_v1"):
    doc = {
        "scorer_id": sid, "kind": "judge", "dataset_id": dataset, "mode": "grade", "explain": False, "task": TASK,
        "prompt": {"file": "judge_prompt.txt"},
        "protocol": {"outputs_per_call": 2, "blinding": True, "order_seed": 0,
                     "position_check_fraction": 0.5, "noise_check_fraction": 0.5},
        "judges": judges, "cost_cap_usd": 1.0,
    }  # fmt: skip
    _runstore.write_text(proj, f"scorers/{sid}.yaml", yaml.safe_dump(doc, sort_keys=False))


try:
    # ── the project: tickets with a gold, five systems, an adapter that counts its calls ─────────────────────────
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    shutil.copytree(KIT / "gold", proj / "tutorial" / "gold")
    (proj / "adapter.py").write_text(ADAPTER, encoding="utf-8")
    for name, n in (("a_v1", 1), ("b_v1", 2), ("b_v2", 3), ("c_v1", 1), ("d_v1", 2)):
        system(name, n)
    for argv in (
        ("dataset", "create", "tk_v1", "--source-dir", "tutorial/tickets"),
        ("dataset", "materialize", "tk_v1"),
        ("label", "import", "tk_v1", "g", "--sheet", "tutorial/gold", "--by", "t"),
        (
            "reference",
            "promote",
            "tk_v1",
            "--labels",
            "g",
            "--tier",
            "gold",
            "--reason",
            "the gold is the first sentence",
            "--by",
            "t",
        ),
        ("run", "create", "--system", "a_v1", "--dataset", "tk_v1"),
        ("run", "create", "--system", "b_v1", "--dataset", "tk_v1"),
    ):
        r = evh(*argv)
        if r.returncode:
            break
    check(
        "setup: tickets, their gold, and a run each of a_v1 and b_v1 before any readers",
        r.returncode == 0,
        out(r)[-400:],
    )
    before = calls()
    check("setup: the adapter counts a call per item (two runs of six items)", before == 12, before)

    # ── dataset set --readers ────────────────────────────────────────────────────────────────────────────────────
    version = record("tk_v1")["version"]
    r = evh("dataset", "set", "tk_v1", "--readers", "a_v1, b_*")
    doc = record("tk_v1")
    check(
        "dataset set --readers a_v1,b_*: written, said (the old and the new), the items and version stay",
        r.returncode == 0
        and doc.get("readers") == READERS
        and "readers (any system) -> a_v1, b_*" in r.stdout
        and doc["version"] == version
        and len(doc["items"]) == 6,
        (out(r)[-300:], doc.get("readers")),
    )
    r2 = evh("dataset", "set", "tk_v1", "--readers", "a_v1,b_*")
    check(
        "... the same readers again: nothing written",
        r2.returncode == 0 and "already so" in r2.stdout,
        out(r2)[-200:],
    )
    bad = evh("dataset", "set", "tk_v1", "--readers", "a v1")
    check(
        "... a name with a space is refused",
        bad.returncode != 0 and "bad-argument" in out(bad) and record("tk_v1")["readers"] == READERS,
        out(bad)[-200:],
    )
    checked = evh("check")
    check(
        "the readers are in the dataset's schema: evh check finds nothing wrong with the record",
        record("tk_v1").get("readers") == READERS
        and "FAIL" not in checked.stdout
        and "tk_v1.json" not in checked.stdout,
        checked.stdout[-400:],
    )

    # ── may_read: the one decision ───────────────────────────────────────────────────────────────────────────────
    # A readers value that is not a list (a record edited by hand) is a rule that cannot be read: it closes the
    # dataset, never opens it.
    malformed = ("a_v1", 5, {"a_v1": True}, [None], ["a_v1", 3], "", None)
    check(
        "may_read: readers that are not a list of names (a string, a number, an object, null) admit no one, never anyone; "
        "only a record with no `readers` key is open",
        not any(_datasets.may_read({"readers": bad}, "a_v1") for bad in malformed)
        and _datasets.may_read({}, "a_v1")
        and _datasets.readers_of({}) is None,
        [_datasets.readers_of({"readers": bad}) for bad in malformed],
    )
    d = {"readers": READERS}
    check(
        "may_read: an id, a glob, a judge by its name; no readers means anyone; a reader that calls nothing is allowed",
        _datasets.may_read(d, "a_v1")
        and _datasets.may_read(d, "b_v7")
        and not _datasets.may_read(d, "c_v1")
        and not _datasets.may_read(d, "a_v10")
        and not _datasets.may_read(d, "judge:s_v1/ja")
        and _datasets.may_read({"readers": ["judge:s_v1/ja"]}, "judge:s_v1/ja")
        and not _datasets.may_read({"readers": ["judge:s_v1/ja"]}, "judge:s_v1/jb")
        and _datasets.may_read({"readers": ["judge:*"]}, "judge:s_v1/jb")
        and _datasets.may_read({}, "anyone")
        and _datasets.may_read(d, None),
    )
    check(
        "narrows/meet: a literal under a glob, a prefix glob under a prefix glob; never a wider glob, a literal under "
        "a literal glob it does not match, or an empty meet",
        _datasets.narrows(["b_v1"], ["b_*"])
        and _datasets.narrows(["b_v*"], ["b_*"])
        and _datasets.narrows(["b_*"], ["b_*"])
        and _datasets.narrows(["a_v1"], None)
        and not _datasets.narrows(["*"], ["b_*"])
        and not _datasets.narrows(["b*"], ["b_*"])
        and not _datasets.narrows(None, ["b_*"])
        and not _datasets.narrows(["c_v1"], ["b_*"])
        and not _datasets.narrows(["b_*"], ["b_?"])
        and _datasets.meet(["a_v1", "b_*"], ["b_*", "z_1"]) == ["b_*"]
        and _datasets.meet(["a_v1"], ["z_*"]) == []
        and _datasets.meet(None, ["z_*"]) == ["z_*"]
        and _datasets.meet(None, None) is None,
    )
    check(
        "inherited: readers, text and content, each only when the parent has it",
        _datasets.inherited({"readers": ["a"], "text": "hidden", "content": "bytes", "use": "selection"})
        == {"readers": ["a"], "text": "hidden", "content": "bytes"}
        and _datasets.inherited({"readers": ["a"]}) == {"readers": ["a"]}
        and _datasets.inherited({}) == {},
    )

    # ── route 1: run create ──────────────────────────────────────────────────────────────────────────────────────
    r = evh("run", "create", "--system", "c_v1", "--dataset", "tk_v1")
    check(
        "run create: a system the readers do not name is refused, not-allowed, with the message; no run, no call",
        refused(r, "c_v1") and not runs_of("c_v1") and calls() == before,
        (out(r)[-400:], runs_of("c_v1"), calls()),
    )
    r = evh("run", "create", "--system", "c_v1", "--dataset", "tk_v1", "--dry-run")
    check("... its dry run too", refused(r, "c_v1") and calls() == before, out(r)[-300:])
    r = evh("run", "create", "--system", "c_v1", "--dataset", "tk_v1", "--scratch")
    check("... and a scratch run", refused(r, "c_v1") and calls() == before, out(r)[-300:])
    r = evh("run", "create", "--system", "a_v1", "--dataset", "tk_v1")
    after_a = calls()
    check(
        "run create: a system the readers name runs (six calls)",
        r.returncode == 0 and after_a == before + 6,
        (out(r)[-300:], after_a),
    )
    r = evh("run", "create", "--system", "b_v2", "--dataset", "tk_v1")
    after_b = calls()
    check(
        "run create: a system a glob matches runs (b_v2 under b_*)",
        r.returncode == 0 and after_b == after_a + 6 and runs_of("b_v2"),
        out(r)[-300:],
    )
    # a dataset that does not name readers is as it was: another dataset, anyone
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "open", ignore=shutil.ignore_patterns("t0[2-9]*"))
    r = evh("dataset", "create", "open_v1", "--source-dir", "tutorial/open")
    r = r if r.returncode else evh("dataset", "materialize", "open_v1")
    r = r if r.returncode else evh("run", "create", "--system", "c_v1", "--dataset", "open_v1")
    check(
        "a dataset with no readers: any system runs on it (today's behaviour)",
        r.returncode == 0 and runs_of("c_v1") and calls() == after_b + 1,
        out(r)[-300:],
    )
    before = calls()
    for stale in runs_of("c_v1"):
        _runstore.rmtree(proj, f"runs/{stale}")  # the run of the open dataset: not a run on tk_v1

    # ── route 1, a child: a sweep's arms are run create ──────────────────────────────────────────────────────────
    r = evh("run", "sweep", "--systems", "d_v1", "c_v1", "b_v1", "--dataset", "tk_v1")
    check(
        "sweep: each arm is run create: d_v1 and c_v1 refused (named), b_v1 ran; the refused have no run and made no call",
        r.returncode != 0
        and "d_v1 is not one" in out(r)
        and "c_v1 is not one" in out(r)
        and not runs_of("d_v1")
        and not runs_of("c_v1")
        and len(runs_of("b_v1")) == 2
        and calls() == before + 6,
        (out(r)[-600:], calls() - before),
    )
    check(
        "sweep: with an arm that ran, a failed one is followed by 'The rest still ran'",
        "The rest still ran" in out(r),
        out(r)[-400:],
    )
    before = calls()
    r = evh("run", "sweep", "--systems", "d_v1", "--dataset", "tk_v1")
    check(
        "sweep: a lone refused arm has no rest, and the command does not say the rest still ran",
        r.returncode != 0
        and "d_v1 is not one" in out(r)
        and "The rest still ran" not in out(r)
        and calls() == before,
        out(r)[-500:],
    )
    r = evh("run", "sweep", "--systems", "d_v1", "c_v1", "--dataset", "tk_v1")
    check(
        "sweep: every arm refused: there is no rest either",
        r.returncode != 0 and "c_v1 is not one" in out(r) and "The rest still ran" not in out(r),
        out(r)[-500:],
    )
    before = calls()

    # ── route 2: arm smoke, and model onboard --system ───────────────────────────────────────────────────────────
    r = evh("arm", "smoke", "--system", "c_v1", "--dataset", "tk_v1", "--no-record")
    check("arm smoke: refused, no call made", refused(r, "c_v1") and calls() == before, out(r)[-300:])
    r = evh("arm", "smoke", "--system", "a_v1", "--dataset", "tk_v1", "--no-record")
    check(
        "arm smoke: a reader is smoked (it calls the system)",
        r.returncode == 0 and calls() > before,
        (out(r)[-300:], calls() - before),
    )
    before = calls()
    _runstore.write_text(proj, "models/lead.yaml", "model_id: lead\nkind: baseline\naliases: [lead-5]\n")
    models_before = _runstore.read_text(proj, "models/lead.yaml")
    r = evh("model", "onboard", "lead", "--system", "c_v1", "--dataset", "tk_v1")
    check(
        "model onboard --system: it is arm smoke, so the same refusal; nothing written to the model's record, no call",
        refused(r, "c_v1")
        and "ONBOARD PASS" not in out(r)
        and _runstore.read_text(proj, "models/lead.yaml") == models_before
        and calls() == before,
        out(r)[-400:],
    )
    r = evh("model", "onboard", "lead", "--system", "a_v1", "--dataset", "tk_v1")
    check(
        "model onboard --system: a reader passes",
        r.returncode == 0 and "ONBOARD PASS" in r.stdout,
        out(r)[-400:],
    )
    before = calls()

    # ── route 6: dataset publish ─────────────────────────────────────────────────────────────────────────────────
    r = evh(
        "dataset", "publish", "tk_v1", "--to", "huggingface", "--query", '{"repo": "nobody/readers-test"}'
    )
    check(
        "dataset publish: refused while readers is set, naming them; nothing recorded as published",
        r.returncode != 0
        and "not-allowed" in out(r)
        and "tk_v1 may be read only by a_v1, b_*" in out(r)
        and not record("tk_v1").get("published"),
        out(r)[-300:],
    )

    # ── no call, so not refused: run rescore ─────────────────────────────────────────────────────────────────────
    r = evh("run", "rescore", "--dataset", "tk_v1", "--match", "a_v1")
    check(
        "run rescore (no call: stored outputs): not refused, though no reader is named for it",
        r.returncode == 0 and "not-allowed" not in out(r) and calls() == before,
        out(r)[-400:],
    )

    # ── show: the dataset says who reads it ──────────────────────────────────────────────────────────────────────
    r = evh("dataset", "show", "tk_v1")
    j = evh("dataset", "show", "tk_v1", "--json")
    try:
        shown = json.loads(j.stdout)["result"]["record"]
    except (ValueError, KeyError):
        shown = {}
    check(
        "dataset show says `read only by a_v1, b_*`; --json carries readers in its record",
        r.returncode == 0 and "read only by a_v1, b_*" in r.stdout and shown.get("readers") == READERS,
        (r.stdout[-300:], shown.get("readers")),
    )
    page = proj / "catalog"
    r = evh("catalog", "build", "--out", str(page))
    html = (page / "datasets" / "tk_v1.html") if (page / "datasets" / "tk_v1.html").exists() else None
    if html is None:
        found = sorted(page.rglob("tk_v1*.html"))
        html = found[0] if found else None
    text = html.read_text(encoding="utf-8") if html else ""
    check(
        "the dataset's catalog page says `read only by a_v1, b_*`, and that it decides who may call, not who may see",
        r.returncode == 0 and "read only by a_v1, b_*" in text and "not who may see it" in text,
        (out(r)[-300:], str(html)),
    )

    # ── route 4: scorer judge, and scorer validate, for each judge ───────────────────────────────────────────────
    import evaluation_harness.judging as judging
    from evaluation_harness import judge_score as js
    from evaluation_harness import judge_validate as jv

    judging.call_judge = js.call_judge = scripted  # nothing is called, nothing is paid; each call is counted
    (proj / "judge_prompt.txt").write_text(PROMPT + "\n", encoding="utf-8")
    scorer_file("rj_v1", [{"id": "ja", "params": PA}, {"id": "jb", "params": PB}])
    evh("dataset", "set", "tk_v1", "--readers", "a_v1,b_*,judge:rj_v1/ja")
    nothing = ("judging-sets", "judge-verdicts", "judge-summaries")
    code, said, why = run_op("scorer-judge", dataset_id="tk_v1", scorer="rj_v1", unvalidated=True)
    check(
        "scorer judge: a judge the readers do not name (jb) is refused, as judge:rj_v1/jb; no judge was called, no "
        "judging set, verdict or summary written",
        code != 0
        and "not-allowed" in why
        and "tk_v1 may be read only by a_v1, b_*, judge:rj_v1/ja; judge:rj_v1/jb is not one" in why
        and not JUDGE_CALLS
        and not any(_runstore.exists(proj, x) for x in nothing),
        (why[-300:], JUDGE_CALLS),
    )
    code, said, why = run_op(
        "scorer-judge", dataset_id="tk_v1", scorer="rj_v1", unvalidated=True, dry_run=True
    )
    check(
        "... its dry run too (it plans the pass, so it is the pass)",
        code != 0
        and "judge:rj_v1/jb is not one" in why
        and not any(_runstore.exists(proj, x) for x in nothing),
        why[-200:],
    )
    code, said, why = run_op(
        "scorer-judge", dataset_id="tk_v1", scorer="rj_v1", unvalidated=True, no_calls=True
    )
    check(
        "... --no-calls makes no call (it projects stored verdicts), so the readers do not refuse it",
        "not-allowed" not in why and not JUDGE_CALLS,
        why[-200:],
    )
    evh("dataset", "set", "tk_v1", "--readers", "a_v1,b_*,judge:rj_v1/*")
    code, said, why = run_op("scorer-judge", dataset_id="tk_v1", scorer="rj_v1", unvalidated=True)
    check(
        "scorer judge: with both judges named (a glob over the scorer's judges) the pass runs and calls them",
        code == 0
        and not why
        and sorted(set(JUDGE_CALLS)) == ["m-bad", "m-good"]
        and _runstore.exists(proj, "judge-verdicts"),
        (why[-300:], said[-300:], JUDGE_CALLS[:3]),
    )
    JUDGE_CALLS.clear()

    (proj / "rated_source.py").write_text(RATED_SOURCE, encoding="utf-8")
    r = evh(
        "dataset",
        "create",
        "rated_v1",
        "--source",
        "rated_source.py:Source",
        "--query",
        '{"answer": "answer"}',
    )
    r = r if r.returncode else evh("dataset", "materialize", "rated_v1")
    r = r if r.returncode else evh("reference", "promote", "rated_v1", "--labels", "answers", "--tier", "gold",
                                   "--reason", "people rated them", "--by", "tester")  # fmt: skip
    r = r if r.returncode else evh("dataset", "set", "rated_v1", "--readers", "judge:rj_v1/ja")
    check("setup: a rated dataset read only by judge ja", r.returncode == 0, out(r)[-300:])
    systems_before = sorted(_runstore.listdir(proj, "systems"))
    code, said, why = run_op("scorer-validate", scorer="rj_v1", dataset="rated_v1")
    check(
        "scorer validate: each judge is checked; jb is refused before a system is written or a call made",
        code != 0
        and "not-allowed" in why
        and "rated_v1 may be read only by judge:rj_v1/ja; judge:rj_v1/jb is not one" in why
        and not JUDGE_CALLS
        and sorted(_runstore.listdir(proj, "systems")) == systems_before
        and not [n for n in _runstore.listdir(proj, "runs") if "validation" in n],
        (why[-300:], JUDGE_CALLS),
    )
    code, said, why = run_op("scorer-validate", scorer="rj_v1", dataset="rated_v1", dry_run=True)
    check(
        "... its dry run too",
        code != 0 and "judge:rj_v1/jb is not one" in why and not JUDGE_CALLS,
        why[-200:],
    )
    code, said, why = run_op("scorer-validate", scorer="rj_v1", dataset="rated_v1", judges="ja")
    ran = [n for n in _runstore.listdir(proj, "runs") if n.startswith("rj_v1__")]
    check(
        "scorer validate --judges ja: the named judge runs as a system (its run create is checked as judge:rj_v1/ja), and "
        "the random floor, which calls no model, is not refused",
        code == 0
        and not why
        and any(n.startswith("rj_v1__ja__validation") for n in ran)
        and any(n.startswith("rj_v1__random__validation") for n in ran)
        and set(JUDGE_CALLS) == {"m-good"},
        (code, why[-300:], ran, set(JUDGE_CALLS)),
    )
    # the same refusal through the child: a judge's system, run create on its own, is the judge by its name
    sc_doc = js.load_scorer(proj / "data" / "scorers" / "rj_v1.yaml")
    jb = next(j for j in sc_doc["judges"] if j["id"] == "jb")
    jv.ensure_system("rj_v1__jb__validation", jv.judge_system_params(sc_doc, jb))
    JUDGE_CALLS.clear()
    r = evh("run", "create", "--system", "rj_v1__jb__validation", "--dataset", "rated_v1")
    check(
        "run create of a judge's validation system is refused by the judge's name, not by its system id",
        refused(r, "judge:rj_v1/jb", ds="rated_v1", names="judge:rj_v1/ja")
        and not [n for n in _runstore.listdir(proj, "runs") if n.startswith("rj_v1__jb")]
        and not JUDGE_CALLS,
        out(r)[-300:],
    )

    # ── route 5: a study's sampler is shown ids and scores, never text ───────────────────────────────────────────
    system("one_v1", 1)
    _runstore.write_text(
        proj,
        "goals/g.yaml",
        "goal_id: g\ntitle: t\nstatement: s\ndecision: d\n"
        "success_criteria: {primary: {measure: overlap_f1, direction: higher}}\n"
        "datasets:\n  - {dataset_id: tk_v1, role: validation}\n",
    )
    evh("dataset", "set", "tk_v1", "--readers", "one_v1")
    r = evh("run", "create", "--system", "one_v1", "--dataset", "tk_v1", "--goal", "g")
    spec = proj / "agent.yaml"
    spec.write_text(
        "dataset: tk_v1\nbaseline: {system: one_v1}\nmeasure: overlap_f1\nsampler: agent\n"
        "accept: {point: {min_gain: 0}}\nstop: {trials: 10}\ndirections: keep what a reader needs\n",
        encoding="utf-8",
    )
    r = r if r.returncode else evh("study", "run", "g/s1", "--spec", str(spec))
    check(
        "setup: an agent study on tk_v1, whose baseline one_v1 is a reader", r.returncode == 0, out(r)[-400:]
    )
    ticket_text = (proj / "tutorial" / "tickets" / "t01_login.txt").read_text(encoding="utf-8").strip()[:30]
    a = evh("study", "ask", "g/s1", "--json")
    try:
        asked = json.loads(a.stdout)["result"]
    except (ValueError, KeyError):
        asked = {}
    state = asked.get("state") or {}
    items = state.get("weakest_items") or []
    events = [
        json.loads(x)
        for x in _runstore.read_text(proj, "studies/g/s1.events.jsonl").splitlines()
        if x.strip()
    ]
    ask_ev: dict = next((e for e in events if e.get("event") == "ask"), {})
    check(
        "study ask on a dataset with readers: the sampler gets item ids and scores only (no text, no hash); the ticket's "
        "words are nowhere in the answer",
        a.returncode == 0
        and len(items) == 5
        and all(set(x) == {"item_id", "overlap_f1"} for x in items)
        and ticket_text not in a.stdout
        and "text_withheld" in state,
        (a.stdout[-500:], a.stderr[-200:]),
    )
    check(
        "... and the study's log says why (its ask event), and still records the ids shown and their hashes",
        "never their text" in str(ask_ev.get("text_withheld"))
        and len(ask_ev.get("shown") or []) == 5
        and all(x.get("sha256") for x in ask_ev["shown"]),
        ask_ev,
    )
    evh("dataset", "set", "tk_v1", "--readers", "open")
    free = evh("study", "ask", "g/s1", "--json")
    free_state = (json.loads(free.stdout)["result"] if free.returncode == 0 else {}).get("state") or {}
    free_items = free_state.get("weakest_items") or []
    check(
        "control: with the readers taken off, the same sampler is shown each item's text",
        free_items and all(x.get("text") for x in free_items) and "text_withheld" not in free_state,
        free.stdout[-300:],
    )
    # a trial is run create as a child: refused as the trial's system
    evh("dataset", "set", "tk_v1", "--readers", "one_v1")
    ask_id = asked.get("ask_id")
    before = calls()
    t = evh("study", "tell", "g/s1", "--ask", str(ask_id), "--proposal-json",
            json.dumps({"params": {"sentences": 2}, "hypothesis": "two sentences cover the gold"}))  # fmt: skip
    check(
        "study tell: the trial's run create is refused as s1-t1 (not a reader); no run, no call",
        "s1-t1 is not one" in out(t) and not runs_of("s1-t1") and calls() == before,
        (out(t)[-500:], calls() - before),
    )
    evh("dataset", "set", "tk_v1", "--readers", "one_v1,s1-t*")
    ask2 = json.loads(evh("study", "ask", "g/s1", "--json").stdout)["result"]["ask_id"]
    t = evh("study", "tell", "g/s1", "--ask", str(ask2), "--proposal-json",
            json.dumps({"params": {"sentences": 2}, "hypothesis": "two sentences cover the gold"}))  # fmt: skip
    check(
        "... and with s1-t* named the next trial (s1-t2: the refused one kept its number) runs, six calls",
        t.returncode == 0 and runs_of("s1-t2") and not runs_of("s1-t1") and calls() == before + 6,
        (out(t)[-400:], calls() - before),
    )
    evh("dataset", "set", "tk_v1", "--readers", "a_v1,b_*")

    # ── route 3: a faithfulness replay ───────────────────────────────────────────────────────────────────────────
    import subprocess

    mine = proj / "examples" / "replay-filing"
    shutil.copytree(EXAMPLE, mine, ignore=shutil.ignore_patterns("__pycache__"))
    made = subprocess.run([sys.executable, str(mine / "make_history.py"), "--out", "replay-filing"], cwd=proj,
                          env=ENV, capture_output=True, text=True, stdin=subprocess.DEVNULL, encoding="utf-8")  # fmt: skip
    steps: list[tuple[str, ...]] = [
        ("capture", "create", "filing_prod", "--importer", "jsonl", "--query", json.dumps({"path": "replay-filing/rows.jsonl"})),
        ("dataset", "from-capture", "filing_history_v1", "--capture", "filing_prod", "--fieldset", "filing",
         "--field", "ts", "--field", "started", "--field", "production_issue"),
        ("dataset", "materialize", "filing_history_v1"),
        ("run", "create", "--system", "filing_production_v1", "--dataset", "filing_history_v1", "--goal", "filing"),
    ]  # fmt: skip
    r = None
    for step in steps:
        r = evh(*step)
        if r.returncode:
            break
    prod = sorted(n for n in _runstore.listdir(proj, "runs") if n.startswith("filing_production_v1_"))
    check("setup: the replay example's history, captured, and production's recorded run",
          made.returncode == 0 and r.returncode == 0 and prod, out(made)[-300:] + out(r)[-300:])  # fmt: skip
    evh("dataset", "set", "filing_history_v1", "--readers", "filing_production_v1")
    measure = ("faithfulness", "measure", "--system", "filing_replay_v1", "--dataset", "filing_history_v1",
               "--production", prod[-1])  # fmt: skip
    only = {"ds": "filing_history_v1", "names": "filing_production_v1"}
    r = evh(*measure)
    check(
        "faithfulness measure: a replay system the readers do not name is refused; no commit unpacked, no record made",
        refused(r, "filing_replay_v1", **only)
        and not (proj / ".build" / "code").exists()
        and not _runstore.exists(proj, "faithfulness"),
        out(r)[-400:],
    )
    r = evh(*measure, "--dry-run")
    check(
        "... its dry run too (it unpacks and calls nothing, but plans the replay)",
        refused(r, "filing_replay_v1", **only) and not (proj / ".build" / "code").exists(),
        out(r)[-300:],
    )
    r = evh(
        "run", "create", "--system", "filing_replay_v1", "--dataset", "filing_history_v1", "--goal", "filing"
    )
    check(
        "run create of the replay system: the same refusal, before its commits are unpacked",
        refused(r, "filing_replay_v1", **only) and not (proj / ".build" / "code").exists(),
        out(r)[-300:],
    )
    evh("dataset", "set", "filing_history_v1", "--readers", "filing_production_v1,filing_replay_v1")
    r = evh(*measure, "--dry-run")
    check(
        "faithfulness measure: a named replay system plans its replay",
        r.returncode == 0 and "DRY RUN" in r.stdout,
        out(r)[-300:],
    )
    before = calls()

    r = evh("dataset", "from-capture", "filing_history_v2", "--capture", "filing_prod", "--from", "filing_history_v1",
            "--fieldset", "filing", "--field", "ts", "--field", "started", "--field", "production_issue")  # fmt: skip
    check(
        "dataset from-capture --from a dataset with readers: the new version has them",
        r.returncode == 0
        and sorted(record("filing_history_v2").get("readers") or [])
        == ["filing_production_v1", "filing_replay_v1"],
        (out(r)[-300:], record("filing_history_v2").get("readers") if r.returncode == 0 else None),
    )

    # ── derived datasets keep readers and text, and narrow, never widen ──────────────────────────────────────────
    evh("dataset", "set", "tk_v1", "--readers", "a_v1,b_*")
    hide("tk_v1")
    r = evh("dataset", "split", "tk_v1", "--test", "0.5")
    val, tst = record("tk_v1_validation"), record("tk_v1_test")
    check(
        "dataset split of a dataset with readers and hidden text: both parts keep the readers and the text (the split "
        "dropped `text` before)",
        r.returncode == 0
        and val.get("readers") == READERS
        and tst.get("readers") == READERS
        and val.get("text") == "hidden"
        and tst.get("text") == "hidden",
        (out(r)[-300:], val.get("readers"), tst.get("text")),
    )
    r = evh("dataset", "materialize", "tk_v1_test")
    r = evh("run", "create", "--system", "c_v1", "--dataset", "tk_v1_test")
    check(
        "a split of a hidden dataset stays closed: run create of a stranger on its part is refused, no call",
        refused(r, "c_v1", ds="tk_v1_test") and calls() == before,
        out(r)[-300:],
    )
    wide = [
        evh("dataset", "set", "tk_v1_test", "--readers", x)
        for x in ("a_v1,b_*,c_v1", "*", "b*", "c_v1", "open")
    ]
    check(
        "a split cannot widen its readers: another system, a wider glob, a glob it cannot show narrows, clearing: all "
        "refused, and the record is as it was",
        all(
            w.returncode != 0 and "not-allowed" in out(w) and "narrow that, not widen it" in out(w)
            for w in wide
        )
        and record("tk_v1_test")["readers"] == READERS,
        [out(w)[-120:] for w in wide],
    )
    ok = [
        evh("dataset", "set", "tk_v1_test", "--readers", x) for x in ("a_v1", "b_v1,a_v1", "b_v*", "b_*,a_v1")
    ]
    check(
        "... and narrows: a literal, a literal and one under a glob, a narrower glob, the same list",
        all(o.returncode == 0 for o in ok) and sorted(record("tk_v1_test")["readers"]) == sorted(READERS),
        [out(o)[-120:] for o in ok],
    )
    r = evh("dataset", "set", "tk_v1_validation", "--readers", "a_v1")
    check(
        "a part's readers narrow on their own: tk_v1_validation to a_v1; the other part is not changed",
        r.returncode == 0
        and record("tk_v1_validation")["readers"] == ["a_v1"]
        and sorted(record("tk_v1_test")["readers"]) == sorted(READERS),
        out(r)[-300:],
    )

    # a new version made from a dataset (dataset create --from), and a re-create of the same id
    r = evh("dataset", "create", "tk_v2", "--source-dir", "tutorial/tickets", "--from", "tk_v1")
    v2 = record("tk_v2")
    check(
        "dataset create --from a dataset with readers and hidden text: the new version has both",
        r.returncode == 0 and v2.get("readers") == READERS and v2.get("text") == "hidden",
        (out(r)[-300:], v2.get("readers"), v2.get("text")),
    )
    r = evh("dataset", "set", "tk_v2", "--readers", "open")
    check(
        "... and cannot clear them",
        r.returncode != 0 and "narrow that, not widen it" in out(r) and record("tk_v2")["readers"] == READERS,
        out(r)[-300:],
    )
    r = evh("dataset", "create", "tk_v2", "--source-dir", "tutorial/tickets", "--from", "tk_v1", "--force")
    check(
        "a --force re-create of the same id keeps the readers (it cannot be the way to widen them)",
        r.returncode == 0 and record("tk_v2").get("readers") == READERS,
        (out(r)[-300:], record("tk_v2").get("readers")),
    )
    r = evh("dataset", "create", "plain_v2", "--source-dir", "tutorial/open")
    r = evh("dataset", "set", "plain_v2", "--readers", "x_v1")
    r = evh("dataset", "create", "plain_v2", "--source-dir", "tutorial/open", "--force")
    check(
        "... for a dataset that was never derived too: --force of its own id keeps its readers",
        record("plain_v2").get("readers") == ["x_v1"],
        (out(r)[-300:], record("plain_v2").get("readers")),
    )

    # dataset extend: the readers every source admits
    (proj / "tutorial" / "other").mkdir()
    (proj / "tutorial" / "other" / "o1.txt").write_text(
        "An item that comes from another dataset.\n", encoding="utf-8"
    )
    (proj / "tutorial" / "third").mkdir()
    (proj / "tutorial" / "third" / "z1.txt").write_text(
        "An item from a third one, read by others.\n", encoding="utf-8"
    )
    setup_steps: list[tuple[str, ...]] = [
        ("dataset", "create", "other_v1", "--source-dir", "tutorial/other"),
        ("dataset", "materialize", "other_v1"),
        ("dataset", "set", "other_v1", "--readers", "b_*"),
        ("dataset", "create", "third_v1", "--source-dir", "tutorial/third"),
        ("dataset", "materialize", "third_v1"),
        ("dataset", "set", "third_v1", "--readers", "z_*"),
    ]
    for step in setup_steps:
        r = evh(*step)
        if r.returncode:
            break
    check("setup: two datasets with other readers (b_*, z_*)", r.returncode == 0, out(r)[-300:])
    evh("dataset", "materialize", "tk_v1_validation")
    evh("dataset", "set", "tk_v1_validation", "--readers", "a_v1,b_*")
    r = evh("dataset", "pick", "other_v1", "--item", "o1", "--for", "tk_v1_validation")
    r = evh("dataset", "extend", "tk_v1_validation", "--as", "tk_v3_validation", "--picks")
    v3 = record("tk_v3_validation") if r.returncode == 0 else {}
    check(
        "dataset extend: the extension's readers are those V1 and the source of the picks both admit (b_*), and the "
        "hidden text is kept",
        r.returncode == 0 and v3.get("readers") == ["b_*"] and v3.get("text") == "hidden",
        (out(r)[-300:], v3.get("readers")),
    )
    r = evh("dataset", "pick", "third_v1", "--item", "z1", "--for", "tk_v1_validation")
    r = evh("dataset", "extend", "tk_v1_validation", "--as", "tk_v4_validation", "--picks")
    check(
        "dataset extend: sources with no reader in common are refused before anything is copied",
        r.returncode != 0
        and "not-allowed" in out(r)
        and "no system in common" in out(r)
        and not _runstore.exists(proj, "datasets/tk_v4_validation.json")
        and not (proj / "data" / "sources" / "tk_v4_validation").exists(),
        out(r)[-400:],
    )

    # ── the readers of a dataset are its own met with every ancestor's, read when the check is made ──────────────
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "lin")
    r = evh("dataset", "create", "lin_v1", "--source-dir", "tutorial/lin")
    r = r if r.returncode else evh("dataset", "split", "lin_v1", "--test", "0.5")
    r = r if r.returncode else evh("dataset", "split", "lin_v1_validation", "--test", "0.5", "--seed", "3")
    r = r if r.returncode else evh("dataset", "materialize", "lin_v1_test")
    r = r if r.returncode else evh("dataset", "materialize", "lin_v1_validation_test")
    check(
        "setup: a split, and a split of one of its parts, of a dataset that names no readers",
        r.returncode == 0 and "readers" not in record("lin_v1_test"),
        out(r)[-300:],
    )
    evh("dataset", "set", "lin_v1", "--readers", "a_v1,b_*")
    parts = ("lin_v1_test", "lin_v1_validation_test")
    before = calls()
    for part in parts:
        r = evh("run", "create", "--system", "c_v1", "--dataset", part)
        check(
            f"readers set on the parent after the split: run create on {part} is refused for a stranger, no call",
            refused(r, "c_v1", ds=part, names="a_v1, b_*") and "from lin_v1" in out(r) and calls() == before,
            out(r)[-300:],
        )
    r = evh("arm", "smoke", "--system", "c_v1", "--dataset", "lin_v1_test", "--no-record")
    check(
        "... arm smoke too",
        refused(r, "c_v1", ds="lin_v1_test", names="a_v1, b_*") and calls() == before,
        out(r)[-300:],
    )
    r = evh("dataset", "publish", "lin_v1_test", "--to", "huggingface", "--query", '{"repo": "nobody/lin"}')
    check(
        "... and publish, naming the readers it inherits",
        r.returncode != 0
        and "not-allowed" in out(r)
        and "lin_v1_test may be read only by a_v1, b_*" in out(r)
        and not record("lin_v1_test").get("published"),
        out(r)[-300:],
    )
    scorer_file("rl_v1", [{"id": "ja", "params": PA}, {"id": "jb", "params": PB}], dataset="lin_v1_test")
    JUDGE_CALLS.clear()
    code, said, why = run_op("scorer-judge", dataset_id="lin_v1_test", scorer="rl_v1", unvalidated=True)
    check(
        "... and scorer judge: the judge is not one of the inherited readers; nothing called",
        code != 0 and "judge:rl_v1/ja is not one" in why and not JUDGE_CALLS,
        why[-300:],
    )
    r = evh("run", "create", "--system", "a_v1", "--dataset", "lin_v1_validation_test")
    check(
        "a system the inherited readers name still runs, two levels down",
        r.returncode == 0 and calls() > before,
        out(r)[-300:],
    )
    r = evh("dataset", "show", "lin_v1_validation_test")
    check(
        "dataset show says where the readers come from",
        "read only by a_v1, b_* (from lin_v1)" in r.stdout,
        r.stdout[-400:],
    )
    r = evh("dataset", "set", "lin_v1_validation_test", "--readers", "c_v1")
    check(
        "dataset set --readers on a grandchild is held to the ancestors' readers",
        r.returncode != 0 and "narrow that, not widen it" in out(r),
        out(r)[-300:],
    )

    # the sampler on a part that inherits
    _runstore.write_text(
        proj,
        "goals/g2.yaml",
        "goal_id: g2\ntitle: t\nstatement: s\ndecision: d\n"
        "success_criteria: {primary: {measure: overlap_f1, direction: higher}}\n"
        "datasets:\n  - {dataset_id: lin_v1_test, role: validation}\n",
    )
    (proj / "tutorial" / "gold_lin").mkdir()
    for it in record("lin_v1_test")["items"]:
        shutil.copy(proj / "tutorial" / "gold" / f"{it['item_id']}.txt", proj / "tutorial" / "gold_lin")
    r = evh("label", "import", "lin_v1_test", "g", "--sheet", "tutorial/gold_lin", "--by", "t")
    r = r if r.returncode else evh("reference", "promote", "lin_v1_test", "--labels", "g", "--tier", "gold",
                                   "--reason", "the gold is the first sentence", "--by", "t")  # fmt: skip
    r = (
        r
        if r.returncode
        else evh("run", "create", "--system", "a_v1", "--dataset", "lin_v1_test", "--goal", "g2")
    )
    spec2 = proj / "agent2.yaml"
    spec2.write_text(
        "dataset: lin_v1_test\nbaseline: {system: a_v1}\nmeasure: overlap_f1\nsampler: agent\n"
        "accept: {point: {min_gain: 0}}\nstop: {trials: 10}\ndirections: keep what a reader needs\n",
        encoding="utf-8",
    )
    r = r if r.returncode else evh("study", "run", "g2/s2", "--spec", str(spec2))
    a = evh("study", "ask", "g2/s2", "--json")
    try:
        st = json.loads(a.stdout)["result"]["state"]
    except (ValueError, KeyError):
        st = {}
    check(
        "the sampler on a part whose parent named its readers later: ids and scores only, and the study says why",
        a.returncode == 0
        and st.get("weakest_items")
        and all("text" not in x for x in st["weakest_items"])
        and "from lin_v1" in str(st.get("text_withheld")),
        (a.stdout[-400:], a.stderr[-200:]),
    )

    # a missing ancestor fails closed; a cycle ends
    doc = record("lin_v1_test")
    for key in ("split", "readers", "sealed"):
        doc.pop(key, None)
    orph = {**doc, "dataset_id": "orph_v1", "derived_from": {**doc["derived_from"], "dataset_id": "gone_v1"}}
    _runstore.write_text(proj, "datasets/orph_v1.json", json.dumps(orph, indent=2) + "\n")
    before = calls()
    r = evh("run", "create", "--system", "a_v1", "--dataset", "orph_v1")
    check(
        "a dataset made from a parent that is not in the project fails closed, naming it, even for a named reader",
        r.returncode != 0
        and "not-allowed" in out(r)
        and "gone_v1" in out(r)
        and "evh dataset set orph_v1 --readers" in out(r)
        and calls() == before,
        out(r)[-300:],
    )
    r = evh("dataset", "set", "orph_v1", "--readers", "a_v1")
    check(
        "a person states who may read it after the parent went: dataset set --readers works",
        r.returncode == 0,
        out(r)[-300:],
    )
    r = evh("run", "create", "--system", "c_v1", "--dataset", "orph_v1")
    check(
        "... its own list is then the effective one: a stranger is refused by it, no call",
        refused(r, "c_v1", ds="orph_v1", names="a_v1") and calls() == before,
        out(r)[-300:],
    )
    r = evh("run", "create", "--system", "a_v1", "--dataset", "orph_v1")
    check(
        "... and a named system is no longer refused as not allowed (it goes on to the next check)",
        "not-allowed" not in out(r) and "may be read only" not in out(r),
        out(r)[-300:],
    )
    check(
        "... the display says so",
        _datasets.readers_line("orph_v1")
        == "read only by a_v1 (set on orph_v1; its parent gone_v1 is not in this project)",
        _datasets.readers_line("orph_v1"),
    )
    nul = {**record("tk_v1"), "dataset_id": "nul_v1", "readers": None}
    _runstore.write_text(proj, "datasets/nul_v1.json", json.dumps(nul, indent=2) + "\n")
    m = evh("dataset", "materialize", "nul_v1")
    before = calls()
    r = evh("run", "create", "--system", "a_v1", "--dataset", "nul_v1")
    check(
        'a record with `"readers": null` is a rule that cannot be read: refused, no call, even for a named system',
        r.returncode != 0 and "not-allowed" in out(r) and calls() == before,
        (out(m)[-200:], out(r)[-300:], calls(), before),
    )
    cyc_a = {**doc, "dataset_id": "cyc_a", "derived_from": {**doc["derived_from"], "dataset_id": "cyc_b"}}
    cyc_b = {**doc, "dataset_id": "cyc_b", "derived_from": {**doc["derived_from"], "dataset_id": "cyc_a"}}
    cyc_b["readers"] = ["a_v1"]
    for rec in (cyc_a, cyc_b):
        _runstore.write_text(proj, f"datasets/{rec['dataset_id']}.json", json.dumps(rec, indent=2) + "\n")
    got = _datasets.lineage_readers(record("cyc_a"))
    check("a lineage that loops ends, and keeps the readers it found", got[0] == ["a_v1"] and not got[2], got)

    # ── issue 79: readers cannot be opened by accident ───────────────────────────────────────────────────────────
    # (a) an unset shell variable is an empty value: it must not clear the list
    alone = {k: v for k, v in record("tk_v1").items() if k not in ("derived_from", "split", "extended_from")}
    _runstore.write_text(
        proj, "datasets/clr_v1.json", json.dumps({**alone, "dataset_id": "clr_v1"}, indent=2) + "\n"
    )
    empties = [evh("dataset", "set", "clr_v1", "--readers", x) for x in ("", " ", ",", " , ")]
    check(
        "`--readers ''` (an unset shell variable), a blank and a comma are refused bad-argument, saying how to clear; the "
        "record is as it was",
        all(
            e.returncode != 0
            and "bad-argument" in out(e)
            and "--readers open" in out(e)
            and "clears" in out(e)
            for e in empties
        )
        and record("clr_v1")["readers"] == READERS,
        [out(e)[-200:] for e in empties],
    )
    r = evh("dataset", "set", "clr_v1", "--readers", "none")
    check(
        "`--readers none` is refused bad-argument (it reads as 'no one', and would open the dataset to any system), "
        "naming `--readers open`; the record is as it was",
        r.returncode != 0
        and "bad-argument" in out(r)
        and "--readers open" in out(r)
        and record("clr_v1")["readers"] == READERS,
        out(r)[-300:],
    )
    r = evh("dataset", "set", "clr_v1", "--readers", "open")
    check(
        "`--readers open` clears them, and says what it did: any system may now read the dataset",
        r.returncode == 0
        and "readers" not in record("clr_v1")
        and "any system may now read it" in out(r)
        and "readers a_v1, b_* -> (any system)" not in out(r),
        out(r)[-300:],
    )

    # (b) a misspelt key leaves the set open: it is malformed, and refused, naming the key
    for bad_key in ("reader", "readres", "Readers", "reders", "readerss"):
        rec = {**alone, "dataset_id": "typo_v1"}
        rec[bad_key] = ["a_v1"]
        rec.pop("readers", None)
        _runstore.write_text(proj, "datasets/typo_v1.json", json.dumps(rec, indent=2) + "\n")
        evh("dataset", "materialize", "typo_v1")
        before = calls()
        for who in ("a_v1", "c_v1"):
            r = evh("run", "create", "--system", who, "--dataset", "typo_v1")
            check(
                f"a record with `{bad_key}:` for `readers:` is malformed and refused for {who}, naming the key; no call",
                r.returncode != 0
                and "not-allowed" in out(r)
                and f"`{bad_key}`" in out(r)
                and "readers" in out(r)
                and "no one may read" in out(r)
                and calls() == before,
                out(r)[-400:],
            )
    check(
        "... the display says so",
        "malformed" in _datasets.readers_line("typo_v1") and "no one" in _datasets.readers_line("typo_v1"),
        _datasets.readers_line("typo_v1"),
    )
    r = evh("arm", "smoke", "--system", "a_v1", "--dataset", "typo_v1")
    check(
        "... arm smoke is refused the same",
        "`readerss`" in out(r) and "no one may read" in out(r),
        out(r)[-300:],
    )
    check(
        "a key that is not near `readers` is no readers' typo: a record with `text` and `content` is still open",
        _datasets.readers_problem({"text": "hidden", "content": "text", "use": "selection"}) is None
        and _datasets.readers_of({"text": "hidden"}) is None,
    )
    both = {**alone, "readers": ["a_v1"], "reader": ["a_v1"]}
    check(
        "a record with both `readers` and a typo is malformed too: no one may read it",
        _datasets.readers_problem(both) is not None and not _datasets.may_read(both, "a_v1"),
        _datasets.readers_problem(both),
    )

    # (c) a malformed value says so, with what it is and what is expected, not "may be read only by ;"
    for bad in ("a_v1", 5, None, [None], ["a_v1", 3]):
        rec = {**alone, "dataset_id": "val_v1", "readers": bad}
        _runstore.write_text(proj, "datasets/val_v1.json", json.dumps(rec, indent=2) + "\n")
        evh("dataset", "materialize", "val_v1")
        before = calls()
        r = evh("run", "create", "--system", "a_v1", "--dataset", "val_v1")
        check(
            f"readers {json.dumps(bad)}: the refusal says the value is malformed, what it is, what is expected (a "
            "list of system or judge names) and that no one may read the dataset until it is fixed",
            r.returncode != 0
            and "not-allowed" in out(r)
            and "readers is malformed" in out(r)
            and json.dumps(bad) in out(r)
            and "a list of system or judge names" in out(r)
            and "no one may read val_v1 until it is fixed" in out(r)
            and "read only by ;" not in out(r)
            and calls() == before,
            out(r)[-500:],
        )
    _runstore.write_text(
        proj, "datasets/val_v1.json", json.dumps({**alone, "dataset_id": "val_v1", "readers": []}) + "\n"
    )
    evh("dataset", "materialize", "val_v1")
    r = evh("run", "create", "--system", "a_v1", "--dataset", "val_v1")
    check(
        "an empty list is a rule that admits no one, and says so (not 'read only by ;')",
        r.returncode != 0
        and "no one" in out(r)
        and "read only by ;" not in out(r)
        and "malformed" not in out(r),
        out(r)[-400:],
    )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
