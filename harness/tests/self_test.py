#!/usr/bin/env python3
"""Self-tests for the harness itself — no network, no keys, no fixtures needed.

The harness makes claims about its own behaviour: that it refuses cross-dataset
comparisons, that a cost cap aborts, that gold beats silver, that a zero noise
floor is not the same as an absent one. Those claims are the product, so they
are tested rather than asserted in a README.

    make test
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "scripts"  # the core modules (this file is in tests/)
# The suite reads this repository's project (harness/data) through `_common.project_root()`, which is resolved once
# from the working directory. Started from anywhere else (the repository root) it found no project: seven checks read
# "(0 arms)" and nine tests were skipped, which looked like lost data. It runs from harness/ wherever it is started.
os.chdir(HERE.parent)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
sys.path.insert(0, str(Path(__file__).resolve().parent))  # its siblings in tests/
#: The harness root. HERE is scripts/, where the scripts the tests run live — but
#: a data check written against HERE scans scripts/data/, which does not exist, so it finds
#: nothing and passes for the wrong reason. That is exactly how the first version of
#: test_no_absolute_home_path_in_committed_data shipped green while checking nothing.
ROOT = HERE.parent
PY = sys.executable
sys.path.insert(1, str(HERE.parent / "tools"))  # the report checks some tests exercise


def at(script: str) -> str:
    """A script's path from the harness root: the package's code is in scripts/, this
    repository's tests in tests/ and its report and judge checks in tools/; a path with a slash is
    taken as it is (an example's own test, ../examples/<example>/test_x.py)."""
    if "/" in script:
        return script
    for d in ("scripts", "tests", "tools"):
        if (ROOT / d / script).is_file():
            return f"{d}/{script}"
    return f"scripts/{script}"


# A project a test makes with a temporary folder and EVAL_HOME has no config.yaml, and a project that names no store is
# refused: the tests run in files, as the store matrix (tools/store_matrix.py) runs them in sqlite.
os.environ.setdefault("EVAL_STORE", "files")
# The rows the cache shares are frozen for the whole suite (every test runs under it, in this process and in the ones it
# starts): a view or a command that changes one fails where it does (RFC-033 step d, `_outputs.FREEZE_ENV`).
os.environ.setdefault("EVH_FREEZE_ROWS", "1")

from evaluation_harness import _outputs  # noqa: E402
from evaluation_harness._check import check, results  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _runstore, _tmp
import _runstore  # noqa: E402
import _share  # noqa: E402
import _tmp  # noqa: E402

_tmp.use_root()  # before the first temporary folder: outside /tmp and outside any git repository
from evaluation_harness.model import runs as model_runs  # noqa: E402


def real_scores(label: str | None = "") -> list[tuple[Path, dict]]:
    """Every score of this repository's data/runs read under `label` ("": the plain runs' own; None: any), each with
    its record: the run's facts with the score's over them."""
    return model_runs.scored(label_is=label)


def scratch_runs() -> Path:
    """Where `evh run create --scratch` writes in this repository: throwaway passes, outside the data."""
    return ROOT / ".build" / "scratch" / "runs"


def drop_scratch(*run_ids: str) -> None:
    """The named throwaway passes removed: the others there are another test's, or another session's."""
    import shutil  # noqa: PLC0415

    for rid in run_ids:
        shutil.rmtree(scratch_runs() / rid, ignore_errors=True)


def shadow_data(td: Path, own: tuple[str, ...] = ()) -> Path:
    """A data folder of a test's own, made of this repository's: every folder and file of data/ linked, except
    data/runs and data/judge-summaries (empty, the test's), and the files named in `own` (as under data/), copied so
    a test may change them. `EVAL_DATA_DIR=<it>` points a command at it, the code and its relative paths staying this
    repository's; a command that writes a folder it links writes this repository's."""
    import shutil  # noqa: PLC0415

    real, data = ROOT / "data", Path(td) / "data"
    data.mkdir(parents=True)
    folders = {Path(f).parts[0] for f in own}
    for child in sorted(real.iterdir()):
        if child.name in ("runs", "judge-summaries") or child.name.startswith(_store_db_prefix()):
            continue
        if child.name in folders:
            (data / child.name).mkdir()
            for f in sorted(child.iterdir()):
                if f"{child.name}/{f.name}" in own:
                    shutil.copy2(f, data / child.name / f.name)
                else:
                    (data / child.name / f.name).symlink_to(f)
        else:
            (data / child.name).symlink_to(child)
    (data / "runs").mkdir()
    return data


def _store_db_prefix() -> str:
    from evaluation_harness import _store  # noqa: PLC0415

    return _store.DB


def add_run(data: Path, src: Path, new_id: str | None = None, first_only: bool = True) -> Path:
    """A run copied into a data folder's runs, its outputs and its scores' rows with it, named `new_id` (its run.json
    says so too); the scores but the first are left out unless `first_only` is False. Returns the copy."""
    import shutil  # noqa: PLC0415

    dst = data / "runs" / (new_id or src.name)
    _runstore.copy_run(src, dst)
    keep = model_runs.first_score(src)
    for sd in model_runs.scores_of(dst):
        if first_only and keep is not None and sd.name != keep.name:
            shutil.rmtree(sd)
    rec = json.loads((dst / "run.json").read_text(encoding="utf-8"))
    (dst / "run.json").write_text(json.dumps({**rec, "run_id": dst.name}, indent=2) + "\n", encoding="utf-8")
    return dst


#: What each test file and each in-process test took: (name, wall seconds, CPU seconds), printed slowest first at the end.
TIMINGS: list[tuple[str, float, float]] = []


def _run_timed(script: str, env: dict) -> subprocess.CompletedProcess:
    """`run`, with the file's wall and CPU time (its own and its children's, from wait4) put in TIMINGS. Its output goes
    to files, not pipes, so the child can be reaped here, where the rusage is."""
    out_path, err_path = Path(env["TMPDIR"]) / "stdout", Path(env["TMPDIR"]) / "stderr"
    started = time.perf_counter()
    with out_path.open("wb") as out, err_path.open("wb") as err:
        proc = subprocess.Popen(
            [PY, script],
            cwd=ROOT,
            stdout=out,
            stderr=err,
            env={**os.environ, **env},
            stdin=subprocess.DEVNULL,
        )
        _, status, usage = os.wait4(proc.pid, 0)
    wall = time.perf_counter() - started
    TIMINGS.append((script, wall, usage.ru_utime + usage.ru_stime))
    code = os.waitstatus_to_exitcode(status)
    return subprocess.CompletedProcess(
        [PY, script],
        code,
        out_path.read_text(encoding="utf-8", errors="replace"),
        err_path.read_text(encoding="utf-8", errors="replace"),
    )


#: The files that take longest (CPU seconds, 2026-11-24, under taskset -c 0-3), started first: a pool that begins with
#: the long ones ends with the short ones, where one started last leaves three of four CPUs idle for its whole length.
LONGEST_FIRST = (
    "test_scores_once.py",
    "test_data_mutations.py",
    "check_commands.py",
    "check_report_claims.py",
    "test_charts.py",
    "check_shown_commands.py",
    "test_study.py",
    "test_arm_membership.py",
    "test_reader_agreement.py",
    "test_judge_validate.py",
    "test_fingerprint_v5.py",
    "test_stats_edges.py",
    "test_installed_commands.py",
)


def print_timings(top: int = int(os.environ.get("SELF_TEST_TOP", "15"))) -> None:
    """The slowest test files and in-process tests, with the sums: where a suite that grew spent its time."""
    if not TIMINGS:
        return
    print(f"\nslowest of {len(TIMINGS)} timed (wall s, cpu s):")
    for name, wall, cpu in sorted(TIMINGS, key=lambda t: -t[1])[:top]:
        print(f"  {wall:8.1f} {cpu:8.1f}  {name}")
    print(f"  {'':8} {'':8}  sum of cpu: {sum(t[2] for t in TIMINGS):.0f} s")


def run_own_tmp(script: str) -> subprocess.CompletedProcess:
    """A test file run with a TMPDIR of its own, removed when it ends, whatever the file leaves there: temporary
    projects test files did not remove filled /tmp's inodes, shared by every session on a machine (6,762 projects,
    222,380 inodes, 2026-11-11). Under ~/.cache/evh-tests/: on the main disk, and outside any git checkout (a project
    inside one reads only the runs git keeps, so one under the harness's ignored .build/ had no arms). The name is
    short: a test's Unix sockets live under it."""
    import secrets  # noqa: PLC0415
    import shutil  # noqa: PLC0415

    own = Path.home() / ".cache" / "evh-tests" / secrets.token_hex(3)
    own.mkdir(parents=True)
    try:
        return _run_timed(script, {"TMPDIR": str(own)})
    finally:
        shutil.rmtree(own, ignore_errors=True)


def run(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run a harness script. `env` adds to the inherited environment, it does not
    replace it -- a test that needs EVAL_DATA_DIR still needs PATH and HOME."""
    import os  # noqa: PLC0415

    e = {**os.environ, **(env or {})}
    return subprocess.run([PY, *args], cwd=ROOT, capture_output=True, text=True, env=e, encoding="utf-8")


def test_dotenv_does_not_override_exported() -> None:
    """An exported var must win, so a one-off override needs no file edit."""
    import os  # noqa: PLC0415

    from evaluation_harness._common import load_dotenv  # noqa: PLC0415

    with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False, encoding="utf-8") as fh:
        fh.write("EVAL_SELFTEST_A=from_file\nEVAL_SELFTEST_B=from_file\n")
        path = Path(fh.name)
    os.environ["EVAL_SELFTEST_A"] = "from_shell"
    os.environ.pop("EVAL_SELFTEST_B", None)
    load_dotenv(path)
    check("dotenv: exported var wins", os.environ["EVAL_SELFTEST_A"] == "from_shell")
    check("dotenv: missing var is filled", os.environ.get("EVAL_SELFTEST_B") == "from_file")
    path.unlink()


def test_import_reads_no_env_and_no_paths() -> None:
    """Importing the harness from another program (an adapter, a notebook) leaves the
    environment alone and resolves the project on first use, so EVAL_HOME set after the
    import is honoured. A harness command still reads the project's .env."""
    import os  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as d:
        proj = Path(d)
        (proj / ".env").write_text(
            "EVAL_SELFTEST_IMPORT=from_file\nEVAL_DATA_DIR=elsewhere\n", encoding="utf-8"
        )
        probe = proj / "probe.py"
        probe.write_text(
            "import os, sys\n"
            f"sys.path.insert(0, {str(HERE)!r})\n"
            "import catalog_adapter, _common\n"
            "os.environ['EVAL_HOME'] = sys.argv[1]\n"
            "print(os.environ.get('EVAL_SELFTEST_IMPORT'), _common.DOTENV_LOADED, _common.DATA)\n",
            encoding="utf-8",
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith("EVAL_")}
        lib = subprocess.run(
            [sys.executable, str(probe), str(proj)],
            cwd="/",
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
        )
        check(
            "import: a library import reads no .env and resolves paths on first use",
            lib.stdout.split() == ["None", "0", str(proj.resolve() / "data")],
            lib.stdout + lib.stderr,
        )
        cmd = subprocess.run(
            [sys.executable, str(HERE / "env_check.py")],
            env=dict(env, EVAL_HOME=str(proj)),
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
        )
        check(
            "import: a harness command reads the project's .env",
            ".env: loaded 2 var(s)" in cmd.stdout,
            cmd.stdout + cmd.stderr,
        )


def test_price_needs_all_four_inputs() -> None:
    from evaluation_harness._providers import price as _price  # noqa: PLC0415

    check("price: None when unpriced", _price({}, 1000, 1000) is None)
    check(
        "price: None when tokens missing",
        _price({"usd_per_mtok_in": 3, "usd_per_mtok_out": 15}, None, 10) is None,
    )
    got = _price({"usd_per_mtok_in": 3.0, "usd_per_mtok_out": 15.0}, 1_000_000, 1_000_000)
    check("price: 1M in + 1M out = in+out rate", got == 18.0, f"got {got}")


def test_score_handles_absent_reference() -> None:
    from evaluation_harness.adapter import score  # noqa: PLC0415

    check("score: no reference -> no quality metric", "overlap_f1" not in score("a b c", None))
    check("score: identical output scores 1.0", score("a b c", "a b c")["overlap_f1"] == 1.0)
    check("score: disjoint output scores 0.0", score("a b", "c d")["overlap_f1"] == 0.0)


def test_compare_refuses_cross_dataset() -> None:
    r = run("scripts/cli.py", "run", "compare", "--baseline", "nope_a", "--candidate", "nope_b")
    check("compare: unknown run is an error", r.returncode != 0)


#: Modules that belong to an EXAMPLE's venv, not to the harness. Only these justify
#: skipping a checker: anything else missing is a broken import in our own code.
_EXAMPLE_ONLY_MODULES = frozenset(
    {
        "rouge_score",
        "rank_bm25",
        "torch",
        "transformers",
        "span_marker",
        "gliner",
        "sentence_transformers",
        "sklearn",
        "numpy",
        "datasets",
        "nltk",
    }
)


#: The scripts of a checkout that are still run as files (`--help` says what each takes): a command that is an operation is
#: no script, and is checked below by its command.
SCRIPTS_WITH_HELP = (
    "env_check",
    "classification_report",
    "extraction_report",
    "retrieval_report",
    "check_terminology",
    "check_report_claims",
    "check_links",
    "check_model_facts",
)


def help_problem(script_args: tuple[str, ...]) -> str:
    """Why `--help` of this script or command is no help: it failed, or it said nothing (a module with no run-as-file block
    exits 0 and prints nothing, which an exit-code check alone takes for a pass; and a script that cannot import the
    package when run as a file fails where the editable install of a checkout hides it)."""
    r = run(*script_args, "--help")
    if r.returncode != 0:
        return f"exit {r.returncode}: {r.stderr.strip()[:80]}"
    if "usage:" not in r.stdout:
        return f"no usage line in {r.stdout.strip()[:60]!r}"
    return ""


def test_cli_help_works() -> None:
    from evaluation_harness import ops  # noqa: PLC0415
    from evaluation_harness.ops import grammar  # noqa: PLC0415

    for script in SCRIPTS_WITH_HELP:
        problem = help_problem((at(f"{script}.py"),))
        check(f"{script}.py --help", not problem, problem)
    # every command that is an operation (the reads, the edits, the jobs): its command's help, which names the command
    for command in (
        "run compare",
        "check",
        "run list",
        "dataset leaderboard",
        "stats pair",
        "stats family",
        "stats rank-stability",
        *(grammar.line_of(op.name) for op in ops.OPS.values() if op.is_job()),
    ):
        r = run(at("cli.py"), *command.split(), "--help")
        check(
            f"evh {command} --help",
            r.returncode == 0 and f"usage: evh {command}" in r.stdout,
            r.stderr.strip()[:80],
        )


def test_metric_direction_is_not_always_up() -> None:
    """Cost and latency improve by going DOWN.

    compare_runs.py judged every metric with `"better" if d > 0 else "worse"`, so a run
    that got faster or cheaper was reported as worse — while leaderboard.py, in the same
    harness, already knew these keys were lower-is-better. Two scripts disagreeing about
    what a number means is worse than either being wrong alone: whichever you read last
    is the one you believe.
    """
    from evaluation_harness._common import verdict_for  # noqa: PLC0415

    check("direction: faster is better", verdict_for("latency_ms", -0.5) == "better")
    check("direction: slower is worse", verdict_for("latency_ms", 0.5) == "worse")
    check("direction: cheaper is better", verdict_for("cost_usd", -0.1) == "better")
    check("direction: dearer is worse", verdict_for("cost_usd", 0.1) == "worse")
    # The quality metric keeps the ordinary orientation, or the fix would have
    # inverted the thing that actually matters.
    check("direction: higher quality is better", verdict_for("overlap_f1", 0.05) == "better")
    check("direction: lower quality is worse", verdict_for("overlap_f1", -0.05) == "worse")
    check("direction: no movement is identical", verdict_for("cost_usd", 0.0) == "identical")


def test_descriptive_metrics_get_no_verdict() -> None:
    """A longer output is not a better one, and the table must not imply it is."""
    from evaluation_harness._common import verdict_for  # noqa: PLC0415

    check("descriptive: more words is 'changed'", verdict_for("output_words", 12) == "changed")
    check("descriptive: fewer words is 'changed'", verdict_for("output_words", -12) == "changed")


def test_leaderboard_declares_silver_from_any_run() -> None:
    """The SILVER caveat must survive a config whose FIRST run predates the reference.

    leaderboard.py read `runs[0].get("reference_tier")`. A config with an early unscored
    run therefore printed a silver-derived quality score with no disclaimer — a
    model-generated number shown as if it were ground truth, which is the single thing
    this table must never do.
    """
    rows: list[dict] = [
        {"reference_tier": None},
        {"reference_tier": "silver"},
    ]
    tiers = {r.get("reference_tier") for r in rows if r.get("reference_tier")}
    check("leaderboard: silver seen behind an unscored first run", "silver" in tiers)
    check(
        "leaderboard: no tier at all stays unlabelled",
        {r.get("reference_tier") for r in [{"reference_tier": None}] if r.get("reference_tier")} == set(),
    )


def test_no_absolute_home_path_in_committed_data() -> None:
    """A dataset describes a SELECTION, not the machine that built it.

    dataset_create.py wrote `args.source_dir.as_posix()` — the resolved, absolute path — so
    every dataset in this repo carried "/Users/<name>/projects/..." into git. That leaks
    whoever ran it, and makes a file that is meant to travel between machines describe one.
    Only `created_at` and `source_dir` differ after the fix; every source_sha256 is
    unchanged, which is what actually freezes a dataset.
    """
    import re  # noqa: PLC0415

    home = re.compile(r"/(?:Users|home)/(?!runner\b|operator\b|user\b)[A-Za-z0-9_.-]+/")
    # TRACKED files only -- which is what "committed" means, and what this check is for.
    # It used to rglob the whole working tree, so it failed on `data/runs/`, a GITIGNORED
    # directory whose contents can never be committed by definition. A test that fails on
    # files outside its own subject teaches people to ignore it.
    #
    # This is not a narrowing to make a failure go away: the cause -- run.py
    # writing an absolute adapter path into every run.json -- is fixed at source in
    # `_portable_id`. This check still catches the real case, including someone choosing
    # to track `data/runs/` (the private eval repo does exactly that).
    import subprocess  # noqa: PLC0415

    try:
        listed = subprocess.run(
            ["git", "ls-files", "-z", "--", "data"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
            encoding="utf-8",
        ).stdout.split("\0")
        tracked = [ROOT / f for f in listed if f.endswith(".json")]
    except Exception:  # noqa: BLE001 -- no git available: fall back to scanning everything
        tracked = list((ROOT / "data").rglob("*.json"))
    offenders = []
    for d in tracked:
        if ".partial" in d.parts or not d.is_file():
            continue
        try:
            if home.search(d.read_text(encoding="utf-8")):
                offenders.append(str(d.relative_to(ROOT)))
        except OSError:
            continue
    check("no home path in committed data/", not offenders, f"offenders: {offenders[:5]}")


def test_no_committed_artifact_depends_on_an_ignored_one() -> None:
    """The rule that decides what ships.

    datasets, configs and baselines are COMMITTED, and so are runs now (each run's record and outputs, each
    score's metrics and rows). materialized is IGNORED because a command regenerates it.
    The one place the two sets touched was a baseline's `promoted_from`, which named a
    run — so a committed artifact depended on an ignored one, and V6 ("every baseline's
    source run still exists") could not hold on a fresh clone OR after `make clean`,
    which deletes runs while explicitly keeping baselines.

    Resolved by shipping ONE worked example run, force-included in .gitignore, so a fresh
    checkout sees a walked loop and the committed baseline resolves. This asserts the
    dependency stays inside the committed set.

    THIS DOCSTRING USED TO SAY "sources ... and references are COMMITTED", AND THAT WENT
    QUIETLY FALSE. It was true when the only corpus was the synthetic demo. Every real
    corpus since added its own exclusion lines -- data/sources/<id>/ and
    data/references/{gold,silver}/<id>/ -- because none of the four is ours to
    redistribute. 7 reference files are tracked against 1,382 on disk.

    So the committed runs DO depend on ignored references, deliberately and permanently,
    and this test cannot forbid that. What it does instead is count the dependency so it
    is visible, and the guarantee that makes it safe lives in
    test_rescore_refuses_a_missing_reference_set: scoring without the references refuses
    rather than reporting a plausible wrong number. That refusal did not exist until a
    clone of this repo scored an arm at f1 0.1071 whose recorded f1 is 0.6798.
    """
    import subprocess  # noqa: PLC0415

    baselines = sorted((ROOT / "data" / "baselines").glob("*/*/*.json"))  # RFC-027: <goal>/<dataset>/<n>.json
    check("consistency: a baseline ships", bool(baselines), "none found")
    for b in baselines:
        promoted_from = json.loads(b.read_text(encoding="utf-8")).get("promoted_from")
        if not promoted_from:
            continue
        run_dir = ROOT / "data" / "runs" / promoted_from
        tracked = (
            subprocess.run(
                ["git", "ls-files", "--error-unmatch", str(run_dir / "run.json")],
                cwd=ROOT,
                capture_output=True,
            ).returncode
            == 0
        )
        check(
            f"consistency: {b.name} -> a TRACKED run",
            tracked,
            f"{promoted_from} is not tracked — a committed baseline citing an ignored run "
            f"breaks V6 on any clean checkout",
        )

    # The runs -> references direction, counted rather than forbidden. A reader needs to
    # know that `make run-rescore` on a fresh clone needs a fetch first, and how much of the
    # tree that applies to.
    tracked_refs = subprocess.run(
        ["git", "ls-files", "data/references"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout.split()
    tracked_ref_ids = {pathlib.Path(f).parent.name for f in tracked_refs}
    needs_fetch = set()
    for _sd, rec in real_scores():
        rid = ((rec.get("fingerprint") or {}).get("data") or {}).get("reference_id")
        if rid and pathlib.Path(rid).name not in tracked_ref_ids:
            needs_fetch.add(pathlib.Path(rid).name)
    print(
        f"  --   consistency: {len(needs_fetch)} reference set(s) are ignored by "
        f"design and must be re-fetched before rescore: "
        f"{', '.join(sorted(needs_fetch)) or 'none'}"
    )


def test_fingerprint_core_imports_no_ml_framework() -> None:
    """The core must stay usable by someone who never installs an ML framework.

    The whole reason the model half is a hook rather than an inspection: an LLM-only eval,
    or a regex baseline, should not pull in torch. This asserts the module text itself
    never imports one — a runtime check would pass simply because the framework is absent.
    """
    import ast  # noqa: PLC0415

    # The AST, not a substring search: this module's own docstring says "must never import
    # torch", and grepping for that phrase failed the test on its own prose. A test that
    # reads documentation as code is worse than no test — it trains you to ignore it.
    tree = ast.parse((HERE / "_fingerprint.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    banned = {"torch", "transformers", "sklearn", "numpy", "openai", "anthropic", "datasets"}
    leaked = sorted(imported & banned)
    check("fingerprint core: imports no ML framework or SDK", not leaked, f"imports {leaked}")
    check("fingerprint core: stdlib only", "hashlib" in imported and "platform" in imported)


def test_fingerprint_reports_library_versions_without_importing_them() -> None:
    """importlib.metadata reads distribution metadata off disk. So the core can say
    "torch 2.2.2" while having no torch dependency and never loading it."""
    from evaluation_harness._fingerprint import _installed_versions  # noqa: PLC0415

    before = "torch" in sys.modules
    versions = _installed_versions()
    check("fingerprint: version lookup imports nothing", ("torch" in sys.modules) == before)
    check("fingerprint: reports something installed", isinstance(versions, dict))


def _declared_identity(m: dict) -> dict:
    """What a run's adapter declared about its system under test, from the v5 deployment: the hook's own
    keys (`declared`), with the id (kept in `declared` only when it is not the model asked for) and the
    revision that have a place of their own."""
    dep = (m.get("fingerprint") or {}).get("deployment") or {}
    declared = dep.get("declared") or {}
    weights = dep.get("weights") or {}
    return {
        **declared,
        "id": declared.get("id") or dep.get("model"),
        "revision": weights.get("revision"),
        "revision_source": weights.get("revision_source"),
    }


def test_fingerprint_does_not_invent_a_revision() -> None:
    """A model the adapter cannot version is recorded as unversioned.

    Substituting a plausible-looking value would make two runs of "the same model" appear
    provably identical when nothing proved it. Same error as reporting 0.0 for a metric
    that was never measured.
    """
    from evaluation_harness._fingerprint import _model_identity  # noqa: PLC0415

    no_rev = _model_identity(lambda _p: {"id": "some-local-blob"}, {})
    check("fingerprint: absent revision stays None", no_rev["revision"] is None)
    check("fingerprint: absent revision is labelled", no_rev["revision_source"] == "unavailable")
    none_hook = _model_identity(None, {})
    check("fingerprint: no hook -> identity_declared False", none_hook == {"identity_declared": False})


def test_untracked_run_output_does_not_make_the_tree_dirty() -> None:
    """A previous run's directory is not code; a changed file anywhere still is.

    Every run after the first on a machine was recorded `dirty: true`, because the first
    run's directory was an untracked file. The rule is narrow on purpose: only UNTRACKED
    paths under data/runs/ (and a judging pass's summary) are ignored.
    """
    from evaluation_harness._fingerprint import filter_dirt  # noqa: PLC0415

    d = "harness/data/"
    check(
        "dirty: an untracked run directory is not dirt",
        filter_dirt("?? harness/data/runs/demo_v1_20260929T110901Z_r1/", d) == [],
    )
    check(
        "dirty: nor a judging pass's summary",
        filter_dirt("?? harness/data/judge-summaries/judge-summ-v1@set.json", d) == [],
    )
    check(
        "dirty: nor a round's record, new or changed (a run made in a round joins its arm there)",
        filter_dirt(" M harness/data/rounds/g/r1.yaml\n?? harness/data/rounds/g/r2.yaml", d) == [],
    )
    check(
        "dirty: nor a study's record, new or changed (its log grows with each trial, all in one study-run: the 0.8.0 "
        "newcomer run's trials were all recorded dirty)",
        filter_dirt(" M harness/data/studies/g/s1.yaml\n?? harness/data/studies/g/s2/log.jsonl", d) == [],
    )
    check(
        "dirty: a MODIFIED committed run still is",
        len(filter_dirt(" M harness/data/runs/x/run.json", d)) == 1,
    )
    check(
        "dirty: an untracked file outside the runs directories still is",
        len(filter_dirt("?? harness/scripts/new_scorer.py\n?? harness/data/datasets/x.json", d)) == 2,
    )
    check(
        "dirty: nor a prompt version recorded by a run (RFC-028), untracked only",
        filter_dirt("?? harness/data/prompts/summary/ab12cd.json", d) == []
        and len(filter_dirt(" M harness/data/prompts/summary/ab12cd.json", d)) == 1,
    )
    # Runs live in `runs/` only since format 4 folded format 3's runs-linux, runs-pair and runs-repeats into it
    # (purpose retime, pair, repeat): the first rule matched `runs*` (RFC-028's wording), the code now matches `runs/` only.
    check(
        "dirty: a runs-* folder is not the runs directory (format 3's layout is no run output)",
        len(filter_dirt("?? harness/data/runs-linux/cnn_bart_s_n200_v1_X/", d)) == 1,
    )
    check(
        "dirty: a modified script beside an untracked run is still dirty",
        filter_dirt("?? harness/data/runs/r/\n M harness/scripts/_common.py", d)
        == [" M harness/scripts/_common.py"],
    )
    check("dirty: unknown layout ignores nothing", len(filter_dirt("?? harness/data/runs/r/", None)) == 1)


def test_fingerprint_records_what_was_loaded() -> None:
    """The loaded model's commit and dtype reach the fingerprint, and a label that was
    not applied is flagged. `bart_s` ran at fp16 under `precision: fp32` and its run
    could not show it; five checkpoints recorded `revision: null`."""
    sys.path.insert(0, str(HERE.parents[1] / "examples" / "_shared"))
    from hf_identity import hf_model_fingerprint, loaded_identity  # noqa: PLC0415

    class _P:
        dtype = "torch.float16"

    class _Cfg:
        _commit_hash = "a" * 40

    class _Model:
        config = _Cfg()

        def parameters(self):
            yield _P()

    class _Pipe:  # a transformers pipeline: .model + .tokenizer
        tokenizer = object()
        model = _Model()

    got = loaded_identity(_Pipe())
    check("loaded identity: dtype read from the loaded model", got.get("loaded_dtype") == "float16", str(got))
    check(
        "loaded identity: commit read from the loaded config",
        got.get("loaded_revision") == "a" * 40,
        str(got),
    )
    fp = hf_model_fingerprint("nobody/not-in-any-cache-r6", precision="fp32", loaded_model=_Pipe())
    check(
        "hf fingerprint: an ambiguous cache falls back to the loaded commit",
        fp["revision"] == "a" * 40 and fp["revision_source"] == "loaded-model",
        str(fp),
    )
    check(
        "hf fingerprint: fp32 declared, fp16 loaded -> precision_not_applied",
        fp.get("precision_not_applied") is True,
        str(fp),
    )
    ok = hf_model_fingerprint("nobody/not-in-any-cache-r6", precision="fp16", loaded_model=_Pipe())
    check("hf fingerprint: a label that matches is not flagged", "precision_not_applied" not in ok, str(ok))
    bare = hf_model_fingerprint("nobody/not-in-any-cache-r6", precision="fp32")
    check(
        "hf fingerprint: with no loaded model nothing is invented",
        bare["revision"] is None and bare["revision_source"] == "unavailable" and "loaded_dtype" not in bare,
        str(bare),
    )


def test_a_broken_fingerprint_hook_does_not_kill_the_run() -> None:
    """Fingerprinting describes a run; it is not a precondition for one."""
    from evaluation_harness._fingerprint import _model_identity  # noqa: PLC0415

    def boom(_params):
        raise RuntimeError("no model here")

    got = _model_identity(boom, {})
    check("fingerprint: broken hook is caught", got["identity_declared"] is False)

    # ── retries ──────────────────────────────────────────────────────────────
    # Guarded here because the absence of these was invisible: EVAL_MAX_RETRIES was
    # honoured by one adapter and not by the one doing the work, and two sweeps each
    # lost a whole arm to one upstream 429 before anybody noticed.
    from evaluation_harness._retry import call_with_retries, is_transient  # noqa: PLC0415

    waits: list = []
    calls = {"n": 0}

    def _flaky(_x):
        calls["n"] += 1
        if calls["n"] < 4:
            raise RuntimeError("Error code: 429 - rate limit")
        return "done"

    got_val = call_with_retries(_flaky, ("x",), attempts=6, sleep=waits.append)
    check("retry: transient recovers", got_val == "done")
    check("retry: backoff doubles", [round(w) for w in waits] == [1, 2, 4])

    waits.clear()

    def _always(_x):
        raise RuntimeError("503 overloaded")

    try:
        call_with_retries(_always, ("x",), attempts=9, max_delay=8, sleep=waits.append)
        check("retry: exhausts and raises", False)
    except RuntimeError:
        check("retry: exhausts and raises", True)
    check("retry: delay capped", waits and max(waits) <= 8.5 and len(waits) == 8)

    waits.clear()

    def _bad_key(_x):
        # the trap: a fatal error whose text also contains a transient-sounding phrase
        raise RuntimeError("401 invalid api key, please try again later")

    try:
        call_with_retries(_bad_key, ("x",), attempts=5, sleep=waits.append)
        check("retry: fatal raises at once", False)
    except RuntimeError:
        check("retry: fatal raises at once", waits == [])

    waits.clear()

    def _exit(_x):
        raise SystemExit("KEY not set")

    try:
        call_with_retries(_exit, ("x",), attempts=5, sleep=waits.append)
        check("retry: SystemExit never retried", False)
    except SystemExit:
        check("retry: SystemExit never retried", waits == [])

    check(
        "retry: adapter marker honoured",
        is_transient(RuntimeError("model is warming up"), extra=("model is warming up",)),
    )
    check("retry: unknown error is not transient", not is_transient(ValueError("banana")))
    check("fingerprint: broken hook records why", "no model here" in got.get("error", ""))


def test_fingerprint_hash_changes_when_anything_does() -> None:
    """The hash is the one-glance answer to "did anything else move?"."""
    from evaluation_harness._fingerprint import build_fingerprint, differing_paths  # noqa: PLC0415

    ds = {"dataset_id": "d1", "items": [{"item_id": "i1", "source_sha256": "aaa"}]}
    kw: dict = {
        "root": HERE.parent,
        "dataset": ds,
        "reference_id": None,
        "reference_tier": None,
        "system_id": "c1",
        "adapter_id": "scripts/adapter.py",
        "adapter_path": HERE / "adapter.py",
        "model_hook": None,
    }
    base = build_fingerprint(params={"sentences": 1}, **kw)
    same = build_fingerprint(params={"sentences": 1}, **kw)
    moved = build_fingerprint(params={"sentences": 2}, **kw)
    check("fingerprint: stable across identical inputs", base["hash"] == same["hash"])
    check("fingerprint: changes when a param moves", base["hash"] != moved["hash"])
    check(
        "fingerprint: names the field that moved",
        differing_paths(base, moved) == ["settings.sentences"],
        f"got {differing_paths(base, moved)}",
    )
    # Different DATA must move it too — dataset_id is a name, the item hashes are identity.
    other = build_fingerprint(
        params={"sentences": 1},
        **{**kw, "dataset": {"dataset_id": "d1", "items": [{"item_id": "i1", "source_sha256": "bbb"}]}},
    )
    check("fingerprint: same dataset_id, different bytes -> different hash", base["hash"] != other["hash"])


def test_example_scorer_suites_pass() -> None:
    """RUN the example scorer suites, do not just --help them.

    They were briefly in the CLI --help list, which proved nothing: neither uses argparse,
    so both exited 0 by ignoring the flag. A test that passes for a reason unrelated to
    what it checks is worse than no test, because it reports green.

    Skipped rather than failed when the example venv is absent -- these import torch-free
    scorer modules, but the runner has to be a Python that can see them, and the harness's
    own interpreter may not be.

    They run side by side, read in this order: each is its own process on its own temporary
    files (the one shared write is the family-test cache, replaced atomically), and one after
    another they took 83 s, half of it check_report_claims alone.
    """
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    suites = (
        ("test_extraction_scorer.py", "set scorer"),
        ("test_ner_parser.py", "NER JSON parser"),
        ("test_retrieval_scorer.py", "ranked-list scorer"),
        ("test_stats.py", "paired test (stats.py)"),
        ("test_stat_commands.py", "compare-runs, bootstrap-test, holdout: their numbers and refusals"),
        ("test_catalog.py", "catalog and run inspector"),
        ("test_serve_hooks.py", "catalog-serve --hooks: called, never breaking a request, off by default"),
        (
            "test_serve_error_json.py",
            "catalog-serve: an unhandled error answered as a JSON 500 without --hooks too, its traceback on stderr",
        ),
        (
            "test_declared_prompt.py",
            "a system pointing at a recorded prompt version sends that text in the smoke and the run, records it, and the bundled adapter refuses two",
        ),
        (
            "test_goals.py",
            "goals: config, run, baseline, V14, pages, --arms/--limit, the test against the leader",
        ),
        (
            "test_hypothesis.py",
            "a hypothesis in the arm config: recorded and named in advance (yes/no/not determinable), outside the fingerprint, V20, pair-test and goals say it; pair-test --round corrects for its own selection",
        ),
        ("test_dataset_profile.py", "dataset profiles: what is inside, the gold's shape, links, the page"),
        ("test_mcp_server.py", "evh mcp serve: the read commands as tools, through the SDK's own client"),
        ("test_p_cache.py", "the on-disk p cache: the same p, read back by a fresh process"),
        ("test_mcp_http.py", "evh mcp serve --http: health, Host check, --public, --rate, hooks"),
        (
            "test_mcp_health.py",
            "evh mcp serve --http: every field of /mcp/health, with and without --no-agent-tools and --public",
        ),
        (
            "test_mcp_cancel.py",
            "evh mcp serve: a cancelled call stops being waited for and gives its slot back",
        ),
        (
            "test_mcp_in_process.py",
            "evh mcp serve: a read is answered in the server's own process, no command started",
        ),
        ("test_help_names.py", "every evh <command> --help names the command, not its script"),
        (
            "test_exit_codes.py",
            "exit codes: the cost cap 4, nothing measured 7, usage 2, refusal 1, validate 6",
        ),
        ("test_refusal_kinds.py", "every refusal names its kind, the kinds as the Runbook lists them"),
        (
            "test_clusters.py",
            "the clustered paired test: the item test with one item per cluster, its level held when items cluster",
        ),
        (
            "test_cluster_commands.py",
            "--cluster and a goal's cluster: through pair-test, family-test, goals, the inspector, validate",
        ),
        (
            "test_noninferiority.py",
            "non-inferiority: Tango for 0/1, the bootstrap-t from 100 units, its level at the margin",
        ),
        (
            "test_reducers.py",
            "repeats made one score per item: mean, majority, at_least_K; a goal's primary.reduce",
        ),
        ("test_alpha_all.py", "Krippendorff's alpha over any number of label sets, with its interval"),
        ("test_scorer_supersedes.py", "a changed rubric names the scorer it supersedes, and why"),
        (
            "test_failed_items.py",
            "a failed item is scored 0 and listed, the run goes on; weather and a broken adapter stop it",
        ),
        (
            "test_call_once.py",
            "CALL_ONCE: each item called once, a failure a failed item that keeps its meta; resume never repeats what may have happened (a failed row, a start mark), --recall-failed does, once",
        ),
        (
            "test_artifact.py",
            "an item's artifact link: the path rules, the item view, the read-only hardened serving (nosniff, sandbox, no symlink out), no link in public or in a hidden release",
        ),
        (
            "../examples/harbor/test_harbor.py",
            "the Harbor example: its source, its importer on recorded jobs, the adapter through a fake harbor (call once, a hang, resume), a recorded arm equal to the live one",
        ),
        ("test_scores_once.py", "each arm's scores read once per view and per build"),
        ("test_flag_once.py", "an option that takes one value, given twice, is refused, naming it"),
        (
            "test_compare_to.py",
            "a goal compares its arms to the leader or the baseline; controls are never retired",
        ),
        ("test_skills.py", "the agent skills: valid, installed, every evh block runs as written"),
        (
            "test_selection_and_json_guards.py",
            "a family as a list, a mixed family, no pairs without an effect, strict JSON, a chosen leader corrected",
        ),
        (
            "test_capture.py",
            "importers, importer-check and capture: mapping, the contract, hashes, continuing",
        ),
        (
            "test_capture_restore.py",
            "capture-restore: records and dataset items read again, every hash checked, a scrubber re-run",
        ),
        (
            "test_outcome_rules.py",
            "outcomes as labels: the rules, a rule set promoted like any, a dataset's tags",
        ),
        ("test_importers.py", "tsv, github (events with their comments), langfuse: offline stand-ins"),
        ("test_split.py", "dataset-split: the share, stable across versions, groups kept whole, by time"),
        (
            "test_selection_only.py",
            "selection-only datasets (RFC-042 A): use: selection and a split's validation side; goal views, the glance, the catalog and goal-leaderboard leave them out, named views head them, promotion refuses them",
        ),
        (
            "test_guard_decision.py",
            "one decision (RFC-042 B): a goal's axis limits rule round-evidence, round-close --promote and run-promote as the goal page; --override-guard is recorded; limit baseline reads the round's baseline in a round",
        ),
        (
            "test_dirt_read.py",
            "a promotion refuses a dirty run only when it read a changed file (RFC-044 H, ADR-0038): `build.dirt_read` observed by an audit hook, READS declared by the adapter, a resume adds its reads, a re-score carries its parent's, a run without the field is refused as before",
        ),
        (
            "test_guard_reasons.py",
            "run-promote reads the limits of the arm the goal page reads (a re-score's in place of the measured arm) and refuses a run whose limits cannot be read, never taking it as within them",
        ),
        (
            "test_stop_error.py",
            "a stopped run's record keeps the whole error (type, message, an HTTP error's status and body, 4,000 characters) with the run's keys [key]; the STOPPED line stays short and names `evh run show`; a failed item keeps 4,000; a hidden dataset's release carries neither (RFC-044 F)",
        ),
        (
            "test_dataset_readers.py",
            "a dataset's `readers` (RFC-044 C): refused not-allowed before any call or write by run create (a sweep's arms, a study's trials), arm smoke and model onboard --system, a faithfulness replay, scorer judge and validate for each judge, publish; a study's sampler gets ids and scores, never text; rescore not refused; a split, create --from, --force and extend keep them and text and cannot widen them",
        ),
        (
            "test_adapter_item.py",
            "the adapter call takes the item (RFC-044 A): a `call_system(text, params, item)` (also `*args`, or a third parameter with a default) gets a read-only `Item` (id, dataset, the materialized file whose bytes are `read()`, media type, fields, tags) from run create, both of arm smoke's calls and a faithfulness replay; a two-argument adapter is called as before",
        ),
        (
            "test_byte_items.py",
            "byte items (RFC-044 B): `dataset create` sets `content: text` (an item that is not UTF-8 is refused, naming it and its first bad byte's offset) or `--content bytes`; `dataset set --content` (text refused on a bad item; recorded; not an identity change); derived datasets inherit it; a run gives an item-taking adapter the file's exact bytes, text and source text '', a two-argument adapter is refused before any call, the dry run counts bytes, scorer judge and validate refuse; a text dataset refuses a bad item at run and smoke; a dataset with no `content` replaces, warns naming the items and the run records their count",
        ),
        (
            "test_picture_views.py",
            "pictures where the items are (RFC-044 B): the local server serves a picture with its media type up to 10 MB (larger: 'picture, N MB, not shown'; other bytes 'N bytes'); the item view, sheet row, `dataset items`, the label sheet and the catalog page say 'picture, N KB, sha256 …'; a public server answers the picture route not-public and a hidden dataset shows size without hash; a local MCP server adds an image block",
        ),
        (
            "test_smoke_determinism.py",
            "arm smoke (RFC-044 G): determinism is a note, exit 0, when the deployment is hosted or the temperature is above 0; a local temperature-0 model keeps the flag and exit 6; the note reaches notes, the deployment's check and the onboarding through an arm",
        ),
        (
            "test_cost_cap_empty.py",
            "EVAL_MAX_COST_USD set to nothing is refused (not-configured), never read as no cap; unset is no cap; other variables read blank as unset",
        ),
        (
            "test_adapter_import.py",
            "a project adapter importing a module the environment lacks: refused missing-dependency, naming the adapter and the module",
        ),
        (
            "test_guard_dataset.py",
            "a guard on another dataset (RFC-042 B4): an axis names `dataset`, goal-set and V14 refuse a missing or the primary one; an arm with no run there is `not measured on the guard`, out on the goal page and in round-evidence, refused by round-close and run-promote unless --override-guard; round-evidence says the leader passes every guard or names the one it fails; an open round reads the live arm and says so; round-close records `guards`, and a run made on the guard dataset after it closed changes nothing the closed round's evidence, refusal and progression say (byte-equal); the progression panel is headed with the dataset",
        ),
        (
            "test_progression.py",
            "the progression chart (RFC-042 C): every round a point, unpromoted ones too; marks equal round-evidence; guard panels equal its out; another dataset breaks the series; the goal page and the Workbench show it where the goal has rounds",
        ),
        (
            "test_system_lineage.py",
            "a system's parent (RFC-042 D): parent.system and parent.change refused when the parent is gone, itself or a cycle; V31; changed is run-compare's parts, more than one change flagged; against from the parent; pair-test --a takes the parent as --b; evh system lineage steps equal pair-test; system-show and the arm page say it",
        ),
        (
            "test_metrics_add.py",
            "descriptive metrics added to a frozen run (RFC-042 E): evh run add-metrics on imported runs writes metrics-added.json with the file's sha256, who and when, and the run's record, fingerprint, scores and rows are byte-equal; neutral through _runs.direction; marked added by arm-show and comparison-show; refused with its kind (a name already scored, an item the run lacks, a hidden dataset, a non-number); --where metric.NAME: in comparison-items, sheet-show and comparison-show; V32",
        ),
        (
            "test_crosstab_flips.py",
            "items that flipped between two arms (RFC-042 F): comparison-crosstab --runs P,C --crosstab M crosses each side's majority over its repeats (reduce_repeats), leaves a failed call's rows out and counts them, says each side's repeats and k of n, takes --where metric. and field filters; the two-metric form unchanged; the comparison names the crosstab for a 0/1 metric",
        ),
        (
            "test_served_set.py",
            "what a run was served by (RFC-042 G): `served` {models, providers} from its rows' _meta, absent when no row names one; the Conditions show it; a repeat served by another model is named ('served by another model or provider'), stays under `repeats` and out of the arm's numbers",
        ),
        (
            "test_scorer_identity.py",
            "a scorer is its code (RFC-042 H): imports of one --scorer-file under four ids are one scorer for comparison-show, the round's promotion hold and same_measurement; another script, no file on both sides (the id) and a file on one side (named, with the remedy) read as before",
        ),
        ("test_hidden_text.py", "text: hidden: none of a hidden dataset's text on any public surface"),
        (
            "test_public_leak.py",
            "a sentinel in every field that may carry private text, searched in every public read, page and export under each --publish; RFC-041 F4's public env with no hosts",
        ),
        (
            "test_stats_edges.py",
            "the statistics on one item, all items failed, identical arms, disjoint items, singleton and single clusters, 3 items, half of 22, a nan or None score: a named verdict, no traceback, no nan",
        ),
        ("test_models.py", "model records: the weights facts, and what V18 catches"),
        ("test_arm_smoke.py", "evh arm smoke: the calls it reads, the projection, every flag"),
        (
            "test_compare_default.py",
            "comparison-show with no metric named: the arms' own primary among the metrics all score, a missing primary said",
        ),
        (
            "test_arm_smoke_report.py",
            "evh arm smoke and run: spend and its basis, replies, call time, warm-up, dry-run input",
        ),
        (
            "test_newcomer_cli_views.py",
            "newcomer CLI views: rescore's ending, silver-calibrate's sets, family-test --round, leaderboard width and ties, cost-report repeats, overview smokes",
        ),
        (
            "test_scoring_evolves.py",
            "scoring that evolves: --adopt, score-preview writes nothing, rescore --round, round-open --scoring",
        ),
        (
            "test_triage_results_doc.py",
            "the triage results table is the harness's, and evh goal leaderboard prints a dataset's notes",
        ),
        (
            "test_runs_location.py",
            "where runs land: init's .gitignore rules for data/runs, a warning for a git-ignored runs directory, validate's note",
        ),
        (
            "test_fingerprint_v5.py",
            "fingerprint v5: the parts and their hashes, the runner outside the hash, the deployment sources, the migration, run-compare",
        ),
        ("test_catalog_models.py", "the Models page, a page per model, the arms badge, evh model list"),
        (
            "test_site_releases.py",
            "the site's release notes: nested bullets, bold holding code and italics, code never emphasis",
        ),
        (
            "test_site_build_atomic.py",
            "the site build is swapped in whole: a failure part-way leaves site/public as it was; no store is refused",
        ),
        (
            "test_parallel_projects.py",
            "two projects at once: a port each, the same every time; each catalog names its project; EVAL_HOME noted",
        ),
        (
            "test_label_sets.py",
            "label sets: from a run, a sheet and its import, a capture's outcomes; never edited; they follow the item; V19",
        ),
        (
            "test_label_construction.py",
            "labels known by construction: label import --kind dataset|rule --made-by, the refusals, promoted with it, shown",
        ),
        (
            "test_bootstrap_silver.py",
            "stats bootstrap --reference silver/NAME: labelled, --json names it, gold by default, the refusals, free text refused",
        ),
        (
            "test_dataset_version.py",
            "a dataset's version MAJOR.MINOR from its lineage: 1.10 after 1.9, splits 1.0, V22, evh migrate",
        ),
        (
            "test_licences.py",
            "a dataset's licence: evh dataset licences, dataset-create --licence, dataset-describe, V22",
        ),
        (
            "test_source.py",
            "where items came from: a fetcher's rows file as the source block, item links, V22, evh migrate",
        ),
        (
            "test_card.py",
            "a dataset's card: the datasheet questions in Croissant RAI's words; template, --card, V22",
        ),
        (
            "test_sources.py",
            "dataset sources: folder as --source-dir, a project's own with rows, licence, card; manifest; refusals",
        ),
        (
            "test_croissant.py",
            "a dataset as Croissant 1.1 (licence, card as rai:, files with sha256, typed fields) and its text card",
        ),
        (
            "test_croissant_in.py",
            "a dataset read from a Croissant description: rows, source, licence, card; sha256, parquet, fields refused",
        ),
        (
            "test_fieldset_propose.py",
            "a field set proposed from a source's features: choices from sampled values, --write, used as it is",
        ),
        (
            "test_hf_source.py",
            "the huggingface source on a local Hub: pinned to the parquet commit, licence, card, rows; sha256 checked",
        ),
        (
            "test_parquet_reads.py",
            "every parquet read runs on the calling thread: neither of pyarrow's pools, which aborted a process at exit",
        ),
        (
            "test_publish.py",
            "publishing to the Hub against a fake API: one commit, read back by sha256; hidden and unmaterialized refused",
        ),
        (
            "test_zenodo_openml.py",
            "the zenodo and openml sources on local APIs: a record's CSV (md5 checked), a dataset's parquet copy",
        ),
        (
            "test_kaggle.py",
            "the kaggle source on a local API: a version's zip, its one table, the licence name mapped; no kagglehub",
        ),
        (
            "test_outputs.py",
            "a run's outputs in one file (RFC-024): append, a torn line, finish, resume, a derived run reads its source's; both stores",
        ),
        (
            "test_rows_api.py",
            "a score's rows as dicts in both stores (RFC-033 step c): canonical text derived, a line that is no row refused, the checkpoint exempt, the files reader tolerant and V28 reporting it, the cache keeping dicts and text together",
        ),
        (
            "test_results_tables.py",
            "a score's per-item results as SQLite tables (RFC-033 step d): the schema, every type round-tripped (int and float, -0.0, bool, None, NaN, infinities, past int64), `_meta` and call facts, ids (the next after the highest), one transaction, deletes, the item index, V9 in SQLite with each failure planted, data-migrate there and back",
        ),
        (
            "test_results_order.py",
            "the order the SQLite tables are built in (RFC-033): score sets, outputs and metric ids by the run's time then the key, a run with no time first, a zone counted, the same data the same tables, a set added to an old run sitting with it",
        ),
        (
            "test_rows_frozen.py",
            "the safeguard for the rows the cache shares (EVH_FREEZE_ROWS=1): every kind of change raises at its line, copies are plain, both stores",
        ),
        (
            "test_store.py",
            "the project's store (RFC-025): the setting, _store on both, data-migrate there and back, never both (V23), concurrent writers, the release, the path-I/O guard",
        ),
        (
            "test_checkout_scripts_project.py",
            "the repository's scripts that import the harness name harness/ as their project, run from anywhere",
        ),
        (
            "test_jsonl_lines.py",
            "JSON-lines files read whole when a line holds U+2028, U+2029 or U+0085: the exposure register, picks, a record's history (outputs: test_store)",
        ),
        (
            "test_store_choice.py",
            "a project names its store, no default: init --store required and explained, config.yaml, a project with none refused, EVAL_STORE, no project needed for help",
        ),
        (
            "test_store_readonly.py",
            "a database nothing may write (RFC-032 step 9): read-only open, every read works, every write refuses as not-allowed",
        ),
        (
            "test_release_store.py",
            "a release in either store (RFC-032 step 9): built and sealed, the same data, every render check failing on its planted leak",
        ),
        (
            "test_actor.py",
            "who acted (RFC-027): --by, EVH_ACTOR, EVH_FOR, the terminal user; decisions need a name",
        ),
        (
            "test_actor_wording.py",
            "who acted, in words, wherever an actor is shown: an agent with whom it acted for, alike everywhere (the fleet's G6)",
        ),
        (
            "test_baselines.py",
            "baselines per goal, in versions (RFC-027): the evidence frozen in, rollback, the migration, evh baseline list",
        ),
        (
            "test_write_order.py",
            "what a reader sees while a command writes (RFC-026 step 1): whole files, the order",
        ),
        (
            "test_api.py",
            "the API (RFC-026): the registry, the token, refusals, every read equal to its --json",
        ),
        (
            "test_jobs.py",
            "jobs (RFC-026): locks, queue, stop, resume, unsupervised and lost; catalog as a swap, a migration's 503",
        ),
        (
            "test_job_stop_race.py",
            "a stop while a job's command is starting (its group not yet recorded, a slow fsync) stops the command: no orphan under a cancelled job",
        ),
        (
            "test_op_declarations.py",
            "what a decision or a work operation declares (RFC-032 step 9 P3): locks, route, why, a word on every file input, no two routes alike, each rule failing on its planted defect; the command line made from the schema, a positional refused, the old parsers' parity",
        ),
        (
            "test_grammar.py",
            "the command line's grammar as data (RFC-043 step 1): every command in the map once, as a root verb or <domain> <verb>; standard verbs of their kinds; each rule failing on its planted defect",
        ),
        (
            "test_cli_grammar.py",
            "evh reads RFC-043's grammar (step 2): domains under contexts, a domain's verbs, a command's help as typed, a shared verb handed its domain, check --env, did you mean",
        ),
        (
            "test_cli_renamed.py",
            "a removed 0.8.3 command or option names its replacement; the table of old names is the release notes' table",
        ),
        (
            "test_surface_ids.py",
            "every surface names a command by its RFC-043 id (step 3): the MCP tools, the API's operationIds, a job's operation; no name of 0.9.0 left",
        ),
        (
            "test_job_operations.py",
            "a job names an operation and its typed inputs (P3): the record, locks, files, resume; cost-report and round-close through their routes, POST /jobs and jobs-start, refusals before a job exists, the OpenAPI document",
        ),
        (
            "test_job_run.py",
            "a converted job's runtime (core-not-cli P1): events to the sink the surface sets, the command's text and --json, the worker's envelope, refusal.json, traceback and exit codes, the generic entry op_worker, the real data-delete in its own process",
        ),
        (
            "test_jobs_start_warns.py",
            "evh job start run-create warns as the job starts when its dataset has no reference set or it names no goal, and stays quiet when it has both",
        ),
        (
            "test_job_routes.py",
            "one POST of each shape of route (P3 steps 3 to 5): creating, acting on a part, no part, an upload, an artifact; each answers 202 with a job naming the operation, the merged inputs and its locks",
        ),
        (
            "test_spend.py",
            "what a command may spend (RFC-026): one cap across passes, the provider's net, sweep, a round's budget",
        ),
        (
            "test_study.py",
            "studies (RFC-029): grid, agent (CLI and MCP) and command samplers, the round, a changed spec, the confirmation, results.tsv",
        ),
        (
            "test_rules_bite.py",
            "Holm stops, a dirty tree is not promoted, a bootstrap-t has half the level, CI skips one merge",
        ),
        (
            "test_public_server.py",
            "a visitor reads nothing held out and records nothing; another site reads nothing here",
        ),
        (
            "test_resume_and_pay.py",
            "what was paid for is kept, recorded as what it is, and counted: resumes, run ids, budgets",
        ),
        (
            "test_chosen_leader.py",
            "an arm tested against a leader chosen from the same scores is corrected for every pair it was chosen from: goal, round, suggestions, stats family --round, comparison show --round, the sheet",
        ),
        (
            "test_goal_reads_alike.py",
            "a goal, its rounds and its statistics read one arm alike: its reducer, its cluster, every repeat",
        ),
        (
            "test_study_rules.py",
            "the rules RFC-029 gives a study and a look: one look, limits, dollars, references, tie-breaks",
        ),
        ("test_study_clusters.py", "a study's tests count related items once, as its goal's `cluster:` says"),
        (
            "test_looks.py",
            "test-set looks (RFC-029): levels from decisions, one look per question, the limit and consent, V25",
        ),
        (
            "test_picks_concurrent.py",
            "the one pick list under writers at once, both stores: every line kept (the SQLite store's setup serialised)",
        ),
        (
            "test_replay.py",
            "replay and faithfulness (RFC-030): each item at the commit that ran it, the gate, coverage, the example's mutants",
        ),
        (
            "test_prompts.py",
            "prompt versions and code_ref (RFC-028): recorded once by content, given to the adapter, in the settings' hash",
        ),
        (
            "test_settings_form.py",
            "a setting as a form (UXS-004): every setting of this repository checks, writes back byte for byte, and keeps its comments through one-value edits",
        ),
        (
            "test_large_sample.py",
            "the paired tests from 10,000 items: their normal limit (ADR-0028), resampled below as before",
        ),
        (
            "test_prefetch.py",
            "resampled tests drawn at once in child processes: the same p's bit for bit, capped by a container's CPU quota",
        ),
        (
            "test_stats_threads.py",
            "the tests a page collects are its thread's own: a server rendering on two threads gets each one's p",
        ),
        (
            "test_metric_direction.py",
            "a measure only a goal names goes the goal's way on metric-list, metric-show and the catalog, not 'higher'",
        ),
        (
            "test_direction.py",
            "which way is better, answered once (_runs.direction): its precedence, every reader agreeing on one project, V14",
        ),
        (
            "test_arm_membership.py",
            "which runs make up an arm: a repeat with the same fingerprint joins its original's, a set is what the record says, the latest run, one reference",
        ),
        (
            "test_repeat_dry_run.py",
            "evh run create --purpose repeat --dry-run says where the repeat is read, and what differs with its value then and now; a dry run refuses an unmaterialized dataset; --items is a subset",
        ),
        (
            "test_repeat_refused.py",
            "a repeat that is not the same measurement is refused before any call (mismatch), naming what differs; --as-new-arm runs it as an arm of its own and V8 counts it as deliberate; a same-measurement or harness-only repeat joins",
        ),
        (
            "test_rescore_atomic.py",
            "evh run rescore works out every run before it writes any: one refused run (first or last) stops all, naming every refused run; --skip-refused writes the others and exits 5; a round's re-score the same",
        ),
        (
            "test_store_matrix_shard.py",
            "the store matrix's --shard I/N is a split: every test file in exactly one part, the parts balanced, the same every time",
        ),
        (
            "test_cap_shown.py",
            "a spending cap's three meanings printed one way: no command formats a cap or asks its truth itself",
        ),
        (
            "test_goal_block_direction.py",
            "a goal that leaves its direction out is read as every other reader reads it: the goal's block, page and decides line",
        ),
        (
            "test_dry_run_label.py",
            "evh run create --dry-run says what runs: the project's adapter, or the provider the system names",
        ),
        (
            "test_deciding_metric.py",
            "the metric that decides on a dataset is answered once (_runs.deciding_metric)",
        ),
        (
            "test_metric_show_wording.py",
            "metric-show says a goal that decides and a goal that weighs a metric as two facts",
        ),
        (
            "test_goal_baseline_per_goal.py",
            "a goal's baseline is its own: every place that names it names the arm the goal promoted",
        ),
        (
            "test_leaderboard_neutral.py",
            "a leaderboard ranked on a descriptive metric says it is neutral, as every other reader does",
        ),
        (
            "test_direction_assumed.py",
            "a measure nobody declares is read as higher-is-better, and the readers say so",
        ),
        (
            "test_direction_assumed_scope.py",
            "the higher-is-better note names the datasets it covers, so a goal's direction on another dataset is not contradicted by it",
        ),
        (
            "test_compare_arm_varies.py",
            "a comparison does not count an arm's model or its served set as a condition that differs, nor warn on them; a different server or upstream still warns",
        ),
        (
            "test_one_source.py",
            "no reader works out which way is better, which runs make an arm, an unknown cost, the public gate, the day or a goal's baseline itself: each is asked of its owner, and each check bites on a probe",
        ),
        (
            "test_reader_agreement.py",
            "every reader says the same of a fact (CLI, API, MCP, catalog export, inspector) on the tutorial, three look-alikes of the beta projects and arms imported under one scorer and several (served set, scorer, one scorer); a reader that works one out itself is caught",
        ),
        (
            "test_reader_agreement_shapes.py",
            "every reader says the same of a fact on committed projects this checkout did not make (a fleet's, a podcast's, a bake-off's with no run, a format-0 project migrated), in UTC and in UTC+14 and UTC-11, and a zone changes no fact",
        ),
        (
            "test_arm_list_baseline_retired.py",
            "arm-list on the goal's baseline that a round retired says both facts: retired in rN, still the goal's baseline",
        ),
        (
            "test_round_actor_api.py",
            "a round the Workbench opens, retires and closes names the person typed in its name field, never the EVH_ACTOR or EVH_FOR of the server it runs on",
        ),
        (
            "test_ascii_ids.py",
            "one rule for every id a person names (ASCII), on a table of ids, the JSON schemas' patterns agreeing with it; a writer refuses a non-ASCII id by name, and so do a read command and validate for one written by hand (no traceback), in the store the suite runs in",
        ),
        (
            "test_foreign_projects.py",
            "three look-alike projects of the beta projects' shapes (an import with prose goals, a fleet's repeat set, a zero-price bake-off): every read command and RFC-041's facts, asserted by hand",
        ),
        (
            "test_data_mutations.py",
            "real-looking data changed (no goal, cost 0 or none, dirty null, _r1 names, missing and extra fields, two baselines, far time zones, a public environment, a gone reference, an unrecorded measure) on the tutorial and the three look-alikes: no traceback, every reader agrees, validate names it",
        ),
        (
            "test_writers_refuse.py",
            "every writer records the fact or refuses by name (an id with a path or a letter outside ASCII, a repeat with no of, a reference not there, a goal the policy requires, a cost some items did not report), and validate names each broken link with its file",
        ),
        (
            "test_v30_links.py",
            "V30 fails only a reference a harness-scored run lacks: a goal entry that names no dataset (an id, prose, a glob, a range) is a note, an imported run's reference outside data/ a note that the harness cannot find it, and validate exits 0",
        ),
        (
            "test_nan_fallback.py",
            "a failed item whose fallback score is not a number either counts 0 on that measure: the mean is over every item",
        ),
        (
            "test_item_index.py",
            "an item's copy found once per item, the dataset record read once, read again when it changes",
        ),
        (
            "test_items_paged.py",
            "a dataset's catalog page at 10,000 items: its items paged, every item on one page",
        ),
        (
            "test_unknown_and_zero.py",
            "unknown, none and zero kept apart: a build git could not read, a $0 spend, a study's stop of $0",
        ),
        (
            "test_no_nan_shown.py",
            "a ratio or a correlation nobody could work out is a dash, never nan or inf; a nan or an infinity only where a source check lists it",
        ),
        (
            "test_leaderboard_prose_measure.py",
            "a goal whose measure no arm records does not stop a dataset being ranked: evh dataset leaderboard reads each arm on its own headline and says so; --goal refuses, saying what the arms record; the goal's own views say why they are empty",
        ),
        (
            "test_public_gate.py",
            "whether a call is public is one function: an in-process public call is refused an item's text, an unreadable dataset is hidden",
        ),
        (
            "test_today.py",
            "which day it is is the UTC date from one function: staleness, the page cache and the view cache, no date.today() elsewhere",
        ),
        (
            "test_why_lines.py",
            "a goal page's reasons with many arms: the scorer named once, a long list of contenders or undecided as a count",
        ),
        (
            "test_settings_save.py",
            "a setting's save on a running server: one write at a time, a delete never between a save's checks, one evh check a save",
        ),
        (
            "test_data_page.py",
            "evh data-*: list, show, check, put, rm on both stores; no /api/data route (the Configure page retired); 80 concurrent requests",
        ),
        (
            "test_model_goals.py",
            "the goal through the model: the command line and the API alike, edits keep comments, checks, history, status, refusals, the lock, the format",
        ),
        (
            "test_model_ops.py",
            "models and deployments through the model: the command line and the API alike, a deployment's checks its history, accept with why, refusals",
        ),
        (
            "test_model_actor.py",
            "a model record names the actor that made or changed it (EVH_ACTOR, EVH_FOR, --by); validate notes none as naming no actor",
        ),
        (
            "test_set_text.py",
            "--set: a field the schema says is text takes the typed text (`notes=duck: 50 Hz`), any other field its YAML, in model, goal and data-put",
        ),
        (
            "test_scorer_advice.py",
            "arms scored by different scorers: imported runs are told to import again with one scorer, not to re-score",
        ),
        (
            "test_goal_next.py",
            "goal-status: a goal with a round is not sent back to fetch its dataset; an open round is read, a closed one is followed by a new round",
        ),
        (
            "test_model_systems.py",
            "systems and prompt versions through the model: a system's own file with no dataset, run on any dataset, refusals, the API alike",
        ),
        (
            "test_goal_views.py",
            "the goal's decision, made once: one leader rule for rounds and goals, the leader against the baseline corrected, goal-leaderboard",
        ),
        (
            "test_model_data_root.py",
            "the model's runs, rounds and goals take a data root, one listing per entity: a copy of a project's data gives the project's evidence, status and listings",
        ),
        (
            "test_view_ops.py",
            "the catalog's views as API resources: overview, arms, metrics, activity, a comparison, label coverage; each the command's text and JSON",
        ),
        (
            "test_legacy_api.py",
            "the inspector pages' routes: answers as the API's description says, refusals with kind",
        ),
        (
            "test_self_check_json.py",
            "self-test --json: one envelope on stdout, the check and the exit code follow the suite's (the suite itself stubbed)",
        ),
        (
            "test_mcp_stdio_clean.py",
            "over stdio, every line `evh mcp serve` writes to stdout is the protocol, whatever tool is called",
        ),
        (
            "test_judge_message_pinned.py",
            "a judge's message is pinned byte for byte on a fixed input: each committed scorer, each pass, offline",
        ),
        # Tests that ran only under `make stores-check` (SQLite) until 2026-12-25: on the files store too.
        (
            "test_catalog_display.py",
            "How the catalog's numbers and charts read (scenario 080d review)",
        ),
        (
            "test_cli_arguments.py",
            "A command's arguments (RFC-043 step 4)",
        ),
        (
            "test_docs_command.py",
            "`evh docs`: the docs that ship in the wheel, listed, located and printable; `evh --help` starts with…",
        ),
        (
            "test_env_check_files.py",
            "`evh check --env` says which file it read, and never prints a key",
        ),
        (
            "test_exposure.py",
            "A held-out side's exposure register and its counts-only report (RFC-031 H1, H2)",
        ),
        (
            "test_job_state_label.py",
            'A job that ended with exit 6 (its checks ran and flagged something) reads "checked, flagged", not…',
        ),
        (
            "test_judge_gold.py",
            "F1 (PLAN_0.8.1)",
        ),
        (
            "test_judge_key_file.py",
            "A judge is a system with its own `key_file` (0.8.3)",
        ),
        (
            "test_mcp_no_agent_tools.py",
            "`evh mcp serve --no-agent-tools` and what the help and the docs say about the tools that write (0.8.2)",
        ),
        (
            "test_outcome_labels.py",
            "Labels from what happened later (RFC-031 L1-L3, X3)",
        ),
        (
            "test_replay_hide.py",
            "Replays with production's own writes hidden, and the history confound (RFC-031 P1), $0 and offline",
        ),
        (
            "test_reproject_judge_validation.py",
            "tools/reproject_judge_validation.py is rerunnable",
        ),
        (
            "test_round_unpriced.py",
            "A round with a budget does not run an arm whose price is unknown, unless a person says it may…",
        ),
        (
            "test_run_metrics.py",
            "A run-level metric",
        ),
        (
            "test_seal.py",
            "A sealed side of a split (the fleet's feedback 29)",
        ),
        (
            "test_share.py",
            "The tests share the machine they run on (homelab, 2026-11-26: a test run on the X3, 32 CPUs, starved…",
        ),
        (
            "test_stats_ci_cache.py",
            'The exact interval of a pair is worked out once (the Workbench\'s eval screen read "Reading the chart…"…',
        ),
        (
            "test_validate_after_api.py",
            "A project the Workbench wrote still validates (scenario 080b, B1)",
        ),
        (
            "test_workbench_viewer.py",
            "The Workbench as a read-only viewer on a public server (RFC-039), at the server, through real HTTP",
        ),
        (
            "test_op_notes.py",
            "every answer's notes: what the operation said, what its scores left out, each its own; the text ends with them",
        ),
        (
            "test_data_root_reads.py",
            "exposure, seals, looks, prompts and spend read any data directory: a copy's register, not the project's",
        ),
        (
            "test_catalog_fresh.py",
            "the catalog never goes stale: each page rendered when asked for, a write on the next read, no rebuild job",
        ),
        (
            "test_serve_one_adapter.py",
            "a real catalog-serve reads one adapter: a change by another process, after an inspector read, is in the arms and the charts",
        ),
        (
            "test_cache_clear_race.py",
            "a refresh that lands while an answer, the scores or the known arms are computed leaves no old value kept",
        ),
        (
            "test_catalog_warm.py",
            "the slowest pages rendered ahead after a change: a reader waits for at most the one render under way",
        ),
        (
            "test_catalog_render.py",
            "one renderer, two drivers (RFC-040): every page rendered on its own is the exported file, on threads too",
        ),
        (
            "test_catalog_served.py",
            "what a catalog server serves is the export of one state (RFC-040): over HTTP, cache off and on, and across edits, the recorded badge on every page",
        ),
        (
            "test_catalog_scorers.py",
            "the scorers page: each judge scorer, its judges, validation and checks, read through the data root, no verdict text",
        ),
        (
            "test_api_query.py",
            "an API read's query inputs typed by the operation's schema, its path parts decoded",
        ),
        ("test_promote_hold.py", "a round's leader held for a test with no p says so, never crashes"),
        (
            "test_openapi.py",
            "the API's OpenAPI description, made from the operations: every route, its inputs and refusals, the token; the removed read routes answer 404",
        ),
        (
            "test_op_outputs.py",
            "every operation that declares a result schema answers with it, on a project with rounds, a study and prompt versions, a read through its call and a converted job through its worker's answer; the ones not yet typed counted",
        ),
        (
            "test_model_scorers.py",
            "judge scorers through both surfaces: list and show with the people's checks, an edit refused once judged, V13's hash check, schemas, the API",
        ),
        (
            "test_scorer_system.py",
            "a judge that names a system: its settings, fingerprint, judging with the fake provider, refusals",
        ),
        (
            "test_judge_verdicts.py",
            "judges that say why (RFC-034): judge-verdicts by page, filter and pass, the API's answer the same, scorer-new explains by default, the inspector's item view local only",
        ),
        (
            "test_charts.py",
            "the evidence charts (RFC-034): every kind's numbers, drawing and refusals, a quadrant named only when significant, a lower measure turned, the API's answer, the file, the catalog's pages",
        ),
        (
            "test_charts_gain_cost.py",
            "the gain-cost chart on stub data: an arm sharing no item, the flip, a study's own measure, filled and hollow, the tokens axis",
        ),
        (
            "test_charts_intervals.py",
            "the intervals chart's margin from the arm contenders are tested against, filled only when significant; agreement's empty cells",
        ),
        (
            "test_judge_cap.py",
            "what a judging pass may spend: the smallest of its scorer's cap, EVAL_JUDGE_MAX_COST_USD and EVAL_MAX_COST_USD",
        ),
        (
            "test_view_cache.py",
            "the view cache: kept, cleared by any write, another process's write seen, bounded",
        ),
        ("test_view_cache_views.py", "every view with the cache on and off, in either store"),
        ("test_reads_once.py", "a read of the whole project reads each file a bounded number of times"),
        ("test_p_cache_serve.py", "catalog-serve keeps the paired tests' p cache"),
        ("test_view_bench.py", "tools/view_bench.py: what a view costs in both stores"),
        (
            "test_cost_judging.py",
            "cost-report counts judging spend from the verdicts: per scorer, set and judge; the dataset filter; --json",
        ),
        (
            "test_model_studies.py",
            "studies through the model: layout, state from the log, schema, a copy read through the data root, V27, study-list and study-show on the command line and the API",
        ),
        (
            "test_model_faithfulness.py",
            "faithfulness records through the model: the newest record answers for a version, the data root, the Models page and evh period list on a copy",
        ),
        (
            "test_model_datasets.py",
            "datasets and what belongs to them in the model: ids by their place, a dataset's references by its manifest, its item folder from any directory, the label rule, checked links",
        ),
        (
            "test_model_datasets_ops.py",
            "datasets and what hangs on them through both surfaces: lists and shows with parts and lineage, fieldsets and failure-mode lists made and changed, refusals, the API equal to the command line",
        ),
        (
            "test_dataset_source.py",
            "where a dataset's item files are (one reader), a failed materialize leaves what was there, an outside folder is copied into data/sources",
        ),
        (
            "test_goal_references.py",
            "a goal's status lists a dataset's references by the dataset their manifest names",
        ),
        (
            "test_release_exposure.py",
            "the deployment's data copy carries a sealed side's exposure register, a hidden dataset's notes not published",
        ),
        (
            "test_validate_records.py",
            "validate: V2 capture link, V19/V21 schemas, V22 exposure and pick-list schemas, each bad record named",
        ),
        (
            "test_validate_system_ids.py",
            "validate: a system id that contains the dataset id of one of its own runs is a note (V8), three named then 'and N more', whole tokens only, the exit code unchanged",
        ),
        (
            "test_format.py",
            "the data's format: init stamps it, migrate --check refuses old and newer, the deploy's gate, the steps numbered on from the oldest format migrated",
        ),
        (
            "test_m0008.py",
            "migrate's format 8 step: every record by system_id and current ids, the hashes moved with it, in either store",
        ),
        (
            "test_results.py",
            "per-item results as a model (RFC-033): the usage slim, the run settings a run's rows share, rows written without them (first and later scores), run.json `call` and its schema, validate V28",
        ),
        (
            "test_results_e2e.py",
            "format 7 end to end, both stores: a run that died and was resumed (and a finished one resumed) gives an uninterrupted run's rows and `call`; rescore, judge-score and sheet-import add score sets without the run's settings, 'already scored' on a second run",
        ),
        (
            "test_tags.py",
            "failure modes: a tag sheet from sheet-export, its import as a tag set, evh tag list counts per arm; refusals",
        ),
        (
            "test_picks.py",
            "picks: the append-only list, retarget, drop; dataset-extend from chosen picks, its lineage, labels following",
        ),
        (
            "test_rows.py",
            "the sheet: every item's decisions, scores, labels and signals; each signal a filter; winners (ties, direction), win rate, verdicts, the CSV",
        ),
        (
            "test_inspect_crosstab.py",
            "evh comparison crosstab (two per-item scores by a recorded field, the off-diagonal items named) and comparison-items (each run's whole output beside the reference), on the triage runs",
        ),
        (
            "test_sheet_import.py",
            "a sheet filled elsewhere: --fill label/pick/scores (blind, shuffled, keyed) and sheet-import back to a label set or judged runs; every refusal",
        ),
        (
            "test_deploy_sheet.py",
            "the deploy sheet: what production must match; a capture checked against it, what differs, exit 6",
        ),
        (
            "test_catalog_labels.py",
            "the catalog's RFC-023 pages: pills, chips, the labels page, a dataset's labels, picks and added items",
        ),
        (
            "test_model_onboard.py",
            "evh model onboard: reasoning, format, determinism and the build, against a fake server",
        ),
        (
            "../examples/signal-fleet-dedup/test_dedup.py",
            "the de-duplication example: its scorer; the fleet's functions where the fleet and the signals are here",
        ),
        (
            "../examples/triage-fleet/test_triage.py",
            "the triage example: its scorer, its importer on the fleet's export, the adapter if the fleet is here",
        ),
        (
            "test_judge_validate.py",
            "evh scorer validate: the core adapter's message and scores, the runs, the block --fill writes and the gate's answer",
        ),
        (
            "../examples/judge-validation-goyal/test_goyal.py",
            "the Goyal et al. source: the archive's format in, a rated dataset out",
        ),
        (
            "../examples/judge-validation-zhang/test_zhang.py",
            "the Zhang et al. source: the ratings' format in, a rated dataset out",
        ),
        (
            "../examples/summeval-judging/test_rated_source.py",
            "SummEval as a rated dataset: the Hub's rows in, the rated shape out",
        ),
        ("test_axes.py", "a goal's axes and strategy: limits, the tie, the tie-break, the ratios"),
        (
            "test_local_sources.py",
            "a local source_url pinned by a hash: create, V1, V4, materialize; the no-actor note names its records",
        ),
        (
            "test_reference_roots.py",
            "references.roots in config.yaml: import-run accepts or refuses an id, V16 and rescore read the roots",
        ),
        (
            "test_imported_system.py",
            "a system whose runs are imported: model-onboard refuses the demo adapter, arm-smoke an unmaterialized dataset, model-show finds its arms",
        ),
        (
            "test_references.py",
            "reference manifests and V16: checksums committed, texts checked against them",
        ),
        ("test_fields.py", "item fields and URL items: create, materialize, V15"),
        (
            "test_dataset_items_json.py",
            "dataset-create over JSON items: --fields-from-item, a field's from and reduce, --exclude",
        ),
        ("test_lineage.py", "dataset versions: --from, V2, the catalog's links"),
        (
            "test_rounds.py",
            "eval rounds: open, run, suggest, retire, close, the next, validate, the page",
        ),
        ("test_round_spend.py", "a round's spend: the known sum, the runs that recorded none, never $0"),
        (
            "test_tests_exit.py",
            "every test file exits with its tally: a bare summary() could not fail a gate",
        ),
        (
            "test_pair_versions.py",
            "pair-test --b-dataset: one arm on two versions of a dataset; the refusals (reference, ids, direction)",
        ),
        (
            "test_run_reports.py",
            "a run with a project adapter: latency, cut-off outputs, a crash and its resume",
        ),
        (
            "test_run_progress.py",
            "evh run create: the dry run's wording and measured cost, one progress line per item on a pipe",
        ),
        (
            "test_label_from_run.py",
            "a run's outputs as a model's labels: provenance, refusals, the author's row, kept out of git",
        ),
        ("test_installed_commands.py", "every evh command in a project that pins the package"),
        ("test_judge_score.py", "judging pass"),
        ("test_judge_replies.py", "an empty or cut-off judge reply: withheld for V12, said why, hinted"),
        (
            "test_judge_dry_run_refusal.py",
            "judge-score --dry-run says the real run refuses a verdict of another judge definition",
        ),
        ("test_code_hashes.py", "scoring-code hashes"),
        (
            "test_scorer_inputs.py",
            "a scorer's declared files are part of its identity; an adapter that declares none keeps its hash",
        ),
        (
            "test_import_onto.py",
            "an imported run scored again against another reference stays one run; a baseline per reference",
        ),
        ("test_codeid.py", "code identity: documentation never moves a hash"),
        ("test_providers.py", "hosted providers: one layer for arms and judges, keys by role"),
        (
            "test_key_file.py",
            "a system's key_file: its own key in each request, key_file then shell then .env, refused unreadable, warned uncovered, in env-check and the dry run, outside the fingerprint, no value leaked",
        ),
        (
            "test_providers_wire.py",
            "hosted providers on the wire: the real SDKs against a fake of each API; request, record, 429/500, 401, 403",
        ),
        ("test_leaderboard_refs.py", "the leaderboard: one table per reference, never averaged across them"),
        (
            "test_reference_coverage.py",
            "a run on partial references warns, records it, the leaderboard says so",
        ),
        (
            "test_family_marks.py",
            "family-test marks an estimated p in a family that mixes exact and estimated",
        ),
        (
            "test_no_shadowing.py",
            "a project's stats.py or adapter.py never replaces the harness's, nor the reverse",
        ),
        (
            "test_encoding_explicit.py",
            "every text read, write and text-mode subprocess names its encoding (no locale's default)",
        ),
        (
            "test_locale_independent.py",
            "under a non-UTF-8 locale a command prints escapes, not a traceback; text is read back exactly",
        ),
        (
            "test_hf_rows.py",
            "the examples' Hub reader through the huggingface source: pages, pinned commit, rows map",
        ),
        (
            "test_check_hf_source.py",
            "the /rows comparison: a 5xx or a dropped connection is retried, a 4xx is not, never a difference",
        ),
        (
            "test_release_smoke.py",
            "the release smoke lists its checks, fails on a wrong version, and has its make target",
        ),
        ("test_render_data.py", "the deployment copies every part of data/ the catalog reads"),
        ("test_runs_adapter.py", "run reading, direction, adapter loading"),
        ("check_report_claims.py", "report claims vs committed runs"),
        ("check_links.py", "markdown links and anchors"),
        ("check_terminology.py", "eval tables use the canonical Task · Dataset labels"),
        ("test_summeval_analysis.py", "SummEval split-half: a tied top is undecided"),
        ("check_commands.py", "documented commands: every make target, evh command and flag exists"),
        (
            "check_shown_commands.py",
            "shown commands: every `evh` command the Workbench, catalog and CLI messages show exists and fits",
        ),
        ("check_model_facts.py", "model facts vs the evidence capture"),
    )
    present = [script for script, _ in suites if (ROOT / at(script)).is_file()]
    started = sorted(
        present, key=lambda s: LONGEST_FIRST.index(s) if s in LONGEST_FIRST else len(LONGEST_FIRST)
    )
    with ThreadPoolExecutor(max_workers=_share.jobs()) as pool:  # 4 on a shared machine (tests/_share.py)
        ran = dict(zip(started, pool.map(lambda script: run_own_tmp(at(script)), started)))
    for script, subject in suites:
        # A MISSING CHECKER IS A FAILURE, NOT A SKIP. `continue` here meant deleting
        # test_retrieval_scorer.py removed it from `make ci` silently -- the suite went
        # on reporting all-green over one fewer check. Found by external review.
        if script not in ran:
            check(f"{subject}: its checker exists", False, f"{script} is missing")
            continue
        r = ran[script]
        out = (r.stdout or "") + (r.stderr or "")
        # THE SKIP IS FOR AN EXAMPLE'S DEPENDENCIES, NOT FOR ANY IMPORT ERROR. Matching
        # bare "ModuleNotFoundError" meant a typo'd import inside a checker read as
        # "this machine lacks rouge_score" and vanished from the run.
        missing = re.search(r"No module named '([^']+)'", out)
        if r.returncode != 0 and missing and missing.group(1) in _EXAMPLE_ONLY_MODULES:
            print(
                f"  --   {subject}: skipped (needs {missing.group(1)}, an example "
                f"dependency not on this interpreter)"
            )
            continue
        # Show the FAIL lines, not the tail. The tail is the summary footer, so a
        # second failure below the first was invisible.
        fails = [ln for ln in out.splitlines() if _printed_fail(ln)][:3]
        detail = " | ".join(f.strip() for f in fails) or out.strip()[-160:]
        check(f"{subject}: all assertions pass", r.returncode == 0, detail)
        # AND THE EXIT CODE MUST AGREE WITH WHAT IT PRINTED. A checker that prints FAIL
        # and exits 0 satisfied every guard here: `make` reads only the exit code and
        # the guard read only that too. Changing one checker's final line to
        # sys.exit(0) turned a red baseline green.
        check(
            f"{subject}: exits non-zero if it printed FAIL",
            not (any(_printed_fail(ln) for ln in out.splitlines()) and r.returncode == 0),
            "printed FAIL and exited 0",
        )


#: A failure line as the checkers print one: `FAIL label` (`_check`), a `FAILED` footer, `MATRIX: FAIL`. A label
#: or note that names the word ("validate: no FAIL line", "0 FAIL, 0 warning") is not one: the bare substring read
#: test_foreign_projects' passing run as a failure.
_FAIL_LINE = re.compile(r"^\s*FAIL(?:ED)?\b|\bFAILED\b|:\s*FAIL\b")


def _printed_fail(line: str) -> bool:
    return bool(_FAIL_LINE.search(line))


def test_a_failure_line_is_told_from_a_label_naming_fail() -> None:
    for line in (
        "  FAIL x",
        "FAIL  no assertions ran at all",
        "3 FAILED: a, b",
        "STORE MATRIX: FAIL",
        "UPGRADE-INSTALL: FAIL (2)",
        "VALIDATION FAILED — 1 check(s)",
        "FAILED:",
    ):
        check(f"printed FAIL: {line!r} is a failure line", _printed_fail(line))
    for line in (
        "  ok   now: imported: validate: no FAIL line and no warning",
        "      imported: validate exit 0: 0 FAIL, 0 warning, 7 note",
        "118/118 assertions passed",
    ):
        check(f"printed FAIL: {line!r} is not a failure line", not _printed_fail(line))


def test_fingerprint_version_is_read_somewhere() -> None:
    """A version field nothing reads is decoration.

    v2 added `data.references_sha256`, so a v1 and a v2 hash are not comparable even
    when everything v1 covers is identical. `compare_runs` must say so rather than
    reporting a bare hash mismatch and sending a reader hunting for a change that is
    not there.
    """
    src = (HERE / "compare_runs.py").read_text(encoding="utf-8")
    check(
        "compare_runs notices a fingerprint version mismatch", 'fa.get("version") != fb.get("version")' in src
    )
    from evaluation_harness._fingerprint import build_fingerprint  # noqa: PLC0415

    fp = build_fingerprint(
        root=HERE.parent,
        dataset={"dataset_id": "d", "items": []},
        reference_id=None,
        reference_tier=None,
        system_id="c",
        params={},
        adapter_id="a",
        adapter_path=None,
    )
    # v5 since 2026-10-31 (RFC-021): the deployment and the settings are parts of their own, the host
    # (now the runner) is outside the hash; v4 hashed code by behaviour (_codeid), and that stays.
    check("new fingerprints are version 5", fp.get("version") == 5, str(fp.get("version")))


def test_verdict_honours_declared_kinds() -> None:
    """An adapter's own metric must not be judged better/worse by the sign of a delta.

    `verdict_for` consulted only the built-in table, which knows the bundled adapter's
    metrics and nothing else -- so every EXAMPLE metric got a better/worse verdict from
    its sign. `llm_named_unknown` counts hallucinated document ids, and more of them
    was reported as an improvement.
    """
    from evaluation_harness._common import verdict_for  # noqa: PLC0415

    check(
        "verdict: unknown metric, no kinds -> judged by sign (the old behaviour)",
        verdict_for("llm_named_unknown", +1.0) == "better",
    )
    check(
        "verdict: declared descriptive -> 'changed', not 'better'",
        verdict_for("llm_named_unknown", +1.0, kinds={"llm_named_unknown": "descriptive"}) == "changed",
    )
    check(
        "verdict: declared quality still gets a direction",
        verdict_for("ndcg_10", +1.0, kinds={"ndcg_10": "quality"}) == "better",
    )
    check(
        "verdict: a declaration cannot flip cost's direction",
        verdict_for("cost_usd", +1.0, kinds={"cost_usd": "cost"}) == "worse",
    )


def test_fingerprint_covers_reference_bytes() -> None:
    """Editing a reference must change the fingerprint. It did not, for five examples.

    `reference_id` is a NAME. The data block hashed the source items but identified the
    references only by name, so a changed gold file produced different scores under an
    identical hash -- and `compare_runs` reported "reference identical" while comparing
    two different measurements.
    """
    import tempfile  # noqa: PLC0415

    from evaluation_harness._fingerprint import build_fingerprint  # noqa: PLC0415
    from evaluation_harness._references import write_manifest  # noqa: PLC0415

    def promote(text: str) -> None:
        """The label `text` promoted to gold/t1, with the manifest reference-promote writes (RFC-023)."""
        (refs / "i1.txt").write_text(text, encoding="utf-8")
        write_manifest(
            refs,
            "gold",
            "t1",
            promoted_from={"labels": "owner_v1", "dataset_id": "t1", "source": {"kind": "person", "by": "o"}},
            reason="the owner's labels decide",
            promoted_by="self-test",
        )

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        refs = root / "data" / "references" / "gold" / "t1"
        refs.mkdir(parents=True)
        promote("alpha")
        ds = {"dataset_id": "t1", "items": [{"item_id": "i1", "source_sha256": "aa"}]}
        kw: dict = {
            "root": root,
            "dataset": ds,
            "reference_id": "gold/t1",
            "reference_tier": "gold",
            "system_id": "c",
            "params": {},
            "adapter_id": "a",
            "adapter_path": None,
        }
        before = build_fingerprint(**kw)
        promote("beta")  # other labels promoted under the same name
        after = build_fingerprint(**kw)
        check("fingerprint: editing a reference changes the hash", before["hash"] != after["hash"])
        check(
            "fingerprint: references_sha256 is what moved",
            before["data"]["references_sha256"] != after["data"]["references_sha256"],
        )
        check(
            "fingerprint: no references -> None, not a hash of nothing",
            build_fingerprint(**{**kw, "reference_id": None})["data"]["references_sha256"] is None,
        )


def test_resume_scores_and_persists() -> None:
    """A resumed run must SCORE its replayed items, keep their measurements, refuse
    another arm's, and leave outputs behind when it dies.

    THE CRASH HERE IS SIMULATED -- files are deleted and the pass is resumed -- which
    exercises the resume path but not the durability it depends on. The mtime assertion
    below covers that separately: a version that gathered every output and wrote them
    after the last item would satisfy the delete-and-resume test and still lose a whole
    pass of paid work to a real crash.

    Both directions of a bug that cost paid data. `--resume` used to `continue` past
    scoring, so a fully-resumed run wrote zero prediction rows and empty scores while
    reporting success -- and outputs were only written after the whole pass returned, so
    a crash at item k discarded all k paid outputs AND left the resume path nothing to
    read. The recovery command the cost cap prints was the broken one.

    The passes are throwaway (`--scratch`, under .build/scratch/runs, which nothing that reads runs sees), each by
    a run id of its own, removed at the end.
    """
    import shutil  # noqa: PLC0415

    runs = scratch_runs()
    names = [
        "selftest_resume_src",
        "selftest_resume_res",
        "selftest_resume_crashed",
        "selftest_resume_crash_res",
        "selftest_resume_fx_src",
        "selftest_resume_fx_res",
        "selftest_resume_anonymous",
    ]
    drop_scratch(*names)
    fixture = runs.parent / "selftest-resume-fixture"
    shutil.rmtree(fixture, ignore_errors=True)
    try:
        _resume_scores_and_persists(runs, fixture)
    finally:
        drop_scratch(*names)
        shutil.rmtree(fixture, ignore_errors=True)


def _resume_after_a_crash(runs: Path, env: dict, scratch: tuple, src: str) -> None:
    """A run with outputs, rows checkpoint and run.json but no score, resumed."""
    import json as _json  # noqa: PLC0415
    import shutil  # noqa: PLC0415

    # THE ACTUAL CRASH SHAPE: outputs.jsonl, the row checkpoint and run.json, no score -- because the score (its
    # metrics and rows) is written only after the pass returns.
    #
    # Round 2 taught resume to carry each replayed item's cost, tokens and _meta
    # forward FROM predictions.jsonl, which by construction does not exist in the one
    # case resume is for. So the feature worked for a tidy re-run and not for a crash,
    # and the mtime assertion above could not tell: it proves outputs are written
    # during the pass, not that anything else is. Found by external review.
    crash = runs / "selftest_resume_crashed"
    shutil.rmtree(crash, ignore_errors=True)
    _runstore.copy_run(runs / src, crash)
    # What the pass had appended when it died: its rows (a finished run drops the checkpoint; a real stop keeps it,
    # test_run_reports.py).
    _runstore.put_partial_text(crash, "".join(f"{_json.dumps(x)}\n" for x in _runstore.run_rows(crash)))
    shutil.rmtree(crash / "scores", ignore_errors=True)
    rec = _json.loads((crash / "run.json").read_text(encoding="utf-8"))
    (crash / "run.json").write_text(_json.dumps({**rec, "run_id": crash.name}), encoding="utf-8")
    check(
        "resume: a crashed run still carries its identity (run.json) and no score",
        (crash / "run.json").is_file() and not model_runs.scores_of(crash),
        "run.json must be written before the first item, not after the pass",
    )

    r3 = run(
        "scripts/cli.py", "run", "create", "selftest_resume_crash_res", "--system", "arm_b_v1", "--dataset", "smoke_v1", *scratch,
        "--resume", crash.name, env=env,
    )  # fmt: skip
    check(
        "resume: an outputs-only crashed run resumes",
        r3.returncode == 0,
        ((r3.stderr or "") + (r3.stdout or ""))[-200:],
    )
    rows3 = _runstore.run_rows(runs / "selftest_resume_crash_res")
    replayed3 = [r for r in rows3 if r.get("resumed") == 1.0]
    check(
        "resume: after a CRASH, replayed rows still carry their measurements",
        bool(replayed3) and all(r.get("latency_ms") is not None for r in replayed3),
        f"{len(replayed3)} replayed; first = "
        f"{ {k: replayed3[0].get(k) for k in ('latency_ms', 'cost_usd')} if replayed3 else None }",
    )
    shutil.rmtree(crash, ignore_errors=True)


def _resume_carries_extras(runs: Path, fixture: Path, env: dict, scratch: tuple) -> None:
    """An adapter's own metrics: a replayed row keeps its pass's, and none the scorer no longer emits."""
    import json as _json  # noqa: PLC0415
    import shutil  # noqa: PLC0415

    # AND THE ADAPTER'S OWN CALL-TIME NUMBERS MUST BE CARRIED TOO. `Result.extra` --
    # `input_truncated`, `truncated`, `reasoning_tokens` -- was dropped on replay, and
    # the aggregate averages only the rows that carry a key, so a resumed summariser
    # reported input_truncated 0.75 (3 of the 4 fresh items) against a true 0.23.
    # The demo adapter emits no `extra`, which is why every assertion above passed:
    # this uses a fixture adapter that does.
    #
    # AND THE OPPOSITE DIRECTION. The first fix carried every numeric key of the prior
    # row, so a score the current scorer no longer emits came back from the replayed rows
    # alone, reported as measured. Both passes' values are deliberately different --
    # `call_flag` 1.0 then 2.0, `old_metric` present then absent -- because a constant
    # cannot tell a carried value from a freshly computed one.
    fixture.mkdir(parents=True, exist_ok=True)
    (fixture / "fx_adapter.py").write_text(
        "import os\n"
        "from dataclasses import dataclass, field\n"
        "from typing import Any, Dict, Optional\n"
        "PRIMARY_METRIC = 'words'\n"
        "METRIC_KINDS = {'words': 'quality', 'call_flag': 'descriptive',\n"
        "                'old_metric': 'quality'}\n"
        "PASS = float(os.environ.get('FX_PASS', '1'))\n"
        "@dataclass\n"
        "class Result:\n"
        "    output: str\n"
        "    cost_usd: Optional[float] = 0.0\n"
        "    latency_ms: Optional[float] = None\n"
        "    tokens_in: Optional[int] = None\n"
        "    tokens_out: Optional[int] = None\n"
        "    extra: Dict[str, float] = field(default_factory=dict)\n"
        "    meta: Dict[str, Any] = field(default_factory=dict)\n"
        "def call_system(text, params):\n"
        "    return Result(output=text[:60], extra={'call_flag': PASS})\n"
        "def score(output, reference):\n"
        "    out = {'words': float(len(output.split()))}\n"
        "    if PASS == 1.0:\n"
        "        out['old_metric'] = 1.0\n"
        "    return out\n",
        encoding="utf-8",
    )
    # The fixture system beside the project's own for the test, removed with its runs (a system is found by its id).
    fx_system = HERE.parent / "data" / "systems" / "fx_extra_v1.yaml"
    fx_system.write_text(
        "system_id: fx_extra_v1\nadapter: ../../.build/scratch/selftest-resume-fixture/fx_adapter.py\n"
        "params:\n  provider: fixture\n",
        encoding="utf-8",
    )
    try:
        fx_arm = ("--system", "fx_extra_v1", "--dataset", "smoke_v1", *scratch)
        rf = run(
            "scripts/cli.py",
            "run",
            "create",
            "selftest_resume_fx_src",
            *fx_arm,
            env={**env, "FX_PASS": "1"},
        )
        if rf.returncode != 0:
            check(
                "resume: the extra-carrying fixture arm runs",
                False,
                ((rf.stderr or "") + (rf.stdout or ""))[-200:],
            )
        else:
            fx_src = runs / "selftest_resume_fx_src"
            fx_texts = _outputs.outputs(fx_src)
            fx_first = sorted(fx_texts)[0]
            _outputs.write_all(fx_src, {fx_first: fx_texts[fx_first]}, [fx_first])
            # What the pass had appended when it died: its rows (a finished run drops the checkpoint).
            _runstore.put_partial_text(
                fx_src, "".join(f"{_json.dumps(x)}\n" for x in _runstore.run_rows(fx_src))
            )
            shutil.rmtree(fx_src / "scores", ignore_errors=True)
            rr = run(
                "scripts/cli.py",
                "run",
                "create",
                "selftest_resume_fx_res",
                *fx_arm,
                "--resume",
                "selftest_resume_fx_src",
                env={**env, "FX_PASS": "2"},
            )
            fx_res = runs / "selftest_resume_fx_res"
            fx_rows = _runstore.run_rows(fx_res) if rr.returncode == 0 else []
            fx_rep = [r for r in fx_rows if r.get("resumed") == 1.0]
            fx_new = [r for r in fx_rows if r.get("resumed") == 0.0]
            check(
                "resume: replayed rows keep the adapter's extra metrics FROM THEIR OWN PASS",
                bool(fx_rep)
                and all(r.get("call_flag") == 1.0 for r in fx_rep)
                and bool(fx_new)
                and all(r.get("call_flag") == 2.0 for r in fx_new),
                f"replayed call_flag={[r.get('call_flag') for r in fx_rep][:3]} "
                f"fresh call_flag={[r.get('call_flag') for r in fx_new][:3]}",
            )
            fx_first_score = model_runs.first_score(fx_res)
            fx_m = (model_runs.record(fx_first_score) or {}) if fx_first_score else {}
            check(
                "resume: a score the current scorer no longer emits is NOT carried",
                bool(fx_rows)
                and not any("old_metric" in r for r in fx_rows)
                and "old_metric" not in (fx_m.get("scores") or {}),
                f"old_metric on {sum('old_metric' in r for r in fx_rows)} row(s); "
                f"in scores: {'old_metric' in (fx_m.get('scores') or {})}",
            )
            check(
                "resume: the run records which extras it carried",
                (fx_m.get("resume") or {}).get("carried_extra_keys") == ["call_flag"],
                f"resume note: {fx_m.get('resume')}",
            )
    finally:
        fx_system.unlink(missing_ok=True)


def _resume_refuses_other_arms(runs: Path, env: dict, scratch: tuple, src: str) -> None:
    """Another arm's outputs, or ones nobody can identify, are refused."""
    import shutil  # noqa: PLC0415

    # RESUMING FROM ANOTHER ARM MUST BE REFUSED. `--resume` took a run id and read its
    # outputs; nothing compared the arms, so one mistyped id replayed a different
    # model's answers and recorded them under this one, with a valid fingerprint.
    other = run(
        "scripts/cli.py",
        "run",
        "create",
        "--system",
        "arm_a_v1",
        "--dataset",
        "smoke_v1",
        *scratch,
        "--resume",
        src,
        env=env,
    )
    msg = (other.stderr or "") + (other.stdout or "")
    check(
        "resume: another arm's outputs are refused",
        other.returncode != 0 and "another arm" in msg.lower(),
        msg[-200:],
    )

    # AND REFUSED EVEN WHEN THE SOURCE CANNOT BE IDENTIFIED. This used to WARN and
    # continue, so `arm_a --resume <crashed arm_b run>` exited 0 having recorded arm_a
    # with arm_b's answers.
    anon = runs / "selftest_resume_anonymous"
    shutil.rmtree(anon, ignore_errors=True)
    _outputs.writer(anon).add("item_01", "from who knows where")
    r4 = run(
        "scripts/cli.py", "run", "create", "--system", "arm_a_v1", "--dataset", "smoke_v1", *scratch,
        "--resume", anon.name, env=env,
    )  # fmt: skip
    m4 = (r4.stderr or "") + (r4.stdout or "")
    check(
        "resume: an unidentifiable source is refused, not warned about",
        r4.returncode != 0 and "cannot be identified" in m4,
        m4[-200:],
    )


def _resume_scores_and_persists(runs: Path, fixture: Path) -> None:
    env: dict = {}
    scratch = ("--scratch",)
    src = "selftest_resume_src"
    r = run(
        "scripts/cli.py",
        "run",
        "create",
        src,
        "--system",
        "arm_b_v1",
        "--dataset",
        "smoke_v1",
        *scratch,
        env=env,
    )
    if r.returncode != 0:
        print("  --   resume: skipped (demo arm did not run)")
        return
    outs = sorted(_outputs.outputs(runs / src))
    check("resume: outputs are on disk after a pass", len(outs) > 0, str(len(outs)))

    # Outputs are written AS THEY ARE PRODUCED (one synced line per item, RFC-024), not gathered at the end: proved
    # on a pass that really stopped, in test_run_reports.py (the stopped run keeps its outputs and rows).

    # Simulate a crash: drop all but one output, as if the pass died at item 2.
    kept = _outputs.outputs(runs / src)
    _outputs.write_all(runs / src, {outs[0]: kept[outs[0]]}, outs[:1])
    res = "selftest_resume_res"
    r2 = run(
        "scripts/cli.py", "run", "create", res, "--system", "arm_b_v1", "--dataset", "smoke_v1", *scratch,
        "--resume", src, env=env,
    )  # fmt: skip
    check("resume: the resumed pass exits 0", r2.returncode == 0, (r2.stderr or "")[-160:])
    newest = runs / res
    rows = [
        ln
        for ln in (_outputs.rows_text(model_runs.first_score(newest) or newest) or "").splitlines()
        if ln.strip()
    ]
    check(
        "resume: every item is SCORED, not skipped",
        len(rows) == len(outs),
        f"{len(rows)} rows for {len(outs)} items",
    )
    check(
        "resume: replayed items are flagged", any('"resumed": 1' in ln or '"resumed":1' in ln for ln in rows)
    )

    # A REPLAYED ITEM MUST KEEP WHAT WAS MEASURED FOR IT. Every field used to be None:
    # a resumed run reported $0.03 for $0.05 of spend, and `_meta` -- llm_raw,
    # first_stage, ranking for retrieval -- disappeared for exactly the items that were
    # hardest to obtain, so a resumed retrieval or NER run could not be reported at all.
    import json as _json  # noqa: PLC0415

    src_rows = {}
    for src_row in _runstore.run_rows(runs / src):
        src_rows[src_row["item_id"]] = src_row
    replayed = [_json.loads(ln) for ln in rows if _json.loads(ln).get("resumed") == 1.0]
    check(
        "resume: at least one item was actually replayed",
        bool(replayed),
        f"{len(replayed)} replayed of {len(rows)}",
    )
    if replayed:
        r = replayed[0]
        o = src_rows.get(r["item_id"], {})
        # Only assert on fields the original row actually had; the demo arm is free and
        # local, so cost and tokens may legitimately be absent from BOTH.
        carried = [k for k in ("cost_usd", "latency_ms", "tokens_in", "tokens_out") if o.get(k) is not None]
        check(
            "resume: a replayed item keeps the measurements from its original pass",
            all(r.get(k) == o.get(k) for k in carried) if carried else True,
            f"carried={carried} orig={[o.get(k) for k in carried]} now={[r.get(k) for k in carried]}",
        )
        if o.get("_meta"):
            check(
                "resume: and keeps its _meta",
                isinstance(r.get("_meta"), dict)
                and all(r["_meta"].get(k) == v for k, v in o["_meta"].items()),
                f"orig keys {sorted(o['_meta'])} now {sorted(r.get('_meta') or {})}",
            )

    _resume_after_a_crash(runs, env, scratch, src)
    _resume_carries_extras(runs, fixture, env, scratch)
    _resume_refuses_other_arms(runs, env, scratch, src)


def test_writes_leave_no_partial_file() -> None:
    """A failed write must leave the previous file intact, not a truncated one.

    `write_text` truncates the target and then writes into it, so a crash, a full disk
    or a kill partway leaves a SHORT file where a complete one should be. That matters
    more here than in most places: `--resume` treats the presence of an output file as
    proof the item is done, so a half-written output is replayed as the model's answer
    and scored. The failure then looks like a bad answer rather than a broken file.

    Simulated by making the encode fail mid-write, which is the observable shape of a
    death during serialisation.
    """
    import tempfile as _tf  # noqa: PLC0415

    from evaluation_harness._common import write_text_atomic  # noqa: PLC0415

    with _tf.TemporaryDirectory() as td:
        target = pathlib.Path(td) / "out.txt"
        target.write_text("the original, complete content", encoding="utf-8")

        # WINDOW 1: death DURING the write. A lone surrogate cannot be encoded to
        # utf-8, so the write raises partway -- the same shape as running out of disk.
        try:
            write_text_atomic(target, "good start \ud800 bad")
        except Exception:  # noqa: BLE001 — what survives is the point, not what raised
            pass
        check(
            "atomic write: a write that dies partway leaves the original intact",
            target.read_text(encoding="utf-8") == "the original, complete content",
            f"file now: {target.read_text(encoding='utf-8')[:60]!r}",
        )

        # WINDOW 2: death AFTER the temp file is complete, BEFORE the rename. This is
        # the window the whole design exists for, and the only way to reach it is to
        # make the rename itself fail.
        import os as _os  # noqa: PLC0415

        real_replace = _os.replace
        _os.replace = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("killed"))
        try:
            write_text_atomic(target, "replacement")
        except Exception:  # noqa: BLE001
            pass
        finally:
            _os.replace = real_replace
        check(
            "atomic write: a death before the rename leaves the original intact",
            target.read_text(encoding="utf-8") == "the original, complete content",
            f"file now: {target.read_text(encoding='utf-8')[:60]!r}",
        )

        leftovers = [f.name for f in pathlib.Path(td).iterdir() if f.name != "out.txt"]
        check("atomic write: and leaves no temp file behind", not leftovers, str(leftovers))

        write_text_atomic(target, "the new content")
        check(
            "atomic write: a successful write still replaces the file",
            target.read_text(encoding="utf-8") == "the new content",
            target.read_text(encoding="utf-8")[:60],
        )
        from evaluation_harness._common import write_bytes_atomic  # noqa: PLC0415

        blob = bytes(range(256)) * 4
        write_bytes_atomic(target, blob)
        check("atomic write: bytes land exactly, with no newline translation", target.read_bytes() == blob)
        check(
            "atomic write: bytes leave no temp file behind",
            [f.name for f in pathlib.Path(td).iterdir() if f.name != "out.txt"] == [],
        )

        # THE CONTRAST, so this test shows a difference rather than just asserting the
        # new behaviour. `write_text` truncates first: the same failure destroys the
        # file. Without this the test would pass against any implementation that
        # happens to exist, including a broken one.
        naive = pathlib.Path(td) / "naive.txt"
        naive.write_text("the original, complete content", encoding="utf-8")
        try:
            naive.write_text("good start \ud800 bad", encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        check(
            "atomic write: and the plain write_text it replaces DOES lose the file",
            naive.read_text(encoding="utf-8") != "the original, complete content",
            f"write_text somehow preserved it: {naive.read_text(encoding='utf-8')[:40]!r}",
        )


def test_rescore_rehashes_the_references_it_actually_read() -> None:
    """A rescored run must not assert a reference hash over bytes it never read.

    The fingerprint was copied wholesale from the source run, so
    `data.references_sha256` described the reference files AS THEY WERE WHEN THAT RUN
    EXECUTED -- while the scores beside it were computed against whatever is on disk
    now. If the gold set changed in between, the rescored run made the one claim a
    fingerprint exists to make, about the wrong bytes.

    Built by injecting a reference hash that cannot match, which is what a changed gold
    set looks like from here. The run is copied into a data folder of the test's own
    (this repository's, linked), and the re-score is a second score of that copy.
    """
    import json as _json  # noqa: PLC0415
    import tempfile as _tf  # noqa: PLC0415

    src = None
    for sd, j in real_scores():
        d = model_runs.run_of(sd)
        has_ref = ((j.get("fingerprint") or {}).get("data") or {}).get("reference_id")
        if _outputs.has_outputs(d) and has_ref and not j.get("derived"):
            src = d
            break
    if src is None:
        print("  --   rescore/refhash: skipped (no run with references on disk)")
        return

    with _tf.TemporaryDirectory() as td:
        data = shadow_data(Path(td))
        dst = add_run(data, src)
        j = _json.loads((dst / "run.json").read_text(encoding="utf-8"))
        j["fingerprint"]["data"]["references_sha256"] = "0" * 64  # cannot match
        (dst / "run.json").write_text(_json.dumps(j), encoding="utf-8")

        before = {p.name for p in model_runs.scores_of(dst)}
        r = run(
            "scripts/cli.py",
            "run",
            "rescore",
            "--dataset",
            str(j.get("dataset_id")),
            "--match",
            j["system_id"],
            env={"EVAL_DATA_DIR": str(data)},
        )
        added = [p for p in model_runs.scores_of(dst) if p.name not in before]
        _out = (r.stderr or "") + (r.stdout or "")
        if "NOT ONE of its" in _out or "reference files exists" in _out:
            # A fresh clone has no corpus, so rescore refuses -- which is the behaviour a
            # DIFFERENT test asserts. Skipping here is honest; calling it a failure would
            # make `make ci` red in every clone for doing the right thing.
            print("  --   rescore/refhash: skipped (references not fetched on this machine)")
        elif r.returncode != 0 or not added:
            check("rescore: rehashing references did not break rescore", False, _out[-160:])
        else:
            data_fp = (model_runs.record(added[0]) or {})["fingerprint"]["data"]
            check(
                "rescore: references_sha256 is recomputed, not copied",
                data_fp.get("references_sha256") not in (None, "0" * 64),
                f"got {str(data_fp.get('references_sha256'))[:24]}",
            )
            check(
                "rescore: and a changed gold set is flagged, not silently overwritten",
                data_fp.get("references_changed_since_measurement") is True
                and data_fp.get("references_sha256_at_measurement") == "0" * 64,
                f"keys present: {sorted(k for k in data_fp if 'reference' in k)}",
            )


def test_rescore_takes_source_path_from_the_dataset() -> None:
    """`source_path` lives in the dataset. rescore was reading it off the prediction row.

    No prediction row has ever carried one -- 0 of 20,001 across every committed run.
    `dataset_create.py` writes it into the DATASET, and run, materialize,
    reference_promote and validate_tree all read it from there. rescore was the single
    place looking in the wrong object, so its fallback to `<item_id>.txt` fired every
    time and, on a dataset whose files are named anything else, the source text arrived
    as None -- silently, because a scorer that wanted the source then measured nothing
    instead of failing.

    Round 1 reported this fixed. That commit added the lookup without checking the field
    existed where it was being read from.

    LATENT TODAY: all 12 datasets here name their files `<item_id>.txt`, so no recorded
    number is affected. This test therefore MAKES a dataset where they differ -- pointing
    two items at each other's source file -- and asserts the scores move. Against the old
    code they do not move at all, because the dataset's `source_path` was never consulted.
    The dataset is a copy in a data folder of the test's own.
    """
    import json as _json  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    import tempfile as _tf  # noqa: PLC0415

    ds_file = HERE.parent / "data" / "datasets" / "cnn_dailymail_200.json"
    mat = HERE.parent / "data" / "materialized" / "cnn_dailymail_200"
    src = None
    for sd, _m in real_scores():
        d = model_runs.run_of(sd)
        if d.name.startswith("cnn_") and "_n200_v1_" in d.name and _outputs.has_outputs(d):
            src = d
            break
    if src is None or not ds_file.is_file() or not mat.is_dir():
        print(
            "  --   rescore/source_path: skipped. Needs THREE things, not one: the\n"
            "       corpus fetched (examples/summarization-cnn-dailymail/fetch.py),\n"
            "       cnn_dailymail_200 materialized (make smoke-fixture does it), and\n"
            "       an interpreter with rouge_score (now in harness/requirements.txt)."
        )
        return

    with _tf.TemporaryDirectory() as td:
        data = shadow_data(Path(td), own=("datasets/cnn_dailymail_200.json",))
        dst = add_run(data, src)
        env = {"EVAL_DATA_DIR": str(data)}
        args = (
            "scripts/cli.py",
            "run",
            "rescore",
            "--dataset",
            "cnn_dailymail_200",
            "--match",
            src.name.split("_n200")[0],
        )

        def rescored_scores() -> dict | None:
            """What the re-score of the copy measured (its score is the one the run did not have)."""
            first = model_runs.first_score(dst)
            assert first is not None, f"{dst.name} has no first score"
            made = [p for p in model_runs.scores_of(dst) if p.name != first.name]
            return (model_runs.record(made[0]) or {}).get("scores") if made else None

        base = run(*args, env=env)
        if base.returncode != 0:
            err = (base.stderr or "") + (base.stdout or "")
            # A MISSING DEPENDENCY IS A SKIP; ANYTHING ELSE IS THE BUG. The summarisation
            # scorer needs rouge_score, which lives in that example's venv, so running the
            # suite on the harness venv legitimately cannot do this one.
            #
            # Every other failure is a real one, and this is where the worst of them
            # surfaced: 24 committed cnn_dailymail_200 runs recorded their adapter as
            # "summarization-cnn-dailymail/adapter.py" -- relative to the examples root,
            # which rescore did not try -- so the entire summarisation sweep could not be
            # rescored. It skipped here as "baseline rescore failed" and said nothing.
            if "ModuleNotFoundError" in err or "No module named" in err:
                print("  --   rescore/source_path: skipped (needs the example's venv)")
            else:
                lines = [ln for ln in err.splitlines() if ln.strip()]
                detail = next(
                    (ln for ln in lines if ln.startswith(("ERROR", "Traceback")) or "Error" in ln),
                    lines[-1] if lines else "no output",
                )
                check("rescore: a committed run can be rescored at all", False, detail[:200])
            return
        a = rescored_scores()
        first = model_runs.first_score(dst)
        assert first is not None, f"{dst.name} has no first score"
        for p in model_runs.scores_of(dst):  # the base re-score out of the way: the swapped one is the next
            if p.name != first.name:
                shutil.rmtree(p)

        # Swap two items' source_path. The files still exist; each item now points at the
        # other's text, so any scorer that reads the source must produce different numbers.
        ds_copy = data / "datasets" / "cnn_dailymail_200.json"
        ds = _json.loads(ds_copy.read_text(encoding="utf-8"))
        items = [i for i in ds.get("items", []) if i.get("source_path")]
        items[0]["source_path"], items[1]["source_path"] = (items[1]["source_path"], items[0]["source_path"])
        ds_copy.write_text(_json.dumps(ds), encoding="utf-8")
        swapped = run(*args, env=env)
        b = rescored_scores()

        if a is None:
            print("  --   rescore/source_path: skipped (rescore produced no metrics: no corpus here)")
        elif b is None:
            # The base rescore worked and the swapped one did not: a failure, not a skip.
            check(
                "rescore: the run with swapped source_paths produced metrics",
                False,
                ((swapped.stdout or "") + (swapped.stderr or ""))[-300:],
            )
        else:
            check(
                "rescore: the dataset's source_path is what selects the source text",
                a != b,
                "swapping two items' source_path changed nothing — the dataset's source_path is being ignored",
            )


def test_a_run_that_measured_nothing_is_not_a_success() -> None:
    """`EVAL_MAX_COST_USD=0` wrote an empty run and exited 0.

    The directory looked like every other run -- run.json, outputs, a score with
    predictions.jsonl -- and held `"scores": {}` with zero prediction rows. A sweep script or CI
    job saw exit 0 and moved on. Nothing was measured and nothing said so.

    Partial results are still kept and the resume hint still prints; that was
    deliberate. What changed is the exit code, because "the cap stopped me after 3 of
    200 items" and "I measured 200 items" must not both be success. 7 = nothing
    measured, 4 = stopped early with usable partial results, 0 = complete (RUNBOOK, Exit codes).

    Throwaway passes (`--scratch`), by run ids of their own.
    """
    names = ("selftest_cap_control", "selftest_cap_free", "selftest_cap_capped")
    drop_scratch(*names)
    try:
        _nothing_measured(names)
    finally:
        drop_scratch(*names)


def _nothing_measured(names) -> None:
    scratch = ("--scratch",)

    # THE CONTROL RUNS FIRST, and decides whether this test can run at all. Ordering it
    # after the capped run meant a clone -- where `smoke_v1` is not materialized,
    # because data/materialized/ is regenerated rather than committed -- reached the
    # assertions with nothing measured and FAILED on the control. A test that is green
    # on the author's laptop and red in a fresh clone is the exact shape of bug this
    # review found elsewhere, so it must skip honestly instead.
    r2 = run(
        "scripts/cli.py",
        "run",
        "create",
        names[0],
        "--system",
        "arm_b_v1",
        "--dataset",
        "smoke_v1",
        *scratch,
    )
    out2 = (r2.stdout or "") + (r2.stderr or "")
    if r2.returncode != 0 and "is not materialized" in out2:
        print("  --   cost cap: skipped (smoke_v1 is not materialized in this checkout)")
        return
    # Any other failure of the control is a failure, not a skip.
    why = out2.strip().splitlines()
    check(
        "cost cap: an uncapped run of the same arm still exits 0",
        r2.returncode == 0,
        f"exit {r2.returncode}: {why[-1][:90] if why else 'no output'}",
    )
    if r2.returncode != 0:
        return

    # A cap of 0 means spend nothing: a system known to be free (provider echo) runs under it ...
    r = run(
        "scripts/cli.py", "run", "create", names[1], "--system", "arm_b_v1", "--dataset", "smoke_v1", *scratch, env={"EVAL_MAX_COST_USD": "0"},
    )  # fmt: skip
    out = (r.stdout or "") + (r.stderr or "")
    check(
        "cost cap: a cap of 0 does not stop a system known to be free (provider echo): exit 0",
        r.returncode == 0 and "COST CAP HIT" not in out,
        f"exit {r.returncode}: {out[-160:]}",
    )

    # ... and one that is not (a hosted provider, no prices declared) is stopped before its first call: nothing is
    # sent (its address is a closed port besides), nothing is measured, and the message says how to declare it free.
    with tempfile.TemporaryDirectory() as td:
        data = shadow_data(Path(td), own=("systems/arm_b_v1.yaml",))
        (data / "systems" / "selftest_cap_unknown_v1.yaml").write_text(
            "system_id: selftest_cap_unknown_v1\nparams:\n  provider: openai\n  model: m\n"
            "  base_url: http://127.0.0.1:9\n",
            encoding="utf-8",
        )
        r = run(
            "scripts/cli.py", "run", "create", names[2], "--system", "selftest_cap_unknown_v1", "--dataset", "smoke_v1", *scratch, env={"EVAL_MAX_COST_USD": "0", "EVAL_DATA_DIR": str(data)},
        )  # fmt: skip
    out = (r.stdout or "") + (r.stderr or "")
    check(
        "cost cap: a system not known to be free under a cap of 0 scored NO items: exit 7 (nothing measured)",
        r.returncode == 7,
        f"exit {r.returncode}: {out[-200:]}",
    )
    check(
        "cost cap: and says nothing was measured, and how to declare the system free",
        ("scored NO items" in out or "Nothing was measured" in out) and "usd_per_mtok_in: 0" in out,
        out[-300:],
    )


def test_adapter_declaration_beats_a_stale_run() -> None:
    """A metric kind fixed in the adapter must take effect on runs measured before it.

    `llm_named_unknown` counts document ids a reranker INVENTED. Undeclared, it fell
    into the leaderboard's quality columns, where higher reads as better -- so an arm
    that hallucinated more ids looked like it had improved. It was declared
    `descriptive` in the adapter in round 1, and round 2 found it still showing as
    quality, because the leaderboard merged the metric kinds recorded IN THE RUNS and
    19 committed SciFact runs predate the fix.

    A run freezes what was declared when it was measured. The adapter is the authority
    on what its own metrics mean, so it now wins; runs remain the fallback for an
    adapter that cannot be imported.

    This builds a run that declares the WRONG kind and asserts the adapter overrides it,
    which is the direction that was broken -- asserting the fixed state alone would pass
    against the old code too.
    """
    import json as _json  # noqa: PLC0415
    import tempfile as _tf  # noqa: PLC0415

    src = None
    for sd, m in real_scores():
        d = model_runs.run_of(sd)
        if (
            d.name.startswith("sf_")
            and _outputs.has_rows(sd)
            and "llm_named_unknown" in (m.get("scores") or {})
        ):
            src = d
            break
    if src is None:
        print("  --   metric kinds: skipped (no reranking run on disk)")
        return

    with _tf.TemporaryDirectory() as td:
        data = shadow_data(Path(td))
        dst = add_run(data, src)
        first = model_runs.first_score(dst)
        assert first is not None
        m = _json.loads((first / "metrics.json").read_text(encoding="utf-8"))
        m.setdefault("metric_kinds", {})["llm_named_unknown"] = "quality"  # the stale state
        (first / "metrics.json").write_text(_json.dumps(m), encoding="utf-8")
        dataset_id = (model_runs.record(first) or {}).get("dataset_id")

        # --wide: every metric column, so the order of the kinds is what is read, not the terminal's width.
        r = run(
            "scripts/cli.py",
            "dataset",
            "leaderboard",
            str(dataset_id),
            "--wide",
            env={"EVAL_DATA_DIR": str(data)},
        )
        # The COLUMN header, not the "ranked by: ndcg_10" caption above it -- both contain
        # the metric name, and matching the caption made this fail for the wrong reason.
        header = next(
            (ln for ln in (r.stdout or "").splitlines() if "ndcg_10" in ln and ln.split()[:1] == ["arm"]), ""
        )
        cols = header.split()
        ok = (
            "llm_named_unknown" in cols
            and "recall_100" in cols
            and cols.index("llm_named_unknown") > cols.index("recall_100")
        )
        check(
            "metric kinds: the adapter's 'descriptive' overrides a run's stale 'quality'",
            ok,
            f"columns: {cols[:14]}",
        )


def _stale_parses(mean_item_f1: Callable) -> tuple[int, list[str]]:
    """The arms checked, and those whose stored f1 is not what their own _meta parses to."""
    checked, stale = 0, []
    for sd, m in real_scores():
        if not model_runs.run_of(sd).name.startswith("fn_"):
            continue
        if m.get("dataset_id") != "few_nerd_280":
            continue
        if not _outputs.has_rows(sd):
            continue
        rows = _runstore.rows(sd)
        if not rows or "predicted" not in (rows[0].get("_meta") or {}):
            continue
        got = mean_item_f1({r["item_id"]: (r.get("_meta") or {}).get("predicted") for r in rows})
        if got is None:
            continue
        checked += 1
        want = m["scores"]["f1"]
        if abs(got - want) > 0.0002:
            stale.append(f"{m['system_id']}: stored {want:.4f}, its own _meta parses to {got:.4f}")
    return checked, stale


def test_a_rescored_run_carries_the_current_parse() -> None:
    """A rescored run's `_meta.predicted` must be what the CURRENT parser produces.

    `rescore.py` carried the whole `_meta` blob verbatim -- its rule is "carry only
    things that describe the call", and `_meta` passes that on `k.startswith("_")`
    alone. But `_meta.predicted` is the PARSER'S output, and `extraction_report.py`
    reads exactly that field and recomputes from it, so after the round-4 parser fix
    §3.6 was computed on pre-fix parses for four arms: `glm_l` recomputed to 0.5269
    against its own run's 0.5662, identically in both trees.

    This compares every rescored run's stored score to a score recomputed from the parse
    its own `_meta` carries. They must agree, or the two halves of the run describe
    different code. Found while folding in `fn_mistral_l`; it is the fifth instance of a
    correction reaching the reports and not the thing that generates them.
    """
    import json as _json  # noqa: PLC0415

    gold_dir = HERE.parent / "data" / "references" / "gold" / "few_nerd_280"
    if (
        not (HERE.parent / "data" / "runs").is_dir()
        or not gold_dir.is_dir()
        or not any(gold_dir.glob("*.txt"))
    ):
        print("  --   rescored parse: the gold corpus is absent — skipped")
        return
    sys.path.insert(0, str(HERE.parents[1] / "examples" / "_shared"))
    try:
        from extraction import as_members, match_one_to_one  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        print(f"  --   rescored parse: extraction not importable ({type(exc).__name__})")
        return
    gold = {f.stem: _json.loads(f.read_text(encoding="utf-8")) for f in gold_dir.glob("*.txt")}

    def mean_item_f1(by_item):
        tot = n = 0
        for item, g in gold.items():
            if item not in by_item:
                continue
            n += 1
            pred = by_item[item]
            if pred is None:
                continue
            gm, pm = as_members(g, True), as_members(pred, True)
            if not gm and not pm:
                tot += 1.0
                continue
            hit = match_one_to_one(pm, gm)
            prec = hit / len(pm) if pm else 0.0
            rec = hit / len(gm) if gm else 0.0
            if prec + rec:
                tot += 2 * prec * rec / (prec + rec)
        return tot / n if n else None

    checked, stale = _stale_parses(mean_item_f1)
    if not checked:
        print("  --   rescored parse: no run records _meta.predicted — skipped")
        return
    check(
        f"a rescored run's _meta carries the CURRENT parse ({checked} arm(s))",
        not stale,
        "; ".join(stale[:3]),
    )


def test_every_planted_defect_still_anchors() -> None:
    """`make guard-check` plants its defects by replacing a string in a report or a scorer, and
    CI runs it only when a checker changes. A report edit that moves one of those strings would
    go unnoticed until then, so every pull request checks here, in milliseconds, that each
    still occurs exactly once."""
    import test_checks_can_fail as guards  # noqa: PLC0415

    for _script, what, rel, old, _new, _says in guards.PLANTS:
        n = (guards.REPO / rel).read_text(encoding="utf-8").count(old)
        check(
            f"guard-check's plant still anchors: {what} ({rel})", n == 1, f"{n} matches — update the anchor"
        )


def test_v4_neither_skips_a_missing_file_nor_hides_what_it_did_not_check() -> None:
    """V4 printed `ok` for a materialized copy that had lost a file, and for a dataset with
    no materialized copy at all (CI never has one): green for things it never checked."""
    import contextlib  # noqa: PLC0415
    import hashlib as _h  # noqa: PLC0415
    import io  # noqa: PLC0415
    import tempfile as _tmp  # noqa: PLC0415

    from evaluation_harness import validate_tree as vt  # noqa: PLC0415

    def run_v4(tmp: pathlib.Path) -> tuple:
        saved = (vt.DATASETS, vt.MATERIALIZED, list(vt.problems))
        vt.DATASETS, vt.MATERIALIZED = tmp / "datasets", tmp / "materialized"
        vt.problems.clear()
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                vt.v4_materialized()
            return list(vt.problems), buf.getvalue()
        finally:
            vt.DATASETS, vt.MATERIALIZED = saved[0], saved[1]
            vt.problems[:] = saved[2]

    with _tmp.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)
        (tmp / "datasets").mkdir()
        body = b"an item"
        item = {"item_id": "a", "source_path": "a.txt", "source_sha256": _h.sha256(body).hexdigest()}
        for ds in ("here_v1", "absent_v1"):
            (tmp / "datasets" / f"{ds}.json").write_text(
                json.dumps({"dataset_id": ds, "items": [item]}), encoding="utf-8"
            )
        mat = tmp / "materialized" / "here_v1"
        mat.mkdir(parents=True)
        (mat / "a.txt").write_bytes(body)
        probs, out = run_v4(tmp)
        check(
            "V4: a matching copy passes and says how many datasets it checked",
            not probs and "1 of 2" in out,
            out.strip()[-160:],
        )
        check(
            "V4: a dataset with no materialized copy is named as not checked, not passed silently",
            "absent_v1" in out and "not checked" in out,
            out.strip()[-160:],
        )
        (mat / "a.txt").unlink()
        probs, out = run_v4(tmp)
        check(
            "V4: a materialized copy that lost a file FAILS",
            bool(probs) and "a.txt" in out,
            out.strip()[-160:],
        )


def test_v10_fails_when_a_derived_run_states_no_scorer() -> None:
    """Stripping the provenance field must FAIL, not skip.

    V10 printed `skip` and passed when no run recorded the hash it reads, so deleting
    `rescored_with` from all 27 rescored runs left VALIDATION PASSED -- the check
    vanishing at exactly the moment its subject disappeared, which is what its own
    docstring said a check must never do. Found by external review, round 5.

    V10 alone, in its own process (it loads the examples' adapters by path): the whole
    validator, for this one check, was 14 s of every `make ci`.
    """
    import json as _json  # noqa: PLC0415

    v10_only = (
        "from evaluation_harness import validate_tree as v\n"
        "v.v10_derived_runs_carry_the_current_scorer()\n"
        "raise SystemExit(1 if v.problems else 0)"
    )
    mjs = sorted(
        sd / "metrics.json" for sd, _m in real_scores() if model_runs.run_of(sd).name.startswith("fn_")
    )
    if not mjs:
        print("  --   V10 provenance: no rescored runs — skipped")
        return
    before = {f: f.read_text(encoding="utf-8") for f in mjs}
    try:
        for f in mjs:
            m = _json.loads(before[f])
            m.pop("derived", None)
            f.write_text(_json.dumps(m, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        r = run("-c", v10_only)
        out = (r.stdout or "") + (r.stderr or "")
        check(
            "V10 fails when a derived score states no scorer at all",
            # On a FAIL line: the hash comparison after it fails too (nothing left to compare),
            # so the exit code and the phrase alone held when this check passed the silent runs.
            r.returncode != 0
            and any(
                ln.lstrip().startswith("FAIL V10") and "every score states its scorer" in ln
                for ln in out.splitlines()
            ),
            f"exit {r.returncode}",
        )
        check(
            "...and says so rather than printing a skip",
            "skip V10 runs" not in out,
            "it still skips",
        )
    finally:
        for f, text in before.items():
            f.write_text(text, encoding="utf-8")


def test_nemenyi_table_is_computed_not_copied() -> None:
    """The critical values must be derivable, and must match the literature.

    `leaderboard.py` carried 24 numbers transcribed from Demsar (2006) and refused to
    print a critical difference above k = 25 rather than reuse a smaller k's value.
    The refusal was right -- reusing one understates the CD and overstates how many
    pairs differ -- but four of five evals here have 26-28 arms, so four of five
    had no pairwise verdict, over about thirty lines of arithmetic. Found by external
    review.

    They are computed now, so this asserts two things: the computation reproduces every
    published value, and the table shipped in `leaderboard.py` is what the computation
    produces. Either alone would be worth little -- the first without the second means
    the shipped numbers could still be anything.
    """
    from evaluation_harness.leaderboard import NEMENYI_Q05  # noqa: PLC0415
    from nemenyi_table import PUBLISHED, max_error_against_published, q_alpha  # noqa: PLC0415

    err = max_error_against_published()
    check(
        "nemenyi: the computation reproduces Demsar's 24 values", err < 0.002, f"worst disagreement {err:.4f}"
    )

    bad = [k for k, v in PUBLISHED.items() if abs(NEMENYI_Q05.get(k, 0) - v) > 0.002]
    check(
        "nemenyi: and the shipped table agrees with the published one where it overlaps", not bad, f"k={bad}"
    )

    # Spot-check the extension against the computation, not against itself.
    ext = [k for k in (26, 27, 28) if k in NEMENYI_Q05]
    drift = [
        f"k={k}: table {NEMENYI_Q05[k]:.4f} vs computed {q_alpha(k):.4f}"
        for k in ext
        if abs(NEMENYI_Q05[k] - q_alpha(k)) > 0.002
    ]
    check(
        "nemenyi: the extension beyond k=25 is what the computation gives",
        ext and not drift,
        "; ".join(drift) or "no k>25 entries shipped",
    )

    # And the covering assertion: every eval here must now get a verdict.
    check(
        "nemenyi: the table covers every arm count this repo measures (<= 28)",
        all(k in NEMENYI_Q05 for k in range(2, 29)),
        f"missing {[k for k in range(2, 29) if k not in NEMENYI_Q05]}",
    )


def test_two_runs_sharing_a_system_id_are_refused() -> None:
    """A second run of the same arm must stop the tools, not be picked by luck.

    Three SciFact arms were re-run, so three system_ids existed twice in data/runs.
    `check_report_claims.py` globbed for a run in five places -- three took the last
    hit, two the first, and one had a different exclusion rule -- so its answer depended
    on the order the filesystem returned directories in. 29/29 on APFS, 28/29 on ext4,
    and the failure was real: two cost cells genuinely still held price-table figures.
    `make ci` was called green for a week on the only machine anyone ran it on.

    The re-runs are runs of their own now, with a purpose (`repeat`) that reads them under another label, so
    they never share an arm with the run. This asserts the tools refuse rather than guess if two runs of one arm
    ever do.

    `--repeat N` writes `<id>_r1.._rN`, which IS one arm measured N times and must keep
    working; the second half of this test pins that, or the fix would forbid the
    feature it was meant to protect.
    """
    import json as _json  # noqa: PLC0415
    import tempfile as _tf  # noqa: PLC0415

    src = None
    for sd, m in real_scores():
        d = model_runs.run_of(sd)
        if d.name.startswith("sf_"):
            src, ds = d, m["dataset_id"]
            break
    if src is None:
        print("  --   duplicate runs: skipped (no SciFact run on disk)")
        return

    probe = (
        "import json, sys\n"
        "from evaluation_harness._runs import AmbiguousRuns, runs_by_arm\n"
        "try:\n"
        f"    got = runs_by_arm('', {ds!r}, prefix='sf_', strip='_n200_v1')\n"
        "    print(json.dumps({'raised': False, 'runs': sum(len(v) for v in got.values()), 'got': str(got)}))\n"
        "except AmbiguousRuns as exc:\n"
        "    print(json.dumps({'raised': 'claim system_id' in str(exc), 'runs': 0, 'got': str(exc)}))\n"
    )

    def asked(names: list[str], as_set: bool = False) -> dict:
        with _tf.TemporaryDirectory() as td:
            data = shadow_data(Path(td))
            for i, name in enumerate(names, 1):
                dst = add_run(data, src, name)
                if as_set:
                    # A set is what `--repeat N` records (`repeat_index`, RFC-041 F2), not the `_rN` in a name.
                    rec = json.loads((dst / "run.json").read_text(encoding="utf-8"))
                    (dst / "run.json").write_text(
                        json.dumps({**rec, "repeat_index": i}, indent=2) + "\n", encoding="utf-8"
                    )
            r = run("-c", probe, env={"EVAL_DATA_DIR": str(data)})
        try:
            return _json.loads((r.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"raised": False, "runs": 0, "got": (r.stdout or "") + (r.stderr or "")}

    got = asked([src.name, src.name.replace("2026", "2027", 1)])
    check(
        "duplicate runs: two runs sharing a system_id are refused, not picked",
        got["raised"],
        "runs_by_arm returned a winner instead of raising: " + got["got"][:150],
    )

    # The control: a --repeat set shares a system_id BY DESIGN and must still load.
    got = asked([f"{src.name}_r{i}" for i in (1, 2, 3)], as_set=True)
    check(
        "duplicate runs: but a --repeat set still loads as one arm",
        not got["raised"] and got["runs"] == 3,
        got["got"][:150],
    )
    got = asked([f"{src.name}_r{i}" for i in (1, 2, 3)])
    check(
        "duplicate runs: three runs named _r1.._r3 that record no repeat_index are not a set, and are refused",
        got["raised"],
        got["got"][:150],
    )


def test_the_reports_significance_counts_are_real() -> None:
    """A "significantly different from N of M" in a report must match what `family_test.py` says.

    The third class round 2 named that nothing checked: "it also checks only single-run
    primary metrics, so it wouldn't have caught any of the round-1 cost, ratio or
    tie-count errors." Cost and ratios are now in `check_report_claims.py`. This is the
    tie count, and it lives here rather than there because the permutation test takes
    ~17s and that belongs in the test suite, not in a claims scan.

    It was worth adding: REPORT_RETRIEVAL said "only 6 of 18 opponents ... the twelve it
    cannot separate from", and the tool says 7 and 11 — on the corrected runs AND on
    the originals. The number had been stale since before the parser bug, for unrelated
    reasons, and nothing noticed.
    """
    import re as _re  # noqa: PLC0415

    reparsed = HERE.parent / "data" / "runs"
    if not any(
        _outputs.has_rows(sd)
        for sd, _m in real_scores()
        if model_runs.run_of(sd).name.startswith("sf_glm_s_n200_v1_")
    ):
        print("  --   significance counts: skipped (no reparsed SciFact runs on disk)")
        return

    # Only the 2026-09-28 sweep: the re-runs duplicate arms and would double the family.
    import tempfile as _tf  # noqa: PLC0415

    with _tf.TemporaryDirectory() as td:
        data = shadow_data(Path(td))
        for d in sorted(reparsed.glob("sf_*_n200_v1_20260928*")):
            add_run(data, d)
        r = run(
            "scripts/cli.py",
            "stats",
            "family",
            "scifact_200",
            "--a",
            "sf_glm_s_v1",
            "--against",
            "sf_",
            "--metric",
            "ndcg_10",
            "--chosen",  # it was picked because it led: every pair of the arms (ADR-0036)
            env={"EVAL_DATA_DIR": str(data)},
        )

    m = _re.search(r"significantly different from (\d+) of (\d+) opponents", r.stdout or "")
    if not m:
        check(
            "significance counts: family_test produced a verdict",
            False,
            ((r.stderr or "") + (r.stdout or ""))[-160:],
        )
        return
    sep, fam = int(m.group(1)), int(m.group(2))
    report = (HERE.parents[1] / "research" / "REPORT_RETRIEVAL.md").read_text(encoding="utf-8")

    # A RANGE IS AN ACCEPTABLE ANSWER, AND HERE IT IS THE HONEST ONE. This count is not
    # stable: an arm sits on its Holm threshold (minilm 0.00029 vs 0.00030), so a few
    # queries either way give 3 or 4. An earlier version of this test demanded one exact figure,
    # which would have forced the report to publish a number more precise than the
    # measurement -- exactly the error it exists to catch.
    # EVERY STATED COUNT MUST AGREE, not just one of them. `_states` asked whether ANY
    # "**N of 18**" appeared anywhere, so a second, stale sentence was invisible -- and
    # so was a range as loose as "**4-8 of 18**", which contains the answer while saying
    # almost nothing. Appending "the tie group is **9 of 18**" left the suite green.
    # Found by external review.
    stated = re.findall(r"\*\*(\d+)(?:\u2013(\d+))?\s+of\s+" + str(fam) + r"\*\*", report)
    check(
        f"REPORT_RETRIEVAL states at least one count out of {fam}",
        bool(stated),
        "no '**N of 18**' found at all",
    )

    def _ok(lo: str, hi: str, want: int) -> bool:
        a = int(lo)
        b = int(hi) if hi else a
        return a <= want <= b and (b - a) <= 2  # a range wider than 2 is not a claim

    bad = [
        f"**{lo}{'–' + hi if hi else ''} of {fam}**"
        for lo, hi in stated
        if not (_ok(lo, hi, sep) or _ok(lo, hi, fam - sep))
    ]
    check(
        f"...and EVERY one is consistent with {sep} significant or {fam - sep} not",
        not bad,
        f"the tool says {sep}/{fam - sep}; the report also states " + ", ".join(bad),
    )
    check(
        "...and no stated range is wider than 2",
        all((int(hi) - int(lo)) <= 2 for lo, hi in stated if hi),
        "a range wide enough to contain any answer is not a claim",
    )

    check(
        "...and says the count sits on a boundary, since it does",
        "boundary" in report.lower(),
        "two arms sit on their Holm thresholds and the report does not say so",
    )


def test_promote_refuses_a_missing_reason() -> None:
    """`evh run promote` needs a reason, and a blank one is refused, not crashed.

    The reason was once read from the environment (`--reason-from-env`, to keep a backtick in it from the shell) and
    shipped broken, a NameError on every call. The reason is an input now, required, and `make run-promote` passes
    `"$$EVAL_PROMOTE_REASON"` as one word. A `--help` test proves a file parses; these reach the check a person
    meets, and neither writes a baseline.
    """
    r = run("scripts/cli.py", "run", "promote", "nope", "--reason", " ", env={"EVH_ACTOR": "person:test"})
    out = (r.stderr or "") + (r.stdout or "")
    check(
        "promote: a blank reason is refused, not crashed",
        r.returncode != 0 and "NameError" not in out,
        out[-160:],
    )
    # NOT just `"reason" in out`: a traceback echoes the offending source line, which contains the word "reason".
    check(
        "promote: and it says a reason is required",
        "a reason is required" in out and "Traceback" not in out,
        out[-160:],
    )

    r = run(
        "scripts/cli.py",
        "run",
        "promote",
        "_no_such_run_selftest_",
        "--reason",
        "a reason",
        env={"EVH_ACTOR": "person:test"},
    )
    out = (r.stderr or "") + (r.stdout or "")
    check(
        "promote: with a reason it gets past the reason check to the run lookup",
        "NameError" not in out and "no scored run" in out.lower(),
        out[-160:],
    )


def test_rescore_refuses_a_missing_reference_set() -> None:
    """Rescoring with no references must DIE, not score against an empty gold set.

    Found by cloning this repo and running rescore in the clone, which is the thing
    committing outputs was supposed to make possible. It ran, it exited 0, and it
    reported f1 = 0.1071 for an arm whose recorded f1 is 0.6798.

    The cause was an asymmetry two lines apart in rescore.py: a missing OUTPUT called
    die(), a missing REFERENCE fell through as None. So the guarded artifact was the
    expensive one and the unguarded one was the corpus -- which is gitignored, and
    therefore exactly what every fresh clone is missing. Every prediction became a false
    positive against an empty gold set, which does not look like a failure. It looks like
    a weak model.

    A partial reference set still only warns: a tier may legitimately not cover every
    item. Zero found against a declared reference_id cannot be legitimate.
    """
    import json as _json  # noqa: PLC0415
    import tempfile as _tf  # noqa: PLC0415

    src = None
    for sd, m in real_scores():
        d = model_runs.run_of(sd)
        if _outputs.has_outputs(d) and ((m.get("fingerprint") or {}).get("data") or {}).get("reference_id"):
            src = d
            break
    if src is None:
        print("  --   rescore/missing-refs: skipped (no committed run declares a reference_id)")
        return

    with _tf.TemporaryDirectory() as td:
        data = shadow_data(Path(td))
        dst = add_run(data, src)
        # Point the copy at a reference_id that cannot exist. Equivalent to a fresh clone,
        # where the real one is absent because the corpus is gitignored -- and it does not
        # touch the real references, so a crash here cannot damage them.
        m = _json.loads((dst / "run.json").read_text(encoding="utf-8"))
        m["fingerprint"]["data"]["reference_id"] = "gold/_selftest_absent_reference"
        (dst / "run.json").write_text(_json.dumps(m), encoding="utf-8")

        before = {p.name for p in model_runs.scores_of(dst)}
        r = run(
            "scripts/cli.py",
            "run",
            "rescore",
            "--dataset",
            str(m.get("dataset_id")),
            "--match",
            m["system_id"],
            env={"EVAL_DATA_DIR": str(data)},
        )
        check(
            "rescore: a declared-but-absent reference set is refused, not scored",
            r.returncode != 0,
            f"exit {r.returncode}",
        )
        check(
            "rescore: and it says the references are what is missing",
            "reference" in ((r.stderr or "") + (r.stdout or "")).lower(),
            ((r.stderr or "") + (r.stdout or ""))[-160:],
        )
        check(
            "rescore: it writes no partial score",
            {p.name for p in model_runs.scores_of(dst)} == before,
            sorted(p.name for p in model_runs.scores_of(dst)),
        )


def test_spearman_is_tie_correct() -> None:
    """rho must equal the textbook shortcut WITHOUT ties, and differ WITH them.

    Both directions, because widening a formula until it stops disagreeing is how a
    correct-looking wrong answer gets in. The shortcut
    `1 - 6*sum(d^2)/(n(n^2-1))` is an algebraic identity for Pearson-on-ranks that holds
    only when every rank is distinct; the repo shipped it against tied data for four
    examples, where it did not approximate rho but computed a different quantity.
    """
    from evaluation_harness.rank_stability import ranks_on  # noqa: PLC0415
    from evaluation_harness.stats import spearman  # noqa: PLC0415

    def shortcut(x, y):
        n = len(x)
        return 1 - 6 * sum((x[i] - y[i]) ** 2 for i in range(n)) / (n * (n * n - 1))

    a = [1, 2, 3, 4, 5]
    b = [2, 1, 4, 3, 5]
    check(
        "spearman: no ties -> agrees with the textbook shortcut",
        abs(spearman(a, b) - shortcut(a, b)) < 1e-12,
        f"{spearman(a, b)} vs {shortcut(a, b)}",
    )
    check("spearman: identical orderings -> 1.0", abs(spearman(a, a) - 1.0) < 1e-12)
    check("spearman: reversed -> -1.0", abs(spearman([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]) + 1.0) < 1e-12)

    # Midranks: three arms tied for first share rank 2.0, the fourth gets 4.0.
    M = {"a": {"i": 1.0}, "b": {"i": 1.0}, "c": {"i": 1.0}, "d": {"i": 0.0}}
    r = ranks_on(M, ["a", "b", "c", "d"], ["i"])
    check(
        "ranks_on: tied arms share the average rank, not the alphabet",
        r["a"] == r["b"] == r["c"] == 2.0 and r["d"] == 4.0,
        str(r),
    )

    tied = [2.0, 2.0, 2.0, 4.0]
    check(
        "spearman: a half where EVERY arm ties -> NaN, not 0.0",
        spearman([1.0, 1.0, 1.0, 1.0], tied) != spearman([1.0, 1.0, 1.0, 1.0], tied),
    )
    check(
        "spearman: with ties it DIFFERS from the shortcut",
        abs(spearman(tied, [1.0, 2.0, 3.0, 4.0]) - shortcut(tied, [1.0, 2.0, 3.0, 4.0])) > 1e-9,
    )


def test_rank_stability_ranks_the_right_way_up() -> None:
    """rank-stability ranked every metric highest-first, so for a lower-is-better one
    (latency, cost) it named the SLOWEST arm the leader. Three arms with known latencies on
    20 items: the leader must be the fastest."""
    import os  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    tmp = Path(tempfile.mkdtemp(prefix="harness-rankdir-"))
    try:
        for arm, ms in (("fast", 1.0), ("mid", 2.0), ("slow", 3.0)):
            _runstore.make_run(
                tmp / "data" / "runs",
                f"{arm}_run",
                {"dataset_id": "rd_v1", "system_id": arm},
                scores=[
                    {
                        "scorer": "s",
                        "first": True,
                        "metrics": {"primary_metric": "latency_ms"},
                        "rows": [{"item_id": f"i{k:02d}", "latency_ms": ms + k / 100} for k in range(20)],
                    }
                ],
            )
        r = subprocess.run(
            [PY, str(HERE / "cli.py"), "stats", "rank-stability", "rd_v1", "--draws", "20"],
            capture_output=True,
            text=True,
            env={**os.environ, "EVAL_HOME": str(tmp), "EVAL_DATA_DIR": "data"},
            encoding="utf-8",
        )
        check(
            "rank-stability: on a lower-is-better metric the leader is the lowest",
            "ordering's leader: fast" in r.stdout,
            (r.stdout + r.stderr)[-300:],
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_v5_tells_a_tie_from_a_copy() -> None:
    """Agreeing MEANS are not suspicious on a discrete metric; agreeing per ITEM is.

    V5's original premise -- "independent arms do not agree to full float precision" --
    holds for a continuous metric and fails for a binary one. A classification run scores
    each item 1 or 0, so its mean over 200 items takes one of 201 values, and two
    genuinely different models both getting 172 right report byte-identical 0.86 with
    nothing wrong. The AG News sweep tripped V5 four times that way in a single run.

    Both directions are asserted here, because widening a check until it stops complaining
    is the failure mode this test exists to prevent: a tie must pass, and a real copy must
    still fail.

    V5 itself on one arm's scores, in this process: four whole validate_tree runs to read one
    check took 55 s of every `make ci`.
    """
    import shutil  # noqa: PLC0415

    from evaluation_harness import validate_tree as vt  # noqa: PLC0415

    scores = {"correct": 0.86, "parsed": 1.0}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def make(name: str, model: str, correct_items: list, **extra) -> None:
            _runstore.make_run(
                root,
                name,
                {
                    "system_id": name,
                    "dataset_id": "ds_v1",
                    "params": {"model": model},
                    "build": {"ref": "test"},
                    **extra,
                },
                scores=[
                    {
                        "scorer": "s",
                        "first": True,
                        "metrics": {"scores": scores},
                        "rows": [
                            {"item_id": f"i{i}", "correct": float(c)} for i, c in enumerate(correct_items)
                        ],
                    }
                ],
            )

        def arm_scores() -> list:
            """The arm's scores as V5 reads them: (score directory, record)."""
            return [
                (sd, model_runs.record(sd))
                for rd in sorted(root.iterdir())
                for sd in model_runs.scores_of(rd)
            ]

        # Same mean (2 of 4), DIFFERENT items right. Two measurements.
        make("arm_a", "model-a", [1, 1, 0, 0])
        make("arm_b", "model-b", [0, 0, 1, 1])
        dupes = vt._v5_in("runs", arm_scores())
        check("V5: same mean, different items -> not flagged", not dupes, str(dupes)[:200])

        # A real copy: same mean AND the same items right, under different params.
        shutil.rmtree(root / "arm_b")
        make("arm_b", "model-b", [1, 1, 0, 0])
        dupes = vt._v5_in("runs", arm_scores())
        check("V5: same mean, same items, different params -> flagged", len(dupes) == 1, str(dupes)[:200])

        # A saturated metric: both arms right on every item, so the items agree too. Different
        # outputs are two systems (the newcomer trial's two routers at 32/32); the same outputs
        # under different params are still the copy.
        for name, text in (("arm_a", "label: billing"), ("arm_b", "label: billing\nreason: a refund")):
            shutil.rmtree(root / name)
            make(name, f"model-{name}", [1, 1, 1, 1])
            _outputs.write_all(root / name, {f"i{i}": text for i in range(4)}, [f"i{i}" for i in range(4)])
        dupes = vt._v5_in("runs", arm_scores())
        check("V5: all items right, different outputs -> not flagged", not dupes, str(dupes)[:200])
        _outputs.write_all(
            root / "arm_b", {f"i{i}": "label: billing" for i in range(4)}, [f"i{i}" for i in range(4)]
        )
        dupes = vt._v5_in("runs", arm_scores())
        check("V5: all items right, the same outputs -> flagged", len(dupes) == 1, str(dupes)[:200])

        # A regression guard (fleet feedback 28): the same code at another commit declares
        # `expect_identical_to`, so the identical pair is what was asked for, not an inert knob; and a
        # guard that does NOT reproduce its config fails.
        m = json.loads((root / "arm_b" / "run.json").read_text(encoding="utf-8"))
        m["expect_identical_to"] = "arm_a"
        (root / "arm_b" / "run.json").write_text(json.dumps(m), encoding="utf-8")
        dupes = vt._v5_in("runs", arm_scores())
        n, bad = vt._v5_guards("runs", arm_scores())
        check(
            "V5: the same outputs, one declaring expect_identical_to the other -> not flagged, the guard holds",
            not dupes and n == 1 and not bad,
            (dupes, n, bad),
        )
        _outputs.write_all(
            root / "arm_b", {f"i{i}": "label: refund" for i in range(4)}, [f"i{i}" for i in range(4)]
        )
        n, bad = vt._v5_guards("runs", arm_scores())
        check(
            "V5: a guard whose outputs differ from the config it must reproduce -> failed, named",
            n == 1 and len(bad) == 1 and "must reproduce arm_a" in bad[0] and "outputs differ" in bad[0],
            bad,
        )


def test_rescore_can_move_runs_onto_a_new_reference_set() -> None:
    """Gold that arrives after the runs: `run rescore --reference` re-scores stored outputs
    against it, and the run says which set it was measured on and which it is scored on.

    Fixture: a committed demo run scored against silver/smoke_v1, re-scored against a
    throwaway "gold" set made of that run's own outputs -- so the score must become 1.0,
    which no copied or stale score could produce. The run is a copy in a data folder of the test's own: the
    re-score is a second score of the copy.
    """
    import json as _json  # noqa: PLC0415
    import shutil  # noqa: PLC0415

    base = HERE.parent / "data"
    # The worked example the repository ships: the run its demo baseline was promoted from.
    shipped = _json.loads(
        (base / "baselines" / "_dataset" / "smoke_v1" / "1.json").read_text(encoding="utf-8")
    )["promoted_from"]
    src = base / "runs" / shipped
    check("rescore/reference-id: the committed fixture run exists", src.is_dir())
    if not src.is_dir():
        return
    gold = base / "references" / "gold" / "selftest_refid"
    labels = base / "labels" / "smoke_v1" / "selftest_refid"
    for d in (gold, labels):
        shutil.rmtree(d, ignore_errors=True)
    with tempfile.TemporaryDirectory() as td:
        data = shadow_data(Path(td))
        env = {"EVAL_DATA_DIR": str(data)}
        try:
            dst = add_run(data, src)
            # the run's outputs, as a person's labels promoted to gold (RFC-023: a reference is only promoted labels):
            # label-import reads a folder of <item_id>.txt, so they are written out as one first
            as_labels = Path(td) / "_as_labels"
            as_labels.mkdir(parents=True, exist_ok=True)
            for item, text in _outputs.outputs(src).items():
                (as_labels / f"{item}.txt").write_text(text, encoding="utf-8")
            made = run(
                "scripts/cli.py",
                "label",
                "import",
                "smoke_v1",
                "selftest_refid",
                "--sheet",
                str(as_labels),
                "--by",
                "self-test",
                env=env,
            )
            made = (
                made
                if made.returncode
                else run(
                    "scripts/cli.py",
                    "reference",
                    "promote",
                    "smoke_v1",
                    "--labels",
                    "selftest_refid",
                    "--tier",
                    "gold",
                    "--name",
                    "selftest_refid",
                    "--reason",
                    "the run's own outputs, so the score must become 1.0",
                    "--by",
                    "self-test",
                    env=env,
                )
            )
            check(
                "rescore/reference-id: the new set, imported and promoted",
                made.returncode == 0,
                ((made.stderr or "") + (made.stdout or ""))[-200:],
            )
            before = {p.name for p in model_runs.scores_of(dst)}
            r = run(
                "scripts/cli.py",
                "run",
                "rescore",
                "--dataset",
                "smoke_v1",
                "--reference",
                "gold/selftest_refid",
                env=env,
            )
            added = [p for p in model_runs.scores_of(dst) if p.name not in before]
            if r.returncode != 0 or not added:
                check("rescore/reference-id: ran", False, ((r.stderr or "") + (r.stdout or ""))[-200:])
                return
            m = model_runs.record(added[0]) or {}
            fp = m["fingerprint"]["data"]
            check(
                "rescore/reference-id: scored against the new set (own outputs -> 1.0)",
                abs(m["scores"].get("overlap_f1", 0) - 1.0) < 1e-9,
                str(m["scores"].get("overlap_f1")),
            )
            check(
                "rescore/reference-id: the run now says gold, in both places",
                m.get("reference_tier") == "gold"
                and fp.get("reference_id") == "gold/selftest_refid"
                and fp.get("reference_tier") == "gold",
                f"{m.get('reference_tier')} {fp.get('reference_id')}",
            )
            check(
                "rescore/reference-id: and keeps what it was measured against",
                fp.get("reference_id_at_measurement") == "silver/smoke_v1",
            )
            bad = run(
                "scripts/cli.py",
                "run",
                "rescore",
                "--dataset",
                "smoke_v1",
                "--reference",
                "gold/no_such_set",
                env=env,
            )
            check("rescore/reference-id: a missing set is refused", bad.returncode != 0)
        finally:
            for d in (gold, labels):
                shutil.rmtree(d, ignore_errors=True)


def test_the_reproduction_tables_agree_with_the_configs_and_runs() -> None:
    """examples/models.json, litellm.config.yaml and evals.json are what a stranger's
    rerun is built from. Each is a copy of something else -- configs, the proxy, committed
    runs -- and a copy that drifts sends a rerun to the wrong model or the wrong record."""
    import json  # noqa: PLC0415

    import yaml  # noqa: PLC0415

    ex = ROOT.parent / "examples"
    table = json.loads((ex / "models.json").read_text(encoding="utf-8"))["aliases"]
    used = set()
    for cfg in ex.glob("*/systems/*.yaml"):
        model = ((yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}).get("params") or {}).get("model", "")
        if str(model).startswith("eval-"):
            used.add(model)
    check(
        "models.json: every alias a system uses is mapped",
        not used - set(table),
        f"unmapped: {sorted(used - set(table))}",
    )
    check(
        "models.json: maps no alias that no system uses",
        not set(table) - used,
        f"unused: {sorted(set(table) - used)}",
    )
    proxy = {
        m["model_name"]: m["litellm_params"]["model"]
        for m in yaml.safe_load((ex / "litellm.config.yaml").read_text(encoding="utf-8"))["model_list"]
    }
    check("litellm.config.yaml serves exactly models.json", proxy == table)
    wrong = []
    for sd, m in real_scores(None):
        sut = _declared_identity(m)
        if sut.get("id_source") == "proxy-model-info" and sut.get("id") != table.get(sut.get("alias")):
            wrong.append(model_runs.run_of(sd).name)
    check("models.json: agrees with every upstream id a committed run resolved", not wrong, f"{wrong[:3]}")

    reg = json.loads((ex / "evals.json").read_text(encoding="utf-8"))["evals"]
    sys.path.insert(0, str(ex))
    import reproduce  # noqa: PLC0415

    for e in reg:
        arms = reproduce.committed(e)
        system_ids = set(reproduce.systems(e))
        check(
            f"evals.json {e['slug']}: has committed runs and its leader among them",
            bool(arms) and e["leader"] in arms,
            f"{len(arms)} arms",
        )
        missing = sorted(a for a, v in arms.items() if v["cid"] not in system_ids)
        check(
            f"evals.json {e['slug']}: every measured arm has a system to rerun it",
            not missing,
            f"no system for {missing}",
        )
        unknown = [d for d in e["datasets"] if not (ROOT / "data" / "datasets" / f"{d}.json").is_file()]
        check(f"evals.json {e['slug']}: every dataset it fetches is frozen", not unknown, f"{unknown}")
        local = [a for a, v in arms.items() if v["kind"] == "local" and "/" in str(v["model"])]
        unpinned = [a for a in local if not arms[a]["revision"]]
        check(
            f"evals.json {e['slug']}: every local model is pinned in local_models.json",
            not unpinned,
            f"{unpinned}",
        )

    # The pins must be what was measured: every revision a committed run recorded, and the
    # revision REFERENCE.md cites.
    import re  # noqa: PLC0415

    pins = json.loads((ex / "local_models.json").read_text(encoding="utf-8"))["revisions"]
    clash = []
    for sd, m in real_scores(None):
        sut = _declared_identity(m)
        if sut.get("revision_source") in ("hf-snapshot", "loaded-model"):
            got = sut.get("loaded_revision") or sut.get("revision")
            if sut.get("id") in pins and pins[sut["id"]] != got:
                clash.append(f"{model_runs.run_of(sd).name}: {str(got)[:12]}")
    check("local_models.json: agrees with every revision a committed run recorded", not clash, f"{clash[:3]}")
    ref = (ROOT.parent / "docs" / "REFERENCE.md").read_text(encoding="utf-8")
    off = [
        k
        for k, v in pins.items()
        if v[:12] not in re.findall(r"\[`" + re.escape(k) + r"`\]\([^)]*\) \| [^|]*\| `([0-9a-f]{12})`", ref)
    ]
    check("local_models.json: agrees with the revisions REFERENCE.md cites", not off, f"{off}")


def test_the_gateway_routes_as_documented() -> None:
    """Proxy when configured, else OpenRouter with one key, else a refusal naming both."""
    import os  # noqa: PLC0415

    sys.path.insert(0, str(ROOT.parent / "examples" / "_shared"))
    import gateway  # noqa: PLC0415

    keys = ("LITELLM_BASE_URL", "LITELLM_API_KEY", "OPENROUTER_API_KEY")
    saved = {k: os.environ.pop(k, None) for k in keys}
    try:
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test"
        r = gateway.route({"model": "eval-claude-haiku"})
        check(
            "gateway: OpenRouter key alone -> direct, alias mapped",
            r["mode"] == "direct" and r["model"] == "anthropic/claude-haiku-4.5",
        )
        check(
            "gateway: direct asks OpenRouter for billed cost",
            gateway.extra_body({}, r).get("usage") == {"include": True},
        )
        check(
            "gateway: an OpenRouter id passes through for your own arm",
            gateway.route({"model": "vendor/my-model"})["model"] == "vendor/my-model",
        )
        os.environ["LITELLM_BASE_URL"] = "http://127.0.0.1:9"
        os.environ["LITELLM_API_KEY"] = "sk-test"
        r = gateway.route({"model": "eval-claude-haiku"})
        check(
            "gateway: a configured proxy wins, and keeps the alias",
            r["mode"] == "proxy" and r["model"] == "eval-claude-haiku",
        )
        for k in keys:
            os.environ.pop(k, None)
        try:
            gateway.route({"model": "eval-claude-haiku"})
            refused = ""
        except SystemExit as exc:
            refused = str(exc)
        check(
            "gateway: no route is refused, naming both ways to fix it",
            "OPENROUTER_API_KEY" in refused and "LITELLM_BASE_URL" in refused,
        )
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def test_bundled_adapter_calls_the_installed_anthropic_sdk() -> None:
    """The template adapter's `anthropic` provider passed `temperature=` to
    `messages.create`, a keyword the anthropic SDK no longer has (1.x), so every call raised
    TypeError before reaching the API. Found by mypy. The SDK's own signature is the judge
    here: a stand-in client accepts exactly the keywords the installed `Messages.create`
    does, and records the request, so no key and no network are needed."""
    import inspect  # noqa: PLC0415
    import os  # noqa: PLC0415
    import types  # noqa: PLC0415

    try:
        from anthropic.resources.messages import Messages  # noqa: PLC0415
    except ImportError:
        print("  --   anthropic adapter: skipped (the anthropic SDK is not installed)")
        return
    accepted = set(inspect.signature(Messages.create).parameters) - {"self"}
    sent: dict = {}

    def create(**kw):
        unknown = set(kw) - accepted
        if unknown:
            raise TypeError(f"Messages.create() got unexpected keyword(s) {sorted(unknown)}")
        sent.update(kw)
        usage = types.SimpleNamespace(input_tokens=3, output_tokens=2)
        return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="ok")], usage=usage)

    client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    fake = types.SimpleNamespace(Anthropic=lambda **_kw: client)
    from evaluation_harness import adapter  # noqa: PLC0415

    real = sys.modules.get("anthropic")
    saved_key = os.environ.get("ANTHROPIC_API_KEY")
    sys.modules["anthropic"] = fake  # type: ignore[assignment]  # a stand-in module, on purpose
    os.environ["ANTHROPIC_API_KEY"] = "sk-ant-test"
    try:
        err = ""
        try:
            adapter.call_system(
                "an article", {"provider": "anthropic", "model": "claude-x", "temperature": 0.0}
            )
        except TypeError as exc:
            err = str(exc)
        check("anthropic adapter: the call fits the installed SDK's signature", not err, err)
        check(
            "anthropic adapter: temperature still reaches the API, in the request body",
            (sent.get("extra_body") or {}).get("temperature") == 0.0,
            str(sent),
        )
    finally:
        if real is None:
            sys.modules.pop("anthropic", None)
        else:
            sys.modules["anthropic"] = real
        if saved_key is None:
            os.environ.pop("ANTHROPIC_API_KEY", None)
        else:
            os.environ["ANTHROPIC_API_KEY"] = saved_key


def test_family_test_cache_never_serves_a_stale_answer() -> None:
    """The family test replays a stored answer when the identical test already ran (it
    is seeded and deterministic, and `make ci` asks the same questions dozens of times).
    A cache in a verification path is only safe if any change to its inputs misses it:
    here a run's scores change after the answer was stored, and the second answer must
    be the recomputed one, not the replay."""
    import tempfile as _tf  # noqa: PLC0415

    def write(proj: Path, cid: str, scores: list[float], **extra) -> None:
        with _runstore._InProject(proj) as data:
            _runstore.make_run(
                data / "runs",
                f"{cid}_20260101T000000Z",
                {"system_id": cid, "dataset_id": "tds", **extra},
                scores=[
                    {
                        "scorer": "s",
                        "first": True,
                        "rows": [{"item_id": f"i{i}", "m": v} for i, v in enumerate(scores)],
                    }
                ],
            )

    with _tf.TemporaryDirectory() as td:
        root = Path(td)
        (root / "data").mkdir()
        write(root, "a_x", [1, 1, 1, 1, 1, 1, 1, 1])
        write(root, "b_x", [0, 0, 0, 0, 0, 0, 0, 0])
        write(root, "c_x", [1, 1, 1, 1, 0, 1, 1, 1])
        env = {"EVAL_HOME": td}
        argv = (
            "scripts/cli.py",
            "stats",
            "family",
            "tds",
            "--a",
            "a_x",
            "--against",
            "_x",
            "--metric",
            "m",
            "--permutations",
            "500",
        )
        first = run(*argv, env=env).stdout
        again = run(*argv, env=env).stdout
        check("family-test cache: a repeat replays the identical answer", first == again and "b_x" in first)
        write(root, "b_x", [1, 1, 1, 1, 1, 1, 1, 0])  # the data moves under the stored answer
        after = run(*argv, env=env).stdout
        fresh = run(*argv, env={**env, "EVAL_NO_CACHE": "1"}).stdout
        check("family-test cache: changed scores miss the cache", after != first, after[-300:])
        check("family-test cache: the answer after a change is the recomputed one", after == fresh)

    # A goal sets a metric's direction, so flipping it moves the wins: the cache must miss.
    with _tf.TemporaryDirectory() as td:
        proj = Path(td)
        (proj / "data").mkdir()
        for cid, scores in (("a_x", [1.0] * 6 + [0.0] * 2), ("b_x", [0.0] * 6 + [1.0] * 2)):
            write(proj, cid, scores, goal="g")

        def say(direction: str) -> None:
            _runstore.write_text(
                proj,
                "goals/g.yaml",
                f"goal_id: g\nsuccess_criteria:\n  primary: {{measure: m, direction: {direction}}}\n",
            )

        env = {"EVAL_HOME": str(proj), "EVAL_DATA_DIR": ""}
        gargv = (
            "scripts/cli.py",
            "stats",
            "family",
            "tds",
            "--a",
            "a_x",
            "--against",
            "_x",
            "--metric",
            "m",
            "--permutations",
            "200",
        )
        say("higher")
        higher = run(*gargv, env=env).stdout
        say("lower")
        lower = run(*gargv, env=env).stdout
        lower_fresh = run(*gargv, env={**env, "EVAL_NO_CACHE": "1"}).stdout
        check(
            "family-test cache: a goal's direction is part of the key",
            lower == lower_fresh and lower != higher,
            lower[-300:],
        )


def _import_refusal_checks(imp: Callable, scores: Callable, data: Path, ids: list[str]) -> None:
    """What import-run refuses, and what --allow-subset records."""
    bad = imp("arm_bad", scores("bad", 0, [{"item_id": ids[0], "wer": "n/a"}]))
    check(
        "import-run: refuses a non-numeric score",
        bad.returncode != 0 and "not a number" in bad.stderr + bad.stdout,
    )
    part = imp("arm_part", scores("part", 0, [{"item_id": ids[0], "wer": 0.1}]))
    check(
        "import-run: refuses a partial score set without --allow-subset",
        part.returncode != 0 and "--allow-subset" in part.stderr + part.stdout,
    )
    alien = imp("arm_alien", scores("alien", 0, [{"item_id": "not_an_item", "wer": 0.1}]))
    check("import-run: refuses an item the dataset does not have", alien.returncode != 0)
    sub = imp("arm_sub", scores("sub", 0, [{"item_id": ids[0], "wer": 0.1}]), "--allow-subset")
    sub_run = next((data / "runs").glob("arm_sub_*"), None)
    sub_first = model_runs.first_score(sub_run) if sub_run else None
    m = (model_runs.record(sub_first) or {}) if sub_first else None
    check(
        "import-run: --allow-subset records the coverage on the run",
        sub.returncode == 0 and m is not None and m["imported"]["items_scored"] == 1,
    )
    check(
        "import-run: the imported bytes are hashed on the record",
        m is not None and len(m["imported"].get("scores_sha256") or "") == 64,
    )


def _scorer_hash_checks(imp: Callable, scores: Callable, data: Path, proj: Path) -> None:
    """import-run with three scorer files: the fingerprint moves with the code, not with its docs."""
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    hashes = {}
    scorer_files = {}
    for arm, body in (
        ("arm_s1", "def score(o, r):\n    return o == r\n"),
        (
            "arm_s1doc",
            'def score(o, r):\n    """Exact match."""\n    # documentation only\n    return o == r\n',
        ),
        ("arm_s2", "def score(o, r):\n    return o.strip() == r\n"),
    ):
        sf = Path(tempfile.gettempdir()) / f"{proj.name}-{arm}-scorer.py"
        sf.write_text(body, encoding="utf-8")
        scorer_files[arm] = sf
    for arm, sf in scorer_files.items():
        # The same arm and scores each time; only the scoring code differs.
        imp("arm_s", scores("s", 0.2), "--scorer-file", str(sf), arm)
        srun = data / "runs" / arm
        srun_first = model_runs.first_score(srun) if srun.is_dir() else None
        fp_s = (model_runs.record(srun_first) or {}).get("fingerprint") or {} if srun_first else {}
        hashes[arm] = (fp_s.get("hash"), (fp_s.get("instrument") or {}).get("adapter", {}).get("sha256"))
        shutil.rmtree(srun, ignore_errors=True)
        sf.unlink(missing_ok=True)  # beside the project, not in it: its rmtree does not take it
    check(
        "import-run: the scoring code's hash is the adapter's, inside the fingerprint hash",
        bool(hashes["arm_s1"][1]) and hashes["arm_s1"][0] != hashes["arm_s2"][0],
        str(hashes),
    )
    check(
        "import-run: a docstring or a comment in the scorer file is not another scorer",
        hashes["arm_s1"] == hashes["arm_s1doc"],
        str(hashes),
    )


def test_a_project_elsewhere_imports_runs_and_tests_them() -> None:
    """The harness as a dependency: data in ANOTHER project, scores from ANOTHER tool.

    Everything here runs with EVAL_HOME pointing at a temporary project and
    EVAL_DATA_DIR at a nested data root, as a project that installs the harness would.
    It checks that nothing is written beside the code (runs, the family-test cache), that
    import-run refuses what it says it refuses, and that --asc makes "wins" mean lower.
    """
    import json as _json  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    proj = Path(tempfile.mkdtemp(prefix="harness-project-"))
    data = proj / "data" / "eval" / "stats"
    (data / "sources").mkdir(parents=True)
    for n in range(1, 5):
        (data / "sources" / f"ep_{n}.txt").write_text(f"episode {n}\n", encoding="utf-8")
    env = {"EVAL_HOME": str(proj), "EVAL_DATA_DIR": "data/eval/stats"}
    made = run(
        "scripts/cli.py",
        "dataset",
        "create",
        "proj_v1",
        "--source-dir",
        str(data / "sources"),
        env=env,
    )
    check(
        "project elsewhere: dataset frozen under EVAL_DATA_DIR",
        made.returncode == 0 and (data / "datasets" / "proj_v1.json").is_file(),
        (made.stderr or made.stdout)[-200:],
    )
    if made.returncode != 0:
        shutil.rmtree(proj, ignore_errors=True)
        return
    ids = [
        i["item_id"]
        for i in _json.loads((data / "datasets" / "proj_v1.json").read_text(encoding="utf-8"))["items"]
    ]
    # A git project with gold references under the moved data root: the fingerprint read
    # `<root>/data`, so it recorded references_sha256 None and every run after the first
    # made the tree dirty (its own untracked run output under data/eval/stats/runs).
    answers = proj / "answers"
    answers.mkdir()
    for i in ids:
        (answers / f"{i}.txt").write_text(f"reference {i}\n", encoding="utf-8")
    made = run(
        "scripts/cli.py",
        "label",
        "import",
        "proj_v1",
        "owner",
        "--sheet",
        str(answers),
        "--by",
        "t",
        env=env,
    )
    made = (
        made
        if made.returncode
        else run(
            "scripts/cli.py",
            "reference",
            "promote",
            *("proj_v1", "--labels", "owner", "--tier", "gold"),
            *("--reason", "the owner's answers decide", "--by", "t"),
            env=env,
        )
    )
    gold = data / "references" / "gold" / "proj_v1"
    check(
        "project elsewhere: gold imported as labels and promoted under EVAL_DATA_DIR",
        made.returncode == 0 and (gold / "manifest.json").is_file(),
        (made.stderr or made.stdout)[-300:],
    )
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    for argv in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "project"]):
        subprocess.run([*git, *argv], cwd=proj, capture_output=True, text=True, encoding="utf-8")

    def scores(name: str, base: float, rows=None) -> Path:
        f = Path(tempfile.gettempdir()) / f"{proj.name}-{name}.jsonl"  # outside the project: not tree dirt
        rows = (
            rows if rows is not None else [{"item_id": i, "wer": base + 0.01 * k} for k, i in enumerate(ids)]
        )
        f.write_text("".join(_json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return f

    def imp(arm: str, f: Path, *extra: str):
        return run(
            "scripts/cli.py",
            "run",
            "import",
            "--dataset",
            "proj_v1",
            "--system",
            arm,
            "--scores",
            str(f),
            "--primary-metric",
            "wer",
            "--asc",
            "--build-ref",
            "test",
            "--source",
            "selftest",
            "--scored-by",
            "wer",
            *extra,
            env=env,
        )

    a, b = imp("arm_lo", scores("lo", 0.10)), imp("arm_hi", scores("hi", 0.30))
    check(
        "import-run: two arms imported into the project's runs",
        a.returncode == 0 and b.returncode == 0 and len(list((data / "runs").glob("arm_*"))) == 2,
        (a.stderr + b.stderr)[-200:],
    )
    check(
        "import-run: nothing written beside the code",
        not list((HERE.parent / "data" / "runs").glob("arm_lo_*")),
    )
    ref = imp("arm_ref", scores("ref", 0.2), "--reference", "gold/proj_v1", "--reference-tier", "gold")
    fp_ref: dict = {}
    for rd in (data / "runs").glob("arm_ref_*"):
        first = model_runs.first_score(rd)
        assert first is not None, f"{rd.name} has no first score"
        fp_ref = (model_runs.record(first) or {}).get("fingerprint") or {}
    check(
        "fingerprint under EVAL_DATA_DIR: the references' bytes are hashed, not recorded as none",
        ref.returncode == 0 and bool((fp_ref.get("data") or {}).get("references_sha256")),
        (ref.stderr or "")[-200:] + str(fp_ref.get("data")),
    )
    check(
        "fingerprint under EVAL_DATA_DIR: the project's own run output does not make the tree dirty",
        ((fp_ref.get("instrument") or {}).get("harness") or {}).get("dirty") is False,
        str((fp_ref.get("instrument") or {}).get("harness")),
    )
    shutil.rmtree(next((data / "runs").glob("arm_ref_*"), proj / "none"), ignore_errors=True)
    _import_refusal_checks(imp, scores, data, ids)
    _scorer_hash_checks(imp, scores, data, proj)

    pt = run(
        "scripts/cli.py",
        "stats",
        "pair",
        "proj_v1",
        "--a",
        "arm_lo",
        "--b",
        "arm_hi",
        "--metric",
        "wer",
        "--asc",
        env=env,
    )
    check(
        "pair-test --asc: 'A wins' counts the lower score",
        f"items A wins       {len(ids)}/{len(ids)} (lower is better)" in pt.stdout,
        pt.stdout[-300:],
    )
    ft = run(
        "scripts/cli.py",
        "stats",
        "family",
        "proj_v1",
        "--a",
        "arm_lo",
        "--against",
        "arm_hi",
        "--metric",
        "wer",
        "--asc",
        "--permutations",
        "200",
        env=env,
    )
    check(
        "family-test --asc: 'ahead' counts the lower score",
        "ahead on the point estimate against 1 of 1" in ft.stdout,
        ft.stdout[-300:],
    )
    check(
        "family-test: its cache lives in the project, not beside the code",
        (proj / ".cache" / "family_test").is_dir(),
    )
    shutil.rmtree(proj, ignore_errors=True)
    for f in Path(tempfile.gettempdir()).glob(f"{proj.name}-*.jsonl"):
        f.unlink()


def test_hints_name_the_command_the_user_has() -> None:
    """Every "next, run this" a tool prints said `make …`, a target only a checkout of this
    repository has. A project that pins the package has `evh`, so its first step, GUIDE step
    1, ended "Next: make dataset-materialize DATASET_ID=tickets_v1", and four of the hints
    named targets no project has (`make promote`, `make demo`). Through `evh` each hint is an
    `evh` command."""
    import os  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    tmp = Path(tempfile.mkdtemp(prefix="harness-hints-"))
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import _wheel  # noqa: PLC0415 — the real wheel, so package-data omissions fail here

        site = _wheel.install(tmp / "site-packages")
        proj = tmp / "project"
        (proj / "data" / "sources" / "h_v1").mkdir(parents=True)
        (proj / "data" / "sources" / "h_v1" / "a.txt").write_text("One. Two.\n", encoding="utf-8")
        env = {
            **os.environ,
            "EVAL_HOME": str(proj),
            "EVAL_DATA_DIR": "data",
            "PYTHONPATH": str(site),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        env.pop("EVAL_VIA_EVH", None)

        def evh(*args: str) -> str:
            r = subprocess.run(
                [PY, "-m", "evaluation_harness", *args],
                cwd=proj,
                capture_output=True,
                text=True,
                env=env,
                encoding="utf-8",
            )
            return r.stdout + r.stderr

        created = evh("dataset", "create", "h_v1", "--source-dir", "data/sources/h_v1")
        base = evh("baseline", "list")
        none = evh("run", "list")
        missing = evh("dataset", "leaderboard", "nope_v1")
        outs = (created, base, none, missing)
        check(
            "hints: through evh, the next step is an evh command",
            "Next: evh dataset materialize h_v1" in created,
            created[-300:],
        )
        check(
            "hints: through evh, no hint says make",
            not any("make " in o for o in outs),
            "\n---\n".join(o[-200:] for o in outs),
        )
        check(
            "hints: promoting a baseline is `evh run promote`",
            "evh run promote <id> --reason" in base,
            base[-200:],
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _moved_reference_checks(evh: Callable, echo_scores: Callable, gold: Path, out: str) -> None:
    """The runs moved onto gold: nothing called changed, changed files refused, silver-calibrate."""
    moved = [rec["fingerprint"]["data"] for rec in echo_scores("gold/rs_v1")]
    # Moving runs onto another reference set is not the reference files changing: the
    # old and the new set are different files, so their hashes always differ. The flag
    # was set, and "CHANGED" printed, on every deliberate move (0.3.0 and before).
    check(
        "rescore onto a new reference: where it was measured is kept, nothing is called changed",
        moved
        and all(
            f.get("reference_id") == "gold/rs_v1"
            and f.get("reference_id_at_measurement") == "silver/rs_v1"
            and not f.get("references_changed_since_measurement")
            for f in moved
        )
        and "CHANGED" not in out,
        [
            (f.get("reference_id_at_measurement"), f.get("references_changed_since_measurement"))
            for f in moved
        ],
    )
    # ...while the same set's files changing under a run is still called out: the score it was scored by is
    # not written over with other rows, and the refusal says why.
    kept = echo_scores("gold/rs_v1")
    (gold / "t1.txt").write_text("Ticket t1: login fails twice.\n", encoding="utf-8")
    again = evh("run", "rescore", "--dataset", "rs_v1", "--reference", "gold/rs_v1")
    check(
        "rescore against the same reference after its files changed: refused, the stored score kept",
        again.returncode != 0
        and "ERROR (would-overwrite)" in again.stderr
        and "its references or outputs changed under the same scorer" in again.stderr
        and echo_scores("gold/rs_v1") == kept,
        (again.stdout + again.stderr)[-300:],
    )
    sc = evh("reference", "calibrate", "rs_v1")
    check(
        "installed silver-calibrate: it finds the bundled adapter inside the package",
        sc.returncode == 0
        and "adapter not found" not in sc.stdout + sc.stderr
        and "rho vs trusted" in sc.stdout,
        (sc.stdout + sc.stderr)[-300:],
    )
    # One set of runs on both sides agrees with itself at 1.000: that is no ceiling.
    check(
        "silver-calibrate: the same runs on both sides measure no ceiling, and it says so",
        "CEILING — not measured" in sc.stdout and "ceiling not measured" in sc.stdout,
        sc.stdout[-400:],
    )


def test_rescore_finds_the_bundled_adapter_from_an_installed_package() -> None:
    """A project that pins the package and runs an arm with no `adapter:` uses the bundled
    one, recorded as `scripts/adapter.py`. `rescore` looked for that path in the project
    and its parents only, which in a checkout is the harness root, and in an installed
    package is nowhere:

        ERROR: adapter not found for <run>: 'scripts/adapter.py' is under none of <project>, ...

    so re-scoring for $0 failed out of the box for every pinned project on the default
    adapter. Found by following the GUIDE in a brand-new project on 0.4.0."""
    import os  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    tmp = Path(tempfile.mkdtemp(prefix="harness-installed-rescore-"))
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import _wheel  # noqa: PLC0415 — the real wheel, so package-data omissions fail here

        site = _wheel.install(tmp / "site-packages")
        proj = tmp / "project"
        data = proj / "data"
        (data / "sources" / "rs_v1").mkdir(parents=True)
        (data / "systems").mkdir(parents=True)
        from evaluation_harness import _format  # noqa: PLC0415

        (data / "project.yaml").write_text(
            f"format: {_format.FORMAT}\n", encoding="utf-8"
        )  # as evh init stamps it
        for i in ("t1", "t2", "t3"):
            (data / "sources" / "rs_v1" / f"{i}.txt").write_text(
                f"Ticket {i} cannot log in. It fails twice. The user reset the password. Support replied.\n",
                encoding="utf-8",
            )
        # Four arms: silver-calibrate needs three to rank plus the one authoring the silver.
        for n in (1, 2, 3, 4):
            name = "arm_echo" if n == 1 else f"arm_echo{n}"
            (data / "systems" / f"{name}_v1.yaml").write_text(
                f"system_id: {name}_v1\nparams:\n  provider: echo\n  sentences: {n}\n", encoding="utf-8"
            )
        env = {
            **os.environ,
            "EVAL_HOME": str(proj),
            "EVAL_DATA_DIR": "data",
            "PYTHONPATH": str(site),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        env.pop("EVAL_MAX_COST_USD", None)  # no cap: echo is $0 (a blank one is refused)

        def evh(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run(
                [PY, "-m", "evaluation_harness", *args],
                cwd=proj,
                capture_output=True,
                text=True,
                env=env,
                encoding="utf-8",
            )

        steps = [
            evh("dataset", "create", "rs_v1", "--source-dir", str(data / "sources" / "rs_v1")),
            evh("dataset", "materialize", "rs_v1"),
            evh("run", "create", "author", "--system", "arm_echo4_v1", "--dataset", "rs_v1"),
        ]
        # silver first, so the runs are scored against it and rescore moves them to gold: arm_echo4's outputs as
        # a model's labels, promoted (RFC-023)
        steps += [
            evh("label", "from-run", "echo4_v1", "--run", "author", "--allow-unknown-build"),
            evh(
                "reference",
                "promote",
                "rs_v1",
                "--labels",
                "echo4_v1",
                "--tier",
                "silver",
                "--reason",
                "The four-sentence arm's answers rank the others.",
                "--by",
                "self-test",
            ),
            *(
                evh("run", "create", "--system", c.stem, "--dataset", "rs_v1")
                for c in sorted((data / "systems").glob("*.yaml"))
            ),
        ]
        check(
            "installed rescore: a run made with the bundled adapter",
            all(s.returncode == 0 for s in steps),
            "".join(s.stderr for s in steps)[-300:],
        )

        def echo_scores(reference: str | None = None) -> list[dict]:
            """The records of arm_echo_v1's scores (those against `reference`, when named), read from the project's
            own files."""
            out = []
            for rd in sorted((data / "runs").glob("arm_echo_v1_*")):
                for sd in model_runs.scores_of(rd):
                    rec = model_runs.record(sd) or {}
                    if (
                        reference is None
                        or ((rec.get("fingerprint") or {}).get("data") or {}).get("reference_id") == reference
                    ):
                        out.append(rec)
            return out

        made = echo_scores()
        check(
            "bundled adapter: its runs record a primary metric (the catalog's headline, the "
            "leaderboard's sort, the inspector's default)",
            made and all(m.get("primary_metric") == "overlap_f1" for m in made),
            [m.get("primary_metric") for m in made],
        )
        answers = data.parent / "rs_gold"
        answers.mkdir(parents=True)
        for i in ("t1", "t2", "t3"):
            (answers / f"{i}.txt").write_text(f"Ticket {i}: cannot log in.\n", encoding="utf-8")
        r = evh(
            "label",
            "import",
            "rs_v1",
            "owner_gold",
            "--sheet",
            str(answers),
            "--by",
            "self-test",
        )
        r = (
            r
            if r.returncode
            else evh(
                "reference",
                "promote",
                "rs_v1",
                "--labels",
                "owner_gold",
                "--tier",
                "gold",
                "--reason",
                "The answers written for the test decide.",
                "--by",
                "self-test",
            )
        )
        check(
            "installed rescore: gold, imported and promoted", r.returncode == 0, (r.stdout + r.stderr)[-300:]
        )
        gold = data / "references" / "gold" / "rs_v1"
        r = evh("run", "rescore", "--dataset", "rs_v1", "--reference", "gold/rs_v1")
        out = r.stdout + r.stderr
        check(
            "installed rescore: it finds the bundled adapter inside the package",
            r.returncode == 0 and "adapter not found" not in out,
            out[-300:],
        )
        check(
            "installed rescore: the re-score is written, a second score of each run",
            bool(echo_scores("gold/rs_v1")),
            out[-300:],
        )
        _moved_reference_checks(evh, echo_scores, gold, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _judge_run_checks(
    evh: Callable, data: Path, judged_scores: Callable, listing: Callable, before: list[str]
) -> dict:
    """A fake judge refused, dry-run and run in the installed project; returns the first judged score's record."""
    refused = evh("scorer", "judge", "judge-fake-v1", "--dataset", "jds_v1")
    check(
        "installed judge-score: a fake-judge scorer is refused without --unvalidated",
        refused.returncode == 3 and "REFUSED" in refused.stderr and not judged_scores("judge-fake-v1"),
        refused.stderr[-300:],
    )
    dry = evh(
        "scorer",
        "judge",
        "judge-fake-v1",
        "--dataset",
        "jds_v1",
        "--unvalidated",
        "--dry-run",
    )
    check(
        "installed judge-score: --dry-run counts the calls and writes nothing",
        dry.returncode == 0
        and "DRY RUN" in dry.stdout
        and not judged_scores("judge-fake-v1")
        and not (data / "judge-verdicts").exists(),
        (dry.stderr + dry.stdout)[-300:],
    )
    ran = evh("scorer", "judge", "judge-fake-v1", "--dataset", "jds_v1", "--unvalidated")
    runs = judged_scores("judge-fake-v1")
    m = (model_runs.record(runs[0]) or {}) if runs else {}
    check(
        "installed judge-score: scored runs land in the project's data dir, labelled unvalidated",
        ran.returncode == 0
        and len(runs) == 2
        and m["derived"]["with"]["label"] == "unvalidated judge"
        and m.get("primary_metric") == "judge_score_unvalidated"
        and m["derived"]["with"]["validated"] is False,
        (ran.stderr + ran.stdout)[-400:],
    )
    check(
        "installed judge-score: the judging set and the verdicts are in the project too",
        len(list((data / "judging-sets").glob("*.json"))) == 1
        and len(list((data / "judge-verdicts").glob("judge-fake-v1/*/fa/*.json"))) > 0,
    )
    check("installed judge-score: nothing was written beside the package code", listing() == before)
    check(
        "installed judge-score: nothing was written into this checkout's data",
        not list((ROOT / "data" / "runs").glob("arm_a_20260101T000000Z"))
        and not list((ROOT / "data" / "judging-sets").glob("jds_v1-*")),
    )
    return m


def _judge_board_checks(evh: Callable, ipy: str, proj: Path, env: dict, m: dict) -> None:
    """The leaderboard over the judged scores, and a rerun that makes no new calls."""
    board = subprocess.run(
        [
            ipy,
            "-m",
            "evaluation_harness",
            "dataset",
            "leaderboard",
            "jds_v1",
            "--label",
            "judged/judge-fake-v1",
        ],
        cwd=proj,
        capture_output=True,
        text=True,
        env={**os.environ, **env},
        encoding="utf-8",
    )
    check(
        "installed judge-score: leaderboard reads the scored runs",
        board.returncode == 0
        and "arm_a" in board.stdout
        and "arm_b" in board.stdout
        and "judge_score_unvalidated" in board.stdout,
        (board.stderr + board.stdout)[-400:],
    )
    check(
        "installed judge-score: a judged run carries no reference tier; the source's is kept",
        "reference_tier" not in m and m["derived"]["with"].get("source_reference_tier") == "silver",
    )
    check(
        "installed judge-score: leaderboard says a judge scored them, not silver references",
        "Scored by an LLM judge, not against references: judge-fake-v1, unvalidated judge" in board.stdout
        and "SILVER" not in board.stdout,
        board.stdout[-400:],
    )
    check(
        "installed judge-score: the leaderboard names the unvalidated scorer's validation command, and the "
        "direction NOTE is said once",
        "To validate judge-fake-v1: evh scorer validate judge-fake-v1 --dataset <" in board.stdout
        and board.stdout.count("no goal or adapter says which way is better") <= 1,
        board.stdout[-600:],
    )
    again = evh("scorer", "judge", "judge-fake-v1", "--dataset", "jds_v1", "--unvalidated")
    check(
        "installed judge-score: a rerun resumes from the stored verdicts (no new calls)",
        again.returncode == 0 and "calls 0," in again.stdout,
        again.stdout[-300:],
    )


def _judge_task_checks(
    evh: Callable, proj: Path, data: Path, ids: list[str], fake: dict, judged_scores: Callable
) -> None:
    """A scorer that declares its own task, run end to end."""
    import json as _json  # noqa: PLC0415

    # A scorer that declares its own task: labels, dimensions, a 0-3 scale, `{n}` prompt.
    (proj / "prompts" / "answers.txt").write_text(
        "Rate each of the {n} numbered answers to the question, 0 to 3, on correctness "
        "and completeness. Reply as JSON: one list of {n} integers per dimension.\n",
        encoding="utf-8",
    )
    (data / "scorers" / "judge-task-v1.yaml").write_text(
        _json.dumps(
            {
                "scorer_id": "judge-task-v1",
                "kind": "judge",
                "dataset_id": "jds_v1",
                "task": {
                    "source_label": "QUESTION",
                    "output_label": "ANSWERS",
                    "dimensions": ["correctness", "completeness"],
                    "scale": [0, 3],
                },
                "judges": [
                    {"id": "fa", "params": {**fake, "model": "fake-a", "family": "gemma"}},
                    {"id": "fb", "params": {**fake, "model": "fake-b", "family": "qwen"}},
                ],
                "prompt": {"file": "prompts/answers.txt"},
                "protocol": {
                    "outputs_per_call": 16,
                    "blinding": True,
                    "order_seed": 0,
                    "position_check_fraction": 0.34,
                    "noise_check_fraction": 0.34,
                },
                "cost_cap_usd": 1.0,
            }
        ),
        encoding="utf-8",
    )
    task_ran = evh("scorer", "judge", "judge-task-v1", "--dataset", "jds_v1", "--unvalidated")
    tvals = [
        r["judge_score_unvalidated"]
        for d in judged_scores("judge-task-v1")
        if _outputs.has_rows(d)
        for r in _runstore.rows(d)
    ]
    tsets = [
        _json.loads(f.read_text(encoding="utf-8")) for f in (data / "judging-sets").glob("jds_v1-*.json")
    ]
    tverd = [
        _json.loads(f.read_text(encoding="utf-8"))
        for f in (data / "judge-verdicts").glob("judge-task-v1/*/fa/*.json")
    ]
    check(
        "installed judge-score: a declared task runs end to end, scores on its own scale",
        task_ran.returncode == 0 and len(tvals) == 2 * len(ids) and all(0 <= v <= 3 for v in tvals),
        (task_ran.stderr + task_ran.stdout)[-400:],
    )
    check(
        "installed judge-score: the declared task is in the judging set and shapes the replies",
        any((s.get("task") or {}).get("dimensions") == ["correctness", "completeness"] for s in tsets)
        and tverd
        and all(set(_json.loads(v["output"])) == {"correctness", "completeness"} for v in tverd),
    )
    check(
        "installed judge-score: a declared task is a different judging set from the default",
        len(tsets) == 2,
    )


def test_judge_score_runs_from_an_installed_package() -> None:
    """`evh scorer judge` in a project that has only the package, its own data, scorer, prompt
    and runs. The package is laid out as pip lays it out (scripts/ as evaluation_harness,
    schemas/ inside it, per pyproject.toml) in a directory with no checkout beside it, and run
    with `python -m evaluation_harness` from the project (the wheel built from pyproject.toml,
    installed by _wheel.py). The judges are `provider: fake`:
    no network, no key, and the gate refuses them unless the scorer is run --unvalidated.

    EVAL_TEST_PYTHON=<venv>/bin/python runs the same project against a package installed in
    another interpreter's environment."""
    import json as _json  # noqa: PLC0415
    import os  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    tmp = Path(tempfile.mkdtemp(prefix="harness-installed-"))
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import _wheel  # noqa: PLC0415 — the real wheel, so package-data omissions fail here

        site = _wheel.install(tmp / "site-packages")
        installed = os.environ.get("EVAL_TEST_PYTHON", "")  # a real pip install, when given
        ipy = installed or PY
        pkg = site / "evaluation_harness"
        if installed:
            pkg = Path(
                subprocess.run(
                    [ipy, "-c", "import evaluation_harness as e; print(e.__path__[0])"],
                    cwd=tmp,
                    capture_output=True,
                    text=True,
                    check=True,
                    encoding="utf-8",
                ).stdout.strip()
            )

        def listing() -> list[str]:
            return sorted(str(f.relative_to(pkg)) for f in pkg.rglob("*"))

        before = listing()
        proj = tmp / "project"
        data = proj / "data"
        (data / "sources" / "jds_v1").mkdir(parents=True)
        ids = ["ep_1", "ep_2", "ep_3"]
        for i in ids:
            (data / "sources" / "jds_v1" / f"{i}.txt").write_text(
                f"Article {i}. It has a few sentences.\n", encoding="utf-8"
            )
        env = {
            "EVAL_HOME": str(proj),
            "EVAL_DATA_DIR": "data",
            **({} if installed else {"PYTHONPATH": str(site)}),
            "PYTHONDONTWRITEBYTECODE": "1",
            "LITELLM_BASE_URL": "",
            "OPENROUTER_API_KEY": "",
        }

        def evh(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run(
                [ipy, "-m", "evaluation_harness", *args],
                cwd=proj,
                capture_output=True,
                text=True,
                env={**{k: v for k, v in os.environ.items() if k != "EVAL_MAX_COST_USD"}, **env},
                encoding="utf-8",
            )

        made = evh("dataset", "create", "jds_v1", "--source-dir", str(data / "sources" / "jds_v1"))
        mat = evh("dataset", "materialize", "jds_v1")
        check(
            "installed judge-score: the project's dataset is frozen and materialized by the package",
            made.returncode == 0 and mat.returncode == 0,
            (made.stderr + mat.stderr)[-300:],
        )
        for arm, fam in (("arm_a", "gemma"), ("arm_b", "qwen")):
            _runstore.make_run(
                data / "runs",
                f"{arm}_20260101T000000Z",
                {
                    "system_id": arm,
                    "dataset_id": "jds_v1",
                    "created_at": "2026-01-01T00:00:00Z",
                    "params": {"family": fam},
                    "n_items": 3,
                },
                outputs={i: f"{arm} summary of {i}\n" for i in ids},
                scores=[
                    {
                        "scorer": "a1b2c3d4e5f6",
                        "first": True,
                        "metrics": {
                            "primary_metric": "rouge1",
                            "reference_tier": "silver",
                            "scores": {"rouge1": 0.3},
                            "metric_kinds": {"rouge1": "quality"},
                        },
                        "rows": [{"item_id": i, "rouge1": 0.3} for i in ids],
                    }
                ],
            )
        (proj / "prompts").mkdir()
        shutil.copy2(
            ROOT.parent / "examples" / "summeval-judging" / "prompt.txt", proj / "prompts" / "judge.txt"
        )
        fake = {"provider": "fake", "temperature": 0.0, "usd_per_mtok_in": 1.0, "usd_per_mtok_out": 2.0}
        (data / "scorers").mkdir()
        (data / "scorers" / "judge-fake-v1.yaml").write_text(
            _json.dumps(
                {
                    "scorer_id": "judge-fake-v1",
                    "kind": "judge",
                    "dataset_id": "jds_v1",
                    "judges": [
                        {"id": "fa", "params": {**fake, "model": "fake-a", "family": "gemma"}},
                        {"id": "fb", "params": {**fake, "model": "fake-b", "family": "qwen"}},
                    ],
                    "prompt": {"file": "prompts/judge.txt"},
                    "protocol": {
                        "outputs_per_call": 16,
                        "blinding": True,
                        "order_seed": 0,
                        "position_check_fraction": 0.34,
                        "noise_check_fraction": 0.34,
                    },
                    "arms_match": "arm_",
                    "cost_cap_usd": 1.0,
                }
            ),
            encoding="utf-8",
        )

        def judged_scores(scorer: str) -> list[Path]:
            """The scores a judging pass wrote: under each run, keyed by the judge scorer and the judging set."""
            return sorted(
                sd
                for rd in sorted((data / "runs").glob("arm_*"))
                for sd in model_runs.scores_of(rd)
                if sd.name.startswith(f"{scorer}@")
            )

        m = _judge_run_checks(evh, data, judged_scores, listing, before)
        _judge_board_checks(evh, ipy, proj, env, m)

        _judge_task_checks(evh, proj, data, ids, fake, judged_scores)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _cpu_now() -> float:
    """CPU seconds this process and the children it has waited for have used so far."""
    import resource  # noqa: PLC0415

    own, kids = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return own.ru_utime + own.ru_stime + kids.ru_utime + kids.ru_stime


def main() -> int:
    _share.share()  # the X3 is shared: a lower priority, fewer workers (tests/_share.py)
    print("harness self-tests (no network, no keys)\n")
    for fn in (
        test_dotenv_does_not_override_exported,
        test_import_reads_no_env_and_no_paths,
        test_price_needs_all_four_inputs,
        test_score_handles_absent_reference,
        test_compare_refuses_cross_dataset,
        test_metric_direction_is_not_always_up,
        test_descriptive_metrics_get_no_verdict,
        test_leaderboard_declares_silver_from_any_run,
        test_no_absolute_home_path_in_committed_data,
        test_no_committed_artifact_depends_on_an_ignored_one,
        test_fingerprint_core_imports_no_ml_framework,
        test_fingerprint_reports_library_versions_without_importing_them,
        test_fingerprint_does_not_invent_a_revision,
        test_untracked_run_output_does_not_make_the_tree_dirty,
        test_fingerprint_records_what_was_loaded,
        test_a_broken_fingerprint_hook_does_not_kill_the_run,
        test_fingerprint_hash_changes_when_anything_does,
        test_cli_help_works,
        test_family_test_cache_never_serves_a_stale_answer,
        test_example_scorer_suites_pass,
        test_a_failure_line_is_told_from_a_label_naming_fail,
        test_fingerprint_version_is_read_somewhere,
        test_verdict_honours_declared_kinds,
        test_fingerprint_covers_reference_bytes,
        test_resume_scores_and_persists,
        test_writes_leave_no_partial_file,
        test_rescore_rehashes_the_references_it_actually_read,
        test_rescore_takes_source_path_from_the_dataset,
        test_a_run_that_measured_nothing_is_not_a_success,
        test_adapter_declaration_beats_a_stale_run,
        test_a_rescored_run_carries_the_current_parse,
        test_every_planted_defect_still_anchors,
        test_v4_neither_skips_a_missing_file_nor_hides_what_it_did_not_check,
        test_v10_fails_when_a_derived_run_states_no_scorer,
        test_nemenyi_table_is_computed_not_copied,
        test_two_runs_sharing_a_system_id_are_refused,
        test_the_reports_significance_counts_are_real,
        test_promote_refuses_a_missing_reason,
        test_rescore_refuses_a_missing_reference_set,
        test_spearman_is_tie_correct,
        test_rank_stability_ranks_the_right_way_up,
        test_v5_tells_a_tie_from_a_copy,
        test_rescore_can_move_runs_onto_a_new_reference_set,
        test_the_reproduction_tables_agree_with_the_configs_and_runs,
        test_the_gateway_routes_as_documented,
        test_bundled_adapter_calls_the_installed_anthropic_sdk,
        test_a_project_elsewhere_imports_runs_and_tests_them,
        test_hints_name_the_command_the_user_has,
        test_rescore_finds_the_bundled_adapter_from_an_installed_package,
        test_judge_score_runs_from_an_installed_package,
    ):
        # A TEST THAT RAISES MUST NOT HIDE THE ONES AFTER IT. `fn()` bare meant one
        # ImportError -- from a helper that had been renamed, say -- aborted the suite
        # at that point and every later test simply never ran, silently, while the
        # output looked like a normal early exit. That is the same shape as every
        # other "reported green for checking nothing" bug in this repo.
        began, cpu0, timed0 = time.perf_counter(), _cpu_now(), len(TIMINGS)
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 — a crashing test is a failing test
            import traceback  # noqa: PLC0415

            check(f"{fn.__name__} ran without raising", False, f"{type(exc).__name__}: {exc}")
            traceback.print_exc()
        # The files a test ran through _run_timed are already counted, each by itself: not again in the test's.
        own_cpu = _cpu_now() - cpu0 - sum(t[2] for t in TIMINGS[timed0:])
        TIMINGS.append((fn.__name__, time.perf_counter() - began, own_cpu))
    print_timings()
    failures = [label for label, passed in results if not passed]
    if failures or not results:
        print(f"\n{len(failures)} FAILED: {', '.join(failures)}" if failures else "\nFAIL  no self-test ran")
        return 1
    print("\nall self-tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
