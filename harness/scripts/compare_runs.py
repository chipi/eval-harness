"""Compare two runs — and REFUSE when the comparison would be meaningless.

The refusals are the feature. A tool that always produces a number teaches you
to trust numbers that mean nothing:

  * different `dataset_id`  -> refused outright. Two metrics measured on
    different data are not comparable; the result would be a coincidence
    wearing a delta's clothes.
  * same build on both sides -> reported. If the code did not change, the
    delta is instrument or noise, not an improvement.
  * a delta smaller than the arm's own spread -> flagged as noise, with the
    command that measures that spread.

    evh run compare --baseline <run_id> --candidate <run_id>
    evh run compare --baseline <run_id> --candidate <run_id> --noise 0.01
"""

from __future__ import annotations

import argparse
from pathlib import Path

from evaluation_harness import _jsonout, _store
from evaluation_harness._adapter import recorded_metric_kinds
from evaluation_harness._common import (
    RUNS,
    die,
    how,
    tree_state,
    verdict_for,
)
from evaluation_harness._runs import note_assumed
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


def _report_fingerprint_delta(a: dict, b: dict) -> None:
    """Say WHICH PART changed between the two runs, not just that something did.

    "The fingerprints differ" is true and useless. A comparison is only an experiment if
    exactly one thing moved, and this names the part (instrument, data, deployment, settings)
    and what in it - so a 3x latency win reads as "the deployment differs: dgx vs mac" rather
    than "the model got faster". The runner (where evh ran) is outside the hash: it is shown as
    a condition, never as a mismatch.
    """
    fa, fb = a.get("fingerprint"), b.get("fingerprint")
    if not (fa and fb):
        _jsonout.value(
            "fingerprint",
            {"comparable": False, "reason": not_comparable(a, b), "match": None},
        )
        print(
            "\n  NOTE: at least one run predates fingerprinting, so what else changed"
            "\n  between them cannot be checked — only asserted."
        )
        return
    if fa.get("version") != fb.get("version"):
        _jsonout.value(
            "fingerprint",
            {
                "comparable": False,
                "reason": not_comparable(a, b),
                "match": None,
            },
        )
        print(
            f"\n  NOTE: fingerprint versions differ (v{fa.get('version')} vs v{fb.get('version')}):"
            "\n  they hash different things, so no part can be compared. Re-run the older arm to put"
            "\n  both on the same version."
        )
        return

    from evaluation_harness._fingerprint import PARTS  # noqa: PLC0415

    delta = moved_between(a, b)
    moved, commit = delta["moved"], delta["commit"]
    ra, rb = fa.get("runner") or {}, fb.get("runner") or {}
    _jsonout.value(
        "fingerprint",
        {
            "comparable": True,
            "match": not moved,
            "moved": moved,
            "detail": delta["detail"],
            "confounds": [p for p in PARTS if p in moved and p in ("instrument", "data")],
            "runner_differs": ra != rb,
            **({"project_commit_moved": True} if commit else {}),
        },
    )
    if not moved:
        print(
            "\n  Fingerprints MATCH: instrument, data, deployment and settings are identical,"
            "\n  so any delta above is the run-to-run noise."
        )
    else:
        print("\n  Fingerprints DIFFER. Parts that moved:")
        for part in PARTS:
            if part in moved:
                marker = "   " if part in ("deployment", "settings") else " ! "
                print(f"   {marker}{_what_moved(part, fa, fb)}")
        confounds = [p for p in moved if p in ("instrument", "data")]
        if confounds:
            print(
                f"\n  {len(confounds)} of those are NOT the arm (marked !). More than one thing"
                "\n  changed, so this is not a controlled comparison — it is two observations."
            )
        elif len(moved) > 1:
            print(
                "\n  The deployment and the settings both moved: two things were varied, so a delta"
                "\n  cannot be put on either alone."
            )
    if commit:
        then, now, version = commit
        what = (
            f"the project's commit moved ({then} vs {now})"
            if then != now
            else f"the project's tree changed at {now}"
        )
        print(f"\n  {what}; the harness is the same (version {version})")
    if ra != rb:
        diff = [k for k in sorted(set(ra) | set(rb)) if k != "libraries" and ra.get(k) != rb.get(k)]
        libs = sorted(
            k
            for k in set(ra.get("libraries") or {}) | set(rb.get("libraries") or {})
            if (ra.get("libraries") or {}).get(k) != (rb.get("libraries") or {}).get(k)
        )
        print(
            "\n  Runner (where evh ran; a condition, outside the hash) differs: "
            + (", ".join(f"{k} {_short(ra.get(k))} vs {_short(rb.get(k))}" for k in diff) or "libraries")
            + (f"; libraries {', '.join(libs)}" if libs else "")
            + "\n  Latency is the deployment's, measured from the runner: speed across runners is not"
            "\n  the same measurement."
        )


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


def _run(args: argparse.Namespace) -> int:
    a, b = load(args.baseline), load(args.candidate)

    if a["dataset_id"] != b["dataset_id"]:
        die(
            "REFUSED — different dataset_id:\n"
            f"    {args.baseline:32} {a['dataset_id']}\n"
            f"    {args.candidate:32} {b['dataset_id']}\n"
            "  A metric compared across two datasets is not a comparison, it is a\n"
            "  coincidence. Re-run one arm on the other's dataset_id. For two versions of one\n"
            "  dataset (same item ids, same reference), `evh stats pair D1 --a A --b B\n"
            "  --b-dataset D2` is the comparison.",
            "mismatch",
        )

    print(f"dataset_id : {a['dataset_id']}")
    print(f"baseline   : {args.baseline}  build={a['build']['ref'][:12]}")
    print(f"candidate  : {args.candidate}  build={b['build']['ref'][:12]}")
    if a["build"]["ref"] == b["build"]["ref"]:
        print("\n  NOTE: identical build on both sides — any delta here is the")
        print("  instrument or run-to-run noise, not a code change.")
    states = [tree_state(a["build"]), tree_state(b["build"])]
    if True in states:
        print("\n  NOTE: a build was DIRTY — its ref does not identify what ran.")
    elif None in states:
        print(
            "\n  NOTE: git could not say whether a build's tree was clean — its ref may not identify what ran."
        )

    _report_fingerprint_delta(a, b)

    keys = sorted(set(a["scores"]) | set(b["scores"]))
    w = max([len(k) for k in keys] + [6])
    # THE KINDS THE RUNS THEMSELVES RECORDED. `verdict_for` otherwise consults only the
    # built-in table, which knows the bundled adapter's metrics and nothing else -- so
    # every example's own metrics were judged "better"/"worse" by sign alone. An arm
    # that hallucinated more document ids was reported as improved.
    # THE ADAPTER'S CURRENT DECLARATION WINS, as it does in `leaderboard`. A run
    # freezes the metric kinds declared when it was measured, so fixing a misdeclared
    # metric changed nothing for any comparison of runs made before the fix. Round 2
    # fixed this in leaderboard.py and not here. Found by external review.
    kinds = {**(a.get("metric_kinds") or {}), **(b.get("metric_kinds") or {})}
    for run in (a, b):
        kinds.update(recorded_metric_kinds(run.get("adapter")) or {})
    # The runs and their dataset, as leaderboard asks: with neither, any goal (the first by name) decided, so a goal on
    # another dataset flipped a verdict here (review, 2026-11-24).
    ask = {
        "kinds": kinds,
        "runs": [(RUNS / args.baseline, a), (RUNS / args.candidate, b)],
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
        if args.noise is not None and abs(d) <= args.noise:
            verdict = f"NOISE (<= {args.noise})"
        else:
            # Direction comes from _common, the same place leaderboard.py gets it.
            # This used to be `"better" if d > 0 else "worse"` for every metric, so a
            # run that got FASTER or CHEAPER was reported as worse.
            verdict = verdict_for(k, d, **ask)
            # Only a real regression or improvement counts toward "moved beyond the
            # noise floor". A descriptive metric moving is not a verdict, and counting
            # it inflated the number a reader uses to decide whether to care.
            if verdict in ("better", "worse"):
                worth += 1
                note_assumed(k, **ask)
        shown.append((k, av, bv, d, verdict))

    if not _jsonout.table(["metric", "baseline", "candidate", "delta", "verdict"], shown):
        print(f"\n  {'metric':{w}} {'baseline':>12} {'candidate':>12} {'delta':>12}   verdict")
        for k, av, bv, d, verdict in shown:
            if d is None:
                print(f"  {k:{w}} {'—':>12} {'—':>12} {'—':>12}   {verdict}")
            else:
                print(f"  {k:{w}} {av:12.6f} {bv:12.6f} {d:+12.6f}   {verdict}")
    _jsonout.values(
        {
            "dataset_id": a["dataset_id"],
            "baseline": args.baseline,
            "candidate": args.candidate,
            "baseline_build": a["build"]["ref"],
            "candidate_build": b["build"]["ref"],
            "same_build": a["build"]["ref"] == b["build"]["ref"],
            "dirty_build": True if True in states else (None if None in states else False),
            "noise": args.noise,
            "moved_beyond_noise": worth,
        }
    )

    if args.noise is None:
        print(
            "\n  --noise was not given, so nothing was judged against the arm's own\n"
            "  spread. Measure it first:  "
            + how(
                "evh run create --system <id> --dataset <id> --repeat 3",
                "make run-create SYSTEM=<id> DATASET_ID=<id> REPEAT=3",
            )
        )
    print(f"\n  {worth} metric(s) moved beyond the stated noise floor")
    return 0
