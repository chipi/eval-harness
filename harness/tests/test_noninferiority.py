#!/usr/bin/env python3
"""The non-inferiority tests behind contenders (`stats.noninferior`, PLAN_0.8.0 A2).

    python tests/test_noninferiority.py

Tango's score test agrees with the simulation's copy (research/internal/stats-0.8.0/tango_binary.py) and
is used for 0/1 scores; a continuous measure below 100 items, or 100 clusters, is "too few", never a guess;
identical arms are tested like any (60 identical items cannot show a 0.02 margin, 600 can). Simulated at a true difference exactly at -margin, the bootstrap-t at half
the level keeps its error at or below the one-sided 2.5% it stands for, with one item per unit and with
clusters of 3 (B reduced to 499 here to keep the test near 30 s; the p granularity, 1/500, is under the
level).
"""

import math
import random
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation_harness import stats
from evaluation_harness._check import check, summary


def tango_z_sim(x12, x21, n, d0):  # the simulation's formula, copied to compare against
    a = 2 * n
    b = -x12 - x21 + (2 * n - x12 + x21) * d0
    c = -x21 * d0 * (1 - d0)
    q21 = (math.sqrt(max(b * b - 4 * a * c, 0.0)) - b) / (2 * a)
    return (x12 - x21 - n * d0) / math.sqrt(n * (2 * q21 + d0 * (1 - d0)))


ok = all(
    abs(stats.tango_p(x12, x21, n, m) - 0.5 * math.erfc(tango_z_sim(x12, x21, n, -m) / math.sqrt(2))) < 1e-12
    for x12, x21, n, m in [(3, 5, 40, 0.1), (0, 2, 24, 0.05), (10, 4, 200, 0.02), (0, 0, 30, 0.1)]
)
check("tango_p is the simulations' Tango score test", ok)

a = {f"i{k}": float(k % 2) for k in range(60)}
same = stats.noninferior(a, dict(a), 0.02)
check(
    "0/1 scores use Tango at any size; 60 identical items cannot show a gap under 0.02 (decide counts "
    "identical arms as contenders on their own)",
    same["method"] == "tango" and same["verdict"] == "not shown" and 0.1 < same["p"] < 0.2,
    same,
)
big = {f"i{k}": float(k % 2) for k in range(600)}
check(
    "600 identical 0/1 items do show it",
    stats.noninferior(big, dict(big), 0.02)["verdict"] == "non-inferior",
    stats.noninferior(big, dict(big), 0.02),
)
cont = {f"i{k}": 0.5 + k / 1000 for k in range(60)}
few = stats.noninferior(cont, {i: v - 0.001 for i, v in cont.items()}, 0.02)
check(
    "a continuous measure on 60 items is 'too few', with no p",
    few["verdict"] == "too few" and few["p"] is None,
    few,
)
clus = stats.noninferior(a, dict(a), 0.02, clusters={i: i[:2] for i in a})
check(
    "with clusters, 0/1 scores are tested as clustered sums: 'too few' below 100 clusters",
    clus["verdict"] == "too few",
    clus,
)
worse = {i: v - 0.2 for i, v in {f"i{k}": 0.5 + (k % 7) / 10 for k in range(150)}.items()}
ref = {f"i{k}": 0.5 + (k % 7) / 10 for k in range(150)}
far = stats.noninferior(worse, ref, 0.02)
check("an arm 0.2 worse is not shown non-inferior at a 0.02 margin", far["verdict"] == "not shown", far)
one = stats.noninferior(big, dict(big), 0.02, clusters={i: i for i in big})
check(
    "clusters of one item each are the item-level test exactly: Tango, as without clusters",
    one["method"] == "tango" and one == stats.noninferior(big, dict(big), 0.02),
    one,
)
ref150 = {f"u{k}": 0.5 + (k % 9) / 20 for k in range(300)}
arm150 = {i: v - 0.001 for i, v in ref150.items()}
uneven = {
    i: ("big" if k < 120 else i) for k, i in enumerate(ref150)
}  # 1 cluster of 120 + 180 of 1: ~2.2 effective
eq = {i: f"c{k // 3}" for k, i in enumerate(ref150)}  # 100 clusters of 3
u = stats.noninferior(arm150, ref150, 0.02, clusters=uneven)
q = stats.noninferior(arm150, ref150, 0.02, clusters=eq)
check(
    "clusters of unequal size need 250 effective clusters; 100 equal ones are enough",
    u["verdict"] == "too few"
    and u["floor"] == stats.NONINF_MIN_UNEQUAL
    and q["floor"] == stats.NONINF_MIN_UNITS
    and q["verdict"] != "too few",
    (u, q),
)

# One family at one level: a 0/1 candidate (Tango at 0.025) and a continuous one (bootstrap-t at 0.0125) are judged
# together, the bootstrap-t's p doubled, not both at the first one's level.
from evaluation_harness import axes  # noqa: E402

ids = [f"m{k:03d}" for k in range(150)]
lead_v = {i: float(k % 5 != 0) for k, i in enumerate(ids)}
bin_v = dict(lead_v)
cont_v = {i: v - 0.01 + (0.004 if k % 2 else -0.004) for k, (i, v) in enumerate(lead_v.items())}


def scored(label, vals):
    return {"label": label, "flags": [], "scores": {"q": {"values": vals}}}


goal = {
    "success_criteria": {
        "primary": {"measure": "q", "direction": "higher"},
        "axes": {"quality": {"margin": 0.1}},
    }
}
d = axes.decide(goal, {"L": scored("A", lead_v), "B": scored("B", bin_v), "C": scored("C", cont_v)})
tb, tc = d["rows"]["B"]["quality"]["noninferior"], d["rows"]["C"]["quality"]["noninferior"]
check(
    "a mixed group: each test keeps its own level, and Holm's threshold is reported in it",
    tb["method"] == "tango"
    and tc["method"] == "bootstrap-t"
    and tc["level"] == stats.NONINF_LEVEL / 2
    and tc["holm_threshold"] <= stats.NONINF_LEVEL / 2 + 1e-12
    and tb["holm_threshold"] <= stats.NONINF_LEVEL + 1e-12,
    (tb, tc),
)

MARGIN, SD = 0.02, 0.05


def type_one(units: int, per: int, sims: int, rng: random.Random) -> float:
    """Share of rejections at a true difference of exactly -MARGIN (each a type I error)."""
    rej = 0
    for _ in range(sims):
        totals, sizes = [], []
        for _u in range(units):
            shift = rng.gauss(0, SD) if per > 1 else 0.0
            vals = [-MARGIN + shift + rng.gauss(0, SD) for _ in range(per)]
            totals.append(math.fsum(vals))
            sizes.append(per)
        p = stats.bootstrap_t_p(totals, sizes, MARGIN, draws=499)
        rej += p is not None and p <= stats.NONINF_LEVEL / 2
    return rej / sims


rng = random.Random(20261105)
e1 = type_one(100, 1, 300, rng)
check(f"bootstrap-t at the margin, 100 items: error {e1:.3f} <= 0.025 (+ Monte Carlo 0.009)", e1 <= 0.034)
e3 = type_one(100, 3, 300, rng)
check(
    f"bootstrap-t at the margin, 100 clusters of 3: error {e3:.3f} <= 0.025 (+ Monte Carlo 0.009)",
    e3 <= 0.034,
)
# A3: the margin a truly equal arm can be shown within, 80% of the time: (z_(1-0.025/k) + z_0.8) * se.
z = __import__("statistics").NormalDist()
check(
    "detectable_margin: one candidate is (1.96 + 0.84) se; more candidates need more",
    abs(stats.detectable_margin(0.01, 1) - (z.inv_cdf(0.975) + z.inv_cdf(0.8)) * 0.01) < 1e-12
    and stats.detectable_margin(0.01, 29)
    > stats.detectable_margin(0.01, 3)
    > stats.detectable_margin(0.01, 1),
)
# A bootstrap-t is held to half the level (0.0125), and Holm's first step divides that: a margin worked out at 0.025 was
# shown 71% of the time, not 80%. A group with one is told the margin its strictest test can show.
ses = [se for v in (bin_v, cont_v) if (se := stats.paired_se(v, lead_v))]
check(
    "the detectable margin is worked out at the level the group's tests are held to",
    d["detectable"] is not None
    and abs(
        d["detectable"] - stats.detectable_margin(statistics.median(ses), 2, level=stats.NONINF_LEVEL / 2)
    )
    < 1e-9,
    (d["detectable"], ses),
)
check(
    "decide says what margin this group can detect, beside the goal's",
    d["detectable"] is not None
    and any(w.startswith("Detectable: with 2 candidate(s) on 150 items") for w in d["why"]),
    d["why"],
)

# A6: `axes.quality.reference: baseline` tests contenders against the promoted baseline, "no worse than what runs
# now". A leader at 0.95, the baseline at 0.80, a cheap arm at 0.80: far from the leader, the same as the baseline.
ids6 = [f"r{k:03d}" for k in range(400)]
top6 = {i: float(k % 20 != 0) for k, i in enumerate(ids6)}  # 0.95
base6 = {i: float(k % 5 != 0) for k, i in enumerate(ids6)}  # 0.80
cheap6 = {
    i: (1.0 - v if k in (3, 7, 10, 15) else v) for k, (i, v) in enumerate(base6.items())
}  # 0.80, 4 items differ


def arm6(label, vals, cost):
    return {
        "label": label,
        "flags": [],
        "scores": {"q": {"values": vals}, "cost_usd": {"values": dict.fromkeys(vals, cost)}},
    }


arms6 = {
    "top": arm6("Top", top6, 0.01),
    "base": arm6("Base", base6, 0.005),
    "cheap": arm6("Cheap", cheap6, 0.0),
}
by_leader = axes.decide(
    {"success_criteria": {"primary": {"measure": "q", "direction": "higher"}}}, arms6, baseline="base"
)
alone = " ".join(
    axes.decide(
        {"success_criteria": {"primary": {"measure": "q", "direction": "higher"}}}, {"top": arms6["top"]}
    )["why"]
)
check(
    "one arm: the contender rule says there is no other arm to test, never 'Holm across 0'",
    "no other arm to test" in alone and "Holm across 0" not in alone,
    alone,
)
by_base = axes.decide(
    {
        "success_criteria": {
            "primary": {"measure": "q", "direction": "higher"},
            "axes": {"quality": {"reference": "baseline"}},
        }
    },
    arms6,
    baseline="base",
)
check(
    "reference: leader (default): the cheap arm, 0.15 behind the leader, is no contender",
    "cheap" not in by_leader["contenders"] and by_leader["recommended"] == "top",
    by_leader["why"],
)
check(
    "reference: baseline: the cheap arm is no worse than the baseline, a contender, and wins on cost; the reasons say so",
    "cheap" in by_base["contenders"]
    and by_base["recommended"] == "cheap"
    and any("tested against the promoted baseline Base" in w for w in by_base["why"]),
    by_base["why"],
)
# The paired reading of every arm against the baseline is kept for the charts and pages when contenders are tested
# against it, and decides nothing: who contends, who is recommended and every reason are what decide() said before it
# was kept (snapshot of 04afdef91), and `compared_to` stays the goal's own compare_to.
check(
    "reference: baseline: the decision is what it was before the paired reading against the baseline was kept",
    by_base["contenders"] == ["top", "cheap"]
    and by_base["recommended"] == "cheap"
    and by_base["compared_to"] == "leader"
    and by_base["why"]
    == [
        "Contenders are tested against the promoted baseline Base (axes.quality.reference: baseline): no worse than what runs now.",
        "Detectable: with 1 candidate(s) on 400 items, a contender can be shown (80% of the time, if it is truly as good) only within a margin of about 0.01403 or more; this goal's is 0.04.",
        "The baseline Base is shown significantly worse than the leader Top: it is not recommended to keep.",
        "Strategy balanced. Quality leader: Top (q 0.95). Contenders beside it (shown no worse than the baseline Base by more than 0.04 (5% of the baseline, balanced's default: set axes.quality.margin to choose): non-inferiority, one-sided 0.025, Holm across 1): Cheap.",
        "By cost (cost_usd): Cheap $0, Top $0.0100.",
        "Recommended: Cheap.",
    ],
    by_base["why"],
)
vb = {a: by_base["rows"][a]["quality"].get("vs_baseline") for a in arms6}
check(
    "reference: baseline: every other arm has its paired difference from the baseline, with an interval; the decision says it tested against it",
    by_base["reference"] == "baseline"
    and vb["base"] is None
    and abs(vb["top"]["delta"] - 0.15) < 1e-9
    and vb["top"]["ci"] is not None
    and vb["top"]["verdict"] == "significant: better"
    and abs(vb["cheap"]["delta"]) < 0.01
    and by_leader["reference"] == "leader"
    and all(by_leader["rows"][a]["quality"].get("vs_baseline") is None for a in arms6),
    (vb, by_base["reference"]),
)
no_base = axes.decide(
    {
        "success_criteria": {
            "primary": {"measure": "q", "direction": "higher"},
            "axes": {"quality": {"reference": "baseline"}},
        }
    },
    arms6,
)
check(
    "reference: baseline with none promoted: the leader is used, and said",
    "cheap" not in no_base["contenders"]
    and any("no eligible promoted baseline" in w for w in no_base["why"]),
    no_base["why"],
)

# A goal that tests contenders against the baseline does not keep the baseline when the leader is shown significantly
# better than it (GitHub #50): here the baseline is the cheapest arm, so the cost tie-break would have kept it.
BASE_GOAL = {
    "success_criteria": {
        "primary": {"measure": "q", "direction": "higher"},
        "axes": {"quality": {"reference": "baseline"}},
    }
}
free_base = arm6("Base", base6, 0.0)
superseded = axes.decide(BASE_GOAL, {"top": arms6["top"], "base": free_base}, baseline="base")
check(
    "reference: baseline: a leader shown significantly better than the baseline is recommended, not the baseline",
    superseded["recommended"] == "top"
    and "base" not in superseded["contenders"]
    and any("significantly worse than the leader Top" in w for w in superseded["why"]),
    superseded["why"],
)
with_cheap = axes.decide(
    BASE_GOAL, {**arms6, "base": free_base, "cheap": arm6("Cheap", cheap6, 0.002)}, baseline="base"
)
check(
    "reference: baseline: an arm shown no worse than the baseline still wins on cost; the baseline is not kept",
    with_cheap["recommended"] == "cheap" and "base" not in with_cheap["contenders"],
    with_cheap["why"],
)
kept = axes.decide(
    BASE_GOAL, {**arms6, "top": arm6("Top", base6, 0.01), "base": arm6("Base", base6, 0.0)}, baseline="base"
)
check(
    "reference: baseline: a baseline the leader is not shown better than stays a contender (no worse than what runs now)",
    "base" in kept["contenders"] and not any("significantly worse than the leader" in w for w in kept["why"]),
    kept["why"],
)


# An arm that makes no calls (provider recorded) never enters the cost or speed tie-break (GitHub #50): its zero cost
# and near-zero latency are not measurements of a system.
def timed(label, cost, latency):
    a = arm6(label, base6, cost)
    return {**a, "scores": {**a["scores"], "latency_ms": {"values": dict.fromkeys(base6, latency)}}}


twins = {"live": timed("Live", 0.01, 900.0), "ledger": timed("Ledger", 0.0, 0.02)}
PLAIN = {"success_criteria": {"primary": {"measure": "q", "direction": "higher"}}}
check(
    "no_calls empty: the free arm wins the cost tie-break, as for any arm",
    axes.decide(PLAIN, twins)["recommended"] == "ledger",
)
mixed = {**twins, "live2": timed("Live2", 0.02, 800.0)}
left_out = axes.decide(PLAIN, mixed, no_calls={"ledger"})
check(
    "no_calls: the recorded arm is left out of the tie-break; the calling arms are compared among themselves",
    left_out["recommended"] == "live"
    and any(
        "Ledger makes no calls (a recorded arm)" in w and "left out of this tie-break" in w
        for w in left_out["why"]
    )
    and not any("Ledger $0" in w for w in left_out["why"]),
    left_out["why"],
)
only = axes.decide(
    PLAIN,
    {"ledger": timed("Ledger", 0.0, 0.02), "ledger2": timed("Ledger2", 0.0, 0.03)},
    no_calls={"ledger", "ledger2"},
)
check(
    "no_calls: only recorded arms in the pick: the axis is skipped, the tie stays",
    only["recommended"] is None
    and not any(w.startswith(("By cost", "By speed")) for w in only["why"])
    and any("cannot break the tie" in w and "makes no calls" in w for w in only["why"])
    and any(w.startswith("Still undecided after the tie-break: ") for w in only["why"]),
    only["why"],
)
sys.exit(summary())
