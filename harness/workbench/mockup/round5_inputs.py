"""The Workbench mockup's round-5 inputs: the harness's own answers for what this project does not hold yet (a held-out
side and its reads, a study, prompt versions, a job, a replay with its faithfulness and periods, outcome labels joined
from another system), each made in a throwaway project under build/round5/ from the tutorial's tickets or the replay
example, by the commands a person would run. Nothing is invented: each JSON file is a command's own `--json` answer.

    python workbench/mockup/round5_inputs.py            (from harness/; writes build/round5/*.json; about two minutes)

mock_data.py reads them into the mockup's `round5` key, beside this project's own baselines (`evh baselines`).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

H = Path(__file__).resolve().parents[2]
OUT = H / "build" / "round5"
CLI = H / "scripts" / "cli.py"
KIT = H / "tutorial"
EXAMPLE = H.parent / "examples" / "replay-filing"
WORDS = [
    "login",
    "invoice",
    "export",
    "api",
    "delete",
    "mobile",
    "cache",
    "queue",
    "retry",
    "token",
    "audit",
    "backup",
]


def project(name: str) -> tuple[Path, dict]:
    p = OUT / "projects" / name
    shutil.rmtree(p, ignore_errors=True)
    p.mkdir(parents=True)
    env = dict(os.environ, EVAL_HOME=str(p), EVH_ACTOR="person:owner", EVAL_BUILD_REF="workbench-round5")
    env["PYTHONPATH"] = str(H) + os.pathsep + env.get("PYTHONPATH", "")
    for k in ("EVAL_DATA_DIR", "EVAL_MAX_COST_USD", "EVH_FOR", "EVAL_STORE"):
        env.pop(k, None)
    subprocess.run(["git", "init", "-q"], cwd=p, check=True)
    evh(p, env, "init", "--store", "files")
    return p, env


def evh(p: Path, env: dict, *args: str, ok: tuple = (0,)) -> subprocess.CompletedProcess:
    r = subprocess.run([sys.executable, str(CLI), *args], cwd=p, env=env, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, encoding="utf-8")  # fmt: skip
    if r.returncode not in ok:
        raise SystemExit(
            f"evh {' '.join(args)} exited {r.returncode}:\n{r.stdout[-800:]}\n{r.stderr[-1500:]}"
        )
    return r


def save(name: str, r: subprocess.CompletedProcess) -> dict:
    """A command's --json envelope, saved as build/round5/<name>.json; its result returned."""
    doc = json.loads(r.stdout)
    (OUT / f"{name}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc.get("result") or {}


def save_text(name: str, r: subprocess.CompletedProcess) -> None:
    """A command's text (what it says, every operation answering --json with its typed result), saved as
    build/round5/<name>.json: {"lines": [...]}, the lines a panel shows."""
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    (OUT / f"{name}.json").write_text(
        json.dumps({"lines": lines}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def commit(p: Path, msg: str) -> None:
    subprocess.run(["git", "add", "-A"], cwd=p, check=True)
    subprocess.run(["git", "-c", "user.name=owner", "-c", "user.email=o@example.com", "commit", "-q", "-m", msg],
                   cwd=p, check=True)  # fmt: skip


def system(p: Path, sid: str, sentences: int, extra: str = "") -> None:
    (p / "data" / "systems" / f"{sid}.yaml").write_text(
        f"system_id: {sid}\nparams:\n  provider: echo\n  sentences: {sentences}\n{extra}", encoding="utf-8"
    )


def metrics_of(p: Path, run_id: str) -> dict:
    """The metrics of a run's first score: runs keep them under scores/<score>/."""
    first = sorted((p / "data" / "runs" / run_id / "scores").glob("*/metrics.json"))[0]
    return json.loads(first.read_text(encoding="utf-8"))


def confound_of(p: Path, run_id: str) -> dict | None:
    """The run's history confound (items met a reaction to what production did), kept in its run.json."""
    return json.loads((p / "data" / "runs" / run_id / "run.json").read_text(encoding="utf-8")).get(
        "history_confound"
    )


def this_project() -> None:
    env = dict(os.environ, EVAL_HOME=str(H))
    for k in ("EVAL_DATA_DIR", "EVAL_STORE"):
        env.pop(k, None)
    save("baselines", evh(H, env, "baseline", "list", "--json"))


def _datasets_and_goal(p: Path, env: dict) -> None:
    """The validation and test sets with their gold references, and the goal over them."""
    for side, rng in (("val", range(12)), ("test", range(12, 24))):
        src, gold = p / f"src_{side}", p / f"gold_{side}"
        src.mkdir()
        gold.mkdir()
        for i in rng:
            s = [
                f"Ticket{i} " + " ".join(WORDS[(i + j * 3 + w) % len(WORDS)] for w in range(5)) + "."
                for j in range(4)
            ]
            (src / f"t{i:02d}.txt").write_text(" ".join(s) + "\n", encoding="utf-8")
            (gold / f"t{i:02d}.txt").write_text(" ".join(s[:2]) + "\n", encoding="utf-8")
    for ds, side in (("tk_val", "val"), ("tk_test", "test")):
        evh(p, env, "dataset", "create", ds, "--source-dir", f"src_{side}")
        evh(p, env, "dataset", "materialize", ds)
        evh(p, env, "label", "import", ds, "g", "--sheet", f"gold_{side}", "--by", "person:owner")
        evh(p, env, "reference", "promote", ds, "--labels", "g", "--tier", "gold",
            "--reason", "the first two sentences of each ticket", "--by", "person:owner")  # fmt: skip
    (p / "data" / "goals").mkdir(exist_ok=True)
    (p / "data" / "goals" / "g.yaml").write_text(
        "goal_id: g\ntitle: Ticket summaries\nstatement: A ticket's summary keeps what support needs\n"
        "decision: which summariser support uses\nsuccess_criteria: {primary: {measure: overlap_f1, direction: higher}}\n"
        "datasets:\n  - {dataset_id: tk_val, role: validation}\n  - {dataset_id: tk_test, role: test}\n",
        encoding="utf-8",
    )


def _study(p: Path, env: dict) -> None:
    """A first run, a grid study and its confirmation, and the baseline history."""
    system(p, "one_v1", 1)
    evh(p, env, "run", "create", "--system", "one_v1", "--dataset", "tk_val", "--goal", "g")
    spec = p / "study.yaml"
    spec.write_text(
        "dataset: tk_val\nbaseline: {system: one_v1}\nmeasure: overlap_f1\nsampler: grid\n"
        "accept: {point: {min_gain: 0}}\nstop: {trials: 5}\n"
        "space:\n  groups:\n    - {name: length, reason: how much of a ticket to keep, params: {sentences: [2, 3, 4]}}\n",
        encoding="utf-8",
    )
    evh(p, env, "study", "run", "g/s1", "--spec", str(spec))
    save("study", evh(p, env, "study", "show", "g", "s1", "--json"))
    save("studies", evh(p, env, "study", "list", "g", "--json"))
    save(
        "study_confirm",
        evh(p, env, "study", "confirm", "g/s1", "--test", "tk_test", "--rule", "superiority", "--json"),
    )
    save("looks", evh(p, env, "heldout", "looks", "--dataset", "tk_test", "--json"))
    save("baseline_history", evh(p, env, "baseline", "list", "--goal", "g", "--all-versions", "--json"))


def _prompts_and_job(p: Path, env: dict) -> None:
    """A recorded prompt version and a finished job."""
    # prompt versions: the CNN example's own prompt, recorded
    prompt = H.parent / "examples" / "summarization-cnn-dailymail" / "prompt.txt"
    evh(
        p,
        env,
        "prompt",
        "create",
        "--name",
        "cnn_summary",
        "--from-file",
        str(prompt),
        "--note",
        "the example's prompt",
    )
    save("prompts", evh(p, env, "prompt", "list", "--json"))
    # a real job, with its cap
    save("job_start", evh(p, env, "job", "start", "run-create", "--arg", "system=one_v1", "--arg", "dataset=tk_val",
                          "--max-cost-usd", "1", "--json"))  # fmt: skip
    for _ in range(120):
        st = json.loads(evh(p, env, "job", "list", "--json").stdout)
        jobs = (st.get("result") or {}).get("jobs") or []
        if jobs and all(j.get("state") not in ("queued", "running") for j in jobs):
            break
        subprocess.run(["sleep", "0.5"], check=True)
    save("jobs", evh(p, env, "job", "list", "--json"))


def _sealed_side(p: Path, env: dict, kinds: list) -> list:
    """A sealed held-out side and one read of it; the item ids of the tickets."""
    # a sealed held-out side, from the tutorial's tickets with a kind and an alert id
    shutil.copytree(KIT / "tickets", p / "tutorial_tickets")
    (p / "data" / "fields").mkdir(exist_ok=True)
    (p / "data" / "fields" / "t.yaml").write_text(
        "fieldset_id: t\nfields:\n  - name: opened\n    type: date\n    required: true\n"
        "  - name: kind\n    type: choice\n    values: [bug, question, access]\n  - name: alert\n    type: text\n",
        encoding="utf-8",
    )
    names = sorted(x.stem for x in (p / "tutorial_tickets").glob("*.txt"))
    dates = ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-08", "2026-11-09", "2026-11-10"]
    (p / "f.csv").write_text("item_id,opened,kind,alert\n" + "".join(
        f"{n},{d},{k},ALERT-{i}\n" for i, (n, d, k) in enumerate(zip(names, dates, kinds))), encoding="utf-8")  # fmt: skip
    evh(p, env, "dataset", "create", "sup_v1", "--source-dir", "tutorial_tickets", "--fieldset", "t",
        "--fields", "f.csv")  # fmt: skip
    evh(p, env, "dataset", "split", "sup_v1", "--split-by", "time", "--key", "opened", "--at", "2026-11-02T00:00:00Z",
        "--seal", "--count-by", "kind")  # fmt: skip
    evh(p, env, "dataset", "materialize", "sup_v1_test")
    save("sealed_counts", evh(p, env, "heldout", "counts", "sup_v1_test", "--json"))
    evh(p, env, "heldout", "add", "sup_v1_test", "--item", names[1], "--what", "decision and reason",
        "--read-by", "agent:homelab", "--at", "2026-11-11T09:00:00Z")  # fmt: skip
    return names


def _leak_check(p: Path, env: dict) -> None:
    """The leak check against a public repository that names a held-out alert."""
    pub = OUT / "projects" / "tickets-public"
    shutil.rmtree(pub, ignore_errors=True)
    pub.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=pub, check=True)
    (pub / "plan.md").write_text("we read ALERT-4 while fixing the gate\n", encoding="utf-8")
    commit(pub, "a plan that names a held-out alert")
    (p / "config.yaml").write_text(
        f"store: files\nexposure:\n  public_repos: [{pub}]\n  ids: [alert]\n", encoding="utf-8"
    )
    save("exposure_check", evh(p, env, "heldout", "check", "--dataset", "sup_v1_test", "--out", "leaks.tsv", "--json",
                               ok=(0, 6)))  # fmt: skip
    evh(p, env, "heldout", "add", "sup_v1_test", "--from", "leaks.tsv")
    save("exposure", evh(p, env, "heldout", "list", "--dataset", "sup_v1_test", "--json"))


def _heldout_pair(p: Path, env: dict, names: list) -> None:
    """The unsealing and a paired score that leaves the read items out."""
    hyp2 = (
        "hypothesis:\n  against: sup_base_v1\n  measure: overlap_f1\n"
        "  direction: better\n  statement: two sentences keep what support needs\n"
    )
    for cid, n, hyp in (("sup_base_v1", 1, ""), ("sup_cand_v1", 2, hyp2)):
        system(p, cid, n, hyp)
    commit(p, "the candidate and its hypothesis, before the held-out side is read")
    save_text("unseal", evh(p, env, "heldout", "unseal", "sup_v1_test", "--system", "sup_cand_v1",
                            "--reason", "the two-sentence candidate, frozen before the side is read"))  # fmt: skip
    gold = p / "gold_sup"
    gold.mkdir()
    for f in (KIT / "gold").iterdir():
        if f.stem in names[1:]:
            shutil.copy(f, gold / f.name)
    evh(p, env, "label", "import", "sup_v1_test", "g", "--sheet", "gold_sup", "--by", "person:owner")
    evh(p, env, "reference", "promote", "sup_v1_test", "--labels", "g", "--tier", "gold",
        "--reason", "the kit's summaries, for the held-out side", "--by", "person:owner")  # fmt: skip
    for cid in ("sup_cand_v1", "sup_base_v1"):
        evh(p, env, "run", "create", "--system", cid, "--dataset", "sup_v1_test")
    save("heldout_pair", evh(p, env, "stats", "pair", "sup_v1_test", "--a", "sup_cand_v1", "--b",
                             "sup_base_v1", "--metric", "overlap_f1", "--include-exposed", "--json", ok=(0, 6)))  # fmt: skip


def tickets() -> None:
    """A goal with validation and test sets, a grid study and its confirmation (one look), prompt versions, a job,
    and a sealed side: its counts, its reads, the leak check and a paired score that leaves the read items out."""
    p, env = project("tickets")
    kinds = ["bug", "question", "bug", "access", "bug", "question"]
    _datasets_and_goal(p, env)
    _study(p, env)
    _prompts_and_job(p, env)
    names = _sealed_side(p, env, kinds)
    _leak_check(p, env)
    _heldout_pair(p, env, names)


def replay() -> None:
    """The replay example: production, the replay and its faithfulness, writes hidden and the confound, periods."""
    p, env = project("replay")
    DS = "filing_history_v1"
    mine = p / "examples" / "replay-filing"
    shutil.copytree(EXAMPLE, mine, ignore=shutil.ignore_patterns("__pycache__"))
    subprocess.run([sys.executable, str(mine / "make_history.py"), "--out", "replay-filing"], cwd=p, env=env,
                   check=True, capture_output=True)  # fmt: skip
    evh(p, env, "capture", "create", "filing_prod", "--importer", "jsonl",
        "--query", json.dumps({"path": "replay-filing/rows.jsonl"}))  # fmt: skip
    evh(p, env, "dataset", "from-capture", "filing_history_v1", "--capture", "filing_prod", "--fieldset", "filing",
        "--field", "ts", "--field", "started", "--field", "production_issue")  # fmt: skip
    evh(p, env, "dataset", "materialize", "filing_history_v1")
    evh(p, env, "label", "import", "filing_history_v1", "gold", "--sheet", "replay-filing/gold",
        "--by", "person:owner")  # fmt: skip
    evh(p, env, "reference", "promote", "filing_history_v1", "--labels", "gold", "--tier", "gold",
        "--reason", "what each decision should have done", "--by", "person:owner")  # fmt: skip
    prod = json.loads(
        evh(
            p,
            env,
            "run",
            "create",
            "--system",
            "filing_production_v1",
            "--dataset",
            DS,
            "--goal",
            "filing",
            "--json",
        ).stdout
    )
    prod_id = prod["result"]["runs"][0]["run_id"]
    save("faithfulness", evh(p, env, "faithfulness", "measure", "--system", "filing_replay_hidden_v1",
                             "--dataset", DS, "--production", prod_id, "--json"))  # fmt: skip
    hid = json.loads(
        evh(
            p,
            env,
            "run",
            "create",
            "--system",
            "filing_replay_hidden_v1",
            "--dataset",
            DS,
            "--goal",
            "filing",
            "--json",
        ).stdout
    )
    hid_id = hid["result"]["runs"][0]["run_id"]
    cand = json.loads(
        evh(
            p,
            env,
            "run",
            "create",
            "--system",
            "filing_candidate_v3_hidden",
            "--dataset",
            DS,
            "--goal",
            "filing",
            "--json",
        ).stdout
    )
    cand_id = cand["result"]["runs"][0]["run_id"]
    (OUT / "replay_runs.json").write_text(json.dumps({
        "production": prod_id, "replay": hid_id, "candidate": cand_id,
        "replay_metrics": metrics_of(p, hid_id),
        "candidate_metrics": metrics_of(p, cand_id),
        "replay_confound": confound_of(p, hid_id),
        "candidate_confound": confound_of(p, cand_id),
    }, indent=1) + "\n", encoding="utf-8")  # fmt: skip
    save("periods", evh(p, env, "period", "list", "toy_filing", "--system", "filing_replay_hidden_v1",
                        "--dataset", DS, "--json"))  # fmt: skip
    for n in (1, 2, 3):
        save(f"period_compare_{n}", evh(p, env, "period", "compare", "filing_replay_hidden_v1", "--dataset", DS,
                                        "--candidate", "filing_candidate_v3_hidden", "--production", "filing_production_v1",
                                        "--period", str(n), "--metric", "exact", "--json"))  # fmt: skip
    save("models_code", evh(p, env, "model", "list", "--json"))


def outcomes() -> None:
    """Decisions joined to the issues they filed, by fingerprint and a window: coverage, a relabel, the mutants."""
    p, env = project("outcomes")
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    day, minute = dt.timedelta(days=1), dt.timedelta(minutes=1)
    shutil.copytree(KIT / "tickets", p / "tickets")
    evh(p, env, "dataset", "create", "decisions_v1", "--source-dir", "tickets")
    items = sorted(x.stem for x in (p / "tickets").glob("*.txt"))
    t = [now - 30 * day, now - 3 * day, now - 30 * day, now - 30 * day, now - 30 * day, now - 20 * day]

    def iso(x):
        return x.isoformat().replace("+00:00", "Z")

    decisions = [{"id": items[i], "created_at": iso(t[i]), "fp": f"fp{i}", "first_seen": f"s{i}",
                  "action": "file" if i == 0 else "dismiss", "body": "x"} for i in range(6)]  # fmt: skip
    issues = [
        {"id": "is0", "created_at": iso(t[0] + 5 * minute), "fp": "fp0", "first_seen": "s0", "state_reason": "completed",
         "closed_at": iso(t[0] + 2 * day)},
        {"id": "is2", "created_at": iso(t[2] + 120 * minute), "fp": "fp2", "first_seen": "s2", "state_reason": "completed",
         "closed_at": iso(t[2] + day)},
        {"id": "is4", "created_at": iso(t[4] + minute), "fp": "fp4", "first_seen": "another", "state_reason": "completed",
         "closed_at": iso(t[4] + day)},
    ]  # fmt: skip
    for name, rows in (("decisions", decisions), ("issues", issues)):
        (p / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        evh(
            p,
            env,
            "capture",
            "create",
            name,
            "--importer",
            "jsonl",
            "--query",
            json.dumps({"path": f"{name}.jsonl"}),
        )
    (p / "rules.yaml").write_text(
        "- {when: {issue.state_reason: completed}, date: issue.closed_at, under: action, label: file}\n"
        "- {when: {issue.count: 0}, min_age_days: 14, label: dismiss}\n",
        encoding="utf-8",
    )
    join = ["--outcomes", "issues", "--outcomes-as", "issue", "--join", "fp=fp", "--within", "-1m,+15m",
            "--identity", "first_seen=first_seen"]  # fmt: skip
    rules = ["--capture", "decisions", "--map", "rules.yaml"]
    save("label_coverage", evh(p, env, "label", "coverage", "decisions_v1", *rules, *join, "--json"))
    save("label_set", evh(p, env, "label", "from-capture", "outcomes_1", "--dataset", "decisions_v1", *rules, *join,
                          "--action-field", "action", "--json"))  # fmt: skip
    save("label_mutants", evh(p, env, "label", "mutants", "decisions_v1", *rules, *join, "--json", ok=(0, 6)))
    doc = json.loads(
        (p / "data" / "labels" / "decisions_v1" / "outcomes_1" / "labels.json").read_text(encoding="utf-8")
    )
    (OUT / "label_set_doc.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    this_project()
    tickets()
    replay()
    outcomes()
    print(f"wrote {len(list(OUT.glob('*.json')))} file(s) to {OUT}")
