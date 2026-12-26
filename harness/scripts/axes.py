"""Quality, cost, speed and a project's own axes: what a goal weighs, and the decision they give.

    axes_of(goal, direction_of)            the goal's axes, built-ins first, then its own
    decide(goal, arms, direction_of, ...)  limits, the quality leader, the contenders, the tie-break

A goal's `success_criteria.primary` is its quality axis. Cost and speed are built in: they need no
configuration and appear whenever runs record `cost_usd` (and token counts) and `latency_ms`. A
goal adds limits, a tie-break order and axes of its own under `success_criteria`:

    axes:
      cost:  {limit: 0.001}                                   # USD per item (mean)
      speed: {limit: 2000}                                    # ms, on the p95
      faithfulness: {measure: grounded_rate, direction: higher, limit: 0.9}
      collisions: {direction: lower, limit: baseline, compare: mean}  # not above the baseline's mean: no test
      stability: {limit: 0.9, dataset: robot_guard_v1}                 # a guard: the same system's arm on another dataset
    tie_break: [cost, speed]

THE RULE (ADR-0006). An arm over a limit is out, with the reason; so is an arm measured on fewer
items than the group's most-measured arm, and one that shares fewer than two items with the
leader. Among the rest, the leader is the best on quality, and the goal's strategy says who the
contenders are (ADR-0026: shown no worse than the leader by more than the strategy's margin by a
one-sided non-inferiority test, Holm across them; balanced 5% of the leader, frugal 10%, quality_first 0;
identical scores are always contenders). Among the contenders,
the tie-break axes pick in order: the
lowest cost, then the lowest latency (or the best value of a project's axis). It recommends;
promoting stays a command. A number an arm does not record is "not recorded": never 0, never a
reason to drop it, and an axis some contender does not record cannot break the tie.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import math
import statistics
from dataclasses import dataclass
from typing import Any, Callable

from evaluation_harness import stats

#: The axes every goal has unless it ignores them: the measure, which way is better, and the
#: statistic a limit is read on (a speed limit is about the slow tail, so p95).
BUILTIN: dict[str, dict[str, Any]] = {
    "cost": {"measure": "cost_usd", "direction": "lower", "stat": "mean", "unit": "USD per item"},
    "speed": {"measure": "latency_ms", "direction": "lower", "stat": "p95", "unit": "ms"},
}
DEFAULT_TIE_BREAK = ("cost", "speed")
#: How a goal turns its axes into a recommendation: who counts as a contender beside the quality leader,
#: so that cost, speed or a project's axis may pick among them (limits always apply first).
STRATEGIES = {
    "balanced": "contenders: shown no worse than the leader by more than the margin, 5% of the leader unless the goal sets one (default)",
    "quality_first": "contenders: only the same quality; cost and speed break exact ties only",
    "frugal": "contenders: shown no worse than the leader by more than the margin, 10% of the leader unless the goal sets one; the cheaper wins",
}
DEFAULT_STRATEGY = "balanced"
#: A strategy is a default margin (owner, 2026-11-05): how much worse than the leader's quality an arm may be
#: and still be a contender, as a share of the leader's mean (so it means the same on a 0-1 rate and a 1-5
#: score), when the goal sets no `axes.quality.margin`. 2% admitted only the leader on every committed goal; the
#: before/after table is in research/internal/PLAN_0.8.0.md (A2).
STRATEGY_MARGINS = {"quality_first": 0.0, "balanced": 0.05, "frugal": 0.10}
DEFAULT_MARGIN = STRATEGY_MARGINS[DEFAULT_STRATEGY]
#: Shown beside cost: what a free local model still uses.
TOKENS = ("tokens_in", "tokens_out")


def axes_of(goal: dict, direction_of: Callable[[str], str | None] | None = None) -> list[dict]:
    """[{"name", "measure", "direction", "stat", "limit", "compare", "dataset", "role", "note", "unit", "builtin"}]:
    quality (the primary measure) first, then cost and speed, then the goal's own, in its order.
    `direction_of(measure)` names a measure's direction when the goal does not: the primary's too, so a goal that
    leaves `direction` out ranks its measure as every other reader does (`_runs.direction`)."""
    crit = goal.get("success_criteria") or {}
    prim = crit.get("primary") or {}
    declared = crit.get("axes") or {}
    q = declared.get("quality") or {}
    said = prim.get("direction")
    if said not in ("lower", "higher") and direction_of:
        said = direction_of(prim.get("measure", ""))
    out = [
        {
            "name": "quality",
            "measure": prim.get("measure", ""),
            "direction": "lower" if said == "lower" else "higher",
            "stat": "mean",
            "limit": q.get("limit"),
            "compare": q.get("compare"),
            "dataset": None,
            "margin": q.get("margin"),
            "reference": q.get("reference") or "leader",
            "role": "decides",
            "note": q.get("note", ""),
            "unit": "",
            "builtin": True,
        }
    ]
    for name, base in BUILTIN.items():
        own = declared.get(name) or {}
        out.append(
            {
                "name": name,
                "measure": own.get("measure") or base["measure"],
                "direction": own.get("direction") or base["direction"],
                "stat": own.get("stat") or base["stat"],
                "limit": own.get("limit"),
                "compare": own.get("compare"),
                "dataset": own.get("dataset"),
                "role": own.get("role") or "show",
                "note": own.get("note", ""),
                "unit": own.get("unit") or (base["unit"] if not own.get("measure") else ""),
                "builtin": True,
            }
        )
    for name, own in declared.items():
        if name in ("quality", *BUILTIN):
            continue
        measure = own.get("measure") or name
        out.append(
            {
                "name": name,
                "measure": measure,
                "direction": own.get("direction")
                or (direction_of(measure) if direction_of else None)
                or "higher",
                "stat": own.get("stat") or "mean",
                "limit": own.get("limit"),
                "compare": own.get("compare"),
                "dataset": own.get("dataset"),
                "role": own.get("role") or "show",
                "note": own.get("note", ""),
                "unit": own.get("unit", ""),
                "builtin": False,
            }
        )
    return out


def strategy_of(goal: dict) -> str:
    """The goal's strategy, or balanced."""
    return (goal.get("success_criteria") or {}).get("strategy") or DEFAULT_STRATEGY


def strategy_text(goal: dict) -> str:
    """What the goal's strategy asks of a contender, in the goal's own terms: the reference it is tested against and
    the margin, the goal's `axes.quality.margin` or the strategy's default share. STRATEGIES says it for a goal that
    sets neither; every surface that prints the line reads this one."""
    strategy = strategy_of(goal)
    if strategy == "quality_first":
        return STRATEGIES[strategy]
    quality = axes_of(goal)[0]
    baseline = quality["reference"] == "baseline"
    if quality["margin"] is not None:
        margin = f"{_num(float(quality['margin']))} (the goal's own)"
    else:
        share = f"{STRATEGY_MARGINS.get(strategy, DEFAULT_MARGIN):.0%}"
        margin = f"{share} of the {'baseline' if baseline else 'leader'} unless the goal sets one" + (
            " (default)" if strategy == DEFAULT_STRATEGY else ""
        )
    return (
        f"contenders: shown no worse than {'the promoted baseline' if baseline else 'the leader'} by more than the "
        f"margin, {margin}" + ("; the cheaper wins" if strategy == "frugal" else "")
    )


def compare_to_of(goal: dict) -> str:
    """What the goal reads each arm against first: `leader` (the default) or `baseline`."""
    return (goal.get("success_criteria") or {}).get("compare_to") or "leader"


def controls_of(goal: dict) -> set[str]:
    """The system ids the goal names as controls: arms meant to be worse, never suggested for retirement."""
    return {str(c) for c in (goal.get("success_criteria") or {}).get("controls") or []}


def is_control(goal: dict, arm: str) -> bool:
    """Whether an arm (`runs/<dataset>/<system>`, or a system id) is one of the goal's controls."""
    return arm.rsplit("/", 1)[-1] in controls_of(goal)


def tie_break_of(goal: dict) -> list[str]:
    """The goal's tie-break order, or cost then speed."""
    tb = (goal.get("success_criteria") or {}).get("tie_break")
    return list(tb) if tb else list(DEFAULT_TIE_BREAK)


def percentile(values: list[float], q: float) -> float:
    """The q-th percentile (0..100), linear between the closest ranks."""
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    pos = (len(xs) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def summarize(values: dict[str, float]) -> dict[str, float | int | None]:
    """{"mean", "p50", "p95", "n"} over an arm's per-item values; all None when there are none."""
    v = [float(x) for x in values.values() if isinstance(x, (int, float)) and not math.isnan(float(x))]
    if not v:
        return {"mean": None, "p50": None, "p95": None, "n": 0}
    return {"mean": statistics.fmean(v), "p50": percentile(v, 50), "p95": percentile(v, 95), "n": len(v)}


def tokens_per_item(scores: dict[str, dict]) -> dict[str, float]:
    """{item: tokens in + out}, for the items that report either."""
    tin = (scores.get("tokens_in") or {}).get("values") or {}
    tout = (scores.get("tokens_out") or {}).get("values") or {}
    return {i: float(tin.get(i, 0.0)) + float(tout.get(i, 0.0)) for i in sorted(set(tin) | set(tout))}


def builtin_axes() -> list[dict]:
    """Cost and speed as a goal with no `axes:` entry weighs them: for pages about an arm, not a goal."""
    return axes_of({})[1:]


def cell_of(axis: dict, scores: dict[str, dict]) -> dict:
    """One arm on one axis: {"mean", "p50", "p95", "n", "value" (the axis's statistic), "within"
    (its limit), "tokens" (cost only: tokens per item)}."""
    s = summarize((scores.get(axis["measure"]) or {}).get("values") or {})
    value = s["p95"] if axis["stat"] == "p95" else s["p50"] if axis["stat"] == "p50" else s["mean"]
    cell: dict[str, Any] = {**s, "value": value, "within": within(axis, value)}
    if axis["name"] == "cost":
        cell["tokens"] = summarize(tokens_per_item(scores))
    return cell


#: An axis limit that is no number but the goal's baseline arm (RFC-022): an arm is within it unless the paired
#: test finds it worse than the baseline on the axis's measure (`compare: mean`: unless its mean is worse, no test).
#: decide() applies it; within() cannot alone.
BASELINE_LIMIT = "baseline"
#: Which baseline a `limit: baseline` reads, in the words a decision says it in (RFC-042 B2): a round reads its own.
WHOSE_BASELINE = {"promoted": "the promoted baseline", "round": "the round's baseline"}


@dataclass(frozen=True)
class GuardRead:
    """What a guard on another dataset read for one arm (RFC-042 B4): the arm's scores on that dataset, None when it has no
    run there (`why` says what was looked for), the arm's id there and the runs read; the guard reader (model/guards)
    makes them."""

    scores: dict | None
    arm: str
    runs: tuple[str, ...] = ()
    why: str = ""
    added: frozenset[str] = frozenset()


def limited(goal: dict) -> bool:
    """Whether the goal puts a limit on any axis it weighs: where none does, no arm is ever out on one."""
    return any(a["limit"] is not None for a in axes_of(goal) if a["role"] != "ignore")


def within(axis: dict, value: float | None) -> bool | None:
    """True or False against the axis's limit; None when there is no limit or no value, or the limit is the
    baseline (decide() tests that one, pairwise)."""
    if axis.get("limit") is None or value is None or axis.get("limit") == BASELINE_LIMIT:
        return None
    return value <= float(axis["limit"]) if axis["direction"] == "lower" else value >= float(axis["limit"])


def _reduced(arm: dict, measure: str, how: str) -> dict:
    """The arm with `measure`'s per-item values made from its repeats by `how` (stats.reduce_repeats); an arm with
    one run per item keeps its values, reduced the same way (majority of one is the value)."""
    sc = (arm.get("scores") or {}).get(measure) or {}
    per_item = sc.get("repeats") or {i: [v] for i, v in (sc.get("values") or {}).items()}
    values = {i: stats.reduce_repeats(v, how) for i, v in per_item.items()}
    return {**arm, "scores": {**(arm.get("scores") or {}), measure: {**sc, "values": values}}}


def _rows_of(
    arms: dict[str, dict],
    axes: list[dict],
    scored: dict[tuple[str, str], dict],
    read: dict[tuple[str, str], GuardRead],
    rows: dict[str, dict],
    out: dict[str, list[str]],
    guards: dict[str, list[str]],
) -> None:
    """Each arm's row of axis cells, recording in `out` and `guards` every limit it breaks."""
    for arm in arms:
        row: dict[str, dict] = {}
        for ax in axes:
            cell = cell_of(ax, scored[(ax["name"], arm)])
            value = cell["value"]
            row[ax["name"]] = cell
            if ax.get("dataset"):
                got = read[(ax["name"], arm)]
                cell["guard"] = {"dataset": ax["dataset"], "arm": got.arm, "measured": got.scores is not None}
                if got.scores is None and ax["limit"] is not None:
                    reason = f"{ax['name']} not measured on the guard {ax['dataset']} ({got.why or 'no run there'})"
                    out.setdefault(arm, []).append(reason)
                    guards.setdefault(arm, []).append(reason)
                    continue
            if cell["within"] is False:
                which = f"{ax['stat']} " if ax["stat"] != "mean" else ""
                reason = (
                    f"{ax['name']} {which}{value_text(ax, value)} {'>' if ax['direction'] == 'lower' else '<'} "
                    f"limit {value_text(ax, float(ax['limit']))}"
                )
                out.setdefault(arm, []).append(reason)
                guards.setdefault(arm, []).append(reason)
        rows[arm] = row


def _vs_leader(
    axes: list[dict],
    eligible: list[str],
    quality: dict,
    arms: dict[str, dict],
    scored: dict[tuple[str, str], dict],
    leader: str,
    family: int,
    clusters: dict | None,
    one_machine: bool,
    rows: dict[str, dict],
    shared_of: dict,
) -> None:
    """Each axis against the leader, paired per item, written into the arms' rows as `vs_leader`."""
    for ax in axes:
        # Quality decides the contenders, so only the eligible arms are its family; every other axis is
        # shown for every arm.
        among = eligible if ax is quality else list(arms)
        series = {x: (scored[(ax["name"], x)].get(ax["measure"]) or {}).get("values") or {} for x in among}
        if not series.get(leader):
            continue
        cmp = stats.compare(
            series,
            leader,
            higher_is_better=ax["direction"] == "higher",
            # The leader is the best of `eligible` on quality and on no other axis (ADR-0036).
            family=stats.pairs_among(len(eligible)) if ax is quality else family,
            clusters=clusters,
            held_ci=True,
        )
        for r in cmp.get("rows") or []:
            if ax is quality:
                shared_of[r["arm"]] = (r["n"], r.get("clusters"))
            note = "" if ax["name"] != "speed" or one_machine else "different machines: not compared"
            rows[r["arm"]][ax["name"]]["vs_leader"] = {
                "delta": r.get("delta"),
                "p": r.get("p"),
                "verdict": note or r.get("verdict"),
                # The 95% interval (stats.cluster_ci) before Holm, kept as it was; the intervals chart draws `ci_held`.
                "ci": r.get("ci"),
                # The simultaneous interval at the family's Bonferroni level, alpha / family (stats.compare held_ci): one
                # that excludes 0 means Holm rejects, the converse is not promised. The verdict goes by the sign-flip p;
                # the interval inverts that test up to 30 units and is a CR1 t interval above, so near the level they can
                # disagree. None when no interval can be drawn at that level (too few units).
                "ci_held": r.get("ci_held"),
                # What the verdict was held to: the Holm family and this row's level, so the interval is not misread
                # against it (the interval is uncorrected).
                "family": cmp.get("family_size"),
                # What the family counts: every pair of the eligible arms on quality, the arms tested on any other axis.
                "family_of": "pairs" if ax is quality else "arms",
                "threshold": r.get("threshold"),
            }


def _descriptive_axes(axes: list[dict], added: set[str], goal: dict) -> tuple[list[dict], list[str]]:
    """The axes on a metric added after the runs were measured (RFC-042 E), made descriptive: no limit, no tie-break,
    and a quality measure that recommends no arm; and the lines that say so."""
    axes = list(axes)
    added_first: list[str] = []
    for k, a in enumerate(axes):
        if a["measure"] in added and (k == 0 or a["limit"] is not None or a["name"] in tie_break_of(goal)):
            axes[k] = {**a, "limit": None, "added": True}
            added_first.append(
                f"{a['name']} is an added metric ({a['measure']}, evh run add-metrics): shown, it decides nothing"
                + (" and recommends no arm." if k == 0 else ": no limit, no tie-break.")
            )
    return axes, added_first


def _baseline_limits(
    axes: list[dict],
    arms: dict[str, dict],
    baseline: str | None,
    baseline_kind: str,
    read: dict,
    scored: dict,
    clusters: dict | None,
    rows: dict[str, dict],
    out: dict[str, list[str]],
    guards: dict[str, list[str]],
) -> list[str]:
    """Each axis whose limit is the baseline (RFC-022), applied to every arm: an arm worse than the baseline on it is
    out, and a guard. The notes it gives, first among the decision's reasons: which baseline each limit read, or why
    none was."""
    why_first: list[str] = []
    whose = WHOSE_BASELINE[baseline_kind]
    for ax in axes:
        if ax.get("limit") != BASELINE_LIMIT:
            continue
        if not baseline or baseline not in arms:
            has_none = (
                "this group has none promoted" if baseline_kind == "promoted" else "this round has none"
            )
            why_first.append(f"{ax['name']}: its limit is the baseline, and {has_none}: no limit applied.")
            continue
        where = f" on {ax['dataset']}" if ax.get("dataset") else ""
        if ax.get("dataset") and read[(ax["name"], baseline)].scores is None:
            why_first.append(
                f"{ax['name']}: its limit is the baseline, and {arms[baseline]['label']} is not measured on the guard "
                f"{ax['dataset']}: no limit applied."
            )
            continue
        plain = ax.get("compare") == "mean"
        lower = ax["direction"] == "lower"
        why_first.append(
            f"{ax['name']}: no worse than {whose} {arms[baseline]['label']}{where} "
            f"({'mean' if plain else 'paired test'})."
        )
        series = {
            x: (scored[(ax["name"], x)].get(ax["measure"]) or {}).get("values") or {}
            for x in arms
            if not ax.get("dataset") or read[(ax["name"], x)].scores is not None
        }
        # A limit gates each arm on its own, as a number does (owner, 2026-10-31): p < ALPHA against the baseline,
        # not corrected across the arms. Holm stays where the decision claims one arm beats the others (the contenders).
        cmp = stats.compare(
            series,
            baseline,
            higher_is_better=ax["direction"] == "higher",
            threshold=stats.ALPHA,
            clusters=clusters,
        )
        for r in cmp.get("rows") or []:
            # `compare: mean` has no test: out when its mean is worse on the axis's direction, equal is within, as a
            # study's limit reads it (stats.fell_by).
            worse = (
                r.get("delta") is not None and stats.fell_by(r["delta"], lower) > 0
                if plain
                else r.get("verdict") == "significant: worse"
            )
            rows[r["arm"]][ax["name"]]["within"] = not worse
            rows[r["arm"]][ax["name"]]["vs_baseline"] = {
                "delta": r.get("delta"),
                "p": None if plain else r.get("p"),
            }
            if worse:
                label = arms[baseline]["label"]
                reason = (
                    f"{ax['name']} {'above' if lower else 'below'} the baseline {label} (mean "
                    f"{value_text(ax, r['mean'])} {'>' if lower else '<'} {value_text(ax, r['baseline_mean'])}, "
                    f"against {whose}{where})"
                    if plain
                    else f"{ax['name']} worse than the baseline {label} (paired test against {whose}{where}, p {r['p']:.3g})"
                )
                out.setdefault(r["arm"], []).append(reason)
                guards.setdefault(r["arm"], []).append(reason)
        rows[baseline][ax["name"]]["within"] = True
    return why_first


def _eligible(arms: dict[str, dict], rows: dict[str, dict], out: dict[str, list[str]]) -> list[str]:
    """The arms that can be recommended; an arm measured on fewer items is recorded in `out` first."""
    # An arm measured on fewer items than the group's most-measured arm is out: its mean is over
    # other items, so it could lead on a part of the set (a 0.95 on 4 items over a 0.8 on 20).
    most = max((rows[x]["quality"]["n"] for x in arms), default=0)
    for arm in arms:
        n = rows[arm]["quality"]["n"]
        if 0 < n < most:
            out.setdefault(arm, []).append(f"n {n} of {most} items")
    eligible = [
        x
        for x in arms
        if x not in out and not arms[x].get("flags") and rows[x]["quality"]["value"] is not None
    ]
    return eligible


def _opening_why(
    why: list[str],
    arms: dict[str, dict],
    out: dict[str, list[str]],
    clusters: dict | None,
    cluster_by: str | None,
) -> None:
    """The first lines of `why`: what the paired tests count as one, and each arm that is out."""
    if clusters is not None and cluster_by:
        why.insert(
            0,
            f"Tested by {cluster_by}: items that share a {cluster_by} count as one in every paired test "
            f"({len(set(clusters.values()))} values).",
        )
    for arm, reasons in out.items():
        why.append(f"{arms[arm]['label']} is out: {'; '.join(reasons)}.")


def _compared_to(goal: dict, arms: dict[str, dict], baseline: str | None, why: list[str]) -> str:
    """What each arm is read against first, "baseline" or "leader", saying in `why` when the goal's baseline is missing."""
    # What each arm is read against first (`compare_to`): the leader, or a baseline the group has (robotics-evals,
    # 2026-12-01: its questions are changes against something fixed). Without a baseline here it is the leader, said.
    compared_to = "baseline" if compare_to_of(goal) == "baseline" and baseline in arms else "leader"
    if compare_to_of(goal) == "baseline" and compared_to == "leader":
        why.append(
            "The goal compares to the baseline, but this group has none: each arm is read against the leader."
        )
    return compared_to


def _drop_untestable(
    eligible: list[str],
    rows: dict[str, dict],
    out: dict[str, list[str]],
    why: list[str],
    arms: dict[str, dict],
    shared_of: dict,
    clusters: dict | None,
    cluster_by: str | None,
) -> None:
    """Takes out of `eligible` the arms the test against the leader could not read, saying why."""
    for x in [
        x for x in eligible if (rows[x]["quality"].get("vs_leader") or {}).get("verdict") == "untestable"
    ]:
        # Untestable is two things: too few shared items, or (tested by a cluster) too few clusters among them; say which.
        shared_n, groups = shared_of.get(x, (0, None))
        if clusters is not None and groups is not None and shared_n >= 2:
            reason = (
                f"shares {shared_n} items with the leader, in {groups} {cluster_by} cluster{'s' if groups != 1 else ''}: "
                "the clustered test needs at least 2"
            )
        else:
            reason = "shares fewer than 2 items with the leader"
        out.setdefault(x, []).append(reason)
        why.append(f"{arms[x]['label']} is out: {reason}.")
        eligible.remove(x)


def _against_baseline(
    quality: dict,
    arms: dict[str, dict],
    rows: dict[str, dict],
    scored: dict[tuple[str, str], dict],
    baseline: str,
    clusters: dict | None,
    compared_to: str,
    why: list[str],
) -> None:
    """Every arm's quality against the baseline, written into the rows as `vs_baseline`."""
    # Every arm against the baseline on quality, paired per item, Holm across them: the goal's first reading, or
    # what the test of contenders against the baseline is drawn from (a chart shows the difference and interval
    # the decision used). The leader's test above stays, second; who contends and what is recommended are
    # decided as before: this reading decides nothing.
    among = [x for x in arms if rows[x]["quality"]["value"] is not None]
    series = {
        x: (scored[(quality["name"], x)].get(quality["measure"]) or {}).get("values") or {} for x in among
    }
    if series.get(baseline):
        cmp = stats.compare(
            series,
            baseline,
            higher_is_better=quality["direction"] == "higher",
            family=max(len(among) - 1, 1),
            clusters=clusters,
        )
        for r in cmp.get("rows") or []:
            rows[r["arm"]]["quality"]["vs_baseline"] = {
                "delta": r.get("delta"),
                "p": r.get("p"),
                "verdict": r.get("verdict"),
                "ci": r.get("ci"),
            }
    if compared_to == "baseline":
        why.insert(
            0,
            f"Each arm is read against the baseline {arms[baseline]['label']} first (the goal's compare_to), "
            "paired, Holm across the arms; against the leader second.",
        )


def _margin(
    quality: dict, strategy: str, top: float, eligible: list[str], rows: dict[str, dict]
) -> tuple[float, str, float]:
    """The margin a contender is held to, the words that say where it is from, and the strategy's share."""
    values = [rows[x]["quality"]["value"] for x in eligible]
    share = STRATEGY_MARGINS.get(strategy, DEFAULT_MARGIN)
    if quality.get("margin") is not None:
        margin, margin_from = float(quality["margin"]), " (the goal's margin)"
    elif top != 0:
        margin = abs(top) * share
        margin_from = f" ({share:.0%} of the leader, {strategy}'s default: set axes.quality.margin to choose)"
    else:
        # A perfect 0 on a lower-is-better measure: a share of 0 admits nothing, so the share is of the
        # spread between the best and the worst eligible arm.
        margin = (max(values) - min(values)) * share
        margin_from = f" ({share:.0%} of the group's range, the leader being 0)"
        if len(eligible) == 2:
            # With one other arm the range is the gap itself, so a share of it never admits it: say how.
            margin_from += "; with one other arm that admits nothing, so set axes.quality.margin"
    return margin, margin_from, share


def _reference(
    quality: dict,
    arms: dict[str, dict],
    rows: dict[str, dict],
    leader: str,
    baseline: str | None,
    tests_baseline: bool,
    strategy: str,
    share: float,
    margin: float,
    margin_from: str,
    why: list[str],
) -> tuple[str, float, str]:
    """The arm contenders are tested against, and the margin and its words, the baseline's where that arm is it."""
    # What contenders are tested against (A6, owner 2026-11-05: opt-in): the leader, or the promoted baseline.
    reference = leader
    if quality.get("reference") == "baseline":
        if tests_baseline and baseline:
            reference = baseline
            ref_top = rows[baseline]["quality"]["value"]
            if quality.get("margin") is None and ref_top:
                margin = abs(ref_top) * share
                margin_from = (
                    f" ({share:.0%} of the baseline, {strategy}'s default: set axes.quality.margin to choose)"
                )
            why.append(
                f"Contenders are tested against the promoted baseline {arms[baseline]['label']} "
                "(axes.quality.reference: baseline): no worse than what runs now."
            )
        else:
            why.append(
                "axes.quality.reference is baseline, but this group has no eligible promoted baseline other than the "
                "leader: contenders are tested against the leader."
            )
    return reference, margin, margin_from


def _noninferior_tests(
    quality: dict,
    arms: dict[str, dict],
    rows: dict[str, dict],
    eligible: list[str],
    leader: str,
    reference: str,
    lead_vals: dict,
    margin: float,
    clusters: dict | None,
) -> tuple[dict[str, dict], dict[str, float]]:
    """Each candidate's non-inferiority test, with Holm across them, and the p values of that family."""
    others = [x for x in eligible if x not in (leader, reference)]

    def test(x: str) -> dict:
        vals = (arms[x]["scores"].get(quality["measure"]) or {}).get("values") or {}
        # Which arm the margin is measured from, kept with the test: a chart drawing the margin from the leader
        # when the goal tests against the baseline drew a line no contender is held to (review, 2026-11-19).
        return stats.noninferior(vals, lead_vals, margin, quality["direction"] == "higher", clusters) | {
            "against": "baseline" if reference != leader else "leader"
        }

    # Their bootstrap-t's drawn at once in child processes first, the same p's (stats.prefetch); only when one of
    # them resamples (with clusters, units can be fewer than items: any test above EXACT_UP_TO items counts).
    def shared(x: str) -> int:
        return len(
            set((arms[x]["scores"].get(quality["measure"]) or {}).get("values") or {}) & set(lead_vals)
        )

    if any(
        (k := shared(x)) > stats.EXACT_UP_TO and (clusters is not None or k < stats.LARGE_SAMPLE)
        for x in others
    ):
        stats.prefetch(lambda: [test(x) for x in others])
    tests = {}
    for x in others:
        tests[x] = test(x)
        rows[x]["quality"]["noninferior"] = tests[x]
    # One family at one level: a p tested at half the level (the bootstrap-t) counts twice.
    ni_p = {
        x: min(1.0, t["p"] * stats.NONINF_LEVEL / t["level"]) for x, t in tests.items() if t["p"] is not None
    }
    held = stats.holm(ni_p, alpha=stats.NONINF_LEVEL) if ni_p else {}
    for x, t in tests.items():
        if x in held:
            t["holm_threshold"] = held[x][0] * t["level"] / stats.NONINF_LEVEL
            t["holm"] = bool(held[x][1])
    return tests, ni_p


def _detectable(
    quality: dict,
    arms: dict[str, dict],
    tests: dict[str, dict],
    lead_vals: dict,
    margin: float,
    clusters: dict | None,
    why: list[str],
) -> float | None:
    """The smallest margin this group could show a contender within, said in `why`; None where no spread gives one."""
    detectable = None
    # Can this group show a contender at all (A3)? The margin a truly equal arm would be shown within, 80% of the
    # time, with this many items (or clusters) and this many candidates, from the candidates' own paired spread.
    ses = [
        se
        for x in tests
        if (
            se := stats.paired_se(
                (arms[x]["scores"].get(quality["measure"]) or {}).get("values") or {}, lead_vals, clusters
            )
        )
    ]
    if ses and tests:
        # At the level the strictest of them is held to: a bootstrap-t's is half of Tango's.
        level = min(t["level"] for t in tests.values())
        detectable = stats.detectable_margin(statistics.median(ses), len(tests), level=level)
        unit = "clusters" if clusters is not None else "items"
        n_units = max((t.get("units") or 0) for t in tests.values())
        why.append(
            f"Detectable: with {len(tests)} candidate(s) on {n_units} {unit}, a contender can be shown (80% of the "
            f"time, if it is truly as good) only within a margin of about {_num(detectable)} or more; this goal's "
            f"is {_num(margin)}"
            + (": raise the margin, compare fewer arms, or add items." if detectable > margin else ".")
        )
    return detectable


def _noninferiority(
    quality: dict,
    arms: dict[str, dict],
    rows: dict[str, dict],
    eligible: list[str],
    leader: str,
    reference: str,
    margin: float,
    margin_from: str,
    clusters: dict | None,
    why: list[str],
) -> tuple[list[str], float | None, str]:
    """The contenders shown no worse than the reference, the detectable margin and the rule's words."""
    # A contender is SHOWN no worse than the leader by more than the margin: a one-sided non-inferiority test
    # (stats.noninferior), Holm across the candidates (owner, 2026-11-05): the tie-break then picks the cheapest
    # arm that passed, so the recommendation is wrong when ANY candidate passes wrongly. Each arm on its own let a
    # too-weak arm be recommended 17% of the time with 8 candidates, 40% with 20 (research/internal/PLAN_0.8.0.md,
    # A2). A bootstrap-t's p is tested at half the level, so it is doubled into the family's one level. "Not
    # significantly different" is not a contender either: it also
    # happens when there are too few items to see a difference (Lakens 2017), so the smaller the dataset the
    # more arms tied, and frugal then picked the cheapest. Identical per-item scores are contenders anyway.
    lead_vals = (arms[reference]["scores"].get(quality["measure"]) or {}).get("values") or {}
    tests, ni_p = _noninferior_tests(
        quality, arms, rows, eligible, leader, reference, lead_vals, margin, clusters
    )
    close = [
        x
        for x, t in tests.items()
        if t.get("holm")
        or (t["p"] is None and t["verdict"] == "non-inferior")
        or (rows[x]["quality"].get("vs_leader") or {}).get("verdict") == "identical"
    ]
    few = [x for x, t in tests.items() if t["verdict"] == "too few"]
    detectable = _detectable(quality, arms, tests, lead_vals, margin, clusters, why)
    against = "the leader" if reference == leader else f"the baseline {arms[reference]['label']}"
    rule = (
        f"shown no worse than {against} by more than {_num(margin)}{margin_from}: non-inferiority, one-sided "
        f"{stats.NONINF_LEVEL:g}" + (f", Holm across {len(ni_p)}" if ni_p else "; no other arm to test")
    )
    if few:
        why.append(
            f"Too few {'clusters' if clusters is not None else 'items'} to call a tie for {len(few)} arm(s): a "
            f"continuous measure needs {max(tests[x].get('floor', stats.NONINF_MIN_UNITS) for x in few)} "
            f"({'effective ' if clusters is not None else ''}units) before a non-inferiority test can be trusted."
        )
    return close, detectable, rule


def _contenders(
    arms: dict[str, dict],
    rows: dict[str, dict],
    leader: str,
    reference: str,
    close: list[str],
    why: list[str],
) -> list[str]:
    """The leader and the arms that contend with it, the reference among them unless shown worse."""
    # A goal that tests contenders against the baseline asks the deployment question: is anything no worse than what
    # runs now, and cheaper. Where the leader is shown significantly better than the baseline the answer is a change,
    # so the baseline is no contender to keep: the leader and the arms shown no worse than the baseline remain.
    if (
        reference != leader
        and (rows[reference]["quality"].get("vs_leader") or {}).get("verdict") == "significant: worse"
    ):
        why.append(
            f"The baseline {arms[reference]['label']} is shown significantly worse than the leader "
            f"{arms[leader]['label']}: it is not recommended to keep."
        )
        contenders = [leader, *[x for x in close if x != reference]]
    else:
        contenders = [
            leader,
            *([reference] if reference != leader else []),
            *[x for x in close if x != reference],
        ]
    return contenders


def _tie_break(
    goal: dict,
    axes: list[dict],
    arms: dict[str, dict],
    rows: dict[str, dict],
    contenders: list[str],
    no_calls: frozenset[str] | set[str],
    one_machine: bool,
    why: list[str],
) -> list[str]:
    """The contenders left after the goal's tie-break axes, in order."""
    pick = list(contenders)
    for name in tie_break_of(goal):
        if len(pick) == 1:
            break
        tb = next((a for a in axes if a["name"] == name), None)
        if tb is None or tb.get("added"):
            continue
        if name == "speed" and not one_machine:
            why.append("Speed was not used to break the tie: the arms ran on different machines.")
            continue
        # A recorded arm calls nothing: its zero cost and near-zero latency are not measurements of a system, so it is
        # left out of the comparison (it cannot win on it) and drops out of the pick when the axis decides.
        silent = [x for x in pick if x in no_calls] if name in BUILTIN else []
        compared = [x for x in pick if x not in silent]
        if silent:
            names = ", ".join(arms[x]["label"] for x in silent)
            why.append(
                f"{names} makes no calls (a recorded arm): its {name} is not a measurement of a system, so it "
                + ("is left out of this tie-break." if compared else "cannot break the tie.")
            )
        if not compared:
            continue
        missing = [x for x in compared if rows[x][name]["value"] is None]
        if missing:
            # A number nobody has is not a win for the arm that has one: an unpriced hosted call
            # must not lose on cost to a priced one.
            why.append(
                f"{name} is not recorded for {', '.join(arms[x]['label'] for x in missing)}: "
                "it cannot break the tie."
            )
            continue
        best = (min if tb["direction"] == "lower" else max)(rows[x][name]["value"] for x in compared)
        keep = [x for x in compared if rows[x][name]["value"] == best]
        if len(keep) < len(compared):
            why.append(
                f"By {name} ({tb['measure']}{' ' + tb['stat'] if tb['stat'] != 'mean' else ''}): "
                + ", ".join(
                    f"{arms[x]['label']} {value_text(tb, rows[x][name]['value'])}"
                    for x in sorted(compared, key=lambda x: rows[x][name]["value"])
                )
                + "."
            )
        pick = keep
    return pick


def decide(
    goal: dict,
    arms: dict[str, dict],
    direction_of: Callable[[str], str | None] | None = None,
    machines: dict[str, str] | None = None,
    baseline: str | None = None,
    clusters: dict | None = None,
    cluster_by: str | None = None,
    baseline_kind: str = "promoted",
    guard_reads: Callable[[dict, str], GuardRead] | None = None,
    added: frozenset[str] | set[str] = frozenset(),
    no_calls: frozenset[str] | set[str] = frozenset(),
) -> dict:
    """The goal's decision over one group of arms (one dataset, scored against one thing).

    arms: {arm: {"label", "flags": [str], "scores": {metric: {"values": {item: float}}}}}; a flagged
    arm (too few items, the wrong format, it wrote the reference) is shown but never recommended.
    machines: {arm: machine label}; with more than one, speed is never compared or tie-broken.
    baseline: the group's baseline arm, for an axis whose limit is `baseline` (RFC-022); baseline_kind says whose it is
    (`WHOSE_BASELINE`): the goal's promoted one, or the round's, which a round's evidence reads (RFC-042 B2).
    clusters: {item: cluster key} from the goal's `cluster:` field (cluster_by names it): every paired test
    then flips one sign per cluster (stats.clustered).
    guard_reads: (axis, arm) -> GuardRead, for an axis that names `dataset` (RFC-042 B4): the arm's scores on that
    dataset. An arm with none there is out of a limited axis, "not measured on the guard"; without it such an axis is not
    read (a view that holds one dataset's rows only).
    added: the metrics added to the arms' runs after they were measured (`evh run add-metrics`, RFC-042 E), beside those a guard
    read names (GuardRead.added). Descriptive, they decide nothing (RFC-042 E): an axis on one is shown with no limit and
    breaks no tie, and a quality measure that is one recommends no arm.

    no_calls: the arms that call nothing (a recorded arm, `provider: recorded`, RFC-023): production's own outputs, read
    back. Their zero cost and near-zero latency are not measurements of a system, so neither breaks a tie.

    Returns {"axes", "rows": {arm: {axis: {"value", "mean", "p50", "p95", "n", "within",
    "tokens"?, "vs_leader"?}}}, "out": {arm: [reason]}, "guards": {arm: [reason]} (`out`, but the axis limits only: what
    a promotion is refused for), "limit_notes" (which baseline each baseline limit read, or that none was read),
    "leader", "contenders", "recommended", "why"}."""
    axes = [
        a
        for a in axes_of(goal, direction_of)
        if a["role"] != "ignore" and (guard_reads is not None or not a.get("dataset"))
    ]
    # What each axis reads of each arm: the arm's own scores, or, for a guard on another dataset, its scores there.
    read = {(a["name"], x): guard_reads(a, x) for a in axes if a.get("dataset") and guard_reads for x in arms}
    added = set(added).union(*(g.added for g in read.values()))
    axes, added_first = _descriptive_axes(axes, added, goal)
    quality = axes[0]

    # How an arm's repeats make one score per item (A4): the mean, or majority / at_least_K for 0/1 scores. Applied to
    # the quality measure where the scores keep their repeats; an arm with one run per item is unchanged.
    how = ((goal.get("success_criteria") or {}).get("primary") or {}).get("reduce") or "mean"
    if how != "mean":
        arms = {x: _reduced(a, quality["measure"], how) for x, a in arms.items()}
    scored = {
        (a["name"], x): (read[(a["name"], x)].scores or {})
        if a.get("dataset")
        else (arms[x].get("scores") or {})
        for a in axes
        for x in arms
    }
    distinct_machines = {m for m in (machines or {}).values() if m}
    one_machine = len(distinct_machines) <= 1
    rows: dict[str, dict] = {}
    out: dict[str, list[str]] = {}
    # `out`, the axis limits only: a promotion is refused for these, never for n
    guards: dict[str, list[str]] = {}
    _rows_of(arms, axes, scored, read, rows, out, guards)
    why_first = _baseline_limits(
        axes, arms, baseline, baseline_kind, read, scored, clusters, rows, out, guards
    )
    eligible = _eligible(arms, rows, out)
    why: list[str] = added_first + why_first
    _opening_why(why, arms, out, clusters, cluster_by)
    compared_to = _compared_to(goal, arms, baseline, why)
    if not eligible:
        why.append(_none_eligible(arms, rows, out))
        return {
            "axes": axes,
            "rows": rows,
            "out": out,
            "guards": guards,
            "limit_notes": why_first,
            "eligible": [],
            "leader": None,
            "contenders": [],
            "recommended": None,
            "cluster": cluster_by if clusters is not None else None,
            "compared_to": compared_to,
            "reference": "leader",
            "why": why,
        }
    better_high = quality["direction"] == "higher"
    # Equal quality: the first by label leads, so the order the arms come in never decides; the
    # strategy then makes identical arms contenders and the tie-break picks among them.
    leader = max(
        sorted(eligible, key=lambda x: arms[x]["label"]),
        key=lambda x: rows[x]["quality"]["value"] * (1 if better_high else -1),
    )
    # Every axis against the leader, paired per item; on quality Holm over every pair of eligible arms (ADR-0036).
    family = max(len(eligible) - 1, 1)
    shared_of: dict = {}  # arm -> (items it shares with the leader, the clusters they make) on the quality axis
    _vs_leader(
        axes,
        eligible,
        quality,
        arms,
        scored,
        leader,
        family,
        clusters,
        one_machine,
        rows,
        shared_of,
    )
    _drop_untestable(eligible, rows, out, why, arms, shared_of, clusters, cluster_by)
    # Whether contenders are tested against the promoted baseline (`axes.quality.reference: baseline`): it needs one
    # that is eligible and is not the leader, else they are tested against the leader, said below.
    tests_baseline = bool(
        quality.get("reference") == "baseline" and baseline and baseline in eligible and baseline != leader
    )
    if (compared_to == "baseline" or tests_baseline) and baseline is not None:
        _against_baseline(quality, arms, rows, scored, baseline, clusters, compared_to, why)
    # WHO IS A CONTENDER is the strategy's call (STRATEGIES); the tie-break then picks.
    strategy = strategy_of(goal)
    top = rows[leader]["quality"]["value"]
    margin, margin_from, share = _margin(quality, strategy, top, eligible, rows)
    detectable = None
    reference, margin, margin_from = _reference(
        quality, arms, rows, leader, baseline, tests_baseline, strategy, share, margin, margin_from, why
    )
    if strategy != "quality_first":
        close, detectable, rule = _noninferiority(
            quality, arms, rows, eligible, leader, reference, margin, margin_from, clusters, why
        )
    else:
        close = [
            x
            for x in eligible
            if x != leader
            and (
                rows[x]["quality"]["value"] == top
                or (rows[x]["quality"].get("vs_leader") or {}).get("verdict") == "identical"
            )
        ]
        rule = "the same quality"
    contenders = _contenders(arms, rows, leader, reference, close, why)
    why.append(
        f"Strategy {strategy}. Quality leader: {arms[leader]['label']} ({quality['measure']} {_num(top)}). "
        f"Contenders beside it ({rule}): "
        + (", ".join(arms[x]["label"] for x in close) if close else "none")
        + "."
    )
    pick = _tie_break(goal, axes, arms, rows, contenders, no_calls, one_machine, why)
    recommended = pick[0] if len(pick) == 1 and not quality.get("added") else None
    if recommended:
        why.append(f"Recommended: {arms[recommended]['label']}.")
    elif not quality.get("added"):
        why.append("Still undecided after the tie-break: " + ", ".join(arms[x]["label"] for x in pick) + ".")
    return {
        "axes": axes,
        "rows": rows,
        "out": out,
        "guards": guards,
        "limit_notes": why_first,
        "eligible": eligible,
        "leader": leader,
        "contenders": contenders,
        "recommended": recommended,
        "cluster": cluster_by if clusters is not None else None,
        "compared_to": compared_to,
        # What contenders were tested against: the promoted baseline (`axes.quality.reference`) or the leader. The one
        # source a chart reads, with `vs_baseline`, to draw the test the decision made.
        "reference": "baseline" if reference != leader else "leader",
        "detectable": detectable,
        "undecided": [] if recommended else pick,
        "why": why,
    }


def _none_eligible(arms: dict, rows: dict, out: dict) -> str:
    """Why no arm can be recommended, counted by reason: "every arm is flagged: n 31 < min_items 32
    (5 arms)", not a list of everything that could have happened."""
    flagged: dict[str, int] = {}
    unscored = 0
    for a in arms:
        if a in out:
            continue
        for f in arms[a].get("flags") or []:
            flagged[f] = flagged.get(f, 0) + 1
        if not arms[a].get("flags") and rows[a]["quality"]["value"] is None:
            unscored += 1
    parts = [f"{len(out)} over a limit (above)"] if out else []
    parts += [
        f"{f} ({n} arm{'s' if n > 1 else ''})" for f, n in sorted(flagged.items(), key=lambda kv: -kv[1])
    ]
    if unscored:
        parts.append(f"no quality score ({unscored} arm{'s' if unscored > 1 else ''})")
    return "No arm is eligible: " + "; ".join(parts) + "."


def value_text(axis: dict, v: float | None) -> str:
    """One value on an axis, in its unit: dollars for cost, milliseconds for latency."""
    if v is None:
        return "not recorded"
    if axis["name"] == "cost" and axis["measure"] == "cost_usd":
        return fmt_usd(v)
    if axis["name"] == "speed" and axis["measure"] == "latency_ms":
        return f"{fmt_ms(v)} ms"
    return _num(v) + (f" {axis['unit']}" if axis.get("unit") else "")


def cell_text(axis: dict, cell: dict) -> str:
    """One arm's value on one axis, in words for a table: cost as USD and tokens per item, speed as
    p50 and p95, a project axis as its statistic. "not recorded" when the arm has no number."""
    if axis["name"] == "cost" and axis["measure"] == "cost_usd":
        tok = (cell.get("tokens") or {}).get("mean")
        usd = fmt_usd(cell["mean"]) if cell.get("mean") is not None else ""
        both = " · ".join(x for x in (usd, f"{tok:,.0f} tok" if tok is not None else "") if x)
        return both or "not recorded"
    if cell.get("n", 0) == 0:
        return "not recorded"
    if axis["name"] == "speed" and axis["measure"] == "latency_ms":
        return f"p50 {fmt_ms(cell['p50'])} · p95 {fmt_ms(cell['p95'])} ms"
    stat = "" if axis["stat"] == "mean" else f"{axis['stat']} "
    return f"{stat}{_num(cell['value'])}" + (f" {axis['unit']}" if axis.get("unit") else "")


def axis_title(axis: dict) -> str:
    """The axis as a column head: its name, the measure when it is not the default, the limit."""
    base = BUILTIN.get(axis["name"], {})
    head = axis["name"] + (
        f" ({axis['measure']})" if axis["measure"] != base.get("measure", axis["name"]) else ""
    )
    if axis["name"] in BUILTIN and axis["measure"] == base["measure"]:
        head += " per item"  # the cost of one item, not of the run
    if axis.get("dataset"):
        head += f" on {axis['dataset']}"
    if axis.get("limit") == BASELINE_LIMIT:
        head += (
            f" · no worse than the baseline ({'mean' if axis.get('compare') == 'mean' else 'paired test'})"
        )
    elif axis.get("limit") is not None:
        op = "≤" if axis["direction"] == "lower" else "≥"
        head += f" · limit {op} {_num(float(axis['limit']))}"
    return head


def fmt_usd(v: float) -> str:
    """A cost in dollars, the one format everywhere: "$0" for none, two significant digits under a cent ("$0.000018"),
    four places up to a dollar ("$0.0027", "$0.1992"), two above."""
    if v == 0:
        return "$0"
    if abs(v) >= 1:
        return f"${v:,.2f}"
    return f"${v:.{max(4, 1 - math.floor(math.log10(abs(v))))}f}"


def with_coverage(text: str, coverage: dict | None) -> str:
    """A run's total cost as shown, said to be of only some items when the run recorded `cost_coverage` (RFC-041 F3):
    the one wording of it, for every view that shows a run's cost."""
    if not coverage:
        return text
    return f"{text} (on {coverage['items_with_cost']} of {coverage['items']} items)"


def fmt_ms(v: float) -> str:
    """Milliseconds, the one precision everywhere: three significant digits ("0.00350", "1.23", "12.5"), whole from 100 up
    with separators ("1,988"); never scientific (a keyword match takes 0.004 ms)."""
    if v == 0:
        return "0"
    if abs(v) >= 100:
        return f"{v:,.0f}"
    return f"{v:.{max(0, 2 - math.floor(math.log10(abs(v))))}f}"


def _num(v: float | None) -> str:
    if v is None:
        return "—"
    if abs(v) >= 100:
        return f"{v:,.0f}"
    if abs(v) >= 1:
        return f"{v:.2f}"
    return f"{v:.4g}"
