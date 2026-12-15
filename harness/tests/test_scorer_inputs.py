#!/usr/bin/env python3
"""A scorer that reads a data file is another scorer when the file changes (GitHub #57).

    python tests/test_scorer_inputs.py

A project's `score()` looked its numbers up in a file the harness never hashed: the file was rebuilt, the scorer kept
its identity, and `evh rescore` refused (would-overwrite) over rows that differed for a reason its message did not
name. In a throwaway project with the tutorial's six tickets: an adapter that declares `SCORER_INPUTS` has the files'
bytes in its scorer hash (a changed file is a new scorer and a rescore writes it; the record says which files the
score depended on); an adapter that declares nothing keeps the exact hash of its file, whatever the files it reads
do, and its would-overwrite names the undeclared read as a cause; a missing file, a path that leaves the project, an
absolute path and a declaration that is not a list are refused as `invalid-file`.
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
KIT = HARNESS / "tutorial"
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore
import _cli  # noqa: E402
import _runstore  # noqa: E402
from evaluation_harness import _format  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as _R  # noqa: E402

os.environ.setdefault("EVAL_STORE", "files")
proj = Path(tempfile.mkdtemp(prefix="evh-scorer-inputs-"))
env = dict(os.environ, EVAL_HOME=str(proj), EVAL_BUILD_REF="test-scorer-inputs")
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD"):
    env.pop(k, None)
os.environ["EVAL_HOME"] = str(proj)  # the library calls below read the same project the commands do


def evh(*args):
    return _cli.run(proj, env, *args, timeout=300)


def out(r):
    return r.stdout + r.stderr


BODY = """
import json

from evaluation_harness import _common
from evaluation_harness.adapter import Result

{declare}

def call_system(text, params):
    return Result(output=text[:80], cost_usd=0.0)


def score(output, reference):
    return {{"score": json.loads((_common.project_root() / "cache" / "value.json").read_text())["v"]}}
"""
ADAPTERS = {
    "declared": 'SCORER_INPUTS = ["cache/value.json"]\n',
    "undeclared": "",
    "two": 'SCORER_INPUTS = ["cache/value.json", "cache/other.json"]\n',
    "two_swapped": 'SCORER_INPUTS = ["cache/other.json", "cache/value.json"]\n',
    "missing": 'SCORER_INPUTS = ["cache/gone.json"]\n',
    "escapes": 'SCORER_INPUTS = ["../outside.json"]\n',
    "absolute": 'SCORER_INPUTS = ["/etc/hostname"]\n',
    "bare_string": 'SCORER_INPUTS = "cache/value.json"\n',
}


def write_cache(v):
    (proj / "cache").mkdir(exist_ok=True)
    (proj / "cache" / "value.json").write_text(json.dumps({"v": v}), encoding="utf-8")


def first_score(rid):
    with _runstore._InProject(proj):
        first = _R.first_score(rid)
        return (_R.record(first) if first else None) or {}


def scores_of(rid):
    with _runstore._InProject(proj):
        return sorted(sd.name for sd in _R.scores_of(rid))


def rescored(rid):
    """The re-score records of a run, newest scorer last."""
    with _runstore._InProject(proj):
        recs = [_R.record(sd) or {} for sd in _R.scores_of(rid)]
    return [m for m in recs if (m.get("derived") or {}).get("kind") == "rescore"]


def adapter_part(m):
    return ((m.get("fingerprint") or {}).get("instrument") or {}).get("adapter") or {}


def file_sha(name):
    from evaluation_harness._codeid import file_sha256  # noqa: PLC0415

    return file_sha256(proj / f"{name}.py")


try:
    _runstore.write_text(proj, _format.NAME, f"format: {_format.FORMAT}\n")
    if not _runstore.sqlite():
        (proj / "data" / "systems").mkdir(parents=True)
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    r = evh("dataset-create", "--dataset-id", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset-materialize", "--dataset-id", "tickets_v1")
    r = r if r.returncode else evh(
        "label-import", "--sheet", str(KIT / "gold"), "--dataset-id", "tickets_v1", "--set", "g", "--by", "owner",
    )  # fmt: skip
    r = r if r.returncode else evh(
        "reference-promote", "--dataset-id", "tickets_v1", "--labels", "g", "--tier", "gold",
        "--reason", "The kit's hand-written summaries decide.", "--by", "owner",
    )  # fmt: skip
    check("setup: the tutorial dataset and its gold", r.returncode == 0, out(r)[-300:])
    write_cache(0.25)
    (proj / "cache" / "other.json").write_text("{}", encoding="utf-8")
    for name, declare in ADAPTERS.items():
        (proj / f"{name}.py").write_text(BODY.format(declare=declare), encoding="utf-8")
        _runstore.write_text(
            proj, f"systems/{name}_v1.yaml", f"system_id: {name}_v1\nadapter: {name}.py\nparams: {{}}\n"
        )

    # --- the adapter declares the file: its bytes are part of the scorer ---
    r = evh("run", "--system", "declared_v1", "--dataset", "tickets_v1", "--run-id", "D1")
    m = first_score("D1")
    inputs = adapter_part(m).get("inputs")
    value_sha = hashlib.sha256((proj / "cache" / "value.json").read_bytes()).hexdigest()
    check(
        "declared: the run records the file the scorer read, with its hash, beside the scorer's hash",
        r.returncode == 0 and inputs == {"cache/value.json": value_sha} and adapter_part(m).get("sha256"),
        out(r)[-300:] + json.dumps(adapter_part(m)),
    )
    check(
        "declared: the scorer's hash is not the adapter file's alone",
        adapter_part(m).get("sha256") != file_sha("declared"),
        adapter_part(m),
    )
    r = evh("rescore", "--dataset-id", "tickets_v1", "--match", "declared_v1")
    check(
        "declared: a rescore with the file as it was finds the score already there",
        r.returncode == 0 and "already scored" in out(r) and len(scores_of("D1")) == 1,
        out(r)[-400:],
    )
    write_cache(0.75)
    r = evh("rescore", "--dataset-id", "tickets_v1", "--match", "declared_v1")
    new = rescored("D1")
    check(
        "declared (the reported case): the file changed, so the scorer is another and the rescore writes its own score "
        "instead of refusing",
        r.returncode == 0 and "would-overwrite" not in out(r) and len(scores_of("D1")) == 2 and len(new) == 1,
        out(r)[-500:],
    )
    with_ = (new[0].get("derived") or {}).get("with") or {} if new else {}
    check(
        "declared: the re-score names the new file in its record, in `derived.with` and in the fingerprint, and its "
        "scorer differs from the run's",
        new
        and with_.get("inputs", {}).get("cache/value.json") != value_sha
        and adapter_part(new[0]).get("inputs") == with_.get("inputs")
        and with_.get("sha256") != adapter_part(m).get("sha256"),
        json.dumps(with_),
    )
    r = evh("validate")
    check(
        "declared: `evh validate` takes a record with `inputs`",
        r.returncode == 0 and "VALIDATION PASSED" in out(r) and "Traceback" not in out(r),
        out(r)[-500:],
    )

    # --- two files: each recorded, in path order whichever order the adapter lists them ---
    from evaluation_harness import _adapter

    a, b = (_adapter.scorer_inputs(proj / f"{n}.py") for n in ("two", "two_swapped"))
    check(
        "two files: each is recorded, in path order, whichever order they are declared in",
        a == b and list(a) == ["cache/other.json", "cache/value.json"],
        (a, b),
    )

    # --- nothing declared: the hash is the adapter file's, exactly as before ---
    write_cache(0.25)
    r = evh("run", "--system", "undeclared_v1", "--dataset", "tickets_v1", "--run-id", "U1")
    m = first_score("U1")
    check(
        "undeclared: the scorer's hash is exactly the adapter file's own hash, and nothing new is recorded",
        r.returncode == 0
        and adapter_part(m).get("sha256") == file_sha("undeclared")
        and set(adapter_part(m)) == {"id", "sha256"},
        out(r)[-300:] + json.dumps(adapter_part(m)),
    )
    before = _adapter.scorer_identity(proj / "undeclared.py")
    write_cache(0.5)
    after = _adapter.scorer_identity(proj / "undeclared.py")
    check(
        "undeclared: the file it reads moving does not move its identity (the harness cannot see the read), and "
        "scorer_identity is the file hash alone",
        before == after == (file_sha("undeclared"), {}),
        (before, after),
    )
    r = evh("rescore", "--dataset-id", "tickets_v1", "--match", "undeclared_v1")
    text = out(r)
    check(
        "undeclared: the rows differ under the same scorer, the rescore refuses, and its message names a file the "
        "adapter does not declare among the causes",
        r.returncode != 0
        and "would-overwrite" in text
        and "SCORER_INPUTS" in text
        and "references or outputs changed" in text,
        text[-600:],
    )
    check(
        "undeclared: that refusal writes nothing",
        len(scores_of("U1")) == 1,
        scores_of("U1"),
    )

    # --- what cannot be hashed is refused, with the harness's own refusal ---
    for name, why in (
        ("missing", "not a file"),
        ("escapes", "leaves the project"),
        ("absolute", "not a path relative"),
        ("bare_string", "must be a list"),
    ):
        r = evh("run", "--system", f"{name}_v1", "--dataset", "tickets_v1", "--run-id", f"X_{name}")
        check(
            f"{name}: refused as invalid-file, saying why, with no traceback",
            r.returncode != 0
            and "ERROR (invalid-file)" in out(r)
            and why in out(r)
            and "Traceback" not in out(r),
            out(r)[-500:],
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)
sys.exit(summary())
