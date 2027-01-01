"""Studies (RFC-029): research by ask/tell over trials on a validation dataset; evidence only from a confirmation.

A study's files (its spec, its log, its trials' systems, its confirmations) are laid out in model/studies, which reads
them too (`state`, `spec`, `events`); this writes them. A study's state (running, stopped, the best so far, what it spent, an open ask) is read from its log, never stored
apart. Every write to the log is under the study's lock (`study:<goal>/<study_id>`, RFC-026). A study never reads a
test set and never suggests a promotion; `study-confirm` is the one step that gives evidence (one look, RFC-029).
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml
from evaluation_harness import _common, _events, _ids, _items, _store, stats
from evaluation_harness.model import runs as _model_runs
from evaluation_harness.model.entity import Problem
from evaluation_harness.model.studies import (
    events,
    log_path,
    spec,
    spec_path,
    state,
    trial_path,
    trial_systems,
)

SAMPLERS = ("grid", "command", "agent")


def fmt_delta(v: Any) -> str:
    """A confirmation's delta as the command and the catalog print it: signed, four significant digits."""
    return f"{v:+.4g}" if isinstance(v, (int, float)) else "none"


STUDY_ID = _ids.STUDY


# ── files ──────────────────────────────────────────────────────────────────────────────────────────────────────────


@contextlib.contextmanager
def locked(goal: str, sid: str):
    """The study's lock for a write, unless this process holds it already (a study job's command holds its own)."""
    from evaluation_harness import _jobs  # noqa: PLC0415

    key = f"study:{goal}/{sid}"
    if key in (os.environ.get("EVH_LOCKS") or "").split(","):
        yield
        return
    with _jobs.holding([(key, True)], os.environ.get("EVH_JOB") or f"pid {os.getpid()}", _jobs.say_waiting):
        yield


@contextlib.contextmanager
def loop_lock(goal: str, sid: str):
    """The study's loop (study-run, study-tell): one at a time, refused at once when another holds it (a job holds it
    already when its command runs). Separate from the log's lock, so study-stop can always write."""
    from evaluation_harness import _jobs  # noqa: PLC0415

    key = f"study-loop:{goal}/{sid}"
    if key in (os.environ.get("EVH_LOCKS") or "").split(","):
        yield
        return
    try:
        with _jobs.holding([(key, True)], os.environ.get("EVH_JOB") or f"pid {os.getpid()}"):
            yield
    except _jobs.Busy as exc:
        _common.die(f"study {goal}/{sid} is running elsewhere ({exc})", "not-allowed")


def append(goal: str, sid: str, ev: dict[str, Any]) -> dict[str, Any]:
    """One event at the log's end, under the study's lock (an append in the SQLite store is a read and a rewrite)."""
    from evaluation_harness._actor import actor  # noqa: PLC0415

    ev = {"at": _common.now(), "actor": actor(), **ev}
    with locked(goal, sid):
        p = log_path(goal, sid)
        before = _store.read_text(p, encoding="utf-8") if _store.is_file(p) else ""
        if before and not before.endswith("\n"):
            before += "\n"
        _store.write_text(p, before + json.dumps(ev, sort_keys=True, default=str) + "\n")
    return ev


# ── the spec ───────────────────────────────────────────────────────────────────────────────────────────────────────


def problems(goal: str, sid: str, s: dict[str, Any]) -> list[str]:
    """What is wrong with a spec, before anything runs."""
    from evaluation_harness import _looks  # noqa: PLC0415

    out = []
    if not STUDY_ID.fullmatch(sid):
        out.append(f"study id {sid!r}: {STUDY_ID.problem(sid)} ({STUDY_ID.says()})")
    goals = _common.load_goals()
    if goal not in goals:
        out.append(f"goal {goal!r} does not exist (data/goals/)")
    ds = s.get("dataset")
    if not ds:
        out.append("dataset: the validation dataset trials run on")
    elif _looks.is_test_set(str(ds)):
        out.append(
            f"dataset {ds} is a test set: a study runs on validation items; study-confirm reads a test set"
        )
    if not (s.get("baseline") or {}).get("system"):
        out.append("baseline: {system: <system_id>} (the system the study starts from)")
    if not s.get("measure"):
        out.append("measure: the goal's metric the study is decided on")
    sampler = s.get("sampler")
    name = sampler if isinstance(sampler, str) else (sampler or {}).get("command") and "command"
    if name not in SAMPLERS:
        out.append("sampler: grid, agent, or {command: '<a program speaking ask/tell>'}")
    acc = s.get("accept") or {}
    if not (acc == "test" or (isinstance(acc, dict) and ("point" in acc or acc.get("rule") == "test"))):
        out.append("accept: {point: {min_gain: 0}} or test")
    stop = s.get("stop") or {}
    if not stop.get("trials") and stop.get("usd") is None and stop.get("wall_h") is None:
        out.append("stop: at least one bound: trials, usd or wall_h")
    if name == "grid" and not ((s.get("space") or {}).get("groups")):
        out.append("space.groups: what the grid sampler tries")
    return out


def frozen_hash(s: dict[str, Any], goal: str | None = None, sid: str | None = None) -> str:
    """One hash over the spec's bytes (a comment changed is a change: the spec is the study's record) and the files it
    freezes, checked before every trial."""
    raw = (
        _store.read_bytes(spec_path(goal, sid))
        if goal and sid and _store.is_file(spec_path(goal, sid))
        else b""
    )
    h = hashlib.sha256(raw or json.dumps(s, sort_keys=True, default=str).encode())
    for f in s.get("frozen") or []:
        p = Path(str(f))
        p = p if p.is_absolute() else _common.ROOT / p
        h.update(str(f).encode())
        h.update(_store.read_bytes(p) if _store.is_file(p) else b"(missing)")
    return h.hexdigest()


# ── a trial's system ───────────────────────────────────────────────────────────────────────────────────────────────


def _set_path(d: dict[str, Any], dotted: str, value: Any) -> None:
    cur = d
    parts = dotted.split(".")
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
        if not isinstance(cur, dict):
            _common.die(f"{dotted}: {p} is not a mapping in the baseline's params", "bad-argument")
    cur[parts[-1]] = value


def _get_path(d: dict[str, Any], dotted: str) -> Any:
    cur: Any = d
    for p in dotted.split("."):
        if not isinstance(cur, dict) or p not in cur:
            return None
        cur = cur[p]
    return cur


def system_of(system_id: str) -> tuple[Path, dict[str, Any]]:
    """A system by its id (a trial's included): its file and its content."""
    from evaluation_harness._hypothesis import system_ids  # noqa: PLC0415

    p = system_ids().get(system_id)
    if p is None:
        _common.die(f"no system {system_id!r} (evh system list)", "not-found")
    return p, yaml.safe_load(_store.read_text(p, encoding="utf-8")) or {}


def write_trial_system(goal: str, sid: str, k: int, base_cid: str, proposal: dict[str, Any]) -> str:
    """Trial k's system: the baseline's (or the best so far's) with the proposal's changes, written once."""
    from evaluation_harness import _prompts  # noqa: PLC0415

    _p, base = system_of(base_cid)
    cfg = copy.deepcopy(base)
    cid = f"{sid}-t{k}"
    cfg["system_id"] = cid
    cfg.pop("hypothesis", None)
    params = cfg.setdefault("params", {})
    for path, value in (proposal.get("params") or {}).items():
        _set_path(params, str(path), value)
    root = cfg.get("prompt_root") or {}
    for name, text in (proposal.get("prompts") or {}).items():
        rel = (
            str(name)[len(str(root.get("name"))) + 1 :]
            if root and str(name).startswith(f"{root.get('name')}/")
            else None
        )
        in_root = rel is not None and rel in (root.get("vary") or [])
        before = (
            (root.get("versions") or {}).get(rel)
            if in_root
            else ((cfg.get("prompts") or {}).get(name) or {}).get("version")
        )
        doc, _new = _prompts.record(
            str(name),
            str(text).encode("utf-8"),
            source={"study": f"{goal}/{sid}", "trial": k},
            note=str(proposal.get("hypothesis") or f"trial {k} of {sid}"),
            parent=before,
        )
        if in_root:
            # A varied file of the prompt root (RFC-028): this version goes into the trial's run copy of the root.
            cfg["prompt_root"] = {**root, "versions": {**(root.get("versions") or {}), rel: doc["id"]}}
            root = cfg["prompt_root"]
        else:
            cfg.setdefault("prompts", {})[str(name)] = {"version": doc["id"]}
    path = trial_path(goal, sid, k)
    try:
        _store.create_new(path, yaml.safe_dump(cfg, sort_keys=False).encode("utf-8"))
    except FileExistsError:
        _common.die(
            f"{path} exists: trial {k} was written before (resume continues after the last trial)",
            "would-overwrite",
        )
    return cid


# ── running and comparing ──────────────────────────────────────────────────────────────────────────────────────────


def run_system(
    cid: str,
    dataset: str,
    goal: str | None = None,
    round_id: str | None = None,
    repeats: int = 1,
    items: Path | None = None,
    most: float | None = None,
) -> tuple[int, float, list[str]]:
    """`evh run create` of a system on a dataset as a child, given what is left of the cap (RFC-026), and no more than
    `most` (what the study has left of its own): (exit, spent, run ids)."""
    import tempfile  # noqa: PLC0415

    from evaluation_harness import _spend  # noqa: PLC0415

    inputs = {
        "system": cid,
        "dataset": dataset,
        **({"goal": goal} if goal else {}),
        **({"round": round_id} if round_id else {}),
        **({"repeat": repeats} if repeats > 1 else {}),
        **({"items": str(items)} if items is not None else {}),
    }
    # run-create in a process of its own, the generic worker's (ADR-0033): its answer on stdout, its lines on stderr
    with tempfile.TemporaryDirectory(prefix="evh-trial-") as td:
        f = Path(td) / "inputs.json"
        _common.write_text_atomic(f, json.dumps(inputs, sort_keys=True) + "\n")
        from evaluation_harness import _cmdline  # noqa: PLC0415

        argv = _cmdline.worker_argv("run-create", f)
        # the arm is a child told to write UTF-8 (_spend.run_child); replacement keeps a stray byte from crashing here
        r, paid = _spend.run_child(
            argv,
            most,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
        )
    sys.stderr.write(r.stderr)
    # run create is a typed job: its runs are its answer's (no {values}). An answer that does not read is no run, said
    # so, not swallowed into an empty list (the resume plan's M10)
    runs = []
    if r.returncode == 0:
        try:
            runs = [x["run_id"] for x in (json.loads(r.stdout).get("result") or {}).get("runs", [])]
        except (ValueError, AttributeError, KeyError, TypeError) as exc:
            _common.die(f"run create for {cid} answered what is not its JSON: {exc}", "failed")
    return r.returncode, paid, runs


def cluster_of(goal: str, s: dict[str, Any], dataset: str) -> str | None:
    """The item field the study's tests on `dataset` count related items by: the goal's `cluster:` for it, else for the
    study's own dataset (a test set the goal lists without one holds the same kind of items, often the other side of one
    split). None: item by item."""
    from evaluation_harness import _common  # noqa: PLC0415

    doc = _common.load_goals().get(goal) or {}
    return _common.goal_cluster(doc, dataset) or _common.goal_cluster(doc, str(s["dataset"]))


def reducer_of(goal: str, metric: str) -> str | None:
    """How the goal makes an arm's repeats one score an item, when the study decides on the goal's own measure; None (the
    mean) for another."""
    prim = ((_common.load_goals().get(goal) or {}).get("success_criteria") or {}).get("primary") or {}
    return str(prim["reduce"]) if prim.get("reduce") and prim.get("measure") == metric else None


def compare(
    dataset: str,
    a: str,
    b: str,
    metric: str,
    lower: bool,
    margin: float | None = None,
    cluster: str | None = None,
    reduce: str | None = None,
) -> dict[str, Any]:
    """`pair-test` of two arms on the dataset (nominal: a study's p values are research): its values, or
    {"error"} when it refuses."""
    try:
        return pair_test(dataset, a, b, metric, lower, margin, cluster=cluster, reduce=reduce)
    except Problem as exc:
        return {"error": f"ERROR ({exc.kind}): {exc}"}


def pair_test(
    dataset: str,
    a: str,
    b: str,
    metric: str,
    lower: bool,
    margin: float | None = None,
    look_level: float | None = None,
    cluster: str | None = None,
    reduce: str | None = None,
) -> dict[str, Any]:
    """The `stats-pair` operation's answer, in this process; the model's refusal (`Problem`) is raised."""
    from evaluation_harness import ops  # noqa: PLC0415

    inputs: dict[str, Any] = {"a": a, "b": b, "metric": metric, "asc" if lower else "desc": True}
    if margin is not None:
        inputs["margin"] = margin
    if look_level is not None:
        inputs["look_level"] = look_level
    if cluster is not None:
        inputs["cluster"] = cluster
    if reduce is not None:
        inputs["reduce"] = reduce
    return ops.OPS["stats-pair"].call(dataset=dataset, **inputs)


def _tie_broken(
    s: dict[str, Any], vs_base: dict[str, Any], vs_tie: dict[str, Any] | None, lower: bool
) -> tuple[bool, str] | None:
    """Whether a trial no better is kept on the spec's `accept.tie_break`, and why: better than the best so far on that
    measure (cheaper, faster), and shown non-inferior to the baseline on the study's own, so concessions do not add up.
    None when the spec names no tie-break."""
    acc = s.get("accept") or {}
    tb = acc.get("tie_break") if isinstance(acc, dict) else None
    if not tb:
        return None
    if not vs_tie or vs_tie.get("error"):
        return False, f"no better on {tb} either: " + str((vs_tie or {}).get("error") or "not compared")
    saved = stats.fell_by(float(vs_tie.get("delta") or 0), lower)
    if saved >= 0:
        return False, f"no better on {tb} either"
    ni = vs_base.get("noninferior")
    if not ni:
        return (
            False,
            f"better on {tb}, and no margin to hold it to the baseline by (accept.margin, or the goal's)",
        )
    if ni.get("verdict") != "non-inferior":
        return False, f"better on {tb}, not shown non-inferior to the baseline ({ni.get('verdict')})"
    return True, f"kept on {tb} (better by {-saved:.4g}): non-inferior to the baseline by the margin"


def decide(
    s: dict[str, Any],
    vs_best: dict[str, Any],
    vs_base: dict[str, Any],
    limits: list[dict[str, Any]],
    vs_tie: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """(kept | dropped | no effect, the reason), by the spec's rule; the limits against the baseline; `vs_tie`, the
    trial against the best so far on the tie-break's measure."""
    if vs_best.get("error"):
        return "dropped", f"not compared: {vs_best['error']}"
    for lim in limits:
        if lim.get("error"):
            return "dropped", f"limit {lim['metric']}: not compared: {lim['error']}"
        if lim["fell_by"] > float(lim["limit"]):
            return (
                "dropped",
                f"{lim['metric']} fell {lim['fell_by']:.4g} against the baseline, beyond its limit {lim['limit']}",
            )
    delta = float(vs_best.get("delta") or 0)
    gain = -delta if vs_best.get("direction") == "lower" else delta
    tie = _tie_broken(s, vs_base, vs_tie, (vs_tie or {}).get("direction") == "lower")
    if gain == 0 and not vs_best.get("wins") and vs_best.get("ties") == vs_best.get("n"):
        same = "measured the same on every item as the best so far"
        return ("kept", f"{same}; {tie[1]}") if tie and tie[0] else ("no effect", same)
    acc = s.get("accept") or {}
    if acc == "test" or acc.get("rule") == "test":
        if vs_best.get("verdict") == "SIGNIFICANT" and gain > 0:
            return "kept", f"separated as better than the best so far (nominal p {vs_best.get('p'):.3g})"
        why = f"not separated from the best so far (nominal p {vs_best.get('p'):.3g})"
    else:
        point = acc.get("point") or {}
        need = float(point.get("min_gain") or 0)
        base = float(vs_best.get("mean_b") or 0)
        if point.get("relative") and base:
            need *= abs(base)
        if gain > need:
            return "kept", f"beat the best so far by {gain:.4g} (needed more than {need:.4g})"
        why = f"gained {gain:.4g} on the best so far, not more than {need:.4g}"
    if tie:
        return ("kept" if tie[0] else "dropped"), f"{why}; {tie[1]}"
    return "dropped", why


def _mean(run_ids: list[str], metric: str) -> float | None:
    vals = []
    for r in run_ids:
        first = _model_runs.first_score(r)
        rec = _model_runs.record(first) if first else None
        if rec is not None:
            v = (rec.get("scores") or {}).get(metric)
            if isinstance(v, (int, float)):
                vals.append(float(v))
    return sum(vals) / len(vals) if vals else None


def lower_is_better(goal: str, metric: str, dataset: str | None = None, declared: str | None = None) -> bool:
    """Whether the study's measure is better lower: the study's own declaration (`declared`, its spec's `direction`: an
    imported study names it) when it is a direction, else the rule every reader uses (`_runs.direction`), the study's
    goal named first: its declaration, else the name table (a study on cost_usd keeps the cheaper trial). The one place
    a study's direction is decided (RFC-041 F1)."""
    from evaluation_harness import _runs  # noqa: PLC0415

    if declared in ("lower", "higher"):
        return declared == "lower"
    return (
        _runs.direction(metric, dataset=dataset, runs=[(Path(), {"goal": goal})], goals=_common.load_goals())
        == "lower"
    )


def trial(
    goal: str,
    sid: str,
    k: int,
    proposal: dict[str, Any],
    ask_id: str | None = None,
    shown: list | None = None,
) -> dict[str, Any]:
    """Run trial k from a proposal, decide it, and append its line (with the items its sampler was shown). Returns
    the line."""
    s, st = spec(goal, sid), state(goal, sid)
    base_cid = st["baseline"]
    best_cid = (st["best"] or {}).get("system_id") or base_cid
    cid = write_trial_system(goal, sid, k, best_cid, proposal)
    code, paid, runs = run_system(
        cid, s["dataset"], goal, st["round"], int(s.get("repeats") or 1), most=dollars_left(s, st)
    )
    metric = str(s["measure"])
    lower = lower_is_better(goal, metric, s.get("dataset"), s.get("direction"))
    line: dict[str, Any] = {
        "event": "trial",
        "k": k,
        "system_id": cid,
        "from": best_cid,
        "change": {"params": proposal.get("params") or {}, "prompts": sorted(proposal.get("prompts") or {})},
        "hypothesis": proposal.get("hypothesis"),
        "rationale": proposal.get("rationale"),
        "runs": runs,
        "cost_usd": round(paid, 8),
        "shown": list(shown or []),
        **({"ask_id": ask_id} if ask_id else {}),
    }
    if code != 0 or not runs:
        line |= {"outcome": "failed", "reason": f"the run ended with exit {code}"}
        return append(goal, sid, line)
    acc = s.get("accept") or {}
    margin = acc.get("margin") if isinstance(acc, dict) else None
    tie_break = acc.get("tie_break") if isinstance(acc, dict) else None
    if margin is None and tie_break:
        crit = (_common.load_goals().get(goal) or {}).get("success_criteria") or {}
        # the goal's margin is in the units of the goal's own measure: it says nothing of another
        if (crit.get("primary") or {}).get("measure") == metric:
            margin = ((crit.get("axes") or {}).get("quality") or {}).get("margin")
    cluster = cluster_of(goal, s, s["dataset"])
    reduce = reducer_of(goal, metric)
    vs_best = compare(s["dataset"], cid, best_cid, metric, lower, cluster=cluster, reduce=reduce)
    vs_best["mean_b"] = _mean(list(_runs_of(s["dataset"], best_cid)), metric)
    vs_base = (
        compare(s["dataset"], cid, base_cid, metric, lower, margin, cluster, reduce)
        if base_cid != best_cid or margin is not None
        else vs_best
    )
    limits = []
    for lim in s.get("limits") or []:
        lo = lower_is_better(goal, str(lim["metric"]), s["dataset"], lim.get("direction"))
        v = compare(s["dataset"], cid, base_cid, str(lim["metric"]), lo, cluster=cluster)
        if v.get("error"):
            limits.append({**lim, "error": v["error"]})
            continue
        d = float(v.get("delta") or 0)
        limits.append({**lim, "fell_by": stats.fell_by(d, lo)})
    vs_tie = (
        compare(
            s["dataset"], cid, best_cid, str(tie_break), lower_is_better(goal, str(tie_break), s["dataset"]),
            cluster=cluster,
        )
        if tie_break
        else None
    )  # fmt: skip
    outcome, reason = decide(s, vs_best, vs_base, limits, vs_tie)
    line |= {
        "outcome": outcome,
        "reason": reason,
        "vs_best": {x: vs_best.get(x) for x in ("delta", "p", "n", "verdict", "error")},
        "vs_baseline": {x: vs_base.get(x) for x in ("delta", "p", "n", "verdict", "error")},
        "nominal": True,
    }
    return append(goal, sid, line)


def right_or_wrong(dataset: str, cids: tuple[str, ...], metric: str, repeats: int = 1) -> bool:
    """Whether the systems' runs on `dataset` say the measure is 0 or 1 an item, as the test will read it: what
    non-inferiority can be shown by (Tango's test, at any size) before a test item is run. Repeats are averaged first, so
    with more than one it is not."""
    from evaluation_harness import _runs  # noqa: PLC0415

    values = [
        row.get(metric)
        for cid in cids
        for d, _m in _runs.runs_on(dataset, system_id=cid)
        for row in _runs.item_rows(d, strict=False, meta=False)
    ]
    known = [v for v in values if isinstance(v, (int, float))]
    return repeats == 1 and bool(known) and all(v in (0, 1) for v in known)


def _runs_of(dataset: str, cid: str) -> list[str]:
    """The system's runs on the study's dataset (a confirmation's runs on the test set are not its trials')."""
    from evaluation_harness import _runs  # noqa: PLC0415

    return [m["run_id"] for _d, m in _runs.runs_on(dataset, system_id=cid)]


# ── samplers ───────────────────────────────────────────────────────────────────────────────────────────────────────


def withheld(goal: str, sid: str) -> str | None:
    """Why the sampler is shown no text: the study's validation dataset names its readers (RFC-044 C), and a sampler is
    not a system that may be called on it. None: its text is shown."""
    from evaluation_harness import _seal  # noqa: PLC0415
    from evaluation_harness.model import datasets as _datasets  # noqa: PLC0415

    dataset = str(spec(goal, sid)["dataset"])
    own = _seal.record_of(dataset)
    names, origins, missing = _datasets.lineage_readers({**own, "dataset_id": dataset})
    never = "the sampler is shown its items' ids and scores, never their text"
    if why := _datasets.lineage_problem({**own, "dataset_id": dataset}):
        return f"{why}; no one may read {dataset} until it is fixed: {never}"
    if missing and _datasets.readers_of(own) is None:
        return f"{dataset} is made from {', '.join(missing)}, which is not in this project: {never}"
    if names is None:
        return None
    where = [o for o in origins if o != dataset]
    return (
        f"{dataset} may be read only by {', '.join(names)}"
        + (f" (readers it has from {', '.join(where)})" if where else "")
        + f": {never}"
    )


def why_withheld(state_: dict[str, Any]) -> dict[str, Any]:
    """The log's line of why a sampler was shown no text, when it was not."""
    return {"text_withheld": state_["text_withheld"]} if state_.get("text_withheld") else {}


def shown_of(goal: str, sid: str, state_: dict[str, Any]) -> list[dict[str, Any]]:
    """The items a sampler's state shows, as the log records them: each one's id and content hash (the dataset's own, so
    it is recorded even where the sampler is not sent it)."""
    from evaluation_harness._common import load_dataset  # noqa: PLC0415

    items = {it["item_id"]: it for it in load_dataset(spec(goal, sid)["dataset"]).get("items") or []}
    return [
        {"item_id": x["item_id"], "sha256": (items.get(x["item_id"]) or {}).get("source_sha256")}
        for x in state_["weakest_items"]
    ]


def weakest(goal: str, sid: str, best_cid: str, n: int) -> list[dict[str, Any]]:
    """The best so far's n weakest validation items on the measure: each one's id, score, text and content hash,
    what a sampler is shown so it can see where the arm fails (and what a confirmation then leaves out). On a dataset
    that names its readers: id and score only."""
    from evaluation_harness import _runs  # noqa: PLC0415
    from evaluation_harness._common import MATERIALIZED, load_dataset  # noqa: PLC0415

    if n <= 0:
        return []
    s = spec(goal, sid)
    metric = str(s["measure"])
    lower = lower_is_better(goal, metric, s.get("dataset"), s.get("direction"))
    runs = _runs.runs_on(s["dataset"], system_id=best_cid)
    if not runs:
        return []
    scores: dict[str, list[float]] = {}
    for d, _m in runs:
        for row in _runs.item_rows(d, strict=False, meta=False):
            v = row.get(metric)
            if isinstance(v, (int, float)):
                scores.setdefault(row["item_id"], []).append(float(v))
    record = load_dataset(s["dataset"])
    items = {it["item_id"]: it for it in record.get("items") or []}
    ranked = sorted(((sum(v) / len(v), i) for i, v in scores.items() if i in items), reverse=lower)[:n]
    out = []
    keep_text = withheld(goal, sid) is None
    for score, iid in ranked:
        it = items[iid]
        if not keep_text:
            out.append({"item_id": iid, metric: score})
            continue
        path = MATERIALIZED / s["dataset"] / (it.get("source_path") or iid)
        text = _items.text_of(path, record, iid) if _store.is_file(path) else ""
        out.append({"item_id": iid, "sha256": it.get("source_sha256"), metric: score, "text": text[:4000]})
    return out


def sampler_state(goal: str, sid: str) -> dict[str, Any]:
    """What a sampler sees: the baseline, the best so far with its weakest validation items (`show_items`, default 5;
    each shown item is recorded), the history, the space, the money left, the directions. Never a test set's items."""
    s, st = spec(goal, sid), state(goal, sid)
    best_cid = (st["best"] or {}).get("system_id") or st["baseline"]
    _p, best_cfg = system_of(best_cid)
    why = withheld(goal, sid)
    return {
        "weakest_items": weakest(goal, sid, best_cid, int(s.get("show_items", 5))),
        **({"text_withheld": why} if why else {}),
        "study": f"{goal}/{sid}",
        "measure": s.get("measure"),
        "baseline": st["baseline"],
        "best": {
            "system_id": best_cid,
            "params": best_cfg.get("params") or {},
            "prompts": {
                n: (_prompt_text(v) if isinstance(v, dict) else None)
                for n, v in (best_cfg.get("prompts") or {}).items()
            },
        },
        "history": [
            {x: t.get(x) for x in ("k", "change", "hypothesis", "outcome", "reason", "vs_best", "cost_usd")}
            for t in st["trials"]
        ],
        "space": s.get("space") or {},
        "money_left": dollars_left(s, st),
        "directions": s.get("directions"),
    }


def _prompt_text(spec_: dict[str, Any]) -> str | None:
    from evaluation_harness import _prompts  # noqa: PLC0415

    with contextlib.suppress(Exception):
        if spec_.get("version"):
            return _prompts.text_of(spec_["version"]).decode("utf-8", "replace")
        if spec_.get("file"):
            p = Path(spec_["file"])
            return _store.read_text(p if p.is_absolute() else _common.ROOT / p, encoding="utf-8")
    return None


def grid_next(goal: str, sid: str) -> dict[str, Any] | None:
    """The grid sampler: the space's groups in order, one value at a time from the best so far; a group ends after
    `move_on_after` trials without a kept one, or when its values are tried. None: the space is exhausted."""
    s, st = spec(goal, sid), state(goal, sid)
    best_cid = (st["best"] or {}).get("system_id") or st["baseline"]
    _p, best_cfg = system_of(best_cid)
    params = best_cfg.get("params") or {}
    tried = {(json.dumps(t.get("change", {}).get("params") or {}, sort_keys=True)) for t in st["trials"]}
    for g in (s.get("space") or {}).get("groups") or []:
        if not g.get("enabled", True) or not g.get("params"):
            continue
        in_group = [t for t in st["trials"] if t.get("group") == g.get("name")]
        move_on_after = g.get("move_on_after")
        since_kept = 0
        for t in in_group:
            since_kept = 0 if t.get("outcome") == "kept" else since_kept + 1
        if move_on_after and since_kept >= int(move_on_after):
            continue
        for path, values in g["params"].items():
            vals = values if isinstance(values, list) else _range(values)
            for v in vals:
                if _get_path(params, str(path)) == v:
                    continue
                change = {str(path): v}
                if json.dumps(change, sort_keys=True) in tried:
                    continue
                return {"params": change, "hypothesis": f"{path} = {v!r} ({g.get('reason') or g.get('name')})",
                        "rationale": "grid: the next value of the group", "group": g.get("name")}  # fmt: skip
    return None


def _range(spec_: Any) -> list[Any]:
    if isinstance(spec_, dict) and {"low", "high", "step"} <= set(spec_):
        out, v = [], float(spec_["low"])
        while v <= float(spec_["high"]) + 1e-12:
            out.append(round(v, 10))
            v += float(spec_["step"])
        return out
    return [spec_]


class CommandSampler:
    """A program speaking ask/tell over stdio, one JSON object a line: {"ask": state} -> a proposal (or
    {"stop": reason}); {"tell": trial} -> {}. Optuna plugs in this way."""

    def __init__(self, command: str) -> None:
        import shlex  # noqa: PLC0415

        self.p = subprocess.Popen(  # nosec B603 - the project's own sampler, named in its spec
            shlex.split(command),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            cwd=_common.ROOT,
            encoding="utf-8",
        )

    def _say(self, msg: dict[str, Any]) -> dict[str, Any]:
        assert self.p.stdin is not None and self.p.stdout is not None
        self.p.stdin.write(json.dumps(msg, default=str) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            return {"stop": "the sampler ended"}
        try:
            out = json.loads(line)
        except ValueError:
            return {"stop": f"the sampler answered no JSON: {line[:120]!r}"}
        return out if isinstance(out, dict) else {"stop": "the sampler answered no object"}

    def ask(self, st: dict[str, Any]) -> dict[str, Any] | None:
        """A proposal for the next trial, or None when the program stops the study."""
        out = self._say({"ask": st})
        return None if out.get("stop") else out

    def tell(self, line: dict[str, Any]) -> None:
        """The trial's line, told to the program."""
        self._say({"tell": line})

    def close(self) -> None:
        """The program's input closed, and the program waited for."""
        with contextlib.suppress(Exception):
            if self.p.stdin:
                self.p.stdin.close()
            self.p.wait(timeout=10)


# ── the loop ───────────────────────────────────────────────────────────────────────────────────────────────────────


def scorer_hash(s: dict[str, Any]) -> str:
    """The scoring code a study's trials are measured by: the harness's code and the baseline system's adapter file,
    by behaviour (_codeid). Checked before every trial: a scorer changed mid-study stops it."""
    from evaluation_harness._adapter import load_adapter, scorer_identity  # noqa: PLC0415
    from evaluation_harness._fingerprint import harness_code_sha256  # noqa: PLC0415

    p, cfg = system_of(s["baseline"]["system"])
    adapter_path = load_adapter(cfg.get("adapter"), p)[3]
    return hashlib.sha256(
        (harness_code_sha256() + ((scorer_identity(adapter_path)[0] or "") if adapter_path else "")).encode()
    ).hexdigest()


def dollars_left(s: dict[str, Any], st: dict[str, Any]) -> float | None:
    """What the next trial may spend: the study's own cap (`stop.usd`) less what its trials spent, whichever process ran
    them, and no more than what this one has left; None with neither."""
    from evaluation_harness import _spend  # noqa: PLC0415

    usd = (s.get("stop") or {}).get("usd")
    own = None if usd is None else max(float(usd) - st["spent_usd"], 0.0)
    return min((c for c in (own, _spend.left()) if c is not None), default=None)


def stop_reason(goal: str, sid: str, started: float, start_hash: str) -> str | None:
    """Why the study stops now, or None: the spec, a file it freezes, the scorer or the references changed, a stop asked for, trials,
    dollars, wall time, patience."""
    from evaluation_harness import _spend  # noqa: PLC0415

    s, st = spec(goal, sid), state(goal, sid)
    if frozen_hash(s, goal, sid) != start_hash:
        return "the spec or a file it freezes changed"
    if (st["start"] or {}).get("scorer_sha256") not in (None, scorer_hash(s)):
        return "the scoring code changed (the harness or the baseline's adapter)"
    if (st["start"] or {}).get("references_sha256") not in (None, _references(s)):
        return "a reference the trials are scored against changed"
    if st["status"] == "stopping":
        return "stopped (study-stop)"
    stop = s.get("stop") or {}
    if stop.get("trials") and len(st["trials"]) >= int(stop["trials"]):
        return f"{stop['trials']} trial(s)"
    if _spend.exhausted() or _spend.reached(st["spent_usd"], stop.get("usd")):
        return "the dollar cap is spent"
    if stop.get("wall_h") and time.time() - started >= float(stop["wall_h"]) * 3600:
        return f"{stop['wall_h']} h of wall time"
    pat = stop.get("patience")
    if pat:
        since = 0
        for t in st["trials"]:
            since = 0 if t.get("outcome") == "kept" else since + 1
        if since >= int(pat):
            return f"{pat} trial(s) without a kept one"
    return None


def open_study(goal: str, sid: str) -> dict[str, Any]:
    """Open the study's round and append `start`."""
    from evaluation_harness import _rounds  # noqa: PLC0415

    s = spec(goal, sid)
    found = problems(goal, sid, s)
    if found:
        _common.die(f"study {goal}/{sid}: " + "; ".join(found), "invalid-file")
    system_of(s["baseline"]["system"])  # refused now when it does not exist
    from evaluation_harness._actor import actor  # noqa: PLC0415
    from evaluation_harness._runs import runs_on  # noqa: PLC0415
    from evaluation_harness.model import rounds as model_rounds  # noqa: PLC0415

    who = actor()
    rid = _rounds.next_id(goal)
    rnd: dict[str, Any] = {
        "round_id": rid,
        "goal": goal,
        "dataset_id": s["dataset"],
        "from": None,
        "hypothesis": str(s.get("directions") or f"study {sid}"),
        "changes": [],
        "baseline": None,
        "arms": [],
        "budget_usd": None,
        "harness": _rounds.harness_now(),
        "status": "open",
        "opened_at": _common.now(),
        "actor": who,
        "study": sid,
    }
    base = s["baseline"]["system"]
    model_rounds.carry(
        rnd,
        base,
        "",
        sorted(m["run_id"] for _d, m in runs_on(s["dataset"], label="", system_id=base)),
        None,
        who,
    )
    _rounds.save(rnd)
    return append(
        goal,
        sid,
        {
            "event": "start",
            "round": rid,
            "baseline": s["baseline"]["system"],
            "spec_sha256": frozen_hash(s, goal, sid),
            "scorer_sha256": scorer_hash(s),
            "references_sha256": _references(s),
            "instruction": s.get("directions"),
        },
    )


def _references(s: dict[str, Any]) -> str | None:
    """The hash of what the trials are scored against: the dataset's gold, else its silver; None with neither."""
    from evaluation_harness import _fingerprint  # noqa: PLC0415

    for tier in ("gold", "silver"):
        with contextlib.suppress(Exception):
            if got := _fingerprint.references_digest(_common.ROOT, f"{tier}/{s['dataset']}", _common.DATA):
                return got
    return None


def close_study(goal: str, sid: str, reason: str) -> dict[str, Any]:
    """Append `end` and close the study's round, its dropped trials retired with their reasons."""
    from evaluation_harness import _rounds  # noqa: PLC0415

    st = state(goal, sid)
    kept = [t for t in st["trials"] if t.get("outcome") == "kept"]
    summary = (
        f"{len(st['trials'])} trial(s), {len(kept)} kept; "
        + (
            f"best: {kept[-1]['system_id']} ({kept[-1].get('hypothesis')})"
            if kept
            else "nothing beat the baseline"
        )
        + ". Research: no evidence; evh study confirm on a test set is the one step that gives it."
    )
    ev = append(
        goal, sid, {"event": "end", "reason": reason, "summary": summary, "spent_usd": st["spent_usd"]}
    )
    if not st["round"]:
        return ev
    from evaluation_harness._actor import actor  # noqa: PLC0415
    from evaluation_harness.model import rounds as model_rounds  # noqa: PLC0415

    who = actor()
    with _rounds.goal_lock(goal):
        rnd = _rounds.find(goal, st["round"])
        if rnd is None or rnd.get("status") == "closed":
            return ev
        for t in st["trials"]:
            if t.get("outcome") != "kept":
                model_rounds.retire(
                    rnd, t["system_id"], str(t.get("reason") or t.get("outcome") or "dropped"), who
                )
        rnd["status"] = "closed"
        rnd["closed_at"] = _common.now()
        rnd["conclusion"] = {"text": summary, "promoted_run": None, "actor": who}
        _rounds.save(rnd)
    return ev


def run_loop(goal: str, sid: str, sampler: Any) -> str:
    """The ask/tell loop for the grid and command samplers, until a stop rule fires. Returns the reason."""
    start = next(e for e in events(goal, sid) if e.get("event") == "start")
    started = time.time()
    while True:
        why = stop_reason(goal, sid, started, start["spec_sha256"])
        if why:
            return why
        st = state(goal, sid)
        k = len(st["trials"]) + 1
        shown: list = []
        if sampler == "grid":
            proposal = grid_next(goal, sid)
        else:
            seen = sampler_state(goal, sid)
            shown = shown_of(goal, sid, seen)
            # Recorded before it is shown: a sampler that then stops, or a trial cut off, has seen the items all the same.
            append(goal, sid, {"event": "shown", "k": k, "shown": shown, **why_withheld(seen)})
            proposal = sampler.ask(seen)
        if proposal is None:
            return "the space is exhausted" if sampler == "grid" else "the sampler stopped"
        group = proposal.pop("group", None)
        _events.say(f"  trial {k}: {proposal.get('hypothesis') or proposal.get('params')}")
        line = trial(goal, sid, k, proposal, shown=shown)
        if group:
            line["group"] = group
            _tag_group(goal, sid, k, group)
        _events.say(f"    {line['outcome']}: {line['reason']}")
        if sampler != "grid":
            sampler.tell(line)


def _tag_group(goal: str, sid: str, k: int, group: str) -> None:
    """The grid's group of trial k, appended (the trial line itself is written once)."""
    append(goal, sid, {"event": "group", "k": k, "group": group})


def _spent_on(cid: str) -> float:
    """What a system's runs spent, finished or not, as their written items say."""
    from evaluation_harness import _spend  # noqa: PLC0415

    base = _model_runs.root()
    ran = (
        [d.name for d in _store.iterdir(base) if d.name.startswith(f"{cid}_")] if _store.is_dir(base) else []
    )
    return round(sum(_spend._run_spend(r)[1] for r in ran), 8)


def mark_interrupted(goal: str, sid: str) -> list[int]:
    """On resume: a trial whose system was written but whose line never was (the study stopped mid-trial) gets a line,
    failed and interrupted, so the numbering goes on after it. Returns those trials' numbers."""
    st = state(goal, sid)
    have = {t.get("k") for t in st["trials"]}
    out = []

    def number(q: Path) -> int | None:
        tail = q.stem[len(f"{sid}-t") :]
        return int(tail) if tail.isdigit() else None

    for p in trial_systems(goal, sid):
        k = number(p)
        if k is None or k in have:
            continue
        append(goal, sid, {"event": "trial", "k": k, "system_id": f"{sid}-t{k}", "change": {"params": {}, "prompts": []},
                           "outcome": "failed", "reason": "interrupted: the study stopped during this trial", "runs": [],
                           "cost_usd": _spent_on(f"{sid}-t{k}"), "shown": []})  # fmt: skip
        out.append(k)
    return out


def new_ask_id() -> str:
    """An ask's id."""
    return secrets.token_hex(4)
