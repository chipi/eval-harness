#!/usr/bin/env python3
"""The paired tests at 10,000 items and more (PLAN_0.8.0 S2, ADR-0028): the normal limit, not resampling.

    python tests/test_large_sample.py

tools/large_sample_check.py measured, over seven kinds of data, the normal approximation against the harness's
resampled p: at 10,000 units it agrees within the resampling's own Monte Carlo error, at 1,000 to 5,000 it does not
for heavy-tailed or sparse data. So from LARGE_SAMPLE units the sign-flip p is erfc(|z| / sqrt 2), z = sum d /
sqrt(sum d^2), and the bootstrap-t p is 1 - Phi(T) with the same cluster-robust se; below it nothing changes.
"""

import hashlib
import math
import random
import sys
import time
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from evaluation_harness import stats  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

N = stats.LARGE_SAMPLE
rng = random.Random(7)
d = [rng.gauss(0.004, 0.2) for _ in range(N)]
s, q = math.fsum(d), math.fsum(x * x for x in d)
t0 = time.time()
p = stats.sign_flip_p(d)
fast = time.time() - t0
check(
    f"sign-flip at {N} items: the normal limit, in well under a second",
    p == math.erfc(abs(s) / math.sqrt(q) / math.sqrt(2)) and fast < 0.5,
    (p, fast),
)
below = d[: N - 1]
t0 = time.time()
p_below = stats.sign_flip_p(below, permutations=2000)
s2, q2 = math.fsum(below), math.fsum(x * x for x in below)
check(
    f"below {N} items: resampled as before (a count over the permutations, not the formula)",
    p_below != math.erfc(abs(s2) / math.sqrt(q2) / math.sqrt(2)) and round(p_below * 2001) == p_below * 2001,
    p_below,
)
m, se = stats._mean_se(d, [1] * N)
t0 = time.time()
pb = stats.bootstrap_t_p(d, [1] * N, 0.01)
fast = time.time() - t0
check(
    f"bootstrap-t at {N} units: 1 - Phi(T), in well under a second",
    pb == 0.5 * math.erfc(((m + 0.01) / se) / math.sqrt(2)) and fast < 0.5,
    (pb, fast),
)
clustered = [sum(d[i : i + 3]) for i in range(0, 3 * (N // 3), 3)]
pc = stats.bootstrap_t_p(clustered, [3] * len(clustered), 0.01, draws=400)
mc, sec = stats._mean_se(clustered, [3] * len(clustered))
check(
    f"clusters are the units: {len(clustered)} clusters of 3 are below {N}, so they are resampled",
    len(clustered) < N
    and pc == stats._bootstrap_draw(clustered, [3] * len(clustered), 0.01, 400)
    and pc != 0.5 * math.erfc(((mc + 0.01) / sec) / math.sqrt(2)),
    pc,
)
pairs = [rng.gauss(0.01, 0.3) + rng.gauss(0.01, 0.3) for _ in range(N)]
mp, sep = stats._mean_se(pairs, [2] * N)
check(
    f"{N} clusters of 2: the limit, with the cluster-robust se",
    stats.bootstrap_t_p(pairs, [2] * N, 0.01) == 0.5 * math.erfc(((mp + 0.01) / sep) / math.sqrt(2)),
)
under = d[: N - 1]
pu = stats.bootstrap_t_p(under, [1] * (N - 1), 0.01, draws=300)
mu, seu = stats._mean_se(under, [1] * (N - 1))
check(
    f"bootstrap-t at {N - 1} units: resampled as before",
    pu == stats._bootstrap_draw(under, [1] * (N - 1), 0.01, 300)
    and pu != 0.5 * math.erfc(((mu + 0.01) / seu) / math.sqrt(2)),
    pu,
)
check(
    "p_method names the three ways at their edges",
    [stats.p_method(n) for n in (stats.EXACT_UP_TO, stats.EXACT_UP_TO + 1, N - 1, N)]
    == ["exact", "sampled", "sampled", "normal limit"],
)


def by_definition(totals: list, sizes: list, margin: float, draws: int) -> float:
    """The bootstrap-t's p as its specification says it, one `randrange` a pick and `_mean_se` a resample."""
    g = len(totals)
    m0, se0 = stats._mean_se(totals, sizes)
    seed = hashlib.sha256(stats._bootstrap_data(totals, sizes, margin).encode()).hexdigest()[:16]
    r0, kept, beyond = random.Random(int(seed, 16)), 0, 0
    for _ in range(draws):
        pick = [r0.randrange(g) for _ in range(g)]
        ms, ses = stats._mean_se([totals[i] for i in pick], [sizes[i] for i in pick])
        if ses:
            kept += 1
            beyond += (ms - m0) / ses >= (m0 + margin) / se0
    return (1 + beyond) / (kept + 1)


for what, totals, sizes in (
    ("items", [rng.gauss(0.01, 0.2) for _ in range(130)], [1] * 130),
    ("a power of two of them", [rng.gauss(0.01, 0.2) for _ in range(128)], [1] * 128),
    ("whole-number differences", [rng.choice((-1, 0, 0, 1)) for _ in range(150)], [1] * 150),
    ("clusters of unequal size", [rng.gauss(0.01, 0.2) for _ in range(120)], [1 + i % 5 for i in range(120)]),
):
    got, want = stats._bootstrap_draw(totals, sizes, 0.03, 500), by_definition(totals, sizes, 0.03, 500)
    check(
        f"bootstrap-t, {what}: the p its definition gives, bit for bit", got.hex() == want.hex(), (got, want)
    )

# family-test's one stream: an opponent past the threshold first, then one that is resampled. The second's p must be
# what it was when the first was resampled too (it drew after the first's draws).
small = [rng.gauss(0.02, 0.3) for _ in range(500)]
saved = stats.LARGE_SAMPLE
stats.LARGE_SAMPLE = 10**18  # as before ADR-0028: the large opponent resampled
r = random.Random(5)
stats.sign_flip_p(d, permutations=200, rng=r)
before = stats.sign_flip_p(small, permutations=200, rng=r)
stats.LARGE_SAMPLE = saved
r = random.Random(5)
stats.sign_flip_p(d, permutations=200, rng=r)
now = stats.sign_flip_p(small, permutations=200, rng=r)
r = random.Random(5)
stats.sign_flip_p(d, permutations=200, rng=r, advance=False)
unmoved = stats.sign_flip_p(small, permutations=200, rng=r)
check(
    "one stream: the opponent after a large one gets the p it had (the stream moved past the large one)",
    now == before and unmoved != before,
    (before, now, unmoved),
)
check("no difference at all is still no test", stats.bootstrap_t_p([0.0] * N, [1] * N, 0.01) is None)
check("all differences zero: p 1", stats.sign_flip_p([0.0] * N) == 1.0)
sys.exit(summary())
