"""Compare two runs — and REFUSE when the comparison would be meaningless.

The refusals are the feature. A tool that always produces a number teaches you
to trust numbers that mean nothing:

  * different `dataset_id`  -> refused outright. Two metrics measured on
    different data are not comparable; the result would be a coincidence
    wearing a delta's clothes.
  * different items (`data.items_sha256` or `data.n_items` in the two fingerprints, e.g. an `--items` subset
    against the whole dataset) -> refused. A mean, a total or a cost over 65 items against 5 is two observations.
    `evh stats pair` on the shared items is the comparison. A run whose fingerprint does not record the items is
    not judged.
  * same build on both sides -> reported. If the code did not change, the
    delta is instrument or noise, not an improvement.
  * a delta smaller than the arm's own spread -> flagged as noise, with the
    command that measures that spread.

    evh run compare --baseline <run_id> --candidate <run_id>
    evh run compare --baseline <run_id> --candidate <run_id> --noise 0.01
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evaluation_harness import _reads, _store
from evaluation_harness._adapter import recorded_metric_kinds
from evaluation_harness._common import (
    RUNS,
    die,
    how,
    tree_state,
    verdict_for,
)
from evaluation_harness._runs import assumed
from evaluation_harness.model import runs as model_runs


def _short(v: object, n: int = 40) -> str:
    text = "—" if v is None else str(v)
    return text if len(text) <= n else text[: n - 1] + "…"


def _paths_in(part: str, fa: dict, fb: dict) -> list[str]:
    from evaluation_harness._fingerprint import differing_paths  # noqa: PLC0415

    return differing_paths({part: fa.get(part)}, {part: fb.get(part)})


def _value(fp: dict, path: str) -> object:
    cur: object = fp
    for key in path.split("."):
        cur = cur.get(key) if isinstance(cur, dict) else None
    return cur


def _name(path: str) -> str:
    return path.partition(".")[2] or path


def _what_moved(part: str, fa: dict, fb: dict) -> str:
    """One line naming a moved part and how: the deployment by id, the settings by key and value."""
    paths = _paths_in(part, fa, fb)
    if part == "deployment":
        da, db = fa.get("deployment") or {}, fb.get("deployment") or {}
        return f"deployment differs: {_short(da.get('id'))} vs {_short(db.get('id'))}"
    if part == "settings":
        moved = [f"{_name(p)} ({_short(_value(fa, p))} vs {_short(_value(fb, p))})" for p in paths]
        return "settings differ: " + ", ".join(moved)
    if part == "data":
        return "data differs: " + ", ".join(_name(p) for p in paths)
    return "instrument differs: " + ", ".join(_name(p) for p in paths)


def _commit_moved(fa: dict, fb: dict) -> tuple[str, str, str] | None:
    """(the project's commit then, now, the harness version) when the instrument differs only in the project's own
    `commit` and `dirty`, under one installed harness (same version and code); else None. In an installed project
    those two are the project's HEAD, which moves with every commit of the project: not a change of the instrument."""
    ha = (fa.get("instrument") or {}).get("harness") or {}
    hb = (fb.get("instrument") or {}).get("harness") or {}
    only = {"instrument.harness.commit", "instrument.harness.dirty"}
    paths = set(_paths_in("instrument", fa, fb))
    if not (paths and paths <= only and ha.get("installed") and hb.get("installed")):
        return None
    if any(ha.get(k) != hb.get(k) for k in ("version", "code_sha256")):
        return None
    return str(ha.get("commit")), str(hb.get("commit")), str(ha.get("version"))


def not_comparable(a: dict, b: dict) -> str | None:
    """Why two runs' fingerprints cannot be compared part by part, None when they can: one predates fingerprinting, or
    they hash different things."""
    fa, fb = a.get("fingerprint"), b.get("fingerprint")
    if not (fa and fb):
        return "at least one run predates fingerprinting"
    if fa.get("version") != fb.get("version"):
        return f"fingerprint versions differ (v{fa.get('version')} vs v{fb.get('version')})"
    return None


def moved_between(a: dict, b: dict) -> dict:
    """The parts that moved between two comparable runs, as `run-compare` names them: {"moved": the parts in order,
    "detail": a line each, "commit": the project's commit moved under one installed harness (not a change of the
    instrument), else None}. The one reading of it: `run-compare` prints it and a system's lineage reads it."""
    from evaluation_harness._fingerprint import PARTS, moved_parts  # noqa: PLC0415

    fa, fb = a["fingerprint"], b["fingerprint"]
    moved = moved_parts(fa, fb)
    commit = _commit_moved(fa, fb)
    if commit:
        moved = [p for p in moved if p != "instrument"]
    parts = [p for p in PARTS if p in moved]
    return {"moved": parts, "detail": [_what_moved(p, fa, fb) for p in parts], "commit": commit}


def moved_names(a: dict, b: dict, parts: list[str]) -> list[str]:
    """Each moved part by name, a setting by its key: `settings: sentences`, `deployment`, `data`, `instrument`."""
    fa, fb = a["fingerprint"], b["fingerprint"]
    return [
        f"settings: {', '.join(_name(p) for p in _paths_in(part, fa, fb))}" if part == "settings" else part
        for part in parts
    ]


def fingerprint_delta(a: dict, b: dict) -> dict[str, Any]:
    """Say WHICH PART changed between the two runs, not just that something did.

    "The fingerprints differ" is true and useless. A comparison is only an experiment if
    exactly one thing moved, and this names the part (instrument, data, deployment, settings)
    and what in it - so a 3x latency win reads as "the deployment differs: dgx vs mac" rather
    than "the model got faster". The runner (where evh ran) is outside the hash: it is shown as
    a condition, never as a mismatch.
    """
    why = not_comparable(a, b)
    if why:
        return {"comparable": False, "reason": why, "match": None}
    from evaluation_harness._fingerprint import PARTS  # noqa: PLC0415

    fa, fb = a["fingerprint"], b["fingerprint"]
    delta = moved_between(a, b)
    moved, commit = delta["moved"], delta["commit"]
    ra, rb = fa.get("runner") or {}, fb.get("runner") or {}
    runner = None
    if ra != rb:
        diff = [k for k in sorted(set(ra) | set(rb)) if k != "libraries" and ra.get(k) != rb.get(k)]
        libs = sorted(
            k
            for k in set(ra.get("libraries") or {}) | set(rb.get("libraries") or {})
            if (ra.get("libraries") or {}).get(k) != (rb.get("libraries") or {}).get(k)
        )
        runner = (
            ", ".join(f"{k} {_short(ra.get(k))} vs {_short(rb.get(k))}" for k in diff) or "libraries"
        ) + (f"; libraries {', '.join(libs)}" if libs else "")
    return {
        "comparable": True,
        "match": not moved,
        "moved": moved,
        "detail": delta["detail"],
        "confounds": [p for p in PARTS if p in moved and p in ("instrument", "data")],
        "runner_differs": ra != rb,
        "runner": runner,
        "commit": dict(zip(("then", "now", "version"), commit, strict=True)) if commit else None,
    }


def _say_fingerprint(fp: dict[str, Any]) -> list[str]:
    """The fingerprint delta as the text says it."""
    if not fp["comparable"]:
        return [
            "",
            f"  NOTE: {fp['reason']}: no part can be compared, so what else changed cannot be checked.",
        ]
    moved = fp["moved"]
    if not moved:
        lines = [
            "",
            "  Fingerprints MATCH: instrument, data, deployment and settings are identical,",
            "  so any delta above is the run-to-run noise.",
        ]
    else:
        lines = ["", "  Fingerprints DIFFER. Parts that moved:"]
        for part, line in zip(moved, fp["detail"], strict=True):
            lines.append(f"   {'   ' if part in ('deployment', 'settings') else ' ! '}{line}")
        if fp["confounds"]:
            lines += [
                "",
                f"  {len(fp['confounds'])} of those are NOT the arm (marked !). More than one thing",
                "  changed, so this is not a controlled comparison — it is two observations.",
            ]
        elif len(moved) > 1:
            lines += [
                "",
                "  The deployment and the settings both moved: two things were varied, so a delta",
                "  cannot be put on either alone.",
            ]
    if c := fp["commit"]:
        what = (
            f"the project's commit moved ({c['then']} vs {c['now']})"
            if c["then"] != c["now"]
            else f"the project's tree changed at {c['now']}"
        )
        lines += ["", f"  {what}; the harness is the same (version {c['version']})"]
    if fp["runner"]:
        lines += [
            "",
            f"  Runner (where evh ran; a condition, outside the hash) differs: {fp['runner']}",
            "  Latency is the deployment's, measured from the runner: speed across runners is not",
            "  the same measurement.",
        ]
    return lines


def load(run_id: str) -> dict:
    """A run's record, as its first score reads it; die if there is no such run or it has no score."""
    # A run is a directory of the runs folder: an id that names a path ("../x") is not one (the MCP tool
    # takes ids from an agent).
    if run_id in ("", ".", "..") or run_id != Path(run_id).name:
        die(f"no run {run_id!r}: a run id names a directory of {RUNS.name}, not a path", "bad-argument")
    d = RUNS / run_id
    if not _store.is_file(d / model_runs.RUN):
        die(f"no run {run_id!r} (looked for {d / model_runs.RUN})", "not-found")
    sd = model_runs.first_score(d) or next(iter(model_runs.scores_of(d)), None)
    rec = model_runs.record(sd) if sd else None
    if rec is None:
        die(f"run {run_id!r} has no score to compare", "not-found")
    return rec


def _refuse_other_items(baseline: str, candidate: str, a: dict, b: dict) -> None:
    """Refuse two runs whose fingerprints record other items (an `--items` subset against the whole dataset). A run
    total, a cost and a mean over 65 items against 5 are two observations; no verdict is printed for them. A run with
    no fingerprint, or one that does not record the items, is not judged here."""
    da = (a.get("fingerprint") or {}).get("data") or {}
    db = (b.get("fingerprint") or {}).get("data") or {}
    sa, sb = da.get("items_sha256"), db.get("items_sha256")
    if not (sa and sb) or (sa == sb and da.get("n_items") == db.get("n_items")):
        return
    die(
        "REFUSED — the two runs are not on the same items:\n"
        f"    {baseline:32} {da.get('n_items')} items, items_sha256 {str(sa)[:12]}\n"
        f"    {candidate:32} {db.get('n_items')} items, items_sha256 {str(sb)[:12]}\n"
        "  This is not a comparison of the same items: a mean, a total or a cost over one set of items\n"
        "  against another's is two observations, not a delta. For the items both runs have, `evh stats pair\n"
        f"  {a['dataset_id']} --a <system of A> --b <system of B> --items FILE` (the shared item ids, one per line)\n"
        "  is the comparison.",
        "mismatch",
    )


def compare(baseline: str, candidate: str, noise: float | None = None) -> dict[str, Any]:
    """The two runs side by side: their builds, the parts of the fingerprint that moved, and each metric's verdict."""
    from evaluation_harness.ops.notes import note  # noqa: PLC0415

    a, b = load(baseline), load(candidate)

    if a["dataset_id"] != b["dataset_id"]:
        die(
            "REFUSED — different dataset_id:\n"
            f"    {baseline:32} {a['dataset_id']}\n"
            f"    {candidate:32} {b['dataset_id']}\n"
            "  A metric compared across two datasets is not a comparison, it is a\n"
            "  coincidence. Re-run one arm on the other's dataset_id. For two versions of one\n"
            "  dataset (same item ids, same reference), `evh stats pair D1 --a A --b B\n"
            "  --b-dataset D2` is the comparison.",
            "mismatch",
        )

    _refuse_other_items(baseline, candidate, a, b)

    states = [tree_state(a["build"]), tree_state(b["build"])]
    keys = sorted(set(a["scores"]) | set(b["scores"]))
    # THE KINDS THE RUNS THEMSELVES RECORDED. `verdict_for` otherwise consults only the
    # built-in table, which knows the bundled adapter's metrics and nothing else -- so
    # every example's own metrics were judged "better"/"worse" by sign alone. An arm
    # that hallucinated more document ids was reported as improved.
    # THE ADAPTER'S CURRENT DECLARATION WINS, as it does in `leaderboard`. A run
    # freezes the metric kinds declared when it was measured, so fixing a misdeclared
    # metric would change nothing for any comparison of runs made before the fix.
    kinds = {**(a.get("metric_kinds") or {}), **(b.get("metric_kinds") or {})}
    for run in (a, b):
        kinds.update(recorded_metric_kinds(run.get("adapter")) or {})
    # The runs and their dataset, as leaderboard asks: with neither, any goal (the first by name) decided, so a goal on
    # another dataset flipped a verdict here (review, 2026-11-24).
    ask = {
        "kinds": kinds,
        "runs": [(RUNS / baseline, a), (RUNS / candidate, b)],
        "dataset": a["dataset_id"],
    }

    worth = 0
    shown: list[tuple] = []  # (metric, baseline, candidate, delta, verdict); None where a side has none
    for k in keys:
        if k not in a["scores"] or k not in b["scores"]:
            shown.append((k, a["scores"].get(k), b["scores"].get(k), None, "only on one side"))
            continue
        av, bv = a["scores"][k], b["scores"][k]
        d = bv - av
        # `is not None`, not truthiness: NOISE=0 is the correct floor for a
        # deterministic arm, and treating it as "not given" nagged the user for
        # doing exactly the right thing.
        if noise is not None and abs(d) <= noise:
            verdict = f"NOISE (<= {noise})"
        else:
            # Direction comes from _common, the same place leaderboard.py gets it.
            # Not `"better" if d > 0 else "worse"` for every metric: a
            # run that got FASTER or CHEAPER would be reported as worse.
            verdict = verdict_for(k, d, **ask)
            # Only a real regression or improvement counts toward "moved beyond the
            # noise floor". A descriptive metric moving is not a verdict, and counting
            # it inflated the number a reader uses to decide whether to care.
            if verdict in ("better", "worse"):
                worth += 1
                if line := assumed(k, **ask):
                    note(line)
        shown.append((k, av, bv, d, verdict))

    return {
        "dataset_id": a["dataset_id"],
        "baseline": baseline,
        "candidate": candidate,
        "baseline_build": a["build"]["ref"],
        "candidate_build": b["build"]["ref"],
        "same_build": a["build"]["ref"] == b["build"]["ref"],
        "dirty_build": True if True in states else (None if None in states else False),
        **(
            {
                "dirt": {
                    side: _reads.says(r["build"])
                    for side, r in (("baseline", a), ("candidate", b))
                    if r["build"].get("dirty") is True
                }
            }
            if True in states
            else {}
        ),
        "fingerprint": fingerprint_delta(a, b),
        "metrics": [
            {"metric": k, "baseline": av, "candidate": bv, "delta": d, "verdict": verdict}
            for k, av, bv, d, verdict in shown
        ],
        "noise": noise,
        "moved_beyond_noise": worth,
    }


def say(r: dict[str, Any]) -> str:
    """The runs and their builds, what moved between them, then a row per metric and how many moved."""
    lines = [
        f"dataset_id : {r['dataset_id']}",
        f"baseline   : {r['baseline']}  build={r['baseline_build'][:12]}",
        f"candidate  : {r['candidate']}  build={r['candidate_build'][:12]}",
    ]
    if r["same_build"]:
        lines += [
            "",
            "  NOTE: identical build on both sides — any delta here is the",
            "  instrument or run-to-run noise, not a code change.",
        ]
    if r["dirty_build"] is True:
        lines += ["", "  NOTE: a build was DIRTY — its ref does not identify what ran."]
        lines += [f"    {side}: {text}" for side, text in (r.get("dirt") or {}).items()]
    elif r["dirty_build"] is None:
        lines += [
            "",
            "  NOTE: git could not say whether a build's tree was clean — its ref may not identify what ran.",
        ]
    lines += _say_fingerprint(r["fingerprint"])
    w = max([len(m["metric"]) for m in r["metrics"]] + [6])
    lines += ["", f"  {'metric':{w}} {'baseline':>12} {'candidate':>12} {'delta':>12}   verdict"]
    for m in r["metrics"]:
        if m["delta"] is None:
            lines.append(f"  {m['metric']:{w}} {'—':>12} {'—':>12} {'—':>12}   {m['verdict']}")
        else:
            lines.append(
                f"  {m['metric']:{w}} {m['baseline']:12.6f} {m['candidate']:12.6f} {m['delta']:+12.6f}   {m['verdict']}"
            )
    if r["noise"] is None:
        lines += [
            "",
            "  --noise was not given, so nothing was judged against the arm's own",
            "  spread. Measure it first:  "
            + how(
                "evh run create --system <id> --dataset <id> --repeat 3",
                "make run-create SYSTEM=<id> DATASET_ID=<id> REPEAT=3",
            ),
        ]
    lines += ["", f"  {r['moved_beyond_noise']} metric(s) moved beyond the stated noise floor"]
    return "\n".join(lines)
