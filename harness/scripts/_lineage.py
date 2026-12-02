"""A system's parent, and what changed from it (RFC-042 D).

    parent:
      system: m2_v1
      change: "the same model, re-deployed on another host"

`change` is the one sentence the author gives. What differs between the system's and its parent's runs is never typed: it
is the parts `run-compare` names between their latest runs on a dataset (compare_runs.moved_between), so a step that says
it changes the prompt and moved the deployment shows both. A step that moved more than one part is flagged. Every reader of
a parent (`system-show`, the arm page, `pair-test`, `evh system lineage`, validate V31, the write that refuses a bad one) reads it
here.
"""

from __future__ import annotations

from typing import Any

from evaluation_harness import _hypothesis, _store

#: What a step that moved more than one part is called, wherever it is shown.
MORE_THAN_ONE = "more than one change"


def block_of(rec: Any) -> dict[str, str] | None:
    """The system's `parent` as {"system", "change"}, None when it has none or it is not a mapping with both."""
    p = rec.get("parent") if isinstance(rec, dict) else None
    if isinstance(p, dict) and isinstance(p.get("system"), str) and isinstance(p.get("change"), str):
        return {"system": p["system"], "change": p["change"]}
    return None


def _read_parents() -> dict[str, dict[str, str]]:
    import yaml  # noqa: PLC0415

    out: dict[str, dict[str, str]] = {}
    for sid, f in _hypothesis.system_ids().items():
        try:
            rec = yaml.safe_load(_store.read_text(f, encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
        if (b := block_of(rec)) is not None:
            out[sid] = b
    return out


def parents(skip: str | None = None) -> dict[str, dict[str, str]]:
    """{system_id: its parent block} for every system of the project that names one (`skip`: leave one out, the system a
    write is about to replace). Read from each system's file, so a file that does not parse is V1's to name; kept while
    the data is what it was read from (a catalog build asks it once for every arm page)."""
    from evaluation_harness.model import view_cache  # noqa: PLC0415

    every = view_cache.get(("system-parents",), _read_parents)
    return {k: v for k, v in every.items() if k != skip}


def chain_from(system: str, parent_of: dict[str, str]) -> list[str]:
    """`system`, its parent, theirs and so on, up to a system with none; ends where a system comes round again."""
    seen = [system]
    cur = parent_of.get(system)
    while cur is not None and cur not in seen:
        seen.append(cur)
        cur = parent_of.get(cur)
    if cur is not None:
        seen.append(cur)
    return seen


def problems(system: str, rec: Any, ids: set[str], others: dict[str, dict[str, str]]) -> list[str]:
    """What is wrong with the system's `parent`, each as one sentence; [] when it has none or it is sound. `ids`: every
    system of the project; `others`: the parent blocks of the other systems (`parents()`)."""
    b = block_of(rec)
    if b is None:
        return []
    p = b["system"]
    if p == system:
        return ["parent.system: a system is not its own parent (it names itself)"]
    if p not in ids:
        return [f"parent.system: no system {p!r} (evh system list)"]
    chain = chain_from(system, {**{k: v["system"] for k, v in others.items()}, system: p})
    if chain[-1] == system:
        return [f"parent: a cycle, {' -> '.join(chain)}"]
    return []


def delta(system: str, parent: str, dataset: str) -> dict[str, Any]:
    """What changed from `parent` to `system` on `dataset`: the parts `run-compare` names between their latest runs there.
    {"dataset", "run", "parent_run", "comparable", "reason", "changed": [parts] | None, "names", "detail",
    "more_than_one"}; `changed` is None when no part can be named: a side has no run on the dataset (comparable None),
    or the runs' fingerprints cannot be compared (comparable False)."""
    from evaluation_harness import _runs, compare_runs  # noqa: PLC0415
    from evaluation_harness.model import runs as model_runs  # noqa: PLC0415

    got: dict[str, Any] = {
        "dataset": dataset,
        "run": None,
        "parent_run": None,
        "comparable": None,
        "reason": None,
    }
    got |= {"changed": None, "names": [], "detail": [], "more_than_one": False}
    mine = model_runs.latest(_runs.runs_on(dataset, system_id=system))
    if mine is None:
        return {**got, "reason": f"no run of {system} on {dataset}"}
    theirs = model_runs.latest(_runs.runs_on(dataset, system_id=parent))
    if theirs is None:
        return {**got, "reason": f"no run of {parent} on {dataset}"}
    got |= {"run": mine[1]["run_id"], "parent_run": theirs[1]["run_id"]}
    a, b = compare_runs.load(got["parent_run"]), compare_runs.load(got["run"])
    why = compare_runs.not_comparable(a, b)
    if why:
        return {**got, "comparable": False, "reason": why}
    moved = compare_runs.moved_between(a, b)
    return {
        **got,
        "comparable": True,
        "changed": moved["moved"],
        "names": compare_runs.moved_names(a, b, moved["moved"]),
        "detail": moved["detail"],
        "more_than_one": len(moved["moved"]) > 1,
    }


def datasets_both_ran_on(system: str, parent: str) -> list[str]:
    """The datasets `system` and `parent` both have a run on, sorted."""
    from evaluation_harness import _runs  # noqa: PLC0415

    def on(s: str) -> set[str]:
        return {str(m["dataset_id"]) for _d, m in _runs.runs_on(None, system_id=s)}

    return sorted(on(system) & on(parent))


def say_step(parent: str, change: str, d: dict[str, Any] | None) -> str:
    """'parent X; changed: prompt (the statement)': one step as the arm page, `system-show` and `arm-show` say it. With no
    delta (no dataset to read the runs on) the parent and the statement alone."""
    if d is None:
        return f"parent {parent}: {change}"
    if d["changed"] is None:
        return f"parent {parent}; changed: not shown, {d['reason']} ({change})"
    what = ", ".join(d["names"]) or "no part of the fingerprint moved"
    return f"parent {parent}; changed: {what} ({change})" + (
        f"; {MORE_THAN_ONE}" if d["more_than_one"] else ""
    )


def of(system: str, rec: dict[str, Any], dataset: str | None = None) -> dict[str, Any] | None:
    """The system's lineage as `system-show` gives it: {"parent", "change", "datasets": [delta, ...]}, None without a
    parent. `dataset`: that one; else every dataset both ran on."""
    b = block_of(rec)
    if b is None:
        return None
    sets = [dataset] if dataset else datasets_both_ran_on(system, b["system"])
    return {
        "parent": b["system"],
        "change": b["change"],
        "datasets": [delta(system, b["system"], d) for d in sets],
    }


def for_arm(system: str, dataset: str) -> dict[str, Any] | None:
    """The system's parent as an arm on `dataset` shows it: {"system", "change", "text", **delta}, None without a parent."""
    b = parents().get(system)
    if b is None:
        return None
    d = delta(system, b["system"], dataset)
    return {"system": b["system"], "change": b["change"], **d, "text": say_step(b["system"], b["change"], d)}


def steps(dataset: str, measure: str | None = None) -> dict[str, Any]:
    """Every system that has a parent or is one, as a tree in reading order (a parent before its children, siblings by id):
    for each step the system's paired difference from its parent on `dataset` (`pair-test --a S --b parent`, one per
    step), what changed, and the statement. A root has no step. A step whose test cannot be made says why."""
    from evaluation_harness import _runs  # noqa: PLC0415
    from evaluation_harness.model import datasets as model_datasets  # noqa: PLC0415
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.ops import stats  # noqa: PLC0415

    model_datasets.DATASET.get(dataset)
    ids = set(_hypothesis.system_ids())
    block = {s: b for s, b in parents().items() if b["system"] in ids}
    kids: dict[str, list[str]] = {}
    for sid, b in block.items():
        kids.setdefault(b["system"], []).append(sid)
    roots = sorted(s for s in kids if s not in block)
    measure = measure or _runs.deciding_metric(dataset, refuse=False)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()

    def visit(sid: str, depth: int) -> None:
        if sid in seen:
            return
        seen.add(sid)
        b = block.get(sid)
        row: dict[str, Any] = {
            "system": sid,
            "parent": b["system"] if b else None,
            "depth": depth,
            "change": b["change"] if b else None,
            "changed": None,
            "test": None,
            "why": None,
        }
        if b:
            d = delta(sid, b["system"], dataset)
            row["changed"] = d
            if d["run"] is None or d["parent_run"] is None:
                row["why"] = d["reason"]
            else:
                try:
                    got = stats.pair_test(dataset=dataset, a=sid, b=b["system"], metric=measure)["values"]
                    row["test"] = {
                        k: got.get(k)
                        for k in ("delta", "p", "verdict", "n", "direction", "method", "threshold")
                    }
                except Problem as exc:
                    row["why"] = str(exc)
        rows.append(row)
        for kid in sorted(kids.get(sid, [])):
            visit(kid, depth + 1)

    for r in roots:
        visit(r, 0)
    for r in sorted(
        block
    ):  # a cycle has no root: shown from where it is first met, once (validate V31 fails it)
        visit(r, 0)
    return {
        "dataset": dataset,
        "measure": measure,
        "rows": rows,
        **({"selection_only": True} if model_datasets.selection_only(dataset) else {}),
    }
