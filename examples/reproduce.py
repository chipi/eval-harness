#!/usr/bin/env python3
"""Rerun any eval in this repository and see whether its findings hold.

    python examples/reproduce.py plan     scifact [--level local|hosted|baselines|all]
    python examples/reproduce.py data     scifact
    python examples/reproduce.py run      scifact  --level local [--arms bm25,e5_base]
    python examples/reproduce.py run      scifact  --system sf_mine_v1     [or --system path/to/sf_mine_v1.yaml]
    python examples/reproduce.py compare  scifact

(or `make plan|data|reproduce|compare EXP=scifact` from the repository root; `SYSTEM=` is --system.)

plan     what a rerun involves before anything is spent: every arm, what it cost and how
         long it took when it was measured, what is installed, which data is present and
         which route a hosted arm would take. Free, offline.
data     the example's environment (`uv sync`), its public data (`fetch.py`), and the
         hash check against the committed dataset files (`make dataset-materialize`).
run      reruns the chosen arms as throwaway runs (`scripts/cli.py run create --scratch`, under
         harness/.build/scratch/runs/ -- gitignored, read by nothing that reads runs), never
         beside the committed runs, which stay the record. A hosted arm's spend is
         capped at twice what it was billed when measured (EVAL_MAX_COST_USD per run).
         Each arm is `scripts/cli.py run create --system <id> --dataset <the eval's dataset>` on the
         system in the example's systems/ folder. --system adds a system of your own, on the
         same items: a system id the harness can find (data/systems/), or a system file
         (system_id: <prefix><name>_v1, params, adapter; no dataset_id, goal or round),
         installed as data/systems/<id>.yaml for the length of the run and removed after.
compare a replication card: each rerun arm against its committed run on the same items,
         and every committed verdict (significant or not) re-tested with your reruns substituted
         in. Written to harness/.build/reproduce/<eval>/REPLICATION.md.

What counts as reproduced is different for the two kinds of arm, and the card says which
applies. A local model with pinned weights should give the same answers, so its card
reports exact item agreement. A hosted model is not deterministic even at temperature 0,
and can be updated or retired upstream, so its digits are not expected to match: what
must hold is the VERDICT -- which arms differ significantly from which. The committed
predictions remain the record either way.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import statistics as st
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HARNESS = ROOT / "harness"
DATA = HARNESS / "data"
CARDS = HARNESS / ".build" / "reproduce"
sys.path.insert(0, str(HERE / "_shared"))
sys.path.insert(0, str(HARNESS))  # the evaluation_harness package (a link to scripts/)
os.environ.setdefault("EVAL_HOME", str(HARNESS))
from eval_arms import arm_of  # noqa: E402
from evaluation_harness import _store  # noqa: E402
from evaluation_harness._runs import runs_on  # noqa: E402
from evaluation_harness.model import runs as model_runs  # noqa: E402

#: Arms that are not models -- floors that check the scorer. Free and deterministic.
BASELINES = {"lead3", "keyword", "constant", "capitalized", "nothing", "random", "first_k", "length"}
HOSTED_PROVIDERS = {"litellm", "rerank"}


def registry() -> dict:
    return {e["slug"]: e for e in json.loads(_store.read_text(HERE / "evals.json"))["evals"]}


def _load_dotenv() -> None:
    """harness/.env, read by the harness's own loader -- an exported variable always wins."""
    from evaluation_harness._common import load_dotenv  # noqa: PLC0415 - harness/ is on sys.path above

    load_dotenv(HARNESS / ".env")


# ── what was measured ───────────────────────────────────────────────────────────────────
def _arm(exp: dict, cid: str) -> str | None:
    """The arm a system id names, None when it is not a measurement arm of this eval (see eval_arms)."""
    return arm_of(exp["prefix"], cid)


def committed(exp: dict) -> dict:
    """{arm: {cid, dir, score, kind, cost, minutes, model, goal}} from the committed record: the score each run
    made when it ran, read under the label `base` names ("runs": a plain run's own)."""
    out = {}
    for d, m in runs_on(exp["dataset"], label="" if exp["base"] == "runs" else exp["base"]):
        cid = m.get("system_id", "")
        arm = _arm(exp, cid) if cid.startswith(exp["prefix"]) else None
        if arm is None:
            continue
        params = m.get("params") or {}
        kind = (
            "baseline"
            if arm in BASELINES
            else "hosted"
            if params.get("provider") in HOSTED_PROVIDERS
            else "local"
        )
        out[arm] = {
            "cid": cid,
            "dir": d,
            "score": m["scores"][exp["metric"]],
            "kind": kind,
            "model": params.get("model"),
            "n": m.get("n_items"),
            "goal": m.get("goal"),
        }
    # Cost and time come from the runs themselves, where the provider's response was recorded.
    table = json.loads(_store.read_text(HERE / "local_models.json"))
    pins, safe = table["revisions"], table.get("safetensors", {})
    made: dict = {}
    for d, m in runs_on(exp["dataset"]):
        made.setdefault(m.get("system_id"), []).append((d, m))
    for _arm_name, a in out.items():
        a["cost"], a["minutes"] = 0.0, None
        # A rerun loads the safetensors conversion where one was verified to give identical
        # outputs, so it never unpickles a checkpoint; otherwise the revision that was measured.
        a["safetensors"] = a["kind"] == "local" and a["model"] in safe
        a["revision"] = (
            (safe[a["model"]]["revision"] if a["safetensors"] else pins.get(a["model"]))
            if a["kind"] == "local"
            else None
        )
        for d, m in made.get(a["cid"], []):
            from evaluation_harness._runs import item_rows  # noqa: PLC0415 - harness/ is on sys.path above

            rows = list(item_rows(d))
            a["cost"] = sum(float(((r.get("_meta") or {}).get("usage") or {}).get("cost") or 0) for r in rows)
            lat = (m.get("scores") or {}).get("latency_ms")
            if lat is not None:
                a["minutes"] = (lat * (m.get("n_items") or 0) + (m.get("warmup_ms") or 0)) / 60000
    return out


def systems(exp: dict) -> dict:
    """{system_id: path} for the example's systems (examples/<task>/systems/, and its subfolders)."""
    out = {}
    for p in sorted(_store.glob(HERE / exp["example"] / "systems", "**/*.yaml")):
        rec = yaml.safe_load(_store.read_text(p)) or {}
        if rec.get("system_id"):
            out[rec["system_id"]] = p
    return out


def select(arms: dict, level: str, only: str | None) -> list:
    if only:
        names = [a.strip() for a in only.split(",") if a.strip()]
        unknown = [a for a in names if a not in arms]
        if unknown:
            raise SystemExit(
                f"not a measured arm of this eval: {', '.join(unknown)}\narms: {', '.join(sorted(arms))}"
            )
        return names
    kinds = {
        "local": {"local", "baseline"},
        "hosted": {"hosted"},
        "baselines": {"baseline"},
        "all": {"local", "baseline", "hosted"},
    }[level]
    return sorted(a for a, v in arms.items() if v["kind"] in kinds)


def _venv_python(exp: dict) -> Path:
    return HERE / exp["example"] / ".venv" / "bin" / "python"


def _route() -> str:
    import gateway  # noqa: PLC0415

    try:
        r = gateway.route({"model": next(iter(gateway.models()))})
        return "proxy " + r["endpoint"] if r["mode"] == "proxy" else "OpenRouter, directly"
    except SystemExit:
        return ""


# ── plan ────────────────────────────────────────────────────────────────────────────────
def plan(exp: dict, level: str, only: str | None) -> int:
    _load_dotenv()
    arms = committed(exp)
    chosen = select(arms, level, only)
    print(
        f"\n{exp['bench']} · {exp['dataset']} · metric {exp['metric']} · "
        f"{len(arms)} measured arms, committed record: harness/data/runs/\n"
    )
    print(f"  {'arm':16s} {'kind':9s} {'committed':>10s} {'billed':>9s} {'time':>9s}")
    for a in sorted(chosen, key=lambda a: (arms[a]["kind"], a)):
        v = arms[a]
        m = v["minutes"]
        t = "?" if m is None else "<1 min" if m < 1 else f"{m:.0f} min"
        print(f"  {a:16s} {v['kind']:9s} {v['score']:10.4f} {'${:.3f}'.format(v['cost']):>9s} {t:>9s}")
    cost = sum(arms[a]["cost"] for a in chosen)
    mins = sum(arms[a]["minutes"] or 0 for a in chosen)
    print(
        f"\n  {len(chosen)} arm(s): billed ${cost:.2f} when measured; about {mins / 60:.1f} h of "
        "compute on the machine that measured them\n  (local timings depend on the machine that measured them; "
        "hosted timings are mostly waiting on the provider)"
    )

    venv = _venv_python(exp)
    have = {d: _store.is_dir(DATA / "materialized" / d) for d in exp["datasets"]}
    needs_hosted = any(arms[a]["kind"] == "hosted" for a in chosen)
    route = _route()
    print("\n  ready?")
    print(f"    environment   {'yes' if _store.is_file(venv) else 'no  -> make data EXP=' + exp['slug']}")
    for d, ok in have.items():
        print(f"    data {d:14s} {'yes, hash-checked' if ok else 'no  -> make data EXP=' + exp['slug']}")
    if needs_hosted:
        print(f"    hosted route  {route or 'NONE -> put OPENROUTER_API_KEY in harness/.env'}")
    if exp.get("note"):
        print(f"\n  note: {exp['note']}")
    if exp["slug"] == "summarization-dailymail":
        print(
            "\n  note: only the five local arms were measured on this slice; the hosted arms"
            " were not, so there is nothing to compare them against"
        )
    print(
        f"\n  then:  make reproduce EXP={exp['slug']} LEVEL={level}"
        + (f" ARMS={only}" if only else "")
        + f"\n         make compare EXP={exp['slug']}\n"
    )
    return 0


# ── data ────────────────────────────────────────────────────────────────────────────────
def data(exp: dict, light: bool = False) -> int:
    ex = HERE / exp["example"]
    if not shutil.which("uv"):
        raise SystemExit(
            "uv is not installed: https://docs.astral.sh/uv/ "
            "(curl -LsSf https://astral.sh/uv/install.sh | sh)"
        )
    # --light: the base environment only -- hosted arms, BM25 and the baselines, no
    # PyTorch. What CI uses; a full rerun of the local models needs the extras.
    sync = ["uv", "sync"] + ([] if light else [f"--extra={x}" for x in exp.get("extras", [])])
    _run(sync, cwd=ex)
    for args in exp["fetch"]:
        _run(["uv", "run", "fetch.py", *args], cwd=ex)
    for d in exp["datasets"]:
        _run(
            [str(_venv_python(exp)), "scripts/cli.py", "dataset", "materialize", d],
            cwd=HARNESS,
        )
    print(f"\ndata for {exp['slug']} fetched and hash-checked against the committed dataset files")
    return 0


def _run(cmd: list, cwd: Path, env: dict | None = None) -> None:
    print("  $", " ".join(cmd), f"   (in {cwd.relative_to(ROOT)})", flush=True)
    r = subprocess.run(cmd, cwd=cwd, env=env)
    if r.returncode != 0:
        raise SystemExit(f"failed ({r.returncode}): {' '.join(cmd)}")


# ── run ─────────────────────────────────────────────────────────────────────────────────
def run(exp: dict, level: str, only: str | None, extra: str | None = None) -> int:
    _load_dotenv()
    arms = committed(exp)
    chosen = [] if extra and not only else select(arms, level, only)
    known = systems(exp)
    venv = _venv_python(exp)
    if not _store.is_file(venv):
        raise SystemExit(f"no environment for {exp['slug']} yet: make data EXP={exp['slug']}")
    missing = [d for d in exp["datasets"] if not _store.is_dir(DATA / "materialized" / d)]
    if missing:
        raise SystemExit(f"data not fetched ({', '.join(missing)}): make data EXP={exp['slug']}")
    if any(arms[a]["kind"] == "hosted" for a in chosen) and not _route():
        raise SystemExit(
            "hosted arms selected but no route: put OPENROUTER_API_KEY in "
            "harness/.env (see docs/REPRODUCE.md)"
        )
    for a in chosen:
        cid = arms[a]["cid"]
        if cid not in known:
            raise SystemExit(f"no system with system_id {cid} under {exp['example']}/systems")
        env = dict(os.environ)
        if arms[a]["kind"] == "hosted":
            # Twice what it was billed, never less than five cents: room for a dearer
            # provider route, not for a runaway loop.
            env["EVAL_MAX_COST_USD"] = f"{max(0.05, 2 * arms[a]['cost']):.2f}"
        print(f"\n── {a} ({arms[a]['kind']})", flush=True)
        with _pinned(known[cid], arms[a]) as system_id:
            _run(_run_cmd(venv, system_id, exp, arms[a]["goal"]), cwd=HARNESS, env=env)
    if extra:
        _run_new_arm(exp, arms, extra, venv)
    print(
        f"\nreruns are throwaway runs in {model_runs.root(scratch=True).relative_to(ROOT)}/   "
        f"next: make compare EXP={exp['slug']}"
    )
    return 0


def _run_cmd(venv: Path, system_id: str, exp: dict, goal: str | None) -> list:
    """The system on the eval's dataset, for the goal the committed run was measured for (a system names neither)."""
    return [
        str(venv),
        "scripts/cli.py",
        "run",
        "create",
        "--system",
        system_id,
        "--dataset",
        exp["dataset"],
        "--scratch",
        *(["--goal", goal] if goal else []),
    ]


@contextlib.contextmanager
def _installed(system_id: str, text: str):
    """The system as data/systems/<id>.yaml for the length of a run, where `run.py --system` finds it; removed after.

    A run finds a system by id in data/systems and in the folders validate.json's `systems` names (the examples'),
    and a copy elsewhere is not found. When the same id is in both, the harness takes the one in data/systems
    (checked here, not assumed), so a pinned copy of an example's system wins while it is there. The copy is
    removed when the run ends, so none is left in the repository."""
    from evaluation_harness.model.systems import SYSTEM  # noqa: PLC0415 - harness/ is on sys.path above

    dst = DATA / "systems" / f"{system_id}.yaml"
    _store.mkdir(dst.parent, parents=True, exist_ok=True)
    if not _store.create_new(dst, text.encode("utf-8")):
        raise SystemExit(f"{dst.relative_to(ROOT)} is already there: a system of that id is in the project")
    try:
        if Path(SYSTEM.path(system_id)).resolve() != dst.resolve():
            raise SystemExit(f"the harness would not run {dst.relative_to(ROOT)} for {system_id}")
        yield system_id
    finally:
        _store.unlink(dst, missing_ok=True)


@contextlib.contextmanager
def _pinned(system_path: Path, arm: dict):
    """The system id to run, with its weights pinned to the ones the committed run loaded.

    The example systems name a model, not a revision, so a fresh machine downloads whatever
    Hugging Face serves today -- which may not be what was measured. Every committed local
    run recorded the snapshot it loaded, so the rerun asks for exactly that one. Run from a copy
    (see `_installed`); the example's system is the record and is not edited.
    """
    sid = yaml.safe_load(_store.read_text(system_path))["system_id"]
    if not arm.get("revision"):
        yield sid
        return
    rec = yaml.safe_load(_store.read_text(system_path))
    rec["adapter"] = str((system_path.parent / rec.get("adapter", "")).resolve())
    rec.setdefault("params", {})["revision"] = arm["revision"]
    what = (
        "the verified safetensors conversion of the committed run's weights"
        if arm.get("safetensors")
        else "the committed run's weights"
    )
    text = f"# {system_path.relative_to(ROOT)}, pinned to {what}\n" + yaml.safe_dump(rec, sort_keys=False)
    print(
        f"  weights pinned to {arm['revision'][:12]}"
        + (
            " (the verified safetensors conversion of the committed weights)"
            if arm.get("safetensors")
            else " (the committed revision)"
        )
    )
    with _installed(sid, text):
        yield sid


def _run_new_arm(exp: dict, arms: dict, given: str, venv: Path) -> None:
    """Your own system, measured on the same items and scored by the same code: a system id the harness
    can find, or a system file (installed under its id for the run)."""
    path = Path(given).resolve()
    rec = yaml.safe_load(_store.read_text(path)) if _store.is_file(path) else None
    if rec is None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", given):
        raise SystemExit(f"no system file at {path} (and {given!r} is not a system id)")
    if rec is not None and not isinstance(rec, dict):
        raise SystemExit(f"{path.name}: not a system file (a system_id and its params)")
    sid = rec.get("system_id", "") if rec is not None else given
    if _arm(exp, sid) is None:
        raise SystemExit(
            f"{given}: system_id must look like {exp['prefix']}<name>_v1 to join the comparison (got {sid!r})"
        )
    if sid in {a["cid"] for a in arms.values()}:
        raise SystemExit(f"{sid} is a committed arm; give yours a new name")
    env = dict(os.environ)
    if not env.get("EVAL_MAX_COST_USD"):
        env["EVAL_MAX_COST_USD"] = "1.00"
        print("  EVAL_MAX_COST_USD not set -- capping this arm at $1.00")
    print(f"\n── {_arm(exp, sid)} (yours)", flush=True)
    goal = next((a["goal"] for a in arms.values() if a["goal"]), None)
    if rec is None:
        _run(_run_cmd(venv, sid, exp, goal), cwd=HARNESS, env=env)
        return
    if rec.get("adapter"):
        rec["adapter"] = str((path.parent / rec["adapter"]).resolve())
    with _installed(sid, f"# {path}, run as a copy\n" + yaml.safe_dump(rec, sort_keys=False)):
        _run(_run_cmd(venv, sid, exp, goal), cwd=HARNESS, env=env)


# ── compare ─────────────────────────────────────────────────────────────────────────────
def _items(run_dir: Path, metric: str) -> dict:
    from evaluation_harness._runs import item_rows  # noqa: PLC0415 - harness/ is on sys.path above

    return {r["item_id"]: float(r[metric]) for r in item_rows(run_dir) if metric in r}


def _latest_repro(exp: dict) -> dict:
    """{arm: score dir} -- the newest rerun (throwaway run) of each measured arm, as the score it made when it ran."""
    out: dict = {}
    root = model_runs.root(scratch=True)
    for run in sorted(_store.iterdir(root)) if _store.is_dir(root) else []:
        first = model_runs.first_score(run)
        m = model_runs.record(first) if first else None
        if m is None or not m.get("system_id", "").startswith(exp["prefix"]):
            continue
        arm = _arm(exp, m["system_id"])
        if (
            m.get("dataset_id") == exp["dataset"]
            and arm is not None
            and (arm not in out or m.get("created_at", "") >= out[arm][1])
        ):
            out[arm] = (first, m.get("created_at", ""))
    return {a: d for a, (d, _) in out.items()}


def _paired_p(a: list, b: list, perms: int = 10000, seed: int = 20261014) -> float:
    """The harness's paired sign-flip p (stats.sign_flip_p) on the per-item differences."""
    from evaluation_harness.stats import sign_flip_p  # noqa: PLC0415 - harness/ is on sys.path above

    return sign_flip_p([x - y for x, y in zip(a, b)], permutations=perms, seed=seed)


def _family(exp: dict, runs: list, cids: dict, arm: str | None = None) -> tuple[list, list]:
    """(not significant, significant) opponents of `arm` (the leader by default), Holm-corrected, over `runs` (run
    directories, one for each arm of the family).

    `cids` is {arm: system id}: the family is the eval's arms, named one by one (the ids no longer share a suffix).
    The runs are read by `family-test` in a project of their own: a temporary one whose data is this project's, but for
    its runs, which are links to `runs` (a rerun in place of the run it re-does)."""
    a_cid = cids[arm or exp["leader"]]
    by_cid = {c: a for a, c in cids.items()}
    with tempfile.TemporaryDirectory(prefix="evh-reproduce-") as tmp:
        home = Path(tmp)
        (home / "data" / "runs").mkdir(parents=True)
        (home / "config.yaml").write_text("store: files\n", encoding="utf-8")
        for entry in sorted(_store.iterdir(DATA)):
            if entry.name != "runs":
                (home / "data" / entry.name).symlink_to(entry.resolve(), target_is_directory=entry.is_dir())
        for run in runs:
            (home / "data" / "runs" / run.name).symlink_to(run.resolve(), target_is_directory=True)
        r = subprocess.run(
            [
                sys.executable,
                str(HARNESS / "scripts" / "cli.py"),
                "stats",
                "family",
                exp["dataset"],
                "--a",
                a_cid,
                "--against",
                ",".join(cids.values()),
                "--metric",
                exp["metric"],
                # the eval's leader was chosen from these scores; an arm of yours was not (ADR-0036)
                *([] if arm else ["--chosen"]),
            ],
            capture_output=True,
            text=True,
            cwd=HARNESS,
            env={**os.environ, "EVAL_HOME": str(home)},
            encoding="utf-8",
        )
    if r.returncode != 0:
        raise SystemExit(f"family test failed:\n{r.stderr[-800:]}")
    level, sep = [], []
    for ln in r.stdout.splitlines():
        parts = ln.split()
        if parts and parts[0] in by_cid and parts[0] != a_cid:
            (level if ln.strip().endswith("--") else sep).append(by_cid[parts[0]])
    return level, sep


def _arm_rows(exp: dict, arms: dict, reruns: dict, lines: list) -> dict:
    """Append the card's table row of each rerun arm to `lines`; each arm's status."""
    statuses = {}
    for a in sorted(reruns):
        if a not in arms:
            continue
        c = _items(arms[a]["dir"], exp["metric"])
        r = _items(reruns[a], exp["metric"])
        common = sorted(set(c) & set(r))
        if not common:
            continue
        ca, ra = [c[i] for i in common], [r[i] for i in common]
        same = sum(abs(x - y) < 1e-9 for x, y in zip(ca, ra))
        p = _paired_p(ca, ra)
        m_new = model_runs.record(reruns[a]) or {}
        m_old = model_runs.record(arms[a]["dir"]) or {}
        up_new, up_old = (_upstream(x) for x in (m_new, m_old))
        upstream = (
            "—"
            if arms[a]["kind"] != "hosted"
            else ("same" if up_new == up_old else f"`{up_old}` → `{up_new}`")
        )
        if len(common) < len(c):
            status = f"PARTIAL ({len(common)}/{len(c)} items)"
        elif same == len(common):
            status = "exact"
        elif p >= 0.05:
            status = "consistent" if arms[a]["kind"] == "hosted" else "within noise, not exact"
        else:
            status = "DIFFERS"
        statuses[a] = status
        lines.append(
            f"| `{a}` | {arms[a]['kind']} | {st.fmean(ca):.4f} | {st.fmean(ra):.4f} | "
            f"{st.fmean(ra) - st.fmean(ca):+.4f} | {same}/{len(common)} | {p:.3f} | "
            f"{upstream} | {status} |"
        )
    return statuses


def compare(exp: dict) -> int:
    arms = committed(exp)
    reruns = _latest_repro(exp)
    if not reruns:
        raise SystemExit(
            f"no reruns yet under {model_runs.root(scratch=True).relative_to(ROOT)}: make reproduce EXP={exp['slug']}"
        )
    lines = [
        f"# Replication card · {exp['bench']}",
        "",
        (
            f"Dataset `{exp['dataset']}`, metric `{exp['metric']}`. Committed record: "
            "`harness/data/runs/`. Reruns: throwaway runs, `harness/.build/scratch/runs/`."
        ),
        "",
        "| arm | kind | committed | rerun | Δ | identical items | paired p | upstream | status |",
        "|---|---|---:|---:|---:|---:|---:|---|---|",
    ]
    statuses = _arm_rows(exp, arms, reruns, lines)

    # VERDICTS. Substitute every rerun for its committed run and re-test the leader against
    # the same family: the committed findings are statements about significant differences, so that is
    # what a replication has to check.
    of = model_runs.run_of
    cids = {a: v["cid"] for a, v in arms.items()}
    level_c, sep_c = _family(exp, [of(v["dir"]) for v in arms.values()], cids)
    level_m, sep_m = _family(exp, [of(reruns.get(a, v["dir"])) for a, v in arms.items()], cids)
    new = sorted(a for a in reruns if a not in arms)
    placed = {}
    # Each new arm against the committed field only -- one family per new arm.
    for a in new:
        field = [of(v["dir"]) for v in arms.values()] + [of(reruns[a])]
        rerun_cid = (model_runs.record(reruns[a]) or {})["system_id"]
        placed[a] = _family(exp, field, {**cids, a: rerun_cid}, a)
    moved = sorted(set(level_c) ^ set(level_m))
    lines += [
        "",
        f"## Verdicts: `{exp['leader']}` against the field, Holm-corrected",
        "",
        f"With {len(reruns)} rerun arm(s) substituted for their committed runs:",
        "",
        f"- not significantly different from the leader — committed: {len(level_c)}, with reruns: {len(level_m)}",
        f"- significantly different — committed: {len(sep_c)}, with reruns: {len(sep_m)}",
    ]
    if moved:
        for a in moved:
            was = "not significant" if a in level_c else "significant"
            now = "not significant" if a in level_m else "significant"
            lines.append(f"- **`{a}` moved: {was} → {now}**")
    else:
        lines.append("- **every committed verdict holds, significant or not**")
    if placed:
        lines += [
            "",
            "## Your arms, against the committed field",
            "",
            "| arm | score | rank | not significantly different from | significantly different from | vs the leader |",
            "|---|---:|---:|---|---:|---|",
        ]
        for a, (level, sep) in placed.items():
            score = st.fmean(_items(reruns[a], exp["metric"]).values())
            rank = 1 + sum(v["score"] > score for v in arms.values())
            vs = "not significant" if exp["leader"] in level else "significant"
            lines.append(
                f"| `{a}` | {score:.4f} | {rank} of {len(arms) + 1} | "
                f"{', '.join(f'`{t}`' for t in sorted(level)) or '—'} | {len(sep)} | {vs} |"
            )
    lines += [
        "",
        (
            "*exact*: every item scored identically. *consistent*: a hosted arm whose "
            "rerun is not distinguishable from its committed run (paired permutation test, "
            "p ≥ 0.05) — hosted models are not deterministic, so the digits are not expected "
            "to match. *DIFFERS*: distinguishable; check the upstream column, the provider "
            "that served it, and the fingerprint diff (`make run-compare`)."
        ),
    ]
    card = "\n".join(lines) + "\n"
    _store.mkdir(CARDS / exp["slug"], parents=True, exist_ok=True)
    _store.write_text(CARDS / exp["slug"] / "REPLICATION.md", card)
    print(card)
    print(f"written to {(CARDS / exp['slug'] / 'REPLICATION.md').relative_to(ROOT)}")
    return 1 if moved or any(s.startswith("DIFFERS") for s in statuses.values()) else 0


def _upstream(m: dict) -> object:
    """The model a run's adapter says answered: the id it declared, else the model asked for."""
    dep = (m.get("fingerprint") or {}).get("deployment") or {}
    return (dep.get("declared") or {}).get("id") or dep.get("model")


def main() -> int:
    reg = registry()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=("plan", "data", "run", "compare", "list"))
    ap.add_argument("eval", nargs="?", help=" | ".join(reg))
    ap.add_argument("--level", default="local", choices=("local", "hosted", "baselines", "all"))
    ap.add_argument("--arms", help="comma-separated arm names; overrides --level")
    ap.add_argument(
        "--system",
        help="run: also measure YOUR system, on the same items: its id (a system the harness finds, e.g. in "
        "data/systems/) or the path of its system file (system_id, params, adapter; installed under its id for the run)",
    )
    ap.add_argument(
        "--light",
        action="store_true",
        help="data: skip the local-model extras (no PyTorch); enough for hosted arms, BM25 and the baselines",
    )
    a = ap.parse_args()
    if a.command == "list" or not a.eval:
        for e in reg.values():
            arms = committed(e)
            kinds = {k: sum(v["kind"] == k for v in arms.values()) for k in ("local", "baseline", "hosted")}
            cost = sum(v["cost"] for v in arms.values())
            print(
                f"  {e['slug']:24s} {e['bench']:32s} {kinds['local']:2d} local, "
                f"{kinds['baseline']} baselines, {kinds['hosted']:2d} hosted   billed ${cost:.2f}"
            )
        return 0
    if a.eval not in reg:
        raise SystemExit(f"unknown eval {a.eval!r}; one of: {', '.join(reg)}")
    exp = reg[a.eval]
    return {
        "plan": lambda: plan(exp, a.level, a.arms),
        "data": lambda: data(exp, a.light),
        "run": lambda: run(exp, a.level, a.arms, a.system),
        "compare": lambda: compare(exp),
    }[a.command]()


if __name__ == "__main__":
    from evaluation_harness._console import degrade_unencodable

    degrade_unencodable()
    raise SystemExit(main())
