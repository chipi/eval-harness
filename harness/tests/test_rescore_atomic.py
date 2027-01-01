#!/usr/bin/env python3
"""`evh run rescore` computes every run's rows before it writes any (RFC-044 J).

    EVAL_STORE=files python tests/test_rescore_atomic.py        (and EVAL_STORE=sqlite)

It wrote run by run in id order and stopped at the first run that already held a score under the same key with other rows
(`would-overwrite`): the runs sorted before it were written, the rest were not, and what a re-score had changed depended
on the names of the runs. Now, if any run would refuse, nothing is written and every refused run is listed with its cause;
`--skip-refused` writes the others and lists what it skipped (exit code 5, EXIT_PARTLY: some of several runs were not
done, the others are kept). A re-score with no refusal writes everything, as before.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
proj = Path(tempfile.mkdtemp(prefix="evh-rescore-atomic-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD"):
    os.environ.pop(k, None)
import _cli  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _format, _store  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as R  # noqa: E402

KIT = HARNESS / "tutorial"
env = dict(os.environ, EVAL_BUILD_REF="test-rescore-atomic", EVAL_MAX_RETRIES="0", EVH_ACTOR="person:test")
DS = "tickets_v1"
PARTLY = 5

ADAPTER = """
from types import SimpleNamespace

def call_system(text, params):
    return SimpleNamespace(output=text[: int(params.get("n", 40))], tokens_in=10, tokens_out=5, cost_usd=None,
                           latency_ms=None, extra={}, meta={})

def score(output, reference):
    return {"words": float(len(output.split())) + %d}

PRIMARY_METRIC = "words"
"""


def evh(*args):
    _store.close()
    return _cli.run(proj, env, *args)


def out(r):
    return r.stdout + r.stderr


def typed(r):
    """The `result` of a --json answer ({} when there is none)."""
    try:
        return json.loads(r.stdout).get("result") or {}
    except ValueError:
        return {}


def system(name, adapter):
    _runstore.write_text(
        proj,
        f"systems/{name}.yaml",
        f"system_id: {name}\nadapter: {adapter}\nparams:\n  provider: echo\n  n: 30\n",
    )


def run_of(sid):
    _store.close()
    (rid,) = [x for x in R.run_ids() if x.startswith(sid + "_2")]
    return rid


def rescores(rid):
    """The run's scores that are not the one it made itself."""
    _store.close()
    return [sd for sd in R.scores_of(rid) if not R.meta(sd).get("first")]


def rows_of(sd):
    _store.close()
    return _runstore.rows(sd)


def scenario(tag, names, adapter_k):
    """Runs of `names` (systems `<tag><name>_v1`) made under one adapter, then the adapter changed (a new scorer): a
    re-score would write a score for each. Gives the run ids by name."""
    adapter = f"{tag}.py"
    (proj / adapter).write_text(ADAPTER % adapter_k, encoding="utf-8")
    ids = {}
    for n in names:
        system(f"{tag}{n}_v1", adapter)
        r = evh("run", "create", "--system", f"{tag}{n}_v1", "--dataset", DS)
        check(f"setup {tag}{n}: a run", r.returncode == 0, out(r)[-300:])
        ids[n] = run_of(f"{tag}{n}_v1")
    (proj / adapter).write_text(ADAPTER % (adapter_k + 1), encoding="utf-8")
    return ids


def make_held(tag, name, rid):
    """A re-score the run already holds, whose rows are then not what a re-score would give: it would refuse."""
    r = evh("run", "rescore", "--dataset", DS, "--match", f"{tag}{name}_v1")
    (sd,) = rescores(rid) or [None]
    check(f"setup {tag}{name}: its re-score is written", r.returncode == 0 and sd is not None, out(r)[-300:])
    rows = rows_of(sd)
    rows[0]["tampered"] = 1
    _store.close()
    _runstore.put_rows(sd, rows)
    return sd, rows_of(sd)


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
        (proj / "data" / "goals").mkdir()
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    _runstore.write_text(proj, "validate.json", json.dumps({"committed": ["runs", "repeats"]}))
    _runstore.write_text(
        proj,
        "goals/tickets_summary.yaml",
        (KIT / "goals" / "tickets_summary.yaml").read_text(encoding="utf-8").replace("overlap_f1", "words"),
    )
    r = evh("dataset", "create", DS, "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", DS)
    check("setup: a materialized dataset", r.returncode == 0, out(r)[-300:])

    # A, B: two runs, one would refuse; the refusing run sorts first (A) or last (B). Nothing is written for either.
    for tag, refuser, other, bump in (("sca", "a", "z", 10), ("scb", "z", "a", 20)):
        ids = scenario(tag, ("a", "z"), bump)
        held, held_rows = make_held(tag, refuser, ids[refuser])
        r = evh("run", "rescore", "--dataset", DS, "--match", tag)
        text = " ".join(out(r).split())
        check(
            f"{tag}: one run would refuse (it sorts {'first' if refuser == 'a' else 'last'}): the re-score refuses "
            "as would-overwrite and names that run",
            r.returncode == 1 and "would-overwrite" in text and ids[refuser] in text,
            (r.returncode, text[-500:]),
        )
        check(
            f"{tag}: the refusal names the first differing row and key, and the two values",
            "first difference: item " + held_rows[0]["item_id"] in text
            and ", tampered: held 1, now (absent)" in text,
            text[-600:],
        )
        check(
            f"{tag}: nothing is written: the other run holds no re-score, the refusing run's held rows are as they were",
            rescores(ids[other]) == [] and rows_of(held) == held_rows and len(rescores(ids[refuser])) == 1,
            (rescores(ids[other]), len(rescores(ids[refuser]))),
        )
        check(
            f"{tag}: the refusal says how to go on without the refused runs (--skip-refused)",
            "--skip-refused" in text,
            text[-400:],
        )
        r = evh("run", "rescore", "--dataset", DS, "--match", tag, "--skip-refused")
        text = " ".join(out(r).split())
        check(
            f"{tag}: --skip-refused writes the other run, leaves the refused one, lists it as skipped, and exits "
            f"{PARTLY} (some not done, the others kept)",
            r.returncode == PARTLY
            and len(rescores(ids[other])) == 1
            and rows_of(held) == held_rows
            and "skipped" in text
            and ids[refuser] in text.split("skipped", 1)[1],
            (r.returncode, text[-600:]),
        )
        res = typed(evh("run", "rescore", "--dataset", DS, "--match", tag, "--skip-refused", "--json"))
        check(
            f"{tag}: the typed answer lists the skipped run and its cause",
            [x.get("run_id") for x in res.get("skipped") or []] == [ids[refuser]]
            and all(x.get("key") and x.get("cause") for x in res.get("skipped") or []),
            res.get("skipped"),
        )

    # C: two runs would refuse, one would not: both are listed in the one refusal, the third is not written
    ids = scenario("scc", ("a", "m", "z"), 30)
    held_a, rows_a = make_held("scc", "a", ids["a"])
    held_z, rows_z = make_held("scc", "z", ids["z"])
    r = evh("run", "rescore", "--dataset", DS, "--match", "scc")
    text = " ".join(out(r).split())
    check(
        "scc: two refused runs (first and last) are both named in one would-overwrite refusal",
        r.returncode == 1 and "would-overwrite" in text and ids["a"] in text and ids["z"] in text,
        (r.returncode, text[-700:]),
    )
    check(
        "scc: nothing written: the run between them holds no re-score",
        rescores(ids["m"]) == [] and rows_of(held_a) == rows_a and rows_of(held_z) == rows_z,
        rescores(ids["m"]),
    )

    # D: no refusal: every run is written, as before
    ids = scenario("scd", ("a", "z"), 40)
    r = evh("run", "rescore", "--dataset", DS, "--match", "scd")
    check(
        "scd: with nothing to refuse every run is written, exit 0",
        r.returncode == 0 and all(len(rescores(ids[n])) == 1 for n in ids),
        (r.returncode, out(r)[-400:]),
    )
    r = evh("run", "rescore", "--dataset", DS, "--match", "scd")
    check(
        "scd: again, the scores are found already there, not written again, exit 0",
        r.returncode == 0 and "already scored" in out(r) and all(len(rescores(ids[n])) == 1 for n in ids),
        (r.returncode, out(r)[-400:]),
    )

    # E: --skip-refused with nothing refused is a plain re-score
    ids = scenario("sce", ("a", "z"), 50)
    r = evh("run", "rescore", "--dataset", DS, "--match", "sce", "--skip-refused")
    check(
        "sce: --skip-refused with no refusal writes everything and exits 0",
        r.returncode == 0 and all(len(rescores(ids[n])) == 1 for n in ids),
        (r.returncode, out(r)[-300:]),
    )
    # F: the same through a goal's round (--goal --round): refused, nothing written and the round records no scoring;
    # --skip-refused writes the other arm and the round records the runs it did write
    adapter = "scf.py"
    (proj / adapter).write_text(ADAPTER % 60, encoding="utf-8")
    r = evh("round", "open", "tickets_summary", "--dataset", DS)
    check("scf setup: a round", r.returncode == 0, out(r)[-300:])
    rn = ("--goal", "tickets_summary", "--round", "r1")
    ids = {}
    for n in ("a", "z"):
        system(f"scf{n}_v1", adapter)
        r = evh("run", "create", "--system", f"scf{n}_v1", "--dataset", DS, *rn)
        check(f"scf setup {n}: a run in the round", r.returncode == 0, out(r)[-300:])
        ids[n] = run_of(f"scf{n}_v1")
    (proj / adapter).write_text(ADAPTER % 61, encoding="utf-8")
    held, held_rows = make_held("scf", "z", ids["z"])
    why = "the scorer counts one word more"
    r = evh("run", "rescore", *rn, "--reason", why)
    doc = yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r1.yaml")) or {}
    check(
        "scf: a round's re-score with a run that would refuse is refused as a whole: nothing written, no scoring recorded",
        r.returncode == 1
        and "would-overwrite" in out(r)
        and ids["z"] in out(r)
        and rescores(ids["a"]) == []
        and rows_of(held) == held_rows
        and not doc.get("scoring"),
        (r.returncode, out(r)[-400:], doc.get("scoring")),
    )
    r = evh("run", "rescore", *rn, "--reason", why, "--skip-refused")
    doc = yaml.safe_load(_runstore.read_text(proj, "rounds/tickets_summary/r1.yaml")) or {}
    check(
        "scf: with --skip-refused the round's other run is written, the refused one is listed, the round records one run",
        r.returncode == PARTLY
        and len(rescores(ids["a"])) == 1
        and rows_of(held) == held_rows
        and ids["z"] in out(r).split("skipped", 1)[-1]
        and [x.get("runs") for x in doc.get("scoring") or []] == [1],
        (r.returncode, out(r)[-500:], doc.get("scoring")),
    )
    # G: an arm re-scored unchanged is "nothing to change", not would-overwrite: what the customer of issue 79 met with
    # three passes of one arm (`--repeat 3`), made under the adapter a re-score loads again. Each adapter reports its
    # cost and its bill (`_meta.usage.cost`) another way; the re-score reads the bill again (a re-cost).
    G_COMMON = """
from types import SimpleNamespace

def call_system(text, params, item):
    return SimpleNamespace(output=text[:30] + item.item_id[:2], tokens_in=10, tokens_out=5, %s,
                           latency_ms=None, extra=%s, meta=%s)

def score(output, reference, source):
    return {"words": float(len(output.split())), "src": float(len(source))}

PRIMARY_METRIC = "words"
"""
    for tag, cost, extra, meta, what in (
        ("sg1", "cost_usd=0.05", "{}", '{"usage": {"cost": 0.05}}', "the cost is the bill"),
        ("sg2", "cost_usd=0.1", "{}", '{"usage": {"cost": 0.045870123456789}}', "the cost is not the bill"),
        ("sg3", "cost_usd=None", "{}", '{"usage": {"cost": 0.05}}', "no cost, a bill"),
        ("sg4", "cost_usd=0.05", '{"words": 7.0}', '{"usage": {"cost": 0.05}}', "an extra named as a score"),
    ):
        (proj / f"{tag}.py").write_text(G_COMMON % (cost, extra, meta), encoding="utf-8")
        system(f"{tag}_v1", f"{tag}.py")
        r = evh("run", "create", "--system", f"{tag}_v1", "--dataset", DS, "--repeat", "3")
        check(f"{tag} setup: three passes", r.returncode == 0, out(r)[-300:])
        r = evh("run", "rescore", "--dataset", DS, "--match", f"{tag}_v1")
        text = " ".join(out(r).split())
        check(
            f"{tag}: {what}: the three passes re-scored unchanged are 'already scored', nothing to change, exit 0",
            r.returncode == 0 and text.count("already scored") == 3 and "would-overwrite" not in text,
            (r.returncode, text[-500:]),
        )
    check(
        "--help names --skip-refused",
        "--skip-refused" in evh("run", "rescore", "--help").stdout,
    )
finally:
    _store.close()
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
