#!/usr/bin/env python3
"""`evh run create --purpose repeat --of RUN` is refused, before any call, when it is not the same measurement (RFC-044 I).

    EVAL_STORE=files python tests/test_repeat_refused.py        (and EVAL_STORE=sqlite)

A repeat after an adapter edit used to run, spend, be read apart under `repeats`, and make `evh check` fail V8 (whose way
out loosened a check: `duplicate_ok`). Now it is refused (`mismatch`) before the warm-up and before any run is written,
naming what differs and how to run it as RUN was run; `--as-new-arm` runs it as an arm of its own, says so on the run, and
V8 counts it as a deliberate second arm. A repeat of the same measurement still joins; a harness-build-only difference
still joins (reported, never a reason to refuse).
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
proj = Path(tempfile.mkdtemp(prefix="evh-repeat-refused-"))
os.environ["EVAL_HOME"] = str(proj)
for k in ("EVAL_DATA_DIR", "EVAL_GOALS_DIR", "EVAL_MAX_COST_USD"):
    os.environ.pop(k, None)
import _cli  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _format, _store  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as R  # noqa: E402

KIT = HARNESS / "tutorial"
env = dict(os.environ, EVAL_BUILD_REF="test-repeat-refused", EVAL_MAX_RETRIES="0", EVH_ACTOR="person:test")
DS = "tickets_v1"
LOG = proj / "calls.log"

ADAPTER = """
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent


def warmup(params):
    with open(HERE / "calls.log", "a", encoding="utf-8") as f:
        f.write("warmup\\n")


def call_system(text, params):
    with open(HERE / "calls.log", "a", encoding="utf-8") as f:
        f.write("call\\n")
    return SimpleNamespace(output=text[: int(params.get("n", 40))], tokens_in=10, tokens_out=5, cost_usd=None,
                           latency_ms=None, extra={}, meta={})


def score(output, reference):
    return {"words": float(len(output.split()))}

PRIMARY_METRIC = "words"
"""
# A model hook that answers differently only once the warm-up has run, and a model that serves the calls: both switched
# by files the test writes, so the first run (made before the switch) and the repeat (after it) differ in nothing else.
HOOKED = (
    ADAPTER.replace("def warmup(params):\n", "def warmup(params):\n    global WARM\n    WARM = True\n")
    .replace("meta={}", 'meta={"response_model": "m2" if (HERE / "serve_switch").exists() else "m1"}')
    .replace(
        "HERE = Path(__file__).resolve().parent\n",
        "HERE = Path(__file__).resolve().parent\nWARM = False\n\n\n"
        "def fingerprint(params):\n"
        '    return {"id": "m2" if (WARM and (HERE / "hook_switch").exists()) else "m1"}\n',
    )
)
EDITED = ADAPTER.replace('"words": float(len(output.split()))', '"words": float(len(output))')


def evh(*args):
    _store.close()
    return _cli.run(proj, env, *args)


def out(r):
    return r.stdout + r.stderr


def calls():
    return len(LOG.read_text(encoding="utf-8").split()) if LOG.exists() else 0


def system(name, **params):
    body = "".join(f"  {k}: {json.dumps(v)}\n" for k, v in params.items())
    _runstore.write_text(
        proj, f"systems/{name}.yaml", f"system_id: {name}\nadapter: a.py\nparams:\n  provider: echo\n{body}"
    )


def all_runs():
    _store.close()
    return sorted(R.run_ids())


def repeat(of, *more):
    return evh(
        "run", "create", "--system", "fleet_v1", "--dataset", DS, "--purpose", "repeat", "--of", of, *more
    )


def v8():
    text = out(evh("check"))
    line = next((ln for ln in text.splitlines() if "V8" in ln), "")
    return line.strip().startswith("ok"), line


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
        (proj / "data" / "goals").mkdir()
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    (proj / "a.py").write_text(ADAPTER, encoding="utf-8")
    _runstore.write_text(proj, "validate.json", json.dumps({"committed": ["runs", "repeats"]}))
    _runstore.write_text(
        proj,
        "goals/tickets_summary.yaml",
        (KIT / "goals" / "tickets_summary.yaml").read_text(encoding="utf-8").replace("overlap_f1", "words"),
    )
    r = evh("dataset", "create", DS, "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", DS)
    check("setup: a materialized dataset", r.returncode == 0, out(r)[-300:])
    system("fleet_v1", n=30)
    r = evh("run", "create", "--system", "fleet_v1", "--dataset", DS)
    (x0,) = all_runs()
    check("setup: the run to repeat", r.returncode == 0 and calls() > 0, out(r)[-300:])

    # A: a repeat after an adapter edit is refused before any call, naming the difference and the way back
    (proj / "a.py").write_text(EDITED, encoding="utf-8")
    LOG.unlink()
    r = repeat(x0)
    text = " ".join(out(r).split())
    check(
        "A: a repeat after an adapter edit is refused (mismatch), and calls nothing (not the warm-up either)",
        r.returncode != 0 and "mismatch" in text and calls() == 0,
        (r.returncode, calls(), text[-500:]),
    )
    check(
        "A: no run was written: the refusal came before anything was",
        all_runs() == [x0],
        all_runs(),
    )
    check(
        "A: the refusal names what differs (the adapter's code hash) and how to run it as RUN was run, and --as-new-arm",
        "adapter code hash" in text and f"as {x0} was run" in text and "--as-new-arm" in text,
        text[-600:],
    )
    r = repeat(x0, "--dry-run")
    check(
        "A: a dry run refuses the same way (it would not run)",
        r.returncode != 0 and "mismatch" in out(r) and calls() == 0,
        out(r)[-400:],
    )

    # B: a changed setting is refused too, and named
    (proj / "a.py").write_text(ADAPTER, encoding="utf-8")
    system("fleet_v1", n=20)
    r = repeat(x0)
    text = " ".join(out(r).split())
    check(
        "B: a repeat with a changed setting is refused, naming it with its value then and now",
        r.returncode != 0 and "mismatch" in text and "30 then" in text and "20 now" in text and calls() == 0,
        text[-500:],
    )
    check("B: no run written", all_runs() == [x0], all_runs())

    # C: --as-new-arm without --purpose repeat is a bad argument
    r = evh("run", "create", "--system", "fleet_v1", "--dataset", DS, "--as-new-arm")
    check(
        "C: --as-new-arm without --purpose repeat is bad-argument, and calls nothing",
        r.returncode != 0 and "bad-argument" in out(r) and calls() == 0 and all_runs() == [x0],
        (r.returncode, out(r)[-300:]),
    )

    # D: --as-new-arm runs it, as an arm of its own, recorded on the run; V8 passes with no duplicate_ok
    (proj / "a.py").write_text(EDITED, encoding="utf-8")
    system("fleet_v1", n=30)
    r = repeat(x0, "--as-new-arm")
    after = [x for x in all_runs() if x != x0]
    check(
        "D: --as-new-arm runs a differing repeat, which says it is read under `repeats` as chosen",
        r.returncode == 0 and calls() > 0 and len(after) == 1 and "(--as-new-arm)" in out(r),
        (r.returncode, out(r)[-500:]),
    )
    rec = R.run(after[0]) if after else None
    check(
        "D: the run records the choice (`as_new_arm`), its purpose and `of`",
        rec is not None
        and rec.get("as_new_arm") is True
        and rec.get("purpose") == "repeat"
        and rec.get("of") == x0,
        rec and {k: rec.get(k) for k in ("as_new_arm", "purpose", "of")},
    )
    r = repeat(x0, "--as-new-arm")
    check("D: a second one, as its own arm too", r.returncode == 0, out(r)[-300:])
    ok, line = v8()
    check(
        "D: `evh check` passes V8 with two --as-new-arm runs beside the run and no duplicate_ok",
        ok and "duplicate_ok" not in (_runstore.read_text(proj, "validate.json") or ""),
        line,
    )
    board = out(evh("dataset", "leaderboard", DS))
    check(
        "D: the leaderboard does not warn of ambiguous runs for --as-new-arm runs, which V8 does not fail",
        "claim system_id" not in board,
        [ln for ln in board.splitlines() if "claim system_id" in ln],
    )
    check(
        "D: --help names --as-new-arm",
        "--as-new-arm" in evh("run", "create", "--help").stdout,
    )

    # E: the same measurement still joins the run's arm
    (proj / "a.py").write_text(ADAPTER, encoding="utf-8")
    before = len(all_runs())
    r = repeat(x0)
    check(
        "E: a repeat that is the same measurement runs, and joins RUN's arm",
        r.returncode == 0 and "joined" in out(r) and len(all_runs()) == before + 1,
        out(r)[-500:],
    )
    ok, line = v8()
    check("E: V8 passes with it", ok, line)

    # F: a difference in the harness build alone is tolerated (reported, not refused)
    system("harness_v1", n=30)
    r = evh("run", "create", "--system", "harness_v1", "--dataset", DS)
    base = next(x for x in all_runs() if x.startswith("harness_v1"))
    rec = R.run(base) or {}
    rec["fingerprint"]["instrument"]["harness"]["code_sha256"] = "0" * 64
    R.write_run(base, rec)
    _store.close()
    r = evh("run", "create", "--system", "harness_v1", "--dataset", DS, "--purpose", "repeat", "--of", base)
    check(
        "F: a repeat that differs only in the harness build joins, and names the difference",
        r.returncode == 0 and "joined" in out(r) and "harness build" in out(r),
        out(r)[-500:],
    )

    # G: a model hook that answers differently only after the warm-up is refused before the first item
    (proj / "b.py").write_text(HOOKED, encoding="utf-8")
    _runstore.write_text(
        proj,
        "systems/hook_v1.yaml",
        "system_id: hook_v1\nadapter: b.py\nparams:\n  provider: echo\n  n: 30\n",
    )
    r = evh("run", "create", "--system", "hook_v1", "--dataset", DS)
    base = next((x for x in all_runs() if x.startswith("hook_v1")), "")
    check("G: setup: a run of the hooked system", r.returncode == 0 and bool(base), out(r)[-300:])
    (proj / "hook_switch").write_text("on", encoding="utf-8")
    LOG.unlink()
    before = all_runs()
    r = evh("run", "create", "--system", "hook_v1", "--dataset", DS, "--purpose", "repeat", "--of", base)
    text = " ".join(out(r).split())
    said = LOG.read_text(encoding="utf-8").split() if LOG.exists() else []
    check(
        "G: a repeat whose hook answers differently only after the warm-up is refused (mismatch) before its first item call",
        r.returncode != 0 and "mismatch" in text and "call" not in said and all_runs() == before,
        (r.returncode, said, text[-400:]),
    )
    check(
        "G: the refusal names what differs and says only the warm-up was called",
        "m1 then" in text and "m2 now" in text and "Nothing was run but the warm-up" in text,
        text[-500:],
    )

    # H: a repeat served by another model, known only after its calls, is recorded as a deliberate second arm
    (proj / "hook_switch").unlink()
    (proj / "serve_switch").write_text("on", encoding="utf-8")
    r = evh("run", "create", "--system", "hook_v1", "--dataset", DS, "--purpose", "repeat", "--of", base)
    now = [x for x in all_runs() if x not in before]
    rec = R.run(now[0]) if now else None
    check(
        "H: a repeat served by another model runs (it could not be known before), and is recorded `as_new_arm` so V8 passes",
        r.returncode == 0 and rec is not None and rec.get("as_new_arm") is True and v8()[0],
        (r.returncode, rec and rec.get("as_new_arm"), out(r)[-300:], v8()[1]),
    )

    # I: the mark exempts only a repeat that names the run it repeats: a plain second run carrying it is still a duplicate
    system("dup_v1", n=30)
    evh("run", "create", "--system", "dup_v1", "--dataset", DS)
    r = evh("run", "create", "--system", "dup_v1", "--dataset", DS)
    dups = [x for x in all_runs() if x.startswith("dup_v1")]
    check("I: setup: two plain runs of one system", len(dups) == 2, (r.returncode, dups, out(r)[-300:]))
    ok, line = v8()
    check("I: V8 fails on the two plain runs", not ok, line)
    rec = R.run(dups[-1]) or {}
    R.write_run(dups[-1], {**rec, "as_new_arm": True})
    _store.close()
    ok, line = v8()
    check(
        "I: `as_new_arm` on a run that is not a repeat of another does not exempt it: V8 still fails",
        not ok,
        line,
    )
    board = out(evh("dataset", "leaderboard", DS))
    check(
        "I: the leaderboard warns of the two plain runs of dup_v1",
        "claim system_id 'dup_v1'" in board,
        board[-400:],
    )
    _runstore.write_text(
        proj,
        "validate.json",
        json.dumps({"committed": ["runs", "repeats"], "duplicate_ok": [[DS, "dup_v1"]]}),
    )
    _store.close()
    board = out(evh("dataset", "leaderboard", DS))
    ok, line = v8()
    check(
        "I: with the pair in duplicate_ok, V8 passes and the leaderboard no longer says `evh check` fails it",
        ok and "claim system_id 'dup_v1'" not in board,
        (line, [ln for ln in board.splitlines() if "claim system_id" in ln]),
    )
finally:
    _store.close()
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
