#!/usr/bin/env python3
"""A hypothesis recorded in an arm's config before the run (ADR-0025).

    python tests/test_hypothesis.py

In a throwaway git project built from the tutorial ($0, offline, the echo provider): a hypothesis committed before
the run is recorded as named in advance (yes, with the commit); one added to the config after the run reads no; one
made outside git or on a dirty tree is not determinable; a hypothesis never changes the fingerprint's hash; validate
V20 and `evh run create` refuse a malformed one in words; `evh stats pair` and `evh goal leaderboard` report it; and pair-test
--round corrects for the selection when it chose A, and refuses --family below 1.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

# named in advance asks git for the commit that last changed the config file; nothing in the sqlite store is in git (RFC-025)
os.environ["EVAL_STORE"] = "files"

HERE = Path(__file__).resolve().parents[1] / "scripts"  # the core modules (this file is in tests/)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # harness/: the evaluation_harness package
KIT = HERE.parent / "tutorial"

proj = Path(tempfile.mkdtemp(prefix="evh-hypothesis-"))
os.environ["EVAL_HOME"] = str(proj)  # the library below reads the same project the commands do
for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD", "EVAL_GOALS_DIR", "EVAL_BUILD_REF"):
    os.environ.pop(k, None)
env = dict(os.environ)

from evaluation_harness import _format, _hypothesis  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402
from evaluation_harness.model import runs as _R  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/: _cli
import _cli  # noqa: E402


def evh(*args, extra_env=None):
    return _cli.run(proj, {**env, **(extra_env or {})}, *args)


def git(*args):
    r = subprocess.run(["git", *args], cwd=proj, capture_output=True, text=True, encoding="utf-8")
    return r.stdout.strip()


def out(r):
    return r.stdout + r.stderr


def commit(msg):
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", msg)


def metrics_of(system_id):
    ids = sorted(rid for rid in _R.run_ids() if rid.startswith(f"{system_id}_"))
    first = _R.first_score(ids[-1]) if ids else None
    return (_R.record(first) if first else None) or {}


def write_system(system_id, sentences, hypothesis=None):
    text = f"system_id: {system_id}\nparams:\n  provider: echo\n  sentences: {sentences}\n"
    if hypothesis:
        text += "hypothesis:\n" + "".join(f"  {k}: {json.dumps(v)}\n" for k, v in hypothesis.items())
    (proj / "data" / "systems" / f"{system_id}.yaml").write_text(text, encoding="utf-8")


HYP = {
    "against": "tickets_lead1_v1",
    "measure": "overlap_f1",
    "direction": "better",
    "statement": "two sentences summarise a ticket better than one",
}

try:
    data = proj / "data"
    (data / "systems").mkdir(parents=True)
    (data / _format.NAME).write_text(f"format: {_format.FORMAT}\n", encoding="utf-8")
    (data / "goals").mkdir()
    shutil.copytree(KIT / "tickets", proj / "tutorial" / "tickets")
    shutil.copy(KIT / "goals" / "tickets_summary.yaml", data / "goals")
    (proj / ".gitignore").write_text(".cache/\n.build/\n__pycache__/\n", encoding="utf-8")
    r = evh("dataset", "create", "--dataset-id", "tickets_v1", "--source-dir", "tutorial/tickets")
    r = r if r.returncode else evh("dataset", "materialize", "--dataset-id", "tickets_v1")
    r = (
        r
        if r.returncode
        else evh(
            "label",
            "import",
            "--sheet",
            str(KIT / "gold"),
            "--dataset-id",
            "tickets_v1",
            "--set",
            "g",
            "--by",
            "o",
        )
    )
    r = (
        r
        if r.returncode
        else evh(
            "reference", "promote", "--dataset-id", "tickets_v1", "--labels", "g", "--tier", "gold",
            "--reason", "The kit's summaries decide.", "--by", "owner",
        )
    )  # fmt: skip
    check("setup: the tutorial dataset and its gold", r.returncode == 0, out(r)[-300:])
    write_system("tickets_lead1_v1", 1)
    r = evh(
        "run",
        "create",
        "--system",
        "tickets_lead1_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
        extra_env={"EVAL_BUILD_REF": "no-git-test"},
    )
    check("setup: the arm it is compared with has run", r.returncode == 0, out(r)[-300:])

    # ── a regression guard (fleet feedback 28): the same settings under another config id, expected identical ──
    write_system("tickets_guard_v1", 1)
    cfgs = proj / "data" / "systems"
    (cfgs / "tickets_guard_v1.yaml").write_text(
        (cfgs / "tickets_guard_v1.yaml").read_text(encoding="utf-8")
        + "expect_identical_to: tickets_lead1_v1\n",
        encoding="utf-8",
    )
    r = evh(
        "run",
        "create",
        "--system",
        "tickets_guard_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
        extra_env={"EVAL_BUILD_REF": "no-git-test"},
    )
    v = evh("check")
    check(
        "run: expect_identical_to is recorded on the run; validate V5 reads the pair as a guard that holds",
        r.returncode == 0
        and metrics_of("tickets_guard_v1").get("expect_identical_to") == "tickets_lead1_v1"
        and "1 regression guard(s) reproduce what they must" in v.stdout,
        out(r)[-300:] + v.stdout[-600:],
    )
    for f in (proj / "data" / "runs").glob("tickets_guard_v1_*"):
        shutil.rmtree(f)
    (cfgs / "tickets_guard_v1.yaml").unlink()

    # The fleet's beta (F2): a guard's runs made before 0.8.0 do not carry the declaration, and runs are frozen. The
    # config's own `expect_identical_to` declares it for them: V5 reads the pair as the guard, not as a copied result.
    (cfgs / "tickets_oldguard_v1.yaml").write_text(
        "system_id: tickets_oldguard_v1\nparams:\n  provider: echo\n  sentences: 1\n  commit: 8213775\n",
        encoding="utf-8",
    )
    r = evh(
        "run",
        "create",
        "--system",
        "tickets_oldguard_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
        extra_env={"EVAL_BUILD_REF": "no-git-test"},
    )
    v = evh("check")
    check(
        "setup: an undeclared pair with other params and the same outputs is V5's copied result",
        r.returncode == 0 and "FAIL V5" in v.stdout and "tickets_oldguard_v1" in v.stdout,
        out(r)[-300:] + v.stdout[-600:],
    )
    (cfgs / "tickets_oldguard_v1.yaml").write_text(
        (cfgs / "tickets_oldguard_v1.yaml").read_text(encoding="utf-8")
        + "expect_identical_to: tickets_lead1_v1\n",
        encoding="utf-8",
    )
    v = evh("check")
    check(
        "validate: a config's expect_identical_to declares the guard for its runs made before it (frozen, unchanged)",
        "FAIL V5" not in v.stdout
        and "1 regression guard(s) reproduce what they must" in v.stdout
        and metrics_of("tickets_oldguard_v1").get("expect_identical_to") is None,
        v.stdout[-600:],
    )
    # The fleet's retest (F10): a project keeps its systems in a folder of its own (this repository's are in examples/);
    # the declaration there was not seen. The project's data/validate.json names such folders under `systems:`.
    own = proj / "projects" / "dedup" / "systems"
    own.mkdir(parents=True)
    (cfgs / "tickets_oldguard_v1.yaml").rename(own / "tickets_oldguard_v1.yaml")
    v = evh("check")
    check(
        "setup: a declaration in a folder the project has not named is not seen",
        "FAIL V5" in v.stdout,
        v.stdout[-400:],
    )
    proj_cfg = data / "validate.json"
    before = proj_cfg.read_text(encoding="utf-8") if proj_cfg.exists() else None
    proj_cfg.write_text(json.dumps({"systems": ["projects/dedup/systems/*.yaml"]}), encoding="utf-8")
    v = evh("check")
    check(
        "validate: validate.json's systems: names where the project keeps its systems; their declarations count",
        "FAIL V5" not in v.stdout and "1 regression guard(s) reproduce what they must" in v.stdout,
        v.stdout[-600:],
    )
    if before is None:
        proj_cfg.unlink()
    else:
        proj_cfg.write_text(before, encoding="utf-8")
    for f in (proj / "data" / "runs").glob("tickets_oldguard_v1_*"):
        shutil.rmtree(f)
    (own / "tickets_oldguard_v1.yaml").unlink()

    # ── robotics r3 (PLAN_0.9.0 R1): a hypothesis committed before the system's first run. A system has no goal
    # (ADR-0002), so V20 on a system's own file knows a measure any goal names, not only the adapter's. ──
    goal_pre = (data / "goals" / "tickets_summary.yaml").read_text(encoding="utf-8")
    goal_pre = goal_pre.replace("goal_id: tickets_summary", "goal_id: tickets_safety").replace(
        "  min_items: 6\n", "  min_items: 6\n  axes:\n    safety: {measure: collisions, direction: lower}\n"
    )
    (data / "goals" / "tickets_safety.yaml").write_text(goal_pre, encoding="utf-8")
    write_system("tickets_pre_v1", 2, {**HYP, "measure": "collisions"})
    write_system("tickets_typo_v1", 2, {**HYP, "measure": "bumps"})
    v = evh("check")
    v20 = [ln.strip() for ln in v.stdout.splitlines() if "hypothesis." in ln]
    check(
        "validate V20: a never-run system's hypothesis on a measure a goal names (not the adapter) passes",
        not any(ln.startswith("tickets_pre_v1.yaml:") for ln in v20),
        v20 or v.stdout[-600:],
    )
    check(
        "validate V20: ... and one on a measure no goal, adapter or run names still fails",
        any(ln.startswith("tickets_typo_v1.yaml: hypothesis.measure: 'bumps'") for ln in v20),
        v20 or v.stdout[-600:],
    )
    for name in ("tickets_pre_v1", "tickets_typo_v1"):
        (cfgs / f"{name}.yaml").unlink()
    (data / "goals" / "tickets_safety.yaml").unlink()

    # ── outside git: not determinable ─────────────────────────────────────────────────────────────────
    write_system("tickets_nogit_v1", 2, HYP)
    r = evh(
        "run",
        "create",
        "--system",
        "tickets_nogit_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
        extra_env={"EVAL_BUILD_REF": "no-git-test"},
    )
    m = metrics_of("tickets_nogit_v1")
    adv = m.get("hypothesis_in_advance") or {}
    check(
        "run: the hypothesis is recorded on the run, as written",
        r.returncode == 0 and m.get("hypothesis", {}).get("against") == "tickets_lead1_v1"
        and m["hypothesis"]["direction"] == "better",
        out(r)[-300:],
    )  # fmt: skip
    check(
        "run: outside a git repository whether it was named in advance is not determinable",
        adv.get("named") is None and "git" in adv.get("why", ""),
        adv,
    )

    # ── committed before the run: yes ──────────────────────────────────────────────────────────────────
    git("init", "-q")
    write_system("tickets_lead2_v1", 2, HYP)
    commit("setup, lead2 with its hypothesis")
    sha = git("log", "-1", "--format=%H", "--", "data/systems/tickets_lead2_v1.yaml")
    r = evh(
        "run",
        "create",
        "--system",
        "tickets_lead2_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
    )
    m = metrics_of("tickets_lead2_v1")
    adv = m.get("hypothesis_in_advance") or {}
    check(
        "run: a hypothesis committed before the run is recorded as named in advance, with the commit",
        r.returncode == 0 and adv.get("named") is True and adv.get("commit") == sha,
        (adv, sha, out(r)[-300:]),
    )
    check(
        "run: it says so while it runs",
        f"named in advance: yes (committed {sha[:8]} before the run)" in r.stdout,
        r.stdout[-400:],
    )

    # ── import-run: tested against the run's own time, --made-at (eval, 2026-12-16) ───────────────────
    from evaluation_harness import _common as _c

    first = json.loads((_c.DATASETS / "tickets_v1.json").read_text(encoding="utf-8"))["items"][0]["item_id"]
    side = Path(tempfile.mkdtemp(prefix="evh-hypothesis-import-"))
    scores = side / "s.jsonl"
    scores.write_text(json.dumps({"item_id": first, "f1": 0.5}) + "\n", encoding="utf-8")
    write_system("tickets_imp_v1", 2, HYP)
    commit("imp with its hypothesis")
    isha = git("log", "-1", "--format=%H", "--", "data/systems/tickets_imp_v1.yaml")
    at = git("log", "-1", "--format=%cI", "--", "data/systems/tickets_imp_v1.yaml")

    def imported(run_id, *extra):
        r = evh(
            "import-run", "--dataset-id", "tickets_v1", "--system-id", "tickets_imp_v1", "--scores", str(scores),
            "--primary-metric", "f1", "--build-ref", "pipeline-abc", "--source", "elsewhere", "--scorer-id", "s1",
            "--allow-subset", "--run-id", run_id, *extra,
        )  # fmt: skip
        rec = _R.record(_R.first_score(run_id)) if r.returncode == 0 else {}
        return r, rec or {}

    r, m = imported("imp_after", "--made-at", "2099-01-01T00:00:00Z")
    check(
        "import-run: a --made-at after now is refused",
        r.returncode != 0 and "after now" in r.stderr,
        out(r)[-300:],
    )

    later = at  # the same second: named_before reads a commit strictly after the run as late
    r, m = imported("imp_yes", "--made-at", later)
    adv = m.get("hypothesis_in_advance") or {}
    check(
        "import-run: a hypothesis committed before --made-at is recorded as named in advance, with the commit; the "
        "run's build is still the importer's",
        r.returncode == 0
        and m.get("hypothesis") == HYP
        and adv.get("named") is True
        and adv.get("commit") == isha
        and m["build"]["ref"] == "pipeline-abc"
        and f"named in advance: yes (committed {isha[:8]} before the run)" in r.stdout,
        (adv, m.get("build"), out(r)[-400:]),
    )
    r, m = imported("imp_no", "--made-at", "2020-01-01T00:00:00Z")
    adv = m.get("hypothesis_in_advance") or {}
    check(
        "import-run: a run made before the hypothesis was committed is not named in advance",
        r.returncode == 0 and adv.get("named") is False and "not before the run" in adv.get("why", ""),
        (adv, out(r)[-300:]),
    )
    r, m = imported("imp_unsaid")
    adv = m.get("hypothesis_in_advance") or {}
    check(
        "import-run: without --made-at the hypothesis is recorded and whether it was named in advance is not "
        "determinable, in words",
        r.returncode == 0 and adv.get("named") is None and "--made-at" in adv.get("why", ""),
        (adv, out(r)[-300:]),
    )
    v = evh("validate")
    check(
        "validate: imported runs carrying a hypothesis pass V1", "FAIL V1 " not in v.stdout, v.stdout[-600:]
    )
    for rid in ("imp_yes", "imp_no", "imp_unsaid"):
        shutil.rmtree(_R.run_dir(rid), ignore_errors=True)
    (data / "systems" / "tickets_imp_v1.yaml").unlink()
    commit("imp gone")
    shutil.rmtree(side, ignore_errors=True)

    fp = m["fingerprint"]
    check(
        "the fingerprint does not carry the hypothesis",
        "two sentences summarise" not in json.dumps(fp) and "hypothesis" not in json.dumps(fp),
    )
    from evaluation_harness import _common
    from evaluation_harness._fingerprint import build_fingerprint

    common: dict[str, Any] = {
        "root": _common.ROOT,
        "data_dir": _common.DATA,
        "dataset": _common.load_dataset("tickets_v1"),
        "reference_id": None,
        "reference_tier": None,
        "system_id": "tickets_lead2_v1",
        "params": {"provider": "echo", "sentences": 2},
        "adapter_id": "scripts/adapter.py",
        "adapter_path": None,
    }
    plain = build_fingerprint(cfg={"system_id": "tickets_lead2_v1"}, **common)
    with_h = build_fingerprint(cfg={"system_id": "tickets_lead2_v1", "hypothesis": HYP}, **common)
    other = build_fingerprint(
        cfg={"system_id": "tickets_lead2_v1"}, **{**common, "params": {"provider": "echo", "sentences": 1}}
    )
    check(
        "fingerprint: the same hash with a hypothesis in the config and without (a prediction is not a measurement)",
        plain["hash"] == with_h["hash"] and plain["hash"] != other["hash"],
        (plain["hash"][:12], with_h["hash"][:12], other["hash"][:12]),
    )

    r = evh("stats", "pair", "tickets_v1", "--a", "tickets_lead2_v1", "--b", "tickets_lead1_v1")
    check(
        "pair-test: A's hypothesis against B on the tested metric, named in advance (yes, the commit), agreement",
        r.returncode == 0
        and f"named in advance   yes (committed {sha[:8]} before the run)" in r.stdout
        and "result agrees" in r.stdout
        and "uncorrected: valid because the hypothesis was committed before the run" in r.stdout,
        out(r)[-600:],
    )  # fmt: skip
    js = evh(
        "stats",
        "pair",
        "tickets_v1",
        "--a",
        "tickets_lead2_v1",
        "--b",
        "tickets_lead1_v1",
        "--json",
    )
    hv = (json.loads(js.stdout)["result"]["values"] if js.returncode == 0 else {}).get("hypothesis") or {}
    check(
        "pair-test --json: values.hypothesis names the direction, the verdict on it and whether it was named in advance",
        hv.get("named_in_advance") == "yes"
        and hv.get("commit") == sha
        and hv.get("direction") == "better"
        and hv.get("agrees") in ("yes", "no", "not shown"),
        hv,
    )  # fmt: skip
    r = evh("stats", "pair", "tickets_v1", "--a", "tickets_lead1_v1", "--b", "tickets_lead2_v1")
    check(
        "pair-test: a pair no run has a hypothesis for prints what it always did",
        "named in advance" not in r.stdout and "uncorrected: valid only if this pair was named" in r.stdout,
        out(r)[-400:],
    )

    r = evh("goal", "leaderboard", "tickets_summary")
    check(
        "goals --goal: the hypothesis beside the arm that has one",
        "hypothesis" in r.stdout
        and "better than tickets_lead1_v1 on overlap_f1; named in advance: yes" in r.stdout,
        out(r)[-800:],
    )
    gj = evh("goal", "leaderboard", "tickets_summary", "--json")
    arms = (
        [a for d in json.loads(gj.stdout)["result"]["datasets"] for g in d["groups"] for a in g["arms"]]
        if gj.returncode == 0
        else []
    )
    check(
        "goals --goal --json: the hypothesis by name on that arm",
        any((a.get("hypothesis") or {}).get("named_in_advance") == "yes" for a in arms),
        arms[:1],
    )

    # ── added to the config after the run: no ──────────────────────────────────────────────────────────
    write_system("tickets_late_v1", 2)
    commit("late arm, no hypothesis yet")
    evh(
        "run", "create", "--system", "tickets_late_v1", "--dataset", "tickets_v1", "--goal", "tickets_summary"
    )
    check(
        "the run of an arm without a hypothesis records none",
        "hypothesis" not in metrics_of("tickets_late_v1"),
    )
    write_system("tickets_late_v1", 2, HYP)
    commit("late arm: hypothesis written after the results")
    r = evh("stats", "pair", "tickets_v1", "--a", "tickets_late_v1", "--b", "tickets_lead1_v1")
    check(
        "pair-test: a hypothesis added to the config after the run reads 'no'",
        r.returncode == 0 and "named in advance   no (" in r.stdout and "added after" in r.stdout
        and "uncorrected: valid because" not in r.stdout,
        out(r)[-600:],
    )  # fmt: skip
    # Final review 2026-11-04 (medium): the arm run again AFTER the hypothesis was committed read "yes ... valid
    # because the hypothesis was committed before the run", while the test averaged in the run made before it.
    evh(
        "run", "create", "--system", "tickets_late_v1", "--dataset", "tickets_v1", "--goal", "tickets_summary"
    )
    r = evh("stats", "pair", "tickets_v1", "--a", "tickets_late_v1", "--b", "tickets_lead1_v1")
    check(
        "pair-test: an arm with a run from before its hypothesis is not named in advance, though a later run is",
        r.returncode == 0 and "named in advance   no (" in r.stdout and "predate the hypothesis" in r.stdout
        and "uncorrected: valid because" not in r.stdout,
        out(r)[-2500:],
    )  # fmt: skip
    r = evh("goal", "leaderboard", "tickets_summary", "--json")
    late = [
        a
        for d in (json.loads(r.stdout)["result"]["datasets"] if r.returncode == 0 else [])
        for g in d["groups"]
        for a in g.get("arms", [])
        if "tickets_late_v1" in str(a.get("arm"))
    ]
    check(
        "goals: the same arm's hypothesis reads 'no' there too, whichever run is newest",
        bool(late) and all((a.get("hypothesis") or {}).get("named_in_advance") == "no" for a in late),
        late[:1] or out(r)[-400:],
    )
    # The run added here, not committed: removed, so the tree is clean again for the checks below (the first run is
    # committed and stays).
    shutil.rmtree(sorted((proj / "data" / "runs").glob("tickets_late_v1_*"))[-1])

    # ── the commit's time against the run's start ──────────────────────────────────────────────────────
    named = _hypothesis.named_before(
        data / "systems" / "tickets_lead2_v1.yaml",
        HYP,
        {"ref": git("rev-parse", "HEAD"), "source": "git"},
        "2000-01-01T00:00:00Z",
    )
    check(
        "a hypothesis committed after the run began reads no, with the commit named",
        named["named"] is False and named["commit"] == sha and "not before the run" in named["why"],
        named,
    )
    old = _hypothesis.named_before(
        data / "systems" / "tickets_lead2_v1.yaml",
        HYP,
        {"ref": git("rev-parse", "HEAD"), "source": "git"},
        "2999-01-01T00:00:00Z",
    )
    check("... and before a later start, yes", old["named"] is True and old["commit"] == sha, old)
    changed = _hypothesis.named_before(
        data / "systems" / "tickets_lead2_v1.yaml",
        {**HYP, "direction": "worse"},
        {"ref": git("rev-parse", "HEAD"), "source": "git"},
        "2999-01-01T00:00:00Z",
    )
    check(
        "a hypothesis that is in no commit reads no",
        changed["named"] is False and changed["commit"] is None,
        changed,
    )

    # ── a dirty tree: not determinable ─────────────────────────────────────────────────────────────────
    write_system("tickets_dirty_v1", 2, HYP)
    commit("dirty arm")
    goal_file = data / "goals" / "tickets_summary.yaml"
    goal_file.write_text(
        goal_file.read_text(encoding="utf-8") + "# edited, not committed\n", encoding="utf-8"
    )
    r = evh(
        "run",
        "create",
        "--system",
        "tickets_dirty_v1",
        "--dataset",
        "tickets_v1",
        "--goal",
        "tickets_summary",
    )
    adv = metrics_of("tickets_dirty_v1").get("hypothesis_in_advance") or {}
    check(
        "run: on a dirty tree whether it was named in advance is not determinable",
        r.returncode == 0 and adv.get("named") is None and "dirty" in adv.get("why", ""),
        (adv, out(r)[-300:]),
    )
    git("checkout", "--", str(goal_file.relative_to(proj)))

    # ── validate V20 and evh run create refuse a malformed one ────────────────────────────────────────────────
    r = evh("check")
    line = next((ln for ln in r.stdout.splitlines() if "V20" in ln), "")
    check(
        "validate V20: passes with sound hypotheses",
        "ok" in line and "FAIL" not in r.stdout and "system(s) with one" in line,
        (line, out(r)[-400:]),
    )
    bad_cases = {
        "direction": (
            {**HYP, "direction": "sideways"},
            "hypothesis.direction: 'sideways' is not one of better, worse, no-worse",
        ),
        "against": (
            {**HYP, "against": "tickets_nope_v1"},
            "hypothesis.against: no system 'tickets_nope_v1'",
        ),
        "measure": (
            {**HYP, "measure": "overlap_f9"},
            "hypothesis.measure: 'overlap_f9' is not one of this arm's metrics",
        ),
        "statement": ({k: v for k, v in HYP.items() if k != "statement"}, "hypothesis.statement: required"),
        "items": ({**HYP, "items": "no/such/file.txt"}, "hypothesis.items: no file 'no/such/file.txt'"),
    }
    for what, (h, words) in bad_cases.items():
        write_system("tickets_bad_v1", 2, h)
        v = evh("check")
        line = next((ln for ln in v.stdout.splitlines() if "V20" in ln), "")
        run_dirs = len(list((data / "runs").glob("tickets_bad_v1_*")))
        rr = evh(
            "run",
            "create",
            "--system",
            "tickets_bad_v1",
            "--dataset",
            "tickets_v1",
            "--goal",
            "tickets_summary",
        )
        check(
            f"validate V20 refuses a hypothesis with a bad {what}, in words",
            v.returncode != 0 and "FAIL" in line and words in v.stdout,
            (line, v.stdout[-500:]),
        )
        check(
            f"evh run create refuses it too, before a call is made ({what})",
            rr.returncode != 0
            and words in out(rr)
            and len(list((data / "runs").glob("tickets_bad_v1_*"))) == run_dirs == 0,
            out(rr)[-300:],
        )
    (data / "systems" / "tickets_bad_v1.yaml").unlink()

    # ── RFC-042 D: `against` left out is the system's parent ───────────────────────────────────────────
    write_system("tickets_kid_v1", 2, {k: v for k, v in HYP.items() if k != "against"})
    v = evh("check")
    line = next((ln for ln in v.stdout.splitlines() if "V20" in ln), "")
    check(
        "validate V20: no `against` and no parent is refused, and says a parent would do",
        "FAIL" in line
        and "hypothesis.against: required, a non-empty string (or give the system a parent)" in v.stdout,
        (line, v.stdout[-500:]),
    )
    kid = data / "systems" / "tickets_kid_v1.yaml"
    kid.write_text(
        kid.read_text(encoding="utf-8")
        + "parent:\n  system: tickets_lead1_v1\n  change: two sentences instead of one\n",
        encoding="utf-8",
    )
    v = evh("check")
    line = next((ln for ln in v.stdout.splitlines() if "V20" in ln), "")
    check(
        "validate V20: the same hypothesis passes once the system has a parent",
        "ok" in line and "FAIL V20" not in v.stdout and "FAIL V31" not in v.stdout,
        (line, v.stdout[-500:]),
    )
    commit("kid with its parent and a hypothesis that leaves out against")
    sha = git("log", "-1", "--format=%H", "--", "data/systems/tickets_kid_v1.yaml")
    r = evh(
        "run", "create", "--system", "tickets_kid_v1", "--dataset", "tickets_v1", "--goal", "tickets_summary"
    )
    m = metrics_of("tickets_kid_v1")
    adv = m.get("hypothesis_in_advance") or {}
    check(
        "run: the hypothesis is recorded against the parent, and committed before the run it is named in advance",
        r.returncode == 0
        and (m.get("hypothesis") or {}).get("against") == "tickets_lead1_v1"
        and adv.get("named") is True
        and adv.get("commit") == sha,
        (m.get("hypothesis"), adv, out(r)[-300:]),
    )
    kid.unlink()

    # ── pair-test --round: the selection is corrected for; --family below 1 is refused ──────────────────
    r = evh(
        "round", "open", "--goal", "tickets_summary", "--dataset", "tickets_v1", "--hypothesis", "sentences",
        "--keep", "tickets_lead1_v1,tickets_lead2_v1,tickets_late_v1",
    )  # fmt: skip
    check("setup: a round with three arms in play", r.returncode == 0, out(r)[-300:])
    base = [
        "stats",
        "pair",
        "tickets_v1",
        "--round",
        "r1",
        "--goal",
        "tickets_summary",
        "--b",
        "tickets_lead1_v1",
    ]
    r = evh(*base)
    jr = evh(*base, "--json")
    v = json.loads(jr.stdout)["result"]["values"] if jr.returncode == 0 else {}
    check(
        "pair-test --round: A chosen as the leader is corrected for the arms in play, and the output says so",
        r.returncode == 0
        and "A was chosen from the table: corrected for the 2 comparisons it could have been" in r.stdout
        and "Bonferroni/2" in r.stdout
        and "valid only if this pair was named" not in r.stdout,
        out(r)[-600:],
    )  # fmt: skip
    check(
        "pair-test --round --json: selection leader, family 2, threshold alpha/2",
        (v.get("selection"), v.get("family"), v.get("candidates")) == ("leader", 2, 2)
        and abs(v.get("threshold", 0) - 0.025) < 1e-12,
        v,
    )
    named = json.loads(evh(*base, "--a", "tickets_lead2_v1", "--json").stdout)["result"]["values"]
    check(
        "pair-test --round --a: a named A is not corrected (selection named, family 1)",
        (named["selection"], named["family"]) == ("named", 1),
        named,
    )
    explicit = json.loads(evh(*base, "--family", "5", "--json").stdout)["result"]["values"]
    check("pair-test --round --family 5: the caller's family stands", explicit["family"] == 5, explicit)
    for bad in ("0", "-2"):
        r = evh(
            "stats",
            "pair",
            "tickets_v1",
            "--a",
            "tickets_lead2_v1",
            "--b",
            "tickets_lead1_v1",
            "--family",
            bad,
        )
        check(
            f"pair-test --family {bad}: refused in words, no traceback",
            r.returncode != 0 and "family must be at least 1" in r.stderr and "Traceback" not in r.stderr,
            r.stderr[-300:],
        )
finally:
    shutil.rmtree(proj, ignore_errors=True)

sys.exit(summary())
