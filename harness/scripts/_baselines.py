"""Baselines per goal, in versions written once (RFC-027 D2).

    data/baselines/<goal_id>/<dataset_id>/<n>.json      a goal's baseline on a dataset, version n
    data/baselines/_dataset/<dataset_id>/<n>.json       a dataset's own (a run with no goal), goal null

The current one is the highest n (compared as numbers). A promotion or a rollback writes n + 1 and never touches n;
the write is exclusive (`_store.create_new`), so two promotions at once land as n + 1 and n + 2, the second computed
against the first. Every reader of a baseline reads it here.

A line holds one baseline per reference its scores are against (ADR-0031): a run scored again against a relabelled
dataset's reference is promoted against that reference, beside the baseline on the first, never over it. A version
records its `reference`; one written before it did is against its run's first score's.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _store
from evaluation_harness._common import die

NO_GOAL = "_dataset"


def root(data_dir: Path | None = None) -> Path:
    """The baselines folder of a data root."""
    return (Path(data_dir) / "baselines") if data_dir else _common.BASELINES


def folder(goal: str | None, dataset: str, data_dir: Path | None = None) -> Path:
    """Where a goal's (or, with no goal, the dataset's own) versions on a dataset live."""
    return root(data_dir) / (goal or NO_GOAL) / dataset


def _read(p: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(_store.read_text(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def versions(goal: str | None, dataset: str, data_dir: Path | None = None) -> list[dict[str, Any]]:
    """Every version of one line, oldest first (by number: 10 after 9)."""
    d = folder(goal, dataset, data_dir)
    if not _store.is_dir(d):
        return []
    out = []
    for p in _store.glob(d, "*.json"):
        if p.stem.isdigit() and (doc := _read(p)) is not None:
            out.append(doc | {"version": int(p.stem)})
    return sorted(out, key=lambda x: x["version"])


def current(goal: str | None, dataset: str, data_dir: Path | None = None) -> dict[str, Any] | None:
    """The current version of one line (the highest), or None."""
    vs = versions(goal, dataset, data_dir)
    return vs[-1] if vs else None


def score_of(run_id: str, reference: str | None = None, data_dir: Path | None = None) -> Path | None:
    """The score of a run a baseline is promoted from: the one against `reference` ("" for none), or with none named
    the score it made when it ran (the first). None when the run has no such score."""
    from evaluation_harness.model import runs as model_runs  # noqa: PLC0415

    d = model_runs.run_dir(run_id, data=data_dir)
    if reference is None:
        return model_runs.first_score(d) or next(iter(model_runs.scores_of(d)), None)
    return next(
        (sd for sd in model_runs.scores_of(d) if (model_runs.meta(sd).get("reference") or "") == reference),
        None,
    )


def reference_of(version: dict[str, Any], data_dir: Path | None = None) -> str:
    """The reference a version's scores are against ("" for none): as it records it, else (a version written before it
    did) its run's first score's."""
    if "reference" in version:
        return str(version.get("reference") or "")
    from evaluation_harness.model import runs as model_runs  # noqa: PLC0415

    sd = (
        score_of(str(version.get("promoted_from") or ""), None, data_dir)
        if version.get("promoted_from")
        else None
    )
    return str(model_runs.meta(sd).get("reference") or "") if sd else ""


def walk(
    vs: list[dict[str, Any]], data_dir: Path | None = None
) -> tuple[list[tuple[dict[str, Any], str, int | None]], dict[str, dict[str, Any]]]:
    """A line's versions in order, each with its reference and the version it replaces, and the current one against
    each reference. A version that records its reference replaces the one before it against that reference (none for
    the first). One written before versions recorded it reads as it always did: it replaces the version before it, and
    the line's latest such version is its only one, whatever reference each was against."""
    latest: dict[str, dict[str, Any]] = {}
    unrecorded: set[str] = set()
    out = []
    for v in vs:
        ref = reference_of(v, data_dir)
        if "reference" in v:
            prev = (latest.get(ref) or {}).get("version")
            unrecorded.discard(ref)
        else:
            prev = v["version"] - 1 if v["version"] > 1 else None
            for r in unrecorded:
                latest.pop(r, None)
            unrecorded = {ref}
        out.append((v, ref, prev))
        latest[ref] = v
    return out, latest


def current_for(
    goal: str | None, dataset: str, reference: str, data_dir: Path | None = None
) -> dict[str, Any] | None:
    """The current version of one line against one reference (`walk`), or None."""
    return walk(versions(goal, dataset, data_dir), data_dir)[1].get(reference)


def current_per_reference(
    goal: str | None, dataset: str, data_dir: Path | None = None
) -> list[dict[str, Any]]:
    """The current version of one line against each reference it has one against (`walk`), by version, each with its
    `reference`."""
    latest = walk(versions(goal, dataset, data_dir), data_dir)[1]
    return sorted(({**v, "reference": r} for r, v in latest.items()), key=lambda x: x["version"])


def lines(data_dir: Path | None = None) -> list[tuple[str | None, str]]:
    """Every (goal or None, dataset) with at least one version, sorted."""
    r = root(data_dir)
    if not _store.is_dir(r):
        return []
    out = []
    for g in sorted(_store.iterdir(r)):
        if not _store.is_dir(g):
            continue
        for ds in sorted(_store.iterdir(g)):
            if _store.is_dir(ds) and any(p.stem.isdigit() for p in _store.glob(ds, "*.json")):
                out.append((None if g.name == NO_GOAL else g.name, ds.name))
    return out


def all_current(data_dir: Path | None = None) -> list[dict[str, Any]]:
    """The current version of every line."""
    return [c for g, ds in lines(data_dir) if (c := current(g, ds, data_dir)) is not None]


def all_current_per_reference(data_dir: Path | None = None) -> list[dict[str, Any]]:
    """The current version of every line against each of its references (`current_per_reference`)."""
    return [c for g, ds in lines(data_dir) for c in current_per_reference(g, ds, data_dir)]


def all_versions(data_dir: Path | None = None) -> list[dict[str, Any]]:
    """Every version of every line, each marked `current`."""
    out = []
    for g, ds in lines(data_dir):
        vs = versions(g, ds, data_dir)
        out += [v | {"current": v is vs[-1]} for v in vs]
    return out


def of_run(run_id: str, data_dir: Path | None = None) -> list[dict[str, Any]]:
    """The current versions whose run is `run_id` (a run can be the baseline of several goals)."""
    return [b for b in all_current(data_dir) if b.get("promoted_from") == run_id]


def write_next(
    goal: str | None,
    dataset: str,
    make: Callable[[dict[str, Any] | None, int], dict[str, Any]],
    data_dir: Path | None = None,
    tries: int = 20,
) -> dict[str, Any]:
    """Write the next version: `make(current, n)` builds it against the current version; when another writer took n
    first, it is built again against theirs. Returns the version written."""
    d = folder(goal, dataset, data_dir)
    _store.mkdir(d, parents=True, exist_ok=True)
    for _ in range(tries):
        cur = current(goal, dataset, data_dir)
        n = (cur["version"] + 1) if cur else 1
        doc = make(cur, n)
        doc["version"] = n
        text = json.dumps(doc, indent=2, sort_keys=True) + "\n"  # as write_json writes every record
        if _store.create_new(d / f"{n}.json", text.encode("utf-8")):
            return doc
    die(
        f"baselines/{goal or NO_GOAL}/{dataset}: {tries} writers took the next version first; try again",
        "failed",
    )
    raise AssertionError  # unreachable: die exits
