"""How good is a MODEL-AUTHORED reference as a stand-in for a trusted one?

Most of the time you have no gold. The usual move is to have a strong model write the
references — "silver" — and rank your candidates against those. This asks the question
nobody asks: **does that ranking match the one real ground truth would have given?**

It costs nothing. "Author silver with model X, same prompt and settings as the arms" is
exactly what X already produced on this dataset, so every arm on disk is a candidate
silver author and all of them can be tried at once.

For each candidate author A:
    use A's outputs as the reference set
    score every OTHER arm against them, and rank those arms
    compare that ranking to the one the TRUSTED reference gives for the same arms

A's own row is excluded throughout — an author that also competes scores itself first,
and that artifact is not the interesting part.

    make reference-calibrate DATASET_ID=my_v1 REF_MATCH=_v1 ARM_MATCH=_v2

Read the output against the CEILING it prints. Two runs of the same arms against the
same gold do not rank identically either, so the gold-vs-gold retest correlation is the
best any proxy could score. It needs two sets of runs (REF_MATCH and ARM_MATCH picking
different runs); with one set it says the ceiling was not measured. A silver at rho 0.5 against a ceiling of 0.93 is not "fairly
good"; it is about half of the available agreement.

`--group-by` (default `family`) reports the bias that matters most and that excluding the
author does NOT remove: whether a silver author systematically promotes models of its own
kind.
"""

from __future__ import annotations

import functools
import math
import os
import re
import statistics
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from evaluation_harness import _events, _items, _outputs, _store
from evaluation_harness._adapter import load_recorded_adapter, score_wants_source
from evaluation_harness._common import (
    DATASETS,
    MATERIALIZED,
    REFERENCES,
    adapter_search_dirs,
    dataset_id_ok,
    die,
    read_json,
)
from evaluation_harness._runs import runs_on, warn_on_ambiguous_runs
from evaluation_harness.stats import spearman


def _collect(dataset_id: str, match: str | None) -> dict[str, dict[str, Any]]:
    """arm -> {"texts": {item: [text, ...]}, "params": {...}, "adapter": str, "runs": {run dir}}"""
    acc: dict[str, dict[str, Any]] = {}
    # SORTED. The reference set is whichever repeat comes first, and glob order is the
    # filesystem's, not the run's: one author's rho moved 0.238 -> 0.391 purely by which
    # repeat the directory happened to list first. A result that changes when you copy the
    # directory is not a result.
    for d, m in runs_on(dataset_id, match=match):
        cid = m["system_id"]
        # Strip ANY numeric version suffix, not a hardcoded three: `_v10` was kept while
        # `_v1` was stripped, so the same arm appeared twice under different names.
        arm = re.sub(r"_v\d+$", "", cid)
        entry = acc.setdefault(
            arm,
            {
                "texts": defaultdict(list),
                "params": m.get("params") or {},
                "adapter": m.get("adapter"),
                "runs": set(),
            },
        )
        entry["runs"].add(d.resolve())
        for item, text in sorted(_outputs.outputs(d).items()):
            entry["texts"][item].append(text.strip())
    return acc


def _sets_message(dataset_id: str) -> str:
    """What --ref-match and --arm-match each take, and an example built from the system ids on this dataset: the
    version suffixes it found (`_v1`, `_v2`) and how many arms carry each."""
    ids = sorted({m["system_id"] for _d, m in runs_on(dataset_id)})
    versions: dict[str, set[str]] = defaultdict(set)
    for cid in ids:
        v = re.search(r"_v\d+$", cid)
        if v:
            versions[v.group(0)].add(cid)
    found = ", ".join(f"{v} ({len(c)} system(s))" for v, c in sorted(versions.items()))
    # A substring: `_v1` also fits `_v10`, so only a pair that picks disjoint systems is offered.
    pair = next(
        (
            (a, b)
            for a in sorted(versions)
            for b in sorted(versions)
            if a != b and not any(a in c or b in x for c in versions[b] for x in versions[a])
        ),
        None,
    )
    out = (
        "  --ref-match takes a substring of the system id: the runs whose outputs are used AS the references.\n"
        "  --arm-match takes a substring of the system id: the runs scored against them. The two sets must be\n"
        "  different runs (two versions of the arms, or repeats)."
    )
    if pair:
        return f"{out}\n  Found on {dataset_id}: {found}.\n  For example: --ref-match {pair[0]} --arm-match {pair[1]}"
    if versions:
        return f"{out}\n  Found on {dataset_id}: only {found}: run the arms again as a new version (for example _v2) first."
    return f"{out}\n  No system id on {dataset_id} ends in a version (_v1, _v2): name the substrings that tell your two sets apart."


#: Below this many arms rho is a few ranks swapping places, not a measurement (a perfect order arises by chance 1 time in
#: n!: 1 in 5,040 at 7, 1 in 40,320 at 8; below 5 even a perfect one is not significant at 0.05).
RELIABLE_ARMS = 8


def sample_note(ns: list[int]) -> str:
    """What the rho column rests on: the arms each was computed over (the field less the author), and why it is thin when
    that is under `RELIABLE_ARMS`; "" when it is not."""
    n = min(ns)
    if n >= RELIABLE_ARMS:
        return ""
    steps = " -1, -0.5, +0.5 or +1:" if n == 3 else ":"
    return (
        f"  Each rho is over {n} arms (the field less the author), so it can only take few values{steps} a perfect order\n"
        f"  arises by chance 1 time in {math.factorial(n):,}. rho over fewer than {RELIABLE_ARMS} arms is unreliable: read its sign,\n"
        f"  not its size, and measure {RELIABLE_ARMS} or more arms to read it as a number."
    )


def _rank_against(
    refs: dict[str, str],
    side: dict[str, dict[str, Any]],
    subject: list[str],
    *,
    items: list[str],
    score: Callable[..., dict],
    wants_source: bool,
    sources: dict[str, str],
    measure: str,
) -> dict[str, float]:
    """Each subject arm's mean of the measure, its outputs scored against `refs`."""
    out = {}
    for a in subject:
        vals = []
        for i in items:
            if i not in refs:
                continue
            for text in side[a]["texts"].get(i, []):
                s = score(text, refs[i], sources.get(i)) if wants_source else score(text, refs[i])
                if measure in s:
                    vals.append(s[measure])
        if vals:
            out[a] = statistics.fmean(vals)
    return out


def _arm_scorer(
    arms_side: dict[str, dict[str, Any]], arms: list[str], metric: str | None
) -> tuple[Callable[..., dict], bool, str]:
    """The arms' adapter's scorer, whether it wants the source, and the measure to compare by."""
    spec = arms_side[arms[0]]["adapter"]
    if not spec:
        die("runs record no adapter — cannot score", "not-found")
    # One lookup for every tool that scores a finished run again (run): this
    # script once joined ROOT.parent unconditionally and could never find the bundled
    # adapter, and later, with its own copy of the lookup, not in a pinned project either.
    found = load_recorded_adapter(spec)
    if found is None:
        die(
            f"adapter not found: {spec!r} is under none of {', '.join(str(d) for d in adapter_search_dirs())}",
            "not-found",
        )
    _call, score, _aid, adapter_path, _w, _fp = found
    wants_source = score_wants_source(score)
    measure = metric
    if not measure:
        from evaluation_harness._adapter import primary_metric  # noqa: PLC0415

        measure = primary_metric(adapter_path) or "overlap_f1"
    return score, wants_source, measure


def _trusted_reference(reference_id: str | None, dataset_id: str) -> str:
    """The reference named, else the dataset's gold, else the one its first run records."""
    ref_id = reference_id
    # GOLD WHEN IT EXISTS -- the rule every run follows (run._reference_for).
    # The reference the first run in glob order recorded as the default would "calibrate" a
    # dataset whose early runs predate its gold set against SILVER: a
    # proxy measured against a proxy, printed as if against ground truth.
    if not ref_id and _store.is_dir(REFERENCES / "gold" / dataset_id):
        ref_id = f"gold/{dataset_id}"
    if not ref_id:
        # In run order, not the filesystem's: which run names the reference was unsorted.
        for _d, m in runs_on(dataset_id):
            ref_id = ((m.get("fingerprint") or {}).get("data") or {}).get("reference_id")
            if ref_id:
                break
    if not ref_id:
        die(
            "no trusted reference found — this measures a proxy AGAINST ground truth, "
            "so there is nothing to calibrate without one",
            "not-enough",
        )
    return ref_id


def _say_ceiling(ceiling: float | None, common: list[str], dataset_id: str) -> None:
    """Say the ceiling, or why it was not measured."""
    if ceiling is None:
        _events.say(
            "\n  CEILING — not measured: the reference side and the arm side are the same runs\n"
            f"  ({len(common)} arm(s) with two different sets). Pick two sets of runs to learn the most a\n"
            f"  proxy could score.\n{_sets_message(dataset_id)}"
        )
    else:
        _events.say(
            f"\n  CEILING — {len(common)} arms scored against the same trusted reference, from two\n"
            f"  different sets of runs, agree at rho = {ceiling:+.3f}. No proxy can beat this."
        )


def _author_rows(
    arms: list[str],
    refs_side: dict[str, dict[str, Any]],
    arms_side: dict[str, dict[str, Any]],
    *,
    gold_arm: dict[str, float],
    key: str | None,
    rank_against: Callable[..., dict[str, float]],
) -> list[tuple[float, float | None, str, int, int]]:
    """A row per silver author: rho, sibling lift, author, siblings, arms."""
    group = {a: (arms_side[a]["params"].get(key) if key else None) for a in arms}

    rows = []
    for author in arms:
        refs = {i: t[0] for i, t in refs_side[author]["texts"].items() if t}
        subject = [a for a in arms if a != author]
        silver = rank_against(refs, arms_side, subject)
        subject = sorted(set(silver) & set(gold_arm))
        if len(subject) < 3:
            continue
        rho = spearman([gold_arm[a] for a in subject], [silver[a] for a in subject], constant=0.0)
        g = {a: i for i, a in enumerate(sorted(subject, key=lambda x: -gold_arm[x]), 1)}
        s = {a: i for i, a in enumerate(sorted(subject, key=lambda x: -silver[x]), 1)}
        sibs = [a for a in subject if key and group[a] and group[a] == group[author]]
        lift = statistics.fmean(g[a] - s[a] for a in sibs) if sibs else None
        rows.append((rho, lift, author, len(sibs), len(subject)))
    return rows


def body(
    *,
    dataset_id: str,
    ref_match: str | None,
    arm_match: str | None,
    reference_id: str | None,
    metric: str | None,
    group_by: str,
) -> dict[str, Any]:
    """Calibrate silver reference outputs. What it says before the table is said as it goes (a refusal can follow it);
    the table and its summary are the answer's."""
    # Two runs sharing a system_id are averaged together below without
    # saying so. See _runs.warn_on_ambiguous_runs.
    warn_on_ambiguous_runs("", dataset_id)

    refs_side = _collect(dataset_id, ref_match)
    arms_side = _collect(dataset_id, arm_match)
    arms = sorted(set(refs_side) & set(arms_side))
    # FOUR, NOT THREE. Each arm takes a turn as the silver AUTHOR and is judged on how
    # it ranks THE OTHERS, so the subject group is always one smaller than the field.
    # With exactly 3 arms every subject group is 2, every author is skipped by the
    # `len(subject) < 3` guard below, `rows` ends up empty, and the script died on
    #   ValueError: max() arg is an empty sequence
    # while formatting a table with no rows. The gate said 3 because it was counting the
    # field instead of the comparison. Found by external review.
    if len(arms) < 4:
        die(
            f"need at least 4 arms present on both sides; found {len(arms)}.\n"
            f"  Each arm authors a silver reference and is scored on how it ranks the "
            f"OTHER {len(arms) - 1 if arms else 0}, so the comparison needs 3 subjects "
            f"plus the author.",
            "not-enough",
        )

    score, wants_source, measure = _arm_scorer(arms_side, arms, metric)

    ref_id = _trusted_reference(reference_id, dataset_id)
    if ref_id.startswith("silver/"):
        _events.say(
            f"  WARNING: the trusted reference is SILVER ({ref_id}). This compares one "
            "proxy with another;\n           author gold for this dataset, or pass "
            "a gold reference after the dataset, for a calibration."
        )
    trusted = {
        os.path.basename(f)[:-4]: _store.read_text(Path(f), encoding="utf-8").strip()
        for f in _store.glob_str(str(REFERENCES / ref_id / "*.txt"))
    }
    mat = MATERIALIZED / dataset_id
    ds_file = DATASETS / f"{dataset_id_ok(dataset_id)}.json"
    reader = _items.Reader(read_json(ds_file) if _store.is_file(ds_file) else None, dataset_id)
    sources = {
        os.path.basename(f)[:-4]: reader.text(Path(f), os.path.basename(f)[:-4])
        for f in _store.glob_str(str(mat / "*.txt"))
    }
    reader.warn()
    items = sorted(trusted)

    rank_against = functools.partial(
        _rank_against,
        items=items,
        score=score,
        wants_source=wants_source,
        sources=sources,
        measure=measure,
    )

    _events.say(f"silver calibration on {dataset_id}   metric={measure}   arms={len(arms)}")
    _events.say(f"  trusted reference: {ref_id}")

    gold_arm = rank_against(trusted, arms_side, arms)
    gold_ref = rank_against(trusted, refs_side, arms)
    # Only arms whose reference runs and arm runs are DIFFERENT runs measure a ceiling: the
    # same runs on both sides agree at 1.000 with themselves, which was printed as a ceiling
    # "from two different sets of runs" when one set was all there was.
    common = sorted(
        a for a in set(gold_arm) & set(gold_ref) if not refs_side[a]["runs"] & arms_side[a]["runs"]
    )
    ceiling = (
        spearman([gold_ref[a] for a in common], [gold_arm[a] for a in common], constant=0.0)
        if len(common) >= 3
        else None
    )
    _say_ceiling(ceiling, common, dataset_id)

    key = group_by or None

    rows = _author_rows(arms, refs_side, arms_side, gold_arm=gold_arm, key=key, rank_against=rank_against)

    rows.sort(key=lambda r: -r[0])
    if not rows:
        # Belt and braces: the gate above makes this unreachable for arm COUNT, but a
        # field where the two sides barely overlap can still leave every subject group
        # under three. Say which, rather than dying in the table formatter.
        die(
            f"no author had 3+ subject arms in common between the two reference sides; "
            f"{len(arms)} arm(s) were present on both, and the overlap is what decides "
            f"this, not the total.",
            "not-enough",
        )
    return {
        "dataset_id": dataset_id,
        "measure": measure,
        "reference": ref_id,
        "arms": len(arms),
        "ceiling": ceiling,
        "ceiling_arms": len(common),
        "group_by": group_by,
        "rows": [
            {"author": author, "rho": rho, "lift": lift, "siblings": n, "arms": n_arms}
            for rho, lift, author, n, n_arms in rows
        ],
        "sample_note": sample_note([r[4] for r in rows]) or None,
    }


def say_calibrate(r: dict[str, Any]) -> str:
    """The table, one silver author a row, and what it says of the authors, as the command prints it (after the lines
    body says as it goes: the dataset, the trusted reference, the ceiling)."""
    rows, group_by, ceiling = r["rows"], r["group_by"], r["ceiling"]
    w = max(len(x["author"]) for x in rows) + 2
    lines = [
        f"\n  {'silver author':{w}}{'rho vs trusted':>16}{'arms':>6}{'sibling lift':>14}",
        "  " + "-" * (w + 36),
    ]
    for x in rows:
        lift_s = f"{x['lift']:+.1f}" if x["lift"] is not None else "—"
        lines.append(
            f"  {x['author']:{w}}{x['rho']:>16.3f}{x['arms']:>6}{lift_s:>14}   ({x['siblings']} sibling(s))"
        )
    lines.append(
        "\n  rho: how far the arms' order on this author's silver agrees with their order on the\n"
        "       trusted reference (1 = the same order); arms: how many it was computed over.\n"
        f"  sibling lift: rank positions the silver moves the author's own {group_by!r} up against the\n"
        "       trusted order; — when no arm here shares it.\n"
        "  Arms are named without their _vN suffix: an arm's versions are pooled."
    )
    rr = [x["rho"] for x in rows]
    ll = [x["lift"] for x in rows if x["lift"] is not None]
    if r["sample_note"]:
        lines.append(f"\n{r['sample_note']}")
    lines.append(
        f"\n  rho: min {min(rr):+.3f}  mean {statistics.fmean(rr):+.3f}  max {max(rr):+.3f}"
        + (f"   (ceiling {ceiling:+.3f})" if ceiling is not None else "   (ceiling not measured)")
    )
    if ll:
        pos = sum(1 for v in ll if v > 0)
        lines.append(
            f"  sibling lift: mean {statistics.fmean(ll):+.1f} rank positions, positive for"
            f" {pos} of {len(ll)} authors"
        )
        if pos > len(ll) * 0.7:
            lines.append(
                f"\n  A silver author systematically PROMOTES models grouped with it by"
                f" {group_by!r}.\n"
                "  Excluding the author's own row does not remove this: the bias is not an\n"
                "  author scoring itself, it is an author rewarding its own kind's style.\n"
                "  A silver-ranked leaderboard is therefore not merely noisier than a gold\n"
                "  one -- it is biased in a direction you can predict from who wrote it."
            )
    return "\n".join(lines)
