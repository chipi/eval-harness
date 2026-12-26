"""How often one of k truly equal arms is called significantly worse than the best of them (ADR-0036): Holm over the
k-1 tests made, and over every pair. 0/1 and continuous scores, 200 items, the sign-flip test's normal limit.

    python3 research/internal/stats-0.8.0/chosen_leader.py
"""

import math
import random
from concurrent.futures import ProcessPoolExecutor


def one(job):
    kind, k, n, trials, seed = job
    rng = random.Random(seed)
    old = new = 0
    m_new = k * (k - 1) // 2
    for _ in range(trials):
        item = [rng.gauss(0, 1) for _ in range(n)]
        if kind == "binary":
            X = [[1.0 if d + rng.gauss(0, 1) > -0.8 else 0.0 for d in item] for _ in range(k)]
        else:
            X = [[d + rng.gauss(0, 1) for d in item] for _ in range(k)]
        lead = max(range(k), key=lambda a: sum(X[a]))
        best = 1.0
        for o in range(k):
            if o == lead:
                continue
            d = [x - y for x, y in zip(X[lead], X[o])]
            ss = sum(v * v for v in d)
            if ss:
                best = min(
                    best, math.erfc(abs(sum(d)) / math.sqrt(ss) / math.sqrt(2))
                )  # sign-flip normal limit
        old += best <= 0.05 / max(k - 1, 1)
        new += best <= 0.05 / m_new
    return kind, k, n, trials, old, new


if __name__ == "__main__":
    jobs = [
        (kind, k, 200, 1000, 7919 * r + k)
        for kind in ("binary", "continuous")
        for k in (2, 3, 5, 10, 20)
        for r in range(4)
    ]
    tot = {}
    with ProcessPoolExecutor(6) as ex:
        for kind, k, _n, t, o, w in ex.map(one, jobs):
            a = tot.setdefault((kind, k), [0, 0, 0])
            a[0] += t
            a[1] += o
            a[2] += w
    for (kind, k), (t, o, w) in tot.items():
        print(f"{kind:10} k={k:2} trials={t}  k-1: {o / t:.3f}   pairs: {w / t:.3f}")
