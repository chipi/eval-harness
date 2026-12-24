"""How many items before a leaderboard stops moving? Measured, not assumed. $0.

    evh stats rank-stability cnn_dailymail_200 [--metric coverage]

WHY
  "Is n big enough?" is normally answered from a power table, which needs an effect size
  you do not have until you have run the eval -- and if you take that effect size
  from a small pilot you inherit the pilot's error. This repo did exactly that: journal
  entry 40 predicted deepseek_m vs deepseek_s would need n~2472 from a delta measured on
  20 articles; it was significant at 200, because the real delta was 4x the pilot's.

  This asks the question the other way round, from data already on disk. Draw TWO DISJOINT
  subsets of n items, rank the arms independently in each, and correlate the two rankings.
  That is the agreement between two honest measurements of size n -- no "true" ordering is
  assumed, neither half is privileged, and nothing is re-used between the halves.

READING IT
  rho is Spearman between the two halves' orderings. It is bounded above by the noise in
  the arms themselves, not by 1.0: two measurements of the same arms on different items disagree
  even when both are correct. The n where the curve flattens is where more items stop
  buying you ordering.
"""

from __future__ import annotations

import random
import statistics
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent

from evaluation_harness._common import die  # noqa: E402
from evaluation_harness._runs import Run, ambiguous_runs, deciding_metric, per_item, ranks_lower  # noqa: E402
from evaluation_harness.stats import spearman  # noqa: E402 - midranks of midranks are the midranks: same rho

#: The half sizes always measured (two disjoint halves of n items each). They are drawn first, in this order, so
#: their numbers do not depend on the sizes added for a dataset (sizes_for).
SIZES = (10, 20, 50, 100)
#: The smallest half measured: a line needs a start, and fewer items say little about an order.
SMALLEST = 5


def sizes_for(n_items: int) -> list[int]:
    """The half sizes measured on a dataset of `n_items`, in the order they are drawn: the SIZES that fit, then SMALLEST
    and the largest half (n_items // 2) when they are not among them. 20 items give a line (5, 10) rather than one
    point (one row gives no line to flatten), and a dataset past 200 items is measured at its own
    size too."""
    fixed = [n for n in SIZES if 2 * n <= n_items]
    extra = {n for n in (SMALLEST, n_items // 2) if n >= SMALLEST and 2 * n <= n_items} - set(fixed)
    return fixed + sorted(extra)


def arms_read(dataset_id: str, match: str | None) -> dict[str, list[Run]]:
    """{arm: its runs} as `evh dataset leaderboard` reads the dataset (`leaderboard._runs_of`): the measured arms, and
    every run of which was re-scored is read from its re-score (`goal_views.by_dataset` marks it superseded), so a metric
    only a re-score holds is ranked. Optionally only the systems whose id contains `match`. An arm is named by its system,
    and by the label it is read under too where a system has two (a re-score of some of its runs beside the rest)."""
    from evaluation_harness.catalog_adapter import load_catalog_adapter, scores_once  # noqa: PLC0415
    from evaluation_harness.leaderboard import _runs_of  # noqa: PLC0415
    from evaluation_harness.model import goal_views  # noqa: PLC0415

    A = scores_once(load_catalog_adapter(None))
    rows = [
        a
        for a in (goal_views.by_dataset(A, {dataset_id}).get(dataset_id) or {}).get("arms", [])
        if not a.get("superseded_by")
        and (not a["read_as"] or a["read_as"].startswith("rescored "))
        and (not match or match in a["arm"].rsplit("/", 1)[-1])
    ]
    systems = [a["arm"].rsplit("/", 1)[-1] for a in rows]
    return {
        sid if systems.count(sid) == 1 else f"{sid} · {a['read_as'] or 'measured'}": _runs_of(
            A, a, dataset_id
        )
        for sid, a in zip(systems, rows, strict=True)
    }


def load(read: dict[str, list[Run]], metric: str) -> dict[str, dict[str, float]]:
    """Each arm's per-item scores of the metric (`arms_read`'s arms); an arm with none is left out."""
    out = {name: per_item(runs, metric) for name, runs in sorted(read.items())}
    return {name: items for name, items in out.items() if items}


def ranks_on(M, arms, items):
    """Ranks by mean score, with TIED ARMS SHARING THE AVERAGE RANK.

    Distinct integers from `sorted` would break ties alphabetically (it is stable), so
    two arms with identical scores would get ranks decided by their names, and rho, the
    median rank move and P(same winner) would measure that. Average ranks (the standard
    midrank convention) make tied arms indistinguishable to the tie-correct rho above.
    """
    mu = {a: statistics.fmean(M[a][i] for i in items) for a in arms}
    order = sorted(arms, key=lambda a: -mu[a])
    out: dict = {}
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and mu[order[j + 1]] == mu[order[i]]:
            j += 1
        midrank = (i + j) / 2 + 1  # 1-indexed average of the tied block
        for k in range(i, j + 1):
            out[order[k]] = midrank
        i = j + 1
    return out


def tied_at_top(M, arms, items) -> int:
    """How many arms share the best mean score on this item set.

    WHY THIS COLUMN EXISTS. `sorted` is stable and `arms` is alphabetical, so when arms
    TIE the ordering is decided by arm name — and every statistic below then measures the
    alphabet rather than the data.

    It is not hypothetical. On dbpedia_280, a saturated 14-class task, this script
    reported P(same winner) = 0.94 at n=10 FALLING to 0.28 at n=100 — backwards, and the
    opposite of AG News (0.32 rising to 0.90). The cause: at n=10 with arms near 0.98
    accuracy, most of the 27 arms score 10/10, the tie is broken by name every time, and
    "the same winner" is guaranteed. As n grows the ties break and the real instability
    appears, so the number falls.

    rho is inflated the same way, which is why it came out non-monotonic (0.782, 0.713,
    0.669, 0.751) instead of rising.

    So the tie count is printed beside them. A number near 1 means the ordering is doing
    the work; a large one means it is not, whatever rho says.
    """
    mu = {a: statistics.fmean(M[a][i] for i in items) for a in arms}
    best = max(mu.values())
    return sum(1 for a in arms if mu[a] == best)


def measure(
    dataset: str,
    metric: str | None = None,
    match: str | None = None,
    draws: int = 400,
    seed: int = 20260926,
    asc: bool = False,
    desc: bool = False,
) -> dict:
    """The table `rank-stability` prints, as values (charts.rank_stability draws it): per half size (sizes_for), the
    halves' mean and 5th-percentile rho, the share of decided draws naming the same winner, the median rank move, the
    arms tied first and the undecided draws, sorted by size; the full set's leader. Refused (Problem) with fewer than 3
    arms; `rows` is empty with too few items for two halves of SMALLEST."""
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415

    read = arms_read(dataset, match)
    every = [r for runs in read.values() for r in runs]
    metric = metric or deciding_metric(dataset, match=match, runs=every)
    M = load(read, metric)
    if ranks_lower(every, metric, asc, desc):
        # Ranked best first, whichever way is better: for cost or latency the best is the
        # lowest. Negating once here keeps every rank and "winner" below the right way up.
        M = {a: {i: -v for i, v in s.items()} for a, s in M.items()}
    arms = sorted(M)
    if len(arms) < 3:
        raise Problem(
            f"{len(arms)} arm(s) with per-item '{metric}' on {dataset}: need at least 3 to rank", "not-enough"
        )
    items = sorted(set.intersection(*(set(M[a]) for a in arms)))
    full = ranks_on(M, arms, items)
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    for n in sizes_for(len(items)):
        rhos, same, moves, ties, undecided = [], 0, [], [], 0
        for _ in range(draws):
            pick = rng.sample(items, 2 * n)
            A, B = pick[:n], pick[n:]
            ra, rb = ranks_on(M, arms, A), ranks_on(M, arms, B)
            r = spearman([ra[a] for a in arms], [rb[a] for a in arms])
            if r == r:  # NaN means every arm tied; no ordering to correlate
                rhos.append(r)
            # A WINNER ONLY COUNTS IF IT IS UNIQUE IN BOTH HALVES. With midranks a tied
            # leading block shares one rank, so `min` would still return the
            # alphabetically first of them and two halves tied the same way would be
            # scored as agreeing. That is exactly the DBpedia artifact: P(same winner)
            # 0.94 at n=10 falling to 0.28 at n=100, because at n=10 most arms were tied
            # and the alphabet decided. A draw where either half has no unique best is
            # counted as UNDECIDED and reported separately, never as agreement.
            wa = [a for a in arms if ra[a] == min(ra.values())]
            wb = [a for a in arms if rb[a] == min(rb.values())]
            if len(wa) == 1 and len(wb) == 1:
                same += 1 if wa[0] == wb[0] else 0
            else:
                undecided += 1
            moves.append(statistics.median(abs(ra[a] - full[a]) for a in arms))
            ties.append(tied_at_top(M, arms, A))
        rhos.sort()
        # Denominator is DECIDED draws, not all draws: "of the times both halves named a
        # unique best arm, how often was it the same one". Dividing by all draws would
        # mix "they disagreed" with "neither half had an answer".
        decided = draws - undecided
        rows.append({
            "n_per_half": n,
            "rho_mean": statistics.fmean(rhos) if rhos else None,
            "rho_5th_pct": rhos[int(0.05 * len(rhos))] if rhos else None,
            "p_same_winner": (same / decided) if decided else None,
            "median_rank_move": statistics.fmean(moves),
            "arms_tied_first": statistics.fmean(ties),
            "undecided_draws": undecided,
        })  # fmt: skip
    rows.sort(key=lambda r: r["n_per_half"])
    return {
        "dataset": dataset,
        "metric": metric,
        "arms": len(arms),
        "items": len(items),
        "draws": draws,
        "seed": seed,
        "leader": min(arms, key=lambda a: full[a]),
        "rows": rows,
    }


def stability(
    dataset: str,
    metric: str | None = None,
    match: str | None = None,
    draws: int = 400,
    seed: int = 20260926,
    asc: bool = False,
    desc: bool = False,
) -> dict[str, Any]:
    """`measure`, with each row's `ties_decide` (two or more arms tied first on average), the worst tie count from the
    sizes where ties mean something, and whether the metric is saturated. Refused with fewer than 3 arms, or too few
    items for two halves of SMALLEST."""
    from evaluation_harness.model.entity import Problem  # noqa: PLC0415
    from evaluation_harness.ops.notes import note  # noqa: PLC0415

    # Two runs sharing a system_id are averaged together below; the answer says so.
    for line in ambiguous_runs("", dataset):
        note(line)
    try:
        m = measure(dataset, metric, match, draws, seed, asc, desc)
    except Problem as exc:
        die(str(exc), "not-enough")  # measure refuses only fewer than 3 arms
    if not m["rows"]:
        die(
            f"{m['items']} items shared by the {m['arms']} arms: too few for two disjoint halves of {SMALLEST}, the "
            f"smallest size measured. Rank stability needs at least {2 * SMALLEST}.",
            "not-enough",
        )
    rows = [{**r, "ties_decide": r["arms_tied_first"] >= 2.0} for r in m["rows"]]
    # Saturation is read from the sizes of SIZES up, where a metric's ties mean something: halves of SMALLEST tie for
    # most metrics (their row says so), and counting them called SciFact saturated. A dataset too small for those is
    # read from what it has.
    judged = [r for r in rows if r["n_per_half"] >= SIZES[0]] or rows
    worst_ties = max(r["arms_tied_first"] for r in judged)
    return {**m, "rows": rows, "worst_ties": worst_ties, "saturated": worst_ties >= 2.0}


def say(r: dict[str, Any]) -> str:
    """The table, a row per half size, then how to read it; a saturated metric's warning last."""

    def shown(v: float | None, spec: str, width: int) -> str:
        # No rho when every draw tied every arm, no rate when no draw had a unique winner in both halves: unknown,
        # which is neither 0 nor nan.
        return f"{'—':>{width}}" if v is None else f"{v:>{width}{spec}}"

    lines = [
        f"  {r['arms']} arms, {r['items']} items, metric={r['metric']}, {r['draws']} draws per size",
        "",
        (
            f"  {'n per half':>11} {'rho(half A, half B)':>21} {'5th pct':>9} "
            f"{'P(same winner)':>15} {'median |rank move|':>19} {'arms tied 1st':>14}"
        ),
    ]
    for row in r["rows"]:
        undecided = row["undecided_draws"]
        lines.append(
            f"  {row['n_per_half']:>11} {shown(row['rho_mean'], '.3f', 21)} {shown(row['rho_5th_pct'], '.3f', 9)} "
            f"{shown(row['p_same_winner'], '.2f', 15)} {row['median_rank_move']:>19.2f} "
            f"{row['arms_tied_first']:>14.1f}{'  <- ties decide' if row['ties_decide'] else ''}"
            + (f"   [{undecided}/{r['draws']} draws undecided]" if undecided else "")
        )
    lines += [
        "",
        f"  full-{r['items']} ordering's leader: {r['leader']}",
        "  'P(same winner)' = of the draws where BOTH halves had a UNIQUE best arm, how",
        "  often it was the same one. Draws where either half's top was tied are counted",
        "  as undecided and excluded, never as agreement. 'rank move' = median",
        "  positions an arm sits from its full-set rank, in a half of that size.",
        "  'arms tied 1st' = how many arms share the best score. Tied arms share a",
        "  midrank, so where this is large rho has little order to agree about and most",
        "  draws are undecided.",
    ]
    if r["saturated"]:
        lines += [
            "",
            f"  WARNING: up to {r['worst_ties']:.1f} arms tie for first in a half. This",
            "  metric is saturated at these sizes; read the tie column before rho.",
        ]
    return "\n".join(lines)
