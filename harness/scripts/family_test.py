"""One arm against a declared family of opponents, Holm step-down over the whole family.

    evh stats family cnn_dailymail_200 \
        --a cnn_bart_l_v1 --against cnn_bart_m_v1,cnn_bart_s_v1,cnn_lead3_v1 --metric coverage

WHY THIS AND NOT k(k-1)/2
  `leaderboard.py --significance` asks "which of all 325 pairs differ?" and pays Nemenyi's
  multiplicity price for every one of them. That is the right price for that question. But
  "how does the local model compare to the hosted field?" is 25 comparisons, not 325, and
  correcting for 300 nobody made throws away the power to answer the one that was asked.

  `pair_test.py` handles ONE pre-registered pair and applies Bonferroni (alpha/m) because a
  single pair cannot do better: Holm's step-down needs every p-value in the family at once.
  This script has them all, so it runs the real thing.

HOLM, AND WHY IT IS STRICTLY BETTER THAN BONFERRONI HERE
  Sort the family's p-values ascending. Compare the smallest to alpha/m, the next to
  alpha/(m-1), ... the largest to alpha/1. Stop at the first failure; everything from there
  down is not significant. Every step after the first is LOOSER than Bonferroni's alpha/m, so
  Holm rejects at least everything Bonferroni does and sometimes more, with the same
  family-wise error guarantee. Nothing is traded away for it.

THE HONESTY CONDITION
  The family is declared by `--against`, before the p-values are read, and printed in the
  output. A family assembled after seeing which opponents looked beatable is a search
  wearing a test's clothes, and no correction repairs that. The same holds for `--a`: an arm
  picked because it leads the table is `--chosen`, and then every pair of the arms is counted
  (ADR-0036); `--round` does so by itself for the round's leader.

  `--items` restricts every comparison to the same stratum -- see pair_test.py for why the
  BART truncation split needs it.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import statistics
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent

from evaluation_harness import (  # noqa: E402
    _events,
    _outputs,
    _store,
)
from evaluation_harness._common import (  # noqa: E402
    GOALS,
    ROOT,
    ROUNDS,
    RUNS,
    dataset_item_ids,
    die,
    item_clusters,
    item_selection,
)
from evaluation_harness._fingerprint import measuring_modules  # noqa: E402
from evaluation_harness._runs import (  # noqa: E402 -- one implementation of "score per item"
    deciding_metric,
    per_item,
    ranks_lower,
    refuse_run_level,
    runs_on,
    warn_on_ambiguous_runs,
)
from evaluation_harness.model import datasets as model_datasets  # noqa: E402
from evaluation_harness.model import runs as model_runs  # noqa: E402
from evaluation_harness.stats import (  # noqa: E402 -- one implementation of the paired test
    EXACT_UP_TO,
    LARGE_SAMPLE,
    clustered,
    fmt_p,
    holm,
    p_method,
    pairs_among,
    refined,
    sign_flip_family,
)


def _one_reference(args, runs: list) -> list:
    """The runs with every arm of the family read against one reference, as pair-test reads its two (ADR-0031):
    --reference reads each through its scores against it, whatever label holds them; without it, a family whose arms
    record the metric against different references is refused, naming them (a metric scored against no reference, cost,
    speed or length, is not)."""
    from evaluation_harness.pair_test import _scores_against, needs_reference  # noqa: PLC0415

    def ref(m: dict) -> str:
        return str(((m.get("fingerprint") or {}).get("data") or {}).get("reference_id") or "")

    if args.reference is not None:
        every = runs_on(args.dataset_id, label=None)
        held = sorted({m["system_id"] for _d, m in every if ref(m) == args.reference})
        return [
            r for sid in held for r in _scores_against(args.dataset_id, sid, args.reference, args.label or "")
        ]
    if not needs_reference(runs, args.metric):
        return runs
    family = {args.a, *(_opponents(runs, args.against, args.a) if args.against else [])}
    by: dict[str, set[str]] = {}
    for _d, m in runs:
        if m["system_id"] in family and args.metric in (m.get("scores") or {}):
            by.setdefault(ref(m) or "no reference", set()).add(m["system_id"])
    if len(by) > 1:
        die(
            "the family's arms are read against different references"
            + (f" (under --label {args.label!r})" if args.label else "")
            + ": "
            + "; ".join(f"{r}: {', '.join(sorted(sids))}" for r, sids in sorted(by.items()))
            + '. Not one comparison: name one with --reference ("" for no reference).',
            "mismatch",
        )
    return runs


def _opponents(runs: list, against: str, exclude: str) -> list[str]:
    """The family: a comma-separated list names its system ids exactly; one value is a substring of
    every opponent's system id (`--against ag_` for every ag_ arm)."""
    names = [x.strip() for x in against.split(",") if x.strip()]
    if len(names) > 1:
        held = {m["system_id"] for _d, m in runs}
        if unknown := [n for n in names if n not in held]:
            # left out in silence, the family was smaller than the one declared, and its correction weaker
            die(f"against {', '.join(unknown)}: no run here is of a system by that id", "not-found")
        return sorted(held.intersection(names) - {exclude})
    return sorted(
        {m["system_id"] for _d, m in runs if m["system_id"] != exclude and against in m["system_id"]}
    )


# Under the PROJECT, not beside the code: installed, the code sits in site-packages.
CACHE = ROOT / ".cache" / "family_test"


def _cache_key(argv: list[str], args) -> str:
    """Everything the answer depends on: this script and every module it imports (read from
    the source, as the run code hash is: a hand-kept list missed an import added later), the exact
    arguments, the bytes of every score read of this dataset (its run.json, score.json, metrics.json + predictions.jsonl),
    the project's goals (a goal sets a metric's direction, so it moves the wins and "ahead"
    counts), and any --items / --exclude-dataset input. Change any of them and the key
    changes, so a hit is the same computation, already done -- the test is seeded and
    deterministic."""
    h = hashlib.sha256()
    for f in measuring_modules(Path(__file__).resolve().parent, ("family_test.py",)):
        h.update(f.name.encode() + b"\0" + _store.read_bytes(f))
    h.update("\0".join(argv).encode())
    for d, _m in runs_on(args.dataset_id, label=args.label):
        run = model_runs.run_of(d)
        for f in (run / model_runs.RUN, d / model_runs.SCORE, d / model_runs.METRICS):
            h.update(f"{run.name}/{d.name}/{f.name}".encode() + b"\0" + _store.read_bytes(f))
        h.update((_outputs.rows_text(d) or "").encode("utf-8"))
    for g in sorted(_store.glob(GOALS, "*.yaml")) if _store.is_dir(GOALS) else []:
        h.update(g.name.encode() + b"\0" + _store.read_bytes(g))
    # A round's record decides which arms --round keeps (its retirements, its carried arms).
    for r in sorted(_store.glob(ROUNDS, "*/*.yaml")) if _store.is_dir(ROUNDS) else []:
        h.update(r.as_posix().encode() + b"\0" + _store.read_bytes(r))
    if args.round:  # a re-score stands in for its run in the round's reading, and picks its leader
        for d, _m in model_runs.scored(args.dataset_id, label_is=None):
            if model_runs.label(d, _m).startswith("rescored"):
                key = f"{model_runs.run_of(d).name}/{d.name}"
                h.update(key.encode() + b"\0" + _store.read_bytes(d / model_runs.METRICS))
    # What the items are counted by (a cluster's value) and which are left out (read on a held-out side, RFC-031): the
    # dataset's record and its register, neither of which a run's files hold.
    from evaluation_harness import _exposure  # noqa: PLC0415

    for f in (model_datasets.record_file(args.dataset_id), _exposure.path(args.dataset_id)):
        h.update(f.name.encode() + b"\0" + (_store.read_bytes(f) if _store.is_file(f) else b""))
    if args.items:
        h.update(_store.read_bytes(args.items))
    if args.exclude_dataset:
        h.update("\0".join(sorted(dataset_item_ids(args.exclude_dataset))).encode())
    return h.hexdigest()


#: What an input the call does not give is, as its option was when the command line did not give it.
DEFAULTS = {
    "a": None,
    "against": None,
    "metric": None,
    "label": "",
    "reference": None,
    "exclude_dataset": None,
    "items": None,
    "reduce": None,
    "cluster": None,
    "permutations": 20000,
    "alpha": 0.05,
    "asc": False,
    "desc": False,
    "seed": 20260926,
    "round": None,
    "goal": None,
    "chosen": False,
}


def _args(dataset: str, given: dict[str, Any]) -> argparse.Namespace:
    args = argparse.Namespace(dataset_id=dataset, **{**DEFAULTS, **given})
    if args.items:
        args.items = Path(args.items)
    if not args.round and not (args.a and args.against):
        die("a and against are required (or round, which defaults them)", "bad-argument")
    return args


def body(dataset: str, **given: Any) -> dict[str, Any]:
    """Test one arm against a declared family of opponents, Holm-corrected over the whole family."""
    return _run(_args(dataset, given))


def replayed(dataset: str, given: dict[str, Any], compute: Any) -> dict[str, Any]:
    """The operation's answer (`compute()`: the blocks and values), replayed from the project's cache when the exact same
    test has run, as `text` replays the printed one (EVAL_NO_CACHE=1 forces a recomputation)."""
    from evaluation_harness.ops.refusing import refusing  # noqa: PLC0415

    with refusing():
        args = _args(dataset, given)
    use_cache = not os.environ.get("EVAL_NO_CACHE") and _store.is_dir(RUNS)
    if use_cache:
        argv = [dataset, "result", *(f"{k}={given[k]}" for k in sorted(given))]
        hit = CACHE / f"{_cache_key(argv, args)}.json"
        if _store.is_file(hit):
            return json.loads(_store.read_text(hit, encoding="utf-8"))
    out = compute()
    if use_cache:
        try:
            _store.mkdir(CACHE, parents=True, exist_ok=True)
            tmp = hit.with_suffix(".tmp")
            _store.write_text(tmp, json.dumps(out), encoding="utf-8")
            tmp.replace(hit)  # atomic: a concurrent reader never sees half a file
        except OSError:
            pass
    return out


def text(dataset: str, **given: Any) -> int:
    """The family test as the command prints it, or replayed when the exact same test has already run.

    Each run is ~20,000 seeded permutations per opponent in pure Python (~18 s for a family
    of 29), and the report checker, the self-test and the site build ask the same questions
    dozens of times per `make ci`. EVAL_NO_CACHE=1 forces a recomputation."""
    args = _args(dataset, given)
    argv = [dataset, *(f"{k}={given[k]}" for k in sorted(given))]
    use_cache = not os.environ.get("EVAL_NO_CACHE") and _store.is_dir(RUNS)
    if use_cache:
        hit = CACHE / f"{_cache_key(argv, args)}.json"
        if _store.is_file(hit):
            c = json.loads(_store.read_text(hit, encoding="utf-8"))
            sys.stdout.write(c["stdout"])
            sys.stderr.write(c["stderr"])
            return c["rc"]
    out = io.StringIO()
    from evaluation_harness.ops import notes  # noqa: PLC0415

    # Its lines are caught where they are said (`_events`), for this call alone: the process's stdout and stderr are
    # never swapped (they were, which a server answering others at the same time must not do).
    with _events.to(out):
        _run(args)
        for left in notes.scores_left_out()[
            0
        ]:  # what its scores left out, said once after, as every answer ends
            _events.say(notes.line(left))
    rc = 0
    sys.stdout.write(out.getvalue())
    if use_cache:
        # Best effort: the answer is in hand, and a read-only project (a server's copy) only loses the speed-up.
        try:
            _store.mkdir(CACHE, parents=True, exist_ok=True)
            tmp = hit.with_suffix(".tmp")
            _store.write_text(
                tmp,
                json.dumps({"stdout": out.getvalue(), "stderr": "", "rc": rc}),
                encoding="utf-8",
            )
            tmp.replace(hit)  # atomic: a concurrent reader never sees half a file
        except OSError:
            pass
    return rc


def _round_defaults(args) -> Any:
    """--round: the round's goal measure, its leader as A and every other arm in play as the family, each as the
    round reads the arm (a re-score stands in for its run, as pair-test --round reads it). Returns values(system_id,
    metric) -> {item_id: value}. The family is the round's own list of arms, fixed before any p-value is computed."""
    from evaluation_harness._rounds import _test_defaults  # noqa: PLC0415
    from evaluation_harness.model import rounds as model_rounds  # noqa: PLC0415
    from evaluation_harness.pair_test import _round_values  # noqa: PLC0415

    rnd, in_play = _test_defaults(args)
    if args.a and args.a not in in_play:
        die(f"{args.a} is not in play in round {args.round} ({', '.join(in_play)})", "not-found")
    values = _round_values(args.dataset_id, args)
    chose = not args.a
    if chose:
        leader = model_rounds.evidence(rnd["goal"], rnd).get("leader")
        if not leader:
            die(f"no arm in round {args.round} records {args.metric} yet", "not-enough")
        args.a = leader.rsplit("/", 1)[-1]
    declared = bool(args.against)
    if not declared:
        rest = [c for c in in_play if c != args.a]
        if not rest:
            die(
                f"round {args.round} has no other arm in play to test {args.a} against: name --against",
                "not-enough",
            )
        args.against = ",".join(rest)
    _events.say(
        f"  round {args.round}: {args.a}{' (its leader)' if chose else ''} against "
        + ("the family named" if declared else f"every other arm in play ({len(args.against.split(','))})")
    )
    if chose:
        args.pairs = pairs_among(sum(1 for c in in_play if values(c, args.metric)))
    args.family_label = None if declared else f"the {len(args.against.split(','))} other arms in play"
    return values


def _opponent_rows(
    args,
    runs: list,
    A: dict,
    values: Any,
    drop: set[str],
    keep: set[str] | None,
    keys: dict | None,
    lower: bool,
) -> list[dict]:
    """The family: one row per opponent with enough shared items, in _opponents order, each carrying the test's
    unit values."""
    rows: list[dict] = []
    for opp in _opponents(runs, args.against, args.a):
        B = (
            values(opp, args.metric)
            if values is not None
            else per_item(
                [r for r in runs if r[1]["system_id"] == opp], args.metric, reduce=args.reduce or "mean"
            )
        )
        items = sorted(set(A) & set(B) - drop)
        if keep is not None:
            items = [i for i in items if i in keep]
        if len(items) < 3:
            continue
        deltas = [A[i] - B[i] for i in items]
        # The unit the test flips: an item, or with --cluster a cluster's summed difference.
        units = clustered(dict(zip(items, deltas, strict=True)), keys)[0] if keys is not None else deltas
        if len(units) < 2:
            continue
        rows.append(
            {
                "opp": opp,
                "n": len(items),
                "units": len(units),
                "delta": statistics.fmean(deltas),
                "wins": sum(1 for d in deltas if (d < 0 if lower else d > 0)),
                "losses": sum(1 for d in deltas if (d > 0 if lower else d < 0)),
                "unit_values": units,
            }
        )
    return rows


def _say_family(args, lower: bool, m: int, over: int, ns: list[int], n_items: int | None) -> None:
    """The table's heading: the arm, the family, the items and the step-down."""
    stratum = (
        f"{n_items} items" if n_items is not None else f"{ns[0]}-{ns[-1]} items (each opponent's n below)"
    )
    if args.items:
        stratum += f" (from {args.items.name})"
    elif args.exclude_dataset:
        stratum += f" (excluding {args.exclude_dataset})"
    _events.say(
        f"  {args.a}  vs family '{getattr(args, 'family_label', None) or args.against}'   metric={args.metric}  {stratum}"
    )
    _events.say(
        f"  family size m={m}, declared before the p-values were read"
        if over == m
        else f"  family size m={m}; corrected for all {over} pairs of the arms {args.a} was chosen from as the best (ADR-0036)"
    )
    if args.cluster:
        _events.say(
            f"  clustered by {args.cluster}: items that share a value count as one (n is items, p is per cluster)"
        )
    _events.say(f"  Holm step-down at alpha={args.alpha}" + ("  (lower is better)" if lower else ""))


def _say_p_kind(args, rows: list[dict], n_items: int | None) -> set[str]:
    """Say how the p-values were computed; the methods the family used."""
    # SAY WHICH p. Up to EXACT_UP_TO items it is exact, and every command prints the same number.
    # Above that it is a seeded estimate drawn from one random stream for the whole family, so
    # pair-test or the inspector, which draw one per pair, can differ in the third decimal.
    # Per row: opponents can share different numbers of items, so one family can hold both.
    est = [r["units"] > EXACT_UP_TO for r in rows]
    kinds = {p_method(r["units"]) for r in rows}
    if "normal limit" in kinds:
        parts = {
            "exact": f"exact up to {EXACT_UP_TO} units",
            "sampled": f"a seeded estimate below {LARGE_SAMPLE:,} ({args.permutations} permutations, one random "
            "stream for the family) -- marked ~",
            "normal limit": f"the permutation distribution's normal limit from {LARGE_SAMPLE:,} units (ADR-0028)"
            + (" -- marked *" if len(kinds) > 1 else ""),
        }
        _events.say(
            "  p: " + "; ".join(parts[k] for k in ("exact", "sampled", "normal limit") if k in kinds) + "\n"
        )
    elif any(est) and not all(est):
        _events.say(
            f"  p: exact up to {EXACT_UP_TO} shared items, a seeded estimate above ({args.permutations} "
            "permutations, one random stream for the family) -- marked ~\n"
        )
    elif not any(est):
        _events.say(
            f"  p: exact, over all 2^{n_items} sign patterns\n"
            if n_items is not None
            else "  p: exact, over all sign patterns of each opponent's shared items\n"
        )
    else:
        _events.say(
            f"  p: a seeded estimate ({args.permutations} permutations, one random stream for the family);\n"
            "     evh stats pair and the inspector estimate one pair at a time and can differ in the third decimal\n"
        )
    return kinds


def _say_opponents(rows: list[dict], over: int, kinds: set[str]) -> None:
    """Give each row its Holm-adjusted p and print the table."""
    # The adjusted p of Holm's step-down: p x (family - i) for the i-th smallest, never below an earlier one.
    # It is at or under alpha exactly when the step-down rejects that opponent.
    running = 0.0
    for i, r in enumerate(rows):
        running = max(running, min(1.0, r["p"] * (over - i)))
        r["p_holm"] = running
    width = max(len(r["opp"]) for r in rows) + 2
    # A's wins and losses against each opponent, ties apart, as the inspector prints them: `A wins 8/32` beside a
    # positive delta read as A losing most items, when 23 of the 32 were ties.
    _events.say(
        f"    {'opponent':{width}} {'delta':>9} {'A wins-losses (ties)':>22} {'p':>8} {'thresh':>8}   verdict"
    )
    for r in rows:
        how = p_method(r["units"])
        mark = {"sampled": "~", "normal limit": "*"}.get(how, "") if len(kinds) > 1 else ""
        pv = mark + fmt_p(r["p"])
        _events.say(
            f"    {r['opp']:{width}} {r['delta']:+9.4f} "
            f"{str(r['wins']) + '–' + str(r['losses']) + ' (' + str(r['n'] - r['wins'] - r['losses']) + ' ties)':>22} "
            f"{pv:>8} {r['thresh']:8.4f}   {'SIGNIFICANT' if r['sep'] else '--'}"
        )


def _run(args) -> dict[str, Any]:
    # Two runs sharing a system_id are averaged together below without
    # saying so. See _runs.warn_on_ambiguous_runs.
    sel = model_datasets.selection_only(args.dataset_id)
    if sel:
        _events.say(model_datasets.SELECTION_NOTE)
    warn_on_ambiguous_runs(args.label, args.dataset_id)
    args.metric = args.metric or deciding_metric(args.dataset_id, label=args.label)
    runs = runs_on(args.dataset_id, label=args.label)
    if not args.round:
        runs = _one_reference(args, runs)
    refuse_run_level(runs, args.metric, "stats-family")
    values = None
    if args.round:
        from evaluation_harness._rounds import arms_of, resolve  # noqa: PLC0415

        values = _round_defaults(args)
        keep_arms = set(arms_of(resolve(args.round, args.goal))) | {args.a}
        runs = [(d, m) for d, m in runs if m["system_id"] in keep_arms]
    lower = ranks_lower(runs, args.metric, args.asc, args.desc)
    if values is not None:
        A = values(args.a, args.metric)
    else:
        A = per_item(
            [r for r in runs if r[1]["system_id"] == args.a], args.metric, reduce=args.reduce or "mean"
        )
    if not A:
        die(f"no runs for {args.a} on {args.dataset_id}", "not-found")

    drop, keep = item_selection(args.exclude_dataset, args.items)

    keys = item_clusters(args.dataset_id, args.cluster) if args.cluster else None
    rows = _opponent_rows(args, runs, A, values, drop, keep, keys, lower)
    if not rows:
        die("no opponents with enough shared items", "not-enough")
    # In opponent order, from the one stream. An opponent past LARGE_SAMPLE takes the normal limit; the stream still
    # moves past it when a later opponent is drawn from it, so that one's p is what it was (ADR-0028).
    # The sampled ones are summed in child processes at once, each from the stream state it starts at: the same p's.
    drawn = [r.pop("unit_values") for r in rows]
    for r, p in zip(rows, sign_flip_family(drawn, args.permutations, args.seed), strict=True):
        r["p"] = p

    # HOLM STEP-DOWN. Sorted ascending, threshold alpha/(m-i), and the moment one fails
    # every larger p-value fails with it -- that carry-forward is the whole procedure, and
    # dropping it turns Holm into a per-test comparison with no family-wise guarantee.
    m = len(rows)
    # A picked as the best of the scores tested (a round's leader, or --chosen): every pair of the arms (ADR-0036).
    over = max(m, getattr(args, "pairs", 0), pairs_among(m + 1) if args.chosen else 0)
    if args.permutations == DEFAULTS["permutations"]:
        fine = refined(
            {r["opp"]: r["p"] for r in rows},
            {r["opp"]: u for r, u in zip(rows, drawn, strict=True)},
            args.alpha / over,
        )
        for r in rows:
            r["p"] = fine[r["opp"]]
    rows.sort(key=lambda r: r["p"])
    verdicts = holm({r["opp"]: r["p"] for r in rows}, alpha=args.alpha, family=over)
    for r in rows:
        r["thresh"], r["sep"] = verdicts[r["opp"]]

    # Opponents can share different numbers of items with A; then no one n is the family's.
    ns = sorted({r["n"] for r in rows})
    n_items = ns[0] if len(ns) == 1 else None
    _say_family(args, lower, m, over, ns, n_items)
    kinds = _say_p_kind(args, rows, n_items)
    _say_opponents(rows, over, kinds)
    sep = sum(1 for r in rows if r["sep"])
    ahead = sum(1 for r in rows if (r["delta"] < 0 if lower else r["delta"] > 0))
    out = {
        "a": args.a,
        "against": args.against,
        "dataset_id": args.dataset_id,
        **({"selection_only": True} if sel else {}),
        "metric": args.metric,
        "direction": "lower" if lower else "higher",
        "n": n_items,  # None when the opponents share different numbers of items
        "n_range": [ns[0], ns[-1]],
        "cluster": args.cluster or None,
        "family_size": m,
        "corrected_for": over,
        "alpha": args.alpha,
        "correction": "holm",
        "method": next(iter(kinds)) if len(kinds) == 1 else "mixed",
        "permutations": args.permutations if "sampled" in kinds else None,
        "seed": args.seed,
        "significant": sep,
        "ahead": ahead,
        # each opponent's test, Holm-adjusted (the table the command prints)
        "opponents": [
            {
                "opponent": r["opp"],
                "n": r["n"],
                "delta": r["delta"],
                "wins": r["wins"],
                "losses": r["losses"],
                "ties": r["n"] - r["wins"] - r["losses"],
                "p": r["p"],
                "p_exact": r["units"] <= EXACT_UP_TO,
                "p_holm": r["p_holm"],
                "threshold": r["thresh"],
                "significant": bool(r["sep"]),
                "p_method": p_method(r["units"]),
            }
            for r in rows
        ],
    }
    _events.say(
        f"\n    significantly different from {sep} of {m} opponents; ahead on the point estimate against {ahead} of {m}"
    )
    # The gap between those two numbers is the finding most of the time: an ordering the
    # means assert and the data cannot support.
    return out
