"""The harness's paired test, in one place: sign-flip on per-item deltas, Holm across a family.
And its rank correlation: Spearman's rho, with ties.

    from evaluation_harness.stats import sign_flip_p, holm, exact_ci, compare, spearman

Used by pair_test.py, family_test.py and the catalog's run inspector, so the command line
and the inspector cannot disagree (ADR-0002). `spearman` is the one copy rank_stability,
summeval_analysis, silver_calibrate and the judge scorer (judging.py) use.

EXACT UP TO 30 ITEMS. The two-sided p is counted over all 2^n sign patterns (meet in the
middle: two halves of at most 2^15 sums each, so it is instant). A Monte Carlo
estimate at every n would not do: near a threshold it can land on either
side: one pair is p 0.0254 exactly (26 of 1024 patterns, not significant at a 0.025 Holm
step) against a 20,000-permutation estimate of 0.0237 (significant). Above 30 items it is the
seeded estimate, unchanged: p = (hits + 1) / (permutations + 1). From LARGE_SAMPLE (10,000) units
it is the permutation distribution's normal limit (ADR-0028), not a count over draws: it can be 0.0.

Standard library only.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

if not __package__:  # run as a file (a checkout's python scripts/x.py, or an installed copy by path)
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # the package's parent

import bisect
import contextlib
import contextvars
import copy
import hashlib
import json
import math
import os
import random
import statistics
import subprocess
import sys
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from itertools import chain, compress
from typing import Any

from evaluation_harness._number import counted as _counted
from evaluation_harness._number import is_number, is_scored

PERMUTATIONS = 20000
#: What a pair near a level finer than PERMUTATIONS can tell is drawn with instead (`fine_p`, ADR-0036).
FINE_PERMUTATIONS = 400_000
SEED = 20260926
ALPHA = 0.05
EXACT_UP_TO = 30
#: From this many units (items, or clusters when clustered) a test's p is its normal limit, not resampled
#: (ADR-0028, PLAN_0.8.0 S2): tools/large_sample_check.py found the limit within the resampling's own Monte Carlo
#: error for every kind of data at 10,000, and off for heavy-tailed or sparse data at 1,000 to 5,000. At 10,000 items
#: a resampled p took 8 s (sign-flip) and 23 s (bootstrap-t), in pure Python.
LARGE_SAMPLE = 10_000
_EPS = 1e-12


def ranks(xs) -> list:
    """1-based ranks, ascending, tied values sharing the average of the ranks they span
    (midranks). Ranking a list of midranks gives the same list back."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    out = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return out


def pearson(xs, ys, constant: float = math.nan) -> float:
    """Pearson's r. When either side has no spread (or there are fewer than two values) there is
    nothing to correlate and `constant` is returned: NaN by default, because 0.0 reads as "no
    agreement" when nothing was asked. A caller that reports 0.0 there says so explicitly."""
    if len(xs) != len(ys):
        raise ValueError(f"correlation: {len(xs)} values against {len(ys)}")
    if len(xs) < 2:
        return constant
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((a - mx) ** 2 for a in xs)
    syy = sum((b - my) ** 2 for b in ys)
    if sxx <= 0 or syy <= 0:
        return constant
    return sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / math.sqrt(sxx * syy)


def spearman(xs, ys, constant: float = math.nan) -> float:
    """Spearman's rho: Pearson's r on the two lists' midranks, which is exact with ties (the
    `1 - 6*sum(d^2)/(n(n^2-1))` shortcut is not). `constant` as for `pearson`."""
    if len(xs) != len(ys):
        raise ValueError(f"correlation: {len(xs)} values against {len(ys)}")
    return pearson(ranks(xs), ranks(ys), constant)


def _signed_sums(xs: list) -> list:
    """Every sum of +-x over xs (2^len values), built by doubling: each element adds itself to,
    and subtracts itself from, every sum so far. The same multiset of sums as enumerating each
    sign pattern, ~20x faster, which is what makes the exact interval (a bisection of exact
    p-values) take about a second instead of ten at 30 items."""
    sums = [0.0]
    for x in xs:
        sums = [s + x for s in sums] + [s - x for s in sums]
    return sums


def counted(xs: list) -> list:
    """The values as the tests count them (`_number.counted`): a number as it is, a NaN, an infinity or a None as 0, the
    score of a failed item; a boolean or text is no score and is left out, as `_runs.score_of` leaves it."""
    return [_counted(x) for x in xs if is_scored(x)]


def exact_p(deltas: list) -> float:
    """Exact two-sided sign-flip p: the share of all 2^n sign patterns with |sum| >= |observed|."""
    deltas = counted(deltas)
    n = len(deltas)
    if n == 0:
        return 1.0
    obs = abs(sum(deltas)) - _EPS * max(1.0, abs(sum(deltas)))
    if obs <= 0:  # no difference at all: every pattern is at least as extreme
        return 1.0
    half = n // 2
    left = _signed_sums(deltas[:half])
    right = sorted(_signed_sums(deltas[half:]))
    hits = 0
    for x in left:  # count r with x + r >= obs or x + r <= -obs
        hits += len(right) - bisect.bisect_left(right, obs - x)
        hits += bisect.bisect_right(right, -obs - x)
    return hits / 2**n


def p_method(units: int) -> str:
    """How sign_flip_p finds the p for this many units: "exact", "sampled" (the seeded estimate) or "normal limit"."""
    return "exact" if units <= EXACT_UP_TO else "sampled" if units < LARGE_SAMPLE else "normal limit"


def sign_flip_p(
    deltas: list,
    permutations: int = PERMUTATIONS,
    seed: int = SEED,
    rng: random.Random | None = None,
    advance: bool = True,
) -> float:
    """Two-sided paired sign-flip p: exact up to EXACT_UP_TO items, a seeded estimate below LARGE_SAMPLE, and from
    LARGE_SAMPLE items the permutation distribution's normal limit (z = sum d / sqrt(sum d^2)).

    rng: a generator shared across calls, for callers whose published estimates drew every
    opponent from one stream (family_test.py); otherwise a fresh one seeded with `seed`.
    advance: with rng, from LARGE_SAMPLE items, move the stream on as if the signs were drawn (about 2 s at
    10,000 items); a caller with no resampled opponent after this one passes False.
    """
    deltas = counted(deltas)
    if not deltas:
        return 1.0
    if len(deltas) <= EXACT_UP_TO:
        return exact_p(deltas)
    if len(deltas) >= LARGE_SAMPLE:
        if rng is not None and advance:
            # The shared stream moves on as if the signs were drawn, so the opponents after this one draw what
            # they drew before the limit (ADR-0028): a family that mixes sizes keeps its other p's.
            for _ in range(permutations):
                _draw(rng, len(deltas))
        q = math.fsum(d * d for d in deltas)
        return 1.0 if q == 0 else math.erfc(abs(math.fsum(deltas)) / math.sqrt(q) / math.sqrt(2))
    obs = statistics.fmean(deltas)
    if rng is None:
        # A fresh generator seeded with `seed` draws the same signs for every call with as many
        # items, so they are drawn once (_signs) and each permutation's mean is summed in C. The
        # same draws in the same order; an item keeps its delta or takes its negation (both
        # exact), and fsum is exactly rounded whatever order it reads the values in: the same
        # p, bit for bit, many times faster.
        key = (tuple(deltas), permutations, seed)
        if (hit := _cached(_P, key)) is not _MISS:
            return hit
        stored = _stored_p(key)
        if stored is None and _collecting():

            def hold(v: float, key: tuple = key) -> None:
                _store_p(key, v)
                _cache(_P, key, v, _P_MAX)

            job = {"kind": "sf", "d": [float(d).hex() for d in deltas], "n": permutations, "s": seed}
            _collecting()[-1].append((_disk_key(key), len(deltas) * permutations, job, hold))
            return 1.0  # a stand-in: prefetch() throws away what it collects with
        if stored is None:
            hits = _count_hits(deltas, abs(obs), _signs(len(deltas), permutations, seed))
            stored = (hits + 1) / (permutations + 1)
            _store_p(key, stored)
        return _cache(_P, key, stored, _P_MAX)
    # The shared stream: the signs fmean(d if rng.random() < 0.5 else -d ...) drew, from _draw,
    # summed as above (fmean is fsum / n). The same p, and the same generator state after, so the
    # next opponent's draws are unchanged too.
    n = len(deltas)
    hits = _count_hits(deltas, abs(obs), (_draw(rng, n) for _ in range(permutations)))
    return (hits + 1) / (permutations + 1)


def fine_p(units: list) -> float:
    """The same two-sided sign-flip p, resolved finer: a unit with no difference changes no sum, so it is left out; up to
    EXACT_UP_TO others the p is exact, above that a seeded estimate of FINE_PERMUTATIONS draws, kept as the others are."""
    moved = [d for d in counted(units) if d]
    if p_method(len(moved)) != "sampled":
        return sign_flip_p(moved)
    key = (tuple(moved), FINE_PERMUTATIONS, SEED)
    if (hit := _cached(_P, key)) is not _MISS:
        return hit
    stored = _stored_p(key)
    if stored is None and _collecting():

        def hold(v: float) -> None:
            _store_p(key, v)
            _cache(_P, key, v, _P_MAX)

        job = {"kind": "fine", "d": [float(d).hex() for d in moved], "n": FINE_PERMUTATIONS, "s": SEED}
        _collecting()[-1].append((_disk_key(key), len(moved) * FINE_PERMUTATIONS, job, hold))
        return 1.0  # a stand-in, as sign_flip_p's
    if stored is None:
        stored = _fine_draw(moved, FINE_PERMUTATIONS, SEED)
        _store_p(key, stored)
    return _cache(_P, key, stored, _P_MAX)


def _fine_draw(moved: list, permutations: int, seed: int) -> float:
    """`fine_p`'s estimate, its signs drawn as they are summed: kept as a table they would be 80 MB at 200 items."""
    rng, n = random.Random(seed), len(moved)
    hits = _count_hits(moved, abs(statistics.fmean(moved)), (_draw(rng, n) for _ in range(permutations)))
    return (hits + 1) / (permutations + 1)


def refined(pvals: dict, units: dict, level: float) -> dict:
    """`pvals` ({name: p}, each from PERMUTATIONS draws of its `units`) as a test at `level`, the strictest of its family,
    can read them. Below ten draws' worth of p the estimate decides by chance (on CNN/DailyMail, 3 or 6 arms told apart
    by the seed), so a pair within 20 times the level is worked out by `fine_p`; one whose p is under the level whatever
    the draws (Hoeffding's bound, 2 exp(-z^2/2)) is left as it is. A coarser level changes nothing."""
    if level * PERMUTATIONS >= 10 or _collecting():
        return pvals

    def near(name: str) -> bool:
        ds = counted(units[name])
        q = math.fsum(d * d for d in ds)
        sure = 2 * math.exp(-(math.fsum(ds) ** 2) / (2 * q)) <= level if q else True
        return p_method(len(ds)) == "sampled" and pvals[name] < 20 * level and not sure

    close = [a for a in pvals if near(a)]
    if len(close) > 1:
        prefetch(lambda: [fine_p(units[a]) for a in close])
    return {**pvals, **{a: fine_p(units[a]) for a in close}}


def _count_hits(deltas: list, a: float, signs: Any) -> int:
    """How many sign patterns give a mean at least as far from 0 as `a`: for each pattern (1 keeps an item's delta, 0
    flips it), `abs(fsum(the kept deltas and the flipped ones negated) / n) >= a`, bit for bit.

    Every finite float is an integer over a power of two, so with every delta over the largest denominator the sum of a
    pattern is the integer 2·(the kept ones) − (all of them), exact; an int divided by an int is correctly rounded, as
    fsum is, so (that integer / the denominator) is the float fsum gave. One C-level sum of small ints a pattern, no
    chain of two compresses into fsum: about four times faster (PLAN_0.8.0, family-test). A delta that is not finite
    is summed with fsum."""
    n = len(deltas)
    try:
        ratios = [d.as_integer_ratio() for d in deltas]
    except (OverflowError, ValueError):
        neg = [-d for d in deltas]
        return sum(
            1
            for keep in signs
            if abs(math.fsum(chain(compress(deltas, keep), compress(neg, keep.translate(_FLIP)))) / n) >= a
        )
    den = max(q for _, q in ratios)
    ints = [num * (den // q) for num, q in ratios]
    total = sum(ints)
    return sum(1 for keep in signs if abs(((2 * sum(compress(ints, keep)) - total) / den) / n) >= a)


def _least_far(a: float, den: int, n: int, top: int) -> int:
    """The least whole number v from 0 whose mean, `(v / den) / n`, is at least `a`; `top` + 1 when none to `top` is."""
    lo, hi = 0, top + 1
    while lo < hi:
        mid = (lo + hi) // 2
        if mid / den / n >= a:
            hi = mid
        else:
            lo = mid + 1
    return lo


def _count_hits_together(rows: list[list], signs: Any) -> list[int]:
    """`_count_hits(row, abs(fmean(row)), signs)` of each row, all of one length and finite, in one pass over the signs:
    the same counts, about five times faster for a dozen rows (tests/test_prefetch.py).

    `_count_hits` sums whole numbers, so the rows' sums can be done at once: item i's whole numbers are put side by side
    in one wide integer, each row in its own span of bytes, and one sum of those gives every row's sum. A span holds the
    row's largest sum, and each sum is raised by what the row's negative numbers come to, so none is below 0 and none
    carries into the next. How far from 0 a mean is grows with |2·kept − all|, so `>= a` is a bound on the whole number,
    found once with the division `_count_hits` makes."""
    n = len(rows[0])
    ints, raised, ups, downs, width = [], [], [], [], 1
    for row in rows:
        ratios = [d.as_integer_ratio() for d in row]
        den = max(q for _, q in ratios)
        whole = [num * (den // q) for num, q in ratios]
        total, top, low = sum(whole), sum(map(abs, whole)), -sum(i for i in whole if i < 0)
        far = _least_far(abs(statistics.fmean(row)), den, n, top)
        ints.append(whole)
        raised.append(low)
        ups.append((total + far + 1) // 2 + low)
        downs.append((total - far) // 2 + low)
        width = max(width, top.bit_length() // 8 + 1)
    wide = [sum(whole[i] << (8 * width * j) for j, whole in enumerate(ints)) for i in range(n)]
    raise_by = sum(low << (8 * width * j) for j, low in enumerate(raised))
    spans = [(j, j * width, (j + 1) * width, ups[j], downs[j]) for j in range(len(rows))]
    hits = [0] * len(rows)
    for keep in signs:
        sums = (sum(compress(wide, keep)) + raise_by).to_bytes(width * len(rows), "little")
        for j, start, end, up, down in spans:
            kept_sum = int.from_bytes(sums[start:end], "little")
            if kept_sum >= up or kept_sum <= down:
                hits[j] += 1
    return hits


def sign_flip_family(units: list, permutations: int = PERMUTATIONS, seed: int = SEED) -> list[float]:
    """Each list's p as `sign_flip_p(units[j], rng=r, advance=...)` gives it in order with one `r = Random(seed)` shared
    by the family (family_test.py), bit for bit, the sampled ones summed in child processes at once.

    The stream is one, so opponent j draws where opponent j-1 stopped. Walking the stream is cheap next to the sums
    (0.11 s against 0.6 s an opponent of 1,000 items at 20,000 draws): here the stream is walked past each sampled
    opponent, the state it starts at handed to a child at once, and the children, started first, sum while the walk
    goes on. 49 opponents at 1,000 items took 44 s one after another. With fewer than two workers, below
    PARALLEL_FROM, or for an opponent whose child failed, it is summed here."""
    sampled = [j for j, u in enumerate(units) if p_method(len(u)) == "sampled"]
    work = sum(len(units[j]) for j in sampled) * permutations
    pool = (
        _Feed(min(workers_allowed(), len(sampled))) if work >= PARALLEL_FROM and len(sampled) >= 2 else None
    )
    if pool is not None and len(pool.procs) < 2:  # no children to speak of: drawn here, in order
        for proc in pool.procs:
            proc.kill()
            proc.wait()
        pool = None
    rng = random.Random(seed)
    out: list[float | None] = [None] * len(units)
    starts: dict[int, Any] = {}
    for j, u in enumerate(units):
        if (
            pool is None or p_method(len(u)) != "sampled"
        ):  # drawn here, in order, as family_test always drew them
            later = any(p_method(len(x)) == "sampled" for x in units[j + 1 :])
            out[j] = sign_flip_p(u, permutations=permutations, rng=rng, advance=later)
            continue
        starts[j] = rng.getstate()
        if pool is not None:
            pool.send(
                j,
                {"kind": "sfr", "d": [float(d).hex() for d in u], "n": permutations, "state": starts[j]},
                len(u),
            )
        for _ in range(permutations):  # the words _draw takes, in its order; their signs are the child's
            rng.getrandbits(64 * len(u))
    got = pool.results() if pool is not None else {}
    for j, state in starts.items():
        v = got.get(j)
        out[j] = v if v is not None else _sampled_from_state(units[j], permutations, state)
    return [float(x) for x in out]  # type: ignore[arg-type]


class _Feed:
    """Child processes started at once (`--family-worker`), each sent jobs as they are known (one JSON line each) and
    answering one line each, "<id> <p as hex>". A child reads its input on a thread of its own, so a parent writing to
    a busy child never waits for it."""

    def __init__(self, workers: int) -> None:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(
            os.environ, PYTHONPATH=os.pathsep.join(x for x in (here, os.environ.get("PYTHONPATH")) if x)
        )
        env["EVH_P_CACHE"] = ""
        self.procs: list[Any] = []
        self.load: list[int] = []
        for _ in range(max(0, workers)):
            try:
                self.procs.append(
                    subprocess.Popen(
                        [sys.executable, "-m", "evaluation_harness.stats", "--family-worker"],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        env=env,
                    )
                )
                self.load.append(0)
            except OSError:
                break

    def send(self, key: int, job: dict, weight: int) -> None:
        while self.procs:
            w = self.load.index(min(self.load))
            try:
                self.procs[w].stdin.write((json.dumps({"id": key, **job}) + "\n").encode())
                self.procs[w].stdin.flush()
                self.load[w] += weight
                return
            except (
                OSError
            ):  # a child that died: the rest share its work; this job is summed by the caller if none is left
                self.procs[w].kill()
                del self.procs[w], self.load[w]

    def results(self) -> dict[int, float]:
        got: dict[int, float] = {}
        for p in self.procs:
            try:
                p.stdin.close()
                for line in p.stdout:
                    key, hexp = line.decode().split()
                    got[int(key)] = float.fromhex(hexp)
            except (OSError, ValueError):
                pass  # what it did not answer is summed by the caller
            p.wait()
        return got


def _family_worker() -> int:
    """`python -m evaluation_harness.stats --family-worker`: sign_flip_family's jobs, one JSON line each on stdin, read
    on a thread as they come; one "<id> <p hex>" line each on stdout, as each is summed."""
    import queue  # noqa: PLC0415
    import threading  # noqa: PLC0415

    lines: queue.Queue = queue.Queue()

    def read() -> None:
        for line in sys.stdin.buffer:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    while (line := lines.get()) is not None:
        c = json.loads(line)
        v = _sampled_from_state([float.fromhex(d) for d in c["d"]], c["n"], c["state"])
        sys.stdout.write(f"{c['id']} {v.hex()}\n")
        sys.stdout.flush()
    return 0


def _sampled_from_state(units: list, permutations: int, state: Any) -> float:
    r = random.Random()
    r.setstate(_as_state(state))
    return sign_flip_p(list(units), permutations=permutations, rng=r)


def _as_state(state: Any) -> tuple:
    """A generator state back from JSON (lists for its tuples)."""
    version, words, gauss = state
    return (version, tuple(words), gauss)


#: Estimated p by (deltas, permutations, seed): a page and the glance test the same pairs.
#: Both caches are bounded, least recently used out first, and a sign is one byte. As tuples of
#: ±1.0 a table was ~31 MB at n=200 and was kept for every item count ever seen: a long-running
#: inspector meets many, and grew past its 256 MiB limit until the kernel killed it every few
#: minutes. A dropped table is drawn again from the same seed, so a p never changes, only speed.
_P: OrderedDict = OrderedDict()
_P_MAX = 4096
#: One lock for the in-process caches (_P, _KEPT, _SIGNS): the server reads p's on many threads, and a look-up's
#: check-then-move raced another thread's eviction (a KeyError, test_stats_threads).
_CACHES_LOCK = threading.Lock()
_MISS = object()
#: The exact interval (`cluster_ci`) by its units' differences and sizes: the same differences give the same interval.
#: Bounded like the others; a dropped one is worked out again, so only speed changes.
_CI: OrderedDict = OrderedDict()
_CI_MAX = 1024
_CI_LOCK = threading.Lock()


def _cached(cache: OrderedDict, key: Any) -> Any:
    with _CACHES_LOCK:
        v = cache.get(key, _MISS)
        if v is not _MISS:
            cache.move_to_end(key)
        return v


def _cache(cache: OrderedDict, key: Any, v: Any, most: int) -> Any:
    with _CACHES_LOCK:
        cache[key] = v
        cache.move_to_end(key)
        while len(cache) > most:
            cache.popitem(last=False)
    return v


#: A file of estimated p's that outlives the process: `EVH_P_CACHE=<path>`, one JSON line per p,
#: {"k": sha256 of the deltas (as float.hex), permutations and seed; "p": the p as float.hex}. Each
#: `evh` command is a fresh process, so without it every `evh goal list` (and every MCP call, RFC-018)
#: drew the same ~500 tests again (about 50 s here). A stored p is the one the test computed, read
#: back exactly; the file is read once, appended when writable, and only read when it is not (a
#: deployment precomputes it). Unset: nothing is stored. A file that cannot be read is no cache.
_DISK: dict | None = None
#: Part of every key: a change to how a p is computed (the draw, the exact cut-off) is a new key,
#: so a file written by other code is never read as this code's answer.
_P_ALGO = f"sign-flip-1:exact<={EXACT_UP_TO}"


def _disk_key(key: tuple) -> str:
    deltas, permutations, seed = key
    h = hashlib.sha256(f"{_P_ALGO}:{permutations}:{seed}:".encode())
    h.update(",".join(float(d).hex() for d in deltas).encode())
    return h.hexdigest()


def _disk() -> dict:
    global _DISK
    if _DISK is None:
        _DISK = {}
        path = os.environ.get("EVH_P_CACHE")
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    for line in fh:
                        try:
                            rec = json.loads(line)
                            _DISK[rec["k"]] = rec["v"] if "v" in rec else float.fromhex(rec["p"])
                        except (ValueError, KeyError, TypeError):
                            continue  # a torn line from an interrupted writer
            except (OSError, ValueError):  # unreadable, or not UTF-8: computed, not read
                _DISK = {}
    return _DISK


def _stored_p(key: tuple) -> float | None:
    if not os.environ.get("EVH_P_CACHE"):
        return None
    return _disk().get(_disk_key(key))


def _store_p(key: tuple, p: float) -> None:
    _keep(_disk_key(key), p)


def kept(algo: str, data: str, compute: Callable[[], Any]) -> Any:
    """Another test's result (JSON: its p, and what a later draw needs from it), kept in the same EVH_P_CACHE
    file: read back exactly when it is there, else computed and appended. `algo` names the test and every
    setting that changes its result (permutations, seed), `data` is its input exactly (floats as float.hex);
    a change to either is a new key."""
    k = hashlib.sha256(f"{algo}:".encode() + data.encode()).hexdigest()
    # Kept in the process too, as the sign-flip p's are (_P): a catalog build decides each goal twice (the glance
    # and its page), and without EVH_P_CACHE every bootstrap-t was drawn again, 9,999 resamples each time.
    if (hit := _cached(_KEPT, k)) is not _MISS:
        return copy.deepcopy(hit)
    if os.environ.get("EVH_P_CACHE") and (v := _disk().get(k)) is not None:
        _remember(k, v)
        return copy.deepcopy(v)
    v = compute()
    _keep(k, v)
    _remember(k, v)
    return copy.deepcopy(v)


_KEPT: OrderedDict = OrderedDict()


def _remember(k: str, v: Any) -> None:
    _cache(_KEPT, k, copy.deepcopy(v), _P_MAX)


def _keep(k: str, v: Any) -> None:
    path = os.environ.get("EVH_P_CACHE")
    if not path:
        return
    _disk()[k] = v
    line = {"k": k, "p": v.hex()} if isinstance(v, float) else {"k": k, "v": v}
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "a+b") as fh:  # one line, one write: an append
            # after a torn last line (a writer killed mid-line), start a new one
            torn = fh.tell() > 0 and (fh.seek(-1, os.SEEK_END) or fh.read(1) != b"\n")
            fh.write((b"\n" if torn else b"") + (json.dumps(line) + "\n").encode())
    except OSError:
        pass  # read-only (a deployment's precomputed file): the p is still right, only not kept


_SIGNS: OrderedDict = OrderedDict()
_SIGNS_MAX = 2
_FLIP = bytes.maketrans(b"\x00\x01", b"\x01\x00")
_TOP_BIT_CLEAR = bytes(int(b < 128) for b in range(256))


def _draw(rng: random.Random, n: int) -> bytes:
    """n signs from rng, exactly as n calls of `rng.random() < 0.5` draw them: 1 keeps an item's
    sign, 0 flips it.

    CPython's random() is (a >> 5, b >> 6) of two 32-bit Mersenne Twister words scaled by 2**-53,
    so it is below 0.5 exactly when a's top bit is clear; getrandbits(64 * n) takes the same 2n
    words in the same order (word i at bits 32i..32i+31), so byte 3 of every 8 is that top byte.
    One call in C instead of n in Python (family_test's 116 million draws were ~7 s a family),
    and the generator is left where the n calls leave it. A generator that defines its own
    random() or getrandbits() is drawn the slow way."""
    t = type(rng)
    if t.random is random.Random.random and t.getrandbits is random.Random.getrandbits:
        return rng.getrandbits(64 * n).to_bytes(8 * n, "little")[3::8].translate(_TOP_BIT_CLEAR)
    return bytes(rng.random() < 0.5 for _ in range(n))


def _signs(n: int, permutations: int, seed: int) -> list:
    """The signs a fresh random.Random(seed) gives `permutations` passes over n items, in the
    order sign_flip_p draws them: one bytes per pass, 1 where a draw below 0.5 keeps the item's
    sign and 0 where it flips. Kept for the last _SIGNS_MAX (n, permutations, seed)."""
    key = (n, permutations, seed)
    if (hit := _cached(_SIGNS, key)) is not _MISS:
        return hit
    rng = random.Random(seed)
    return _cache(_SIGNS, key, [_draw(rng, n) for _ in range(permutations)], _SIGNS_MAX)


def fmt_p(p: float | None) -> str:
    """A p-value as every command prints it: four decimals, and "<0.0001" for what would print
    as 0.0000 (a resampled p is never zero; one from the normal limit can be, ADR-0028). Every other value prints
    exactly as it always has. None, a pair whose paired differences do not vary (the test has no p), prints "n/a"."""
    if p is None:
        return "n/a"
    s = f"{p:.4f}"
    return "<0.0001" if s == "0.0000" else s


def holm(pvalues: dict, alpha: float = ALPHA, family: int | None = None) -> dict:
    """{name: (threshold, significant)} by Holm step-down; stops at the first p over its threshold.

    family: the number of comparisons being corrected for, when it is larger than the ones
    passed (a pair opened from a page that tested many keeps that page's correction).
    """
    out, m, stopped = {}, max(len(pvalues), family or 0), False
    for i, (name, p) in enumerate(sorted(pvalues.items(), key=lambda kv: kv[1])):
        thr = alpha / (m - i)
        ok = not stopped and p <= thr
        stopped = stopped or not ok
        out[name] = (thr, ok)
    return out


def pairs_among(k: int) -> int:
    """The family of a test against the best of `k` arms, chosen from the scores it is tested on: every pair of them,
    since any could have been the one read. Holm over the k-1 tests made calls an equal arm worse up to 20% of the time
    (ADR-0036). An arm named in advance is held to its k-1."""
    return max(k * (k - 1) // 2, 1)


def min_attainable_p(n: int) -> float:
    """The smallest two-sided p a paired sign-flip test can return on n items."""
    return 2 / 2**n if n else 1.0


def exact_p_one_sided(deltas: list) -> float:
    """Exact one-sided sign-flip p (RFC-029): the share of the 2^n sign patterns whose sum is at least the observed
    one, the deltas taken in the better direction (positive: the arm is better). Computed directly, not by halving
    the two-sided p, which differs from it when the observed sum is negative or the distribution has ties."""
    deltas = counted(deltas)
    n = len(deltas)
    if n == 0:
        return 1.0
    total = math.fsum(deltas)
    obs = total - _EPS * max(1.0, abs(total))
    half = n // 2
    left = _signed_sums(deltas[:half])
    right = sorted(_signed_sums(deltas[half:]))
    hits = sum(len(right) - bisect.bisect_left(right, obs - x) for x in left)
    return hits / 2**n


def sign_flip_p_one_sided(deltas: list, permutations: int = PERMUTATIONS, seed: int = SEED) -> float:
    """One-sided paired sign-flip p, H1: the mean difference is above 0 (RFC-029's looks decide one-sided): exact up
    to EXACT_UP_TO items, a seeded estimate below LARGE_SAMPLE, the normal limit from LARGE_SAMPLE."""
    deltas = counted(deltas)
    if not deltas:
        return 1.0
    if len(deltas) <= EXACT_UP_TO:
        return exact_p_one_sided(deltas)
    q = math.fsum(d * d for d in deltas)
    if len(deltas) >= LARGE_SAMPLE:
        return 1.0 if q == 0 else 0.5 * math.erfc(math.fsum(deltas) / math.sqrt(q) / math.sqrt(2))
    n, obs = len(deltas), math.fsum(deltas) / len(deltas)
    neg = [-d for d in deltas]
    hits = sum(
        1
        for keep in _signs(n, permutations, seed)
        if math.fsum(chain(compress(deltas, keep), compress(neg, keep.translate(_FLIP)))) / n >= obs - _EPS
    )
    return (hits + 1) / (permutations + 1)


def min_attainable_p_one_sided(
    deltas: list | None = None,
    n: int | None = None,
    rule: str = "superiority",
    binary: bool = False,
    margin: float = 0.0,
) -> float | None:
    """The smallest p a look's one-sided test can reach on these items (RFC-029): before any run, from `n` (every
    item may differ); after, from the paired `deltas`. Superiority: 1/2^n' over the non-zero differences.
    Non-inferiority on 0/1: Tango's p with every discordant item favouring the arm. Non-inferiority on a continuous
    measure: None below NONINF_MIN_UNITS items ("too few": the contender test does not answer there)."""
    if deltas is not None:
        nonzero = sum(1 for d in deltas if d != 0)
        total = len(deltas)
    else:
        nonzero = total = int(n or 0)
    if rule == "superiority":
        return 1 / 2**nonzero if nonzero else 1.0
    if binary:
        return tango_p(nonzero, 0, total, margin)
    return None if total < NONINF_MIN_UNITS else 1 / (NONINF_DRAWS + 1)


def least_items(
    level: float, rule: str = "superiority", margin: float = 0.0, binary: bool = False
) -> int | None:
    """The fewest items whose best p (`min_attainable_p_one_sided`) reaches `level`: what a look at that level needs,
    for the refusal that says how many are enough. None when no item count does (a level under the rule's floor)."""
    for n in range(1, NONINF_MIN_UNITS + 1):
        reach = min_attainable_p_one_sided(n=n, rule=rule, margin=margin, binary=binary)
        if reach is not None and reach <= level:
            return n
    return None


def exact_ci(deltas: list, alpha: float = ALPHA):
    """A 95% interval for the mean paired difference: `cluster_ci` with every item its own cluster.

    Up to EXACT_UP_TO items it agrees with the paired test: the set of shifts d for which the
    sign-flip test on (delta - d) does not reject at alpha, found by bisection on each side of
    the mean. Above that it is a t interval, which is close to the test but not derived from it. None when no shift can be rejected at all (n=5 and below:
    the smallest attainable p is over alpha), so there is no interval to draw.
    """
    return cluster_ci(list(deltas), [1] * len(deltas), alpha)


def clustered(deltas: dict, clusters: dict) -> tuple[list[float], list[int]]:
    """Per cluster, the sum of its items' paired differences and how many items it has, in a fixed order.

    deltas: {item_id: difference}; clusters: {item_id: cluster key}. An item with no key is a cluster of
    its own. Items that share a source (one thread's comments, one document's questions) are not
    independent: testing them one by one counts the same evidence several times and makes p and the
    interval too small (Miller 2024, "Adding error bars to evals"). The test then flips one sign per
    cluster, which is valid when the clusters, not the items, are independent."""
    totals: dict = {}
    sizes: dict = {}
    for item in sorted(deltas):
        key = clusters.get(item)
        key = ("item", item) if key is None or key == "" else ("cluster", str(key))
        totals[key] = totals.get(key, 0.0) + deltas[item]
        sizes[key] = sizes.get(key, 0) + 1
    keys = sorted(totals)
    return [totals[k] for k in keys], [sizes[k] for k in keys]


def cluster_ci(totals: list, sizes: list, alpha: float = ALPHA):
    """A (1 - alpha) interval, 95% by default, for the mean per-item difference when items come in clusters.

    totals, sizes: per cluster, its summed difference and its number of items (`clustered`). Up to
    EXACT_UP_TO clusters it inverts the cluster sign-flip test: the shifts d for which the test on
    (total - d * size) does not reject at alpha. Above that it is the cluster-robust t interval (CR1:
    the clusters' residuals, G/(G-1), G-1 degrees of freedom). With one item per cluster both are the
    item-level interval exactly. None below 2 clusters, or when no shift can be rejected (5 clusters
    and fewer, where the smallest attainable p is over alpha: at alpha 4e-5, fewer than 16 clusters)."""
    kept_ = [(_counted(t), m) for t, m in zip(totals, sizes, strict=True) if is_scored(t)]
    totals, sizes = [t for t, _ in kept_], [m for _, m in kept_]
    g, n = len(totals), sum(sizes)
    if g < 2 or min_attainable_p(g) > alpha:
        return None
    mean = math.fsum(totals) / n
    if g > EXACT_UP_TO:
        resid = [t - m * mean for t, m in zip(totals, sizes, strict=True)]
        var = g / (g - 1) * math.fsum(r * r for r in resid) / n**2
        # The 95% quantile as it was; another alpha (the level a Holm verdict was held to) reads the normal's.
        z = 1.959964 if alpha == ALPHA else statistics.NormalDist().inv_cdf(1 - alpha / 2)
        # Cornish-Fisher, first order: the t quantile without scipy. Tuned at 95%; at a Bonferroni level it
        # understates the t's tail (checked against the t's own quantile: -1.9% at alpha 3.8e-5 on 31 clusters, -2.4% at
        # 1e-5, under 1% from 100 clusters), so an interval there is a shade narrow.
        t = z + (z**3 + z) / (4 * (g - 1))
        half = t * math.sqrt(var)
        return [mean - half, mean + half]
    key = (tuple(totals), tuple(sizes), alpha)
    if (hit := _cached(_CI, key)) is not _MISS:
        return list(hit)
    # The bisection is ~60 exact p's, half a second at 15 units, and the server asks it for the same arms once per
    # chart: a second thread asking while the first works waits for the answer instead of working it out again.
    with _CI_LOCK:
        if (hit := _cached(_CI, key)) is not _MISS:
            return list(hit)
        ratios = [t / m for t, m in zip(totals, sizes, strict=True)]
        span = (max(ratios) - min(ratios)) or abs(mean) or 1.0

        def rejected(d):
            return exact_p([t - d * m for t, m in zip(totals, sizes, strict=True)]) <= alpha

        lo_start, hi_start = min(ratios) - span, max(ratios) + span

        def bound(outer):
            inner = mean  # never rejected: the shifted sum is 0
            for _ in range(30):  # the interval to ~1e-9 of its span; it is shown to 3 decimals
                mid = (inner + outer) / 2
                inner, outer = (inner, mid) if rejected(mid) else (mid, outer)
            return inner

        made = (bound(lo_start), bound(hi_start))
        _cache(_CI, key, made, _CI_MAX)
    return list(made)


#: The one-sided level of a non-inferiority test, and the fewest items (or clusters) a continuous measure needs
#: before one is run (RFC-015, research/internal/stats-0.8.0: below 100 the bootstrap-t does not hold its level).
NONINF_LEVEL = 0.025
NONINF_MIN_UNITS = 100
#: The floor when clusters differ in size, on their effective number: sizes 1-20 with a heavy tail of cluster losses
#: erred 0.033 at 147 effective clusters and 0.026 at 236 (1500 and 1000 simulations, nominal 0.025).
NONINF_MIN_UNEQUAL = 250
NONINF_DRAWS = 9999
_Z975 = 1.959963984540054


def is_binary(*series: dict) -> bool:
    """Every value of every series is 0 or 1 (right/wrong per item)."""
    return all(v in (0, 1, 0.0, 1.0, True, False) for x in series for v in x.values())


def tango_p(x12: int, x21: int, n: int, margin: float) -> float:
    """One-sided p of Tango's score test (1998) for paired 0/1 outcomes, H0: difference <= -margin.

    x12: items the arm got right and the reference wrong; x21: the reverse; n: all paired items. Valid with
    zero discordant items, where McNemar-type tests are not; at or below its level on every grid simulated
    (research/internal/stats-0.8.0/tango_binary.py)."""
    if n == 0:
        return 1.0
    d0 = -margin
    a = 2 * n
    b = -x12 - x21 + (2 * n - x12 + x21) * d0
    c = -x21 * d0 * (1 - d0)
    q21 = (math.sqrt(max(b * b - 4 * a * c, 0.0)) - b) / (2 * a)
    var = n * (2 * q21 + d0 * (1 - d0))
    num = x12 - x21 - n * d0
    if var <= 0:
        return 0.0 if num > 0 else 1.0
    return 0.5 * math.erfc(num / math.sqrt(var) / math.sqrt(2))


def _mean_se(totals: list, sizes: list) -> tuple[float, float]:
    """The mean per item and its (cluster-robust, CR1) standard error; with one item per cluster s/sqrt(n)."""
    g, n = len(totals), sum(sizes)
    m = math.fsum(totals) / n
    ss = math.fsum((t - k * m) ** 2 for t, k in zip(totals, sizes, strict=True))
    return m, math.sqrt(g / (g - 1) * ss) / n


def bootstrap_t_p(totals: list, sizes: list, margin: float, draws: int = NONINF_DRAWS) -> float | None:
    """One-sided p of the studentized bootstrap for H0: mean difference <= -margin (RFC-015's specification,
    resampling clusters when there are clusters). T = (m + margin)/se; t* = (m* - m)/se* over resamples, those
    with se* = 0 dropped; p = (1 + #{t* >= T})/(kept + 1). None when every unit's difference is the same (no
    test is possible). Seeded by the data, so the same comparison always gives the same p. From LARGE_SAMPLE units,
    1 - Phi(T): the limit the resamples estimate (ADR-0028)."""
    g = len(totals)
    m, se = _mean_se(totals, sizes)
    if se == 0:
        return None
    t_obs = (m + margin) / se
    if g >= LARGE_SAMPLE:
        return 0.5 * math.erfc(t_obs / math.sqrt(2))
    data = _bootstrap_data(totals, sizes, margin)
    algo = f"bootstrap-t-1:{draws}"
    if _collecting() and not _known(algo, data):
        k = hashlib.sha256(f"{algo}:".encode() + data.encode()).hexdigest()
        job = {
            "kind": "bt",
            "t": [float(t).hex() for t in totals],
            "k": list(sizes),
            "m": float(margin).hex(),
            "d": draws,
        }

        def keep(v: float) -> None:
            _keep(k, v)
            _remember(k, v)

        _collecting()[-1].append((k, g * draws, job, keep))
        return 1.0  # a stand-in: prefetch() throws away what it collects with
    return kept(algo, data, lambda: _bootstrap_draw(totals, sizes, margin, draws))


def _bootstrap_data(totals: list, sizes: list, margin: float) -> str:
    """A bootstrap-t's input exactly (floats as float.hex): its cache key and its generator's seed."""
    # float(t): an adapter's whole-number scores are ints (a 1-5 rating); t.hex() raised on them, and the contender
    # test with it. A float's key and seed are unchanged.
    return (
        ",".join(f"{float(t).hex()}/{k}" for t, k in zip(totals, sizes, strict=True))
        + f"|{float(margin).hex()}"
    )


def _bootstrap_draw(totals: list, sizes: list, margin: float, draws: int) -> float:
    """bootstrap_t_p's resampled p, drawn: the same in a child process as here (prefetch)."""
    g = len(totals)
    m, se = _mean_se(totals, sizes)
    t_obs = (m + margin) / se
    rng = random.Random(
        int(hashlib.sha256(_bootstrap_data(totals, sizes, margin).encode()).hexdigest()[:16], 16)
    )
    # `rng.randrange(g)` and, for clusters of one item, `_mean_se`, written out: the same draws and the same floats (a p
    # is recorded and compared bit for bit), in half the time.
    bits, width, units = rng.getrandbits, g.bit_length(), range(g)
    single = all(k == 1 for k in sizes)
    kept = beyond = 0
    for _ in range(draws):
        pick = []
        for _ in units:
            i = bits(width)
            while i >= g:
                i = bits(width)
            pick.append(i)
        if single:
            drawn = [totals[i] for i in pick]
            ms = math.fsum(drawn) / g
            ses = math.sqrt(g / (g - 1) * math.fsum([(t - ms) ** 2 for t in drawn])) / g
        else:
            ms, ses = _mean_se([totals[i] for i in pick], [sizes[i] for i in pick])
        if ses == 0:
            continue
        kept += 1
        beyond += (ms - m) / ses >= t_obs
    return (1 + beyond) / (kept + 1)


#: While prefetch() runs its calls: one list of the tests they would draw that are not yet kept, each (its key, its
#: work in units x draws, its job for a child, how to keep its p). Each thread's own: catalog-serve renders pages and
#: answers its API on several threads at once, and a p asked for on one thread while another collected was the
#: collector's stand-in, 1.0 (tests/test_stats_threads.py).
_COLLECT = threading.local()


def _collecting() -> list[list]:
    """This thread's prefetch() stack: empty outside one."""
    got = getattr(_COLLECT, "stack", None)
    if got is None:
        got = _COLLECT.stack = []
    return got


#: Below this much resampling (units x draws, summed) the tests are drawn here, one after another: a child process
#: costs about a second to start and import, a 1,000-item bootstrap-t about 2 s, a sign-flip about 0.6 s.
PARALLEL_FROM = 20_000_000


def _known(algo: str, data: str) -> bool:
    k = hashlib.sha256(f"{algo}:".encode() + data.encode()).hexdigest()
    return k in _KEPT or (bool(os.environ.get("EVH_P_CACHE")) and k in _disk())


def workers_allowed() -> int:
    """How many child processes prefetch may start: `EVH_WORKERS` when set (1 turns it off), else the CPUs this process
    may run on, capped by its container's CPU quota (cgroup v2 `cpu.max`, v1 `cpu.cfs_quota_us`). A quota is not seen
    by sched_getaffinity, which counts the host's cores: the deployment's inspector and MCP server run at `cpus: 0.5`
    and `mem_limit: 384m`, where a worker per host core (about 20 MB each) would gain nothing and could overrun the
    limit; under one whole CPU nothing is drawn in parallel."""
    env = os.environ.get("EVH_WORKERS", "").strip()
    if env:
        try:
            return max(1, int(env))
        except ValueError:
            pass
    n = cpus()
    v2 = _read("/sys/fs/cgroup/cpu.max").split()  # "50000 100000", or "max 100000"
    v1 = [
        _read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").strip(),
        _read("/sys/fs/cgroup/cpu/cpu.cfs_period_us").strip(),
    ]
    quota, period = v2 if len(v2) == 2 else v1
    if quota.isdigit() and period.isdigit() and int(period) > 0:
        n = min(n, int(quota) // int(period))
    return max(1, n)


def cpus() -> int:
    """The CPUs this process may run on: its affinity where the system has one (Linux), else every core (macOS)."""
    affinity = getattr(os, "sched_getaffinity", None)
    return len(affinity(0)) if affinity else os.cpu_count() or 1


def _read(path: str) -> str:
    try:
        with open(path, encoding="ascii") as fh:
            return fh.read()
    except OSError:
        return ""


def prefetch(calls: Callable[[], Any]) -> int:
    """Run `calls` once to learn which resampled tests it draws (bootstrap-t's, and sign-flips from a fresh
    generator), then draw those not yet kept in child processes at once, and keep them: `calls` run again afterwards
    reads every p back, the same p bit for bit (each is seeded by its data, or by its seed). What the first run
    returns is thrown away (each p in it a stand-in). Nothing is drawn in parallel below PARALLEL_FROM, with one test,
    or when a child fails: those are drawn as before, when asked. Returns how many were drawn in parallel.
    PLAN_0.8.0 S2: a 50-arm catalog at 1,000 items drew 47 bootstrap-t's and 96 sign-flips one after another."""
    if _collecting():  # inside another prefetch: its calls are collected there
        calls()
        return 0
    _collecting().append([])
    try:
        calls()
    except (Exception, SystemExit):  # noqa: BLE001 - a look ahead with stand-in p's never stops its caller:
        pass  # what it collected is drawn, and the real run that follows meets the same error, if it is one
    finally:
        cases = list({c[0]: c for c in _collecting().pop()}.values())
    if len(cases) < 2 or sum(c[1] for c in cases) < PARALLEL_FROM:
        return 0
    got = _in_children([c[2] for c in cases], [c[1] for c in cases])
    done = 0
    for c, v in zip(cases, got, strict=False):
        if v is not None:
            c[3](v)
            done += 1
    return done


class _Workers:
    """One operation's bootstrap workers: started when a batch needs more than are idle, taken for a batch and given
    back once they answered it, so one with an unread answer is never asked again; `close` ends the idle ones."""

    def __init__(self) -> None:
        self.idle: list[subprocess.Popen] = []

    def take(self) -> subprocess.Popen | None:
        while self.idle:
            p = self.idle.pop()
            if p.poll() is None:
                return p
            _end_worker(p)
        return _start_worker()

    def give(self, p: subprocess.Popen) -> None:
        self.idle.append(p)

    def close(self) -> None:
        while self.idle:
            _end_worker(self.idle.pop())


#: The open `children()` scope's workers. A context variable: two operations a server answers at once never share one.
_WORKERS: contextvars.ContextVar[_Workers | None] = contextvars.ContextVar("_WORKERS", default=None)


@contextlib.contextmanager
def children() -> Iterator[None]:
    """A scope in which prefetch's batches share one set of worker processes, ended on the way out; inside another
    scope, that one's. Outside any, each batch starts its own."""
    if _WORKERS.get() is not None:
        yield
        return
    workers = _Workers()
    token = _WORKERS.set(workers)
    try:
        yield
    finally:
        _WORKERS.reset(token)
        workers.close()


def _start_worker() -> subprocess.Popen | None:
    """A `--bootstrap-worker` child, or None when it cannot start."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(x for x in (here, os.environ.get("PYTHONPATH")) if x))
    env["EVH_P_CACHE"] = ""  # the children only draw; this process keeps
    try:
        return subprocess.Popen(
            [sys.executable, "-m", "evaluation_harness.stats", "--bootstrap-worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
        )
    except OSError:
        return None


def _end_worker(p: subprocess.Popen) -> None:
    """Close a worker's pipes and reap it: at the end of its input it exits by itself."""
    with contextlib.suppress(OSError):  # a dead child's pipe can refuse the flush
        p.stdin.close()  # type: ignore[union-attr]
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    p.stdout.close()  # type: ignore[union-attr]


def _ask(workers: _Workers | None, jobs: list[dict]) -> subprocess.Popen | None:
    """A child holding `jobs`, one line on its input; None when there is none to hold them."""
    p = workers.take() if workers else _start_worker()
    if p is None:
        return None
    try:
        p.stdin.write((json.dumps(jobs) + "\n").encode())  # type: ignore[union-attr]
        if workers:
            p.stdin.flush()  # type: ignore[union-attr]
        else:
            p.stdin.close()  # type: ignore[union-attr]
    except OSError:
        p.kill()
        _end_worker(p)
        return None
    return p


def _answer(p: subprocess.Popen, shared: bool) -> list[float]:
    """The p's a child answered, [] when it failed: a shared worker answers one line and stays, another all it says
    before it exits."""
    try:
        if shared:
            out = p.stdout.readline()  # type: ignore[union-attr]
            answered = out.endswith(b"\n")
        else:
            out = p.stdout.read()  # type: ignore[union-attr]
            answered = p.wait() == 0
        return [float.fromhex(x) for x in json.loads(out)] if answered else []
    except (OSError, ValueError):
        return []


def _shared_out(weights: list[int], workers: int) -> list[list[int]]:
    """The jobs' indices for each worker: the longest first, each to the one with the least work so far, so the
    children end about together."""
    chunks: list[list[int]] = [[] for _ in range(workers)]
    load = [0] * workers
    for i in sorted(range(len(weights)), key=lambda i: -weights[i]):
        w = load.index(min(load))
        chunks[w].append(i)
        load[w] += weights[i]
    return chunks


def _in_children(jobs: list[dict], weights: list[int]) -> list[float | None]:
    """Each job's p, drawn in child processes at once (the worker's kinds), None for a job whose child failed; [] when
    fewer than two workers are allowed or there are fewer than two jobs (the caller draws them itself)."""
    count = min(workers_allowed(), len(jobs))
    if count < 2:
        return []
    workers = _WORKERS.get()
    busy: list[tuple[subprocess.Popen, list[int]]] = []
    got: list[float | None] = [None] * len(jobs)
    try:
        # Every child gets its input before any is read from, or they would run one after another.
        for chunk in _shared_out(weights, count):
            if (p := _ask(workers, [jobs[i] for i in chunk])) is not None:
                busy.append((p, chunk))  # else: this chunk is drawn here when asked
        while busy:
            p, chunk = busy[0]
            ps = _answer(p, workers is not None)
            busy.pop(0)
            if len(ps) != len(chunk):  # drawn by the caller, as without children
                p.kill()
                _end_worker(p)
                continue
            for i, v in zip(chunk, ps, strict=True):
                got[i] = v
            if workers:
                workers.give(p)
    finally:
        for p, _ in busy:  # an interrupted batch: what is unread would answer the next one
            p.kill()
            _end_worker(p)
    return got


def _bootstrap_worker() -> int:
    """`python -m evaluation_harness.stats --bootstrap-worker`: prefetch's tests from stdin, a batch a line (JSON,
    floats as hex), their p's to stdout in order, a line a batch: a bootstrap-t ("bt") or a sign-flip from a fresh
    generator ("sf")."""
    for line in sys.stdin:
        json.dump([p.hex() for p in _drawn_batch(json.loads(line))], sys.stdout)
        sys.stdout.write("\n")
        sys.stdout.flush()
    return 0


def _drawn_batch(jobs: list[dict]) -> list[float]:
    """Each job's p, in order. Sign-flips from a fresh generator with as many items and one seed read the same signs, so
    those are summed together."""
    alike: dict[tuple, list[int]] = {}
    for i, c in enumerate(jobs):
        if c["kind"] == "sf":
            alike.setdefault((len(c["d"]), c["n"], c["s"]), []).append(i)
    out: dict[int, float] = {}
    for (n, permutations, seed), at in alike.items():
        rows = [[float.fromhex(d) for d in jobs[i]["d"]] for i in at]
        if len(at) < 2 or p_method(n) != "sampled" or not all(math.isfinite(d) for row in rows for d in row):
            continue
        hits = _count_hits_together(rows, _signs(n, permutations, seed))
        out.update((i, (h + 1) / (permutations + 1)) for i, h in zip(at, hits, strict=True))
    return [out[i] if i in out else _drawn(c) for i, c in enumerate(jobs)]


def _drawn(c: dict) -> float:
    """One job's p."""
    if c["kind"] == "bt":
        return _bootstrap_draw([float.fromhex(t) for t in c["t"]], c["k"], float.fromhex(c["m"]), c["d"])
    if c["kind"] == "fine":
        return _fine_draw([float.fromhex(d) for d in c["d"]], c["n"], c["s"])
    if c["kind"] == "sfr":  # one opponent of a family, from the stream state it starts at
        return _sampled_from_state([float.fromhex(d) for d in c["d"]], c["n"], c["state"])
    return sign_flip_p([float.fromhex(d) for d in c["d"]], permutations=c["n"], seed=c["s"])


REDUCERS = ("mean", "majority", "at_least_K")


def reduce_repeats(values: list, how: str = "mean") -> float:
    """One item's score from its repeats (inspect_ai's epochs reducers, under our word "repeat"): `mean` (the
    default), `majority` (1 when more than half of 0/1 repeats are 1, else 0) or `at_least_K` (1 when at least K
    of them are 1: pass@k's question, "did any of K tries work", is at_least_1). The last two are for 0/1 scores and
    refuse others."""
    if how in ("", "mean"):
        return statistics.fmean(values)
    if any(v not in (0, 1, 0.0, 1.0, True, False) for v in values):
        raise ValueError(f"reduce {how!r} is for 0/1 scores; these repeats are not")
    ones = sum(1 for v in values if v)
    if how == "majority":
        return 1.0 if ones * 2 > len(values) else 0.0
    if how.startswith("at_least_") and how[len("at_least_") :].isdigit():
        return 1.0 if ones >= int(how[len("at_least_") :]) else 0.0
    raise ValueError(f"reduce {how!r}: one of mean, majority, at_least_K (e.g. at_least_2)")


def paired_se(arm: dict, reference: dict, clusters: dict | None = None) -> float | None:
    """The standard error of the mean paired difference arm - reference over their shared items (cluster-robust
    with clusters); None below 2 units."""
    shared = sorted(set(arm) & set(reference))
    d = {i: arm[i] - reference[i] for i in shared}
    totals, sizes = clustered(d, clusters) if clusters is not None else (list(d.values()), [1] * len(d))
    if len(totals) < 2:
        return None
    return _mean_se(totals, sizes)[1]


def detectable_margin(se: float, candidates: int, power: float = 0.8, level: float = NONINF_LEVEL) -> float:
    """The smallest margin a truly equal arm can be shown within, with probability `power`, when `candidates` arms are
    tested together (Holm's first step, level / candidates, one-sided): (z_(1 - level/k) + z_power) * se. Miller 2024's
    recommendation 5 (power before running), for the contender test. A margin under it will rarely admit anyone, so
    a goal with many arms on few items says so."""
    z = statistics.NormalDist()
    return (z.inv_cdf(1 - level / max(candidates, 1)) + z.inv_cdf(power)) * se


def noninferior(
    arm: dict,
    reference: dict,
    margin: float,
    higher_is_better: bool = True,
    clusters: dict | None = None,
    level: float = NONINF_LEVEL,
) -> dict:
    """Is `arm` no worse than `reference` by more than `margin` (in the measure's units)? A one-sided test
    of H0: difference <= -margin, the difference taken in the measure's better direction.

    0/1 per item and no clusters: Tango's score test at `level`, at any size. Anything else (a continuous
    measure, repeats averaged, or clusters): the bootstrap-t at half the level, from NONINF_MIN_UNITS items or
    clusters; below that the answer is "too few", never a guess. Returns {"verdict": "non-inferior" |
    "not shown" | "too few" | "untestable", "method", "p", "level", "n", "units", "delta"}."""
    shared = sorted(set(arm) & set(reference))
    sign = 1 if higher_is_better else -1
    d = {i: (arm[i] - reference[i]) * sign for i in shared}
    out: dict = {"n": len(shared), "delta": math.fsum(d.values()) / len(d) if d else None, "margin": margin}
    if len(shared) < 2:
        return {
            **out,
            "verdict": "untestable",
            "method": None,
            "p": None,
            "level": level,
            "units": len(shared),
        }
    if clusters is None and is_binary({i: arm[i] for i in shared}, {i: reference[i] for i in shared}):
        x12 = sum(1 for v in d.values() if v > 0)
        x21 = sum(1 for v in d.values() if v < 0)
        p = tango_p(x12, x21, len(shared), margin)
        return {
            **out,
            "verdict": "non-inferior" if p <= level else "not shown",
            "method": "tango",
            "p": p,
            "level": level,
            "units": len(shared),
        }
    totals, sizes = clustered(d, clusters) if clusters is not None else (list(d.values()), [1] * len(d))
    if clusters is not None and all(k == 1 for k in sizes):
        # Every cluster one item: the item-level test exactly, Tango included, as compare() promises.
        return noninferior(arm, reference, margin, higher_is_better, None, level)
    # The units a bootstrap counts: clusters of very unequal size carry less information than their number, so the
    # floor is on the effective number (sum k)^2 / sum k^2, equal to the count only when sizes are equal. With sizes
    # 1-20 and a heavy tail of cluster losses, 100 clusters (about 60 effective) erred 0.043 at a nominal 0.025.
    effective = sum(sizes) ** 2 / sum(k * k for k in sizes)
    base = {
        **out,
        "method": "bootstrap-t",
        "level": level / 2,
        "units": len(totals),
        "effective": round(effective, 1),
    }
    floor = NONINF_MIN_UNITS if len(set(sizes)) == 1 else NONINF_MIN_UNEQUAL
    base["floor"] = floor
    if effective < floor:
        return {**base, "verdict": "too few", "p": None}
    bp = bootstrap_t_p(totals, sizes, margin)
    if bp is None:  # every unit differs by the same amount: decided by that amount alone
        return {**base, "verdict": "non-inferior" if out["delta"] > -margin else "not shown", "p": None}
    return {**base, "verdict": "non-inferior" if bp <= level / 2 else "not shown", "p": bp}


def fell_by(delta: float, lower_is_better: bool) -> float:
    """How far an arm fell short of its baseline on a measure, from their mean difference (arm - baseline): positive
    when worse (above, for a measure where lower is better; below, for one where higher is), 0 when equal. A study's
    limit and an axis's `compare: mean` both read a plain comparison this way."""
    return delta if lower_is_better else -delta


def compare(
    arms: dict,
    baseline: str,
    higher_is_better: bool = True,
    neutral: bool = False,
    family: int | None = None,
    threshold: float | None = None,
    clusters: dict | None = None,
    held_ci: bool = False,
) -> dict:
    """Test every arm against `baseline` on the items both scored; Holm across the family.

    arms: {arm_id: {item_id: float}}. clusters: {item_id: cluster key}, when items come in related
    groups: p and the interval then come from one sign per cluster (`clustered`), and each row says how
    many clusters it had. Returns {"items": [...], "rows": [...]} where each row has n (shared items),
    mean, baseline_mean, delta (arm - baseline), wins/losses/ties (by direction), p, ci, threshold,
    verdict, and with clusters "clusters". An item either arm scored with a value that is not a number counts as 0, as a failed
    item does, and the row says how many (`non_finite`, `note`). `held_ci`: each row also carries `ci_held`, the
    simultaneous interval at the family's Bonferroni level (`cluster_ci` at alpha / family_size, the same for every row
    of the family). One that excludes 0 means Bonferroni rejects, so Holm does; the converse is not promised. None when
    no interval can be drawn at that level (too few units for a p to reach it). The p is the sign-flip test's; the
    interval inverts that test up to EXACT_UP_TO units and is a CR1 t interval above, so near the level they can
    disagree, and the verdict goes by the p.
    """
    base = arms.get(baseline) or {}
    # The pairs' sign-flips drawn at once in child processes first, the same p's; only when one of them resamples
    # (with clusters a pair's units can be fewer than its items, so any pair above EXACT_UP_TO items counts).
    if not _collecting() and any(
        (k := len(set(s) & set(base))) > EXACT_UP_TO and (clusters is not None or k < LARGE_SAMPLE)
        for a, s in arms.items()
        if a != baseline
    ):
        prefetch(
            lambda: compare(arms, baseline, higher_is_better, neutral, family, threshold, clusters, held_ci)
        )
    rows, pvals, tested = [], {}, {}
    for arm, scores in arms.items():
        if arm == baseline:
            continue
        both = sorted(i for i in set(scores) & set(base) if is_scored(scores[i]) and is_scored(base[i]))
        mine = {i: _counted(scores[i]) for i in both}
        theirs = {i: _counted(base[i]) for i in both}
        deltas = [mine[i] - theirs[i] for i in both]
        # The unit the test counts: an item, or with clusters a cluster's summed difference.
        if clusters is not None:
            units, sizes = clustered(dict(zip(both, deltas, strict=True)), clusters)
        else:
            units, sizes = deltas, [1] * len(deltas)
        sign = 1 if higher_is_better else -1
        row = {
            "arm": arm,
            "n": len(both),
            "mean": statistics.fmean(mine.values()) if both else None,
            "baseline_mean": statistics.fmean(theirs.values()) if both else None,
            "delta": statistics.fmean(deltas) if deltas else None,
            "wins": sum(1 for d in deltas if d * sign > 0),
            "losses": sum(1 for d in deltas if d * sign < 0),
            "ties": sum(1 for d in deltas if d == 0),
            "min_p": min_attainable_p(len(units)),
            "ci": cluster_ci(units, sizes),
            "_units": (units, sizes),
        }
        if clusters is not None:
            row["clusters"] = len(units)
        if unnumbered := [i for i in both if not (is_number(scores[i]) and is_number(base[i]))]:
            row["non_finite"] = len(unnumbered)
            row["note"] = (
                f"{len(unnumbered)} item(s) with a score that is not a number count as 0, as a failed item does"
            )
        if len(units) >= 2 and any(deltas):
            row["p"] = sign_flip_p(units)
            pvals[arm], tested[arm] = row["p"], units
        else:
            row["p"] = None
        rows.append(row)
    if pvals:
        pvals = refined(pvals, tested, min(ALPHA / max(len(pvals), family or 0), threshold or 1.0))
        for row in rows:
            row["p"] = pvals.get(row["arm"])
    verdicts = holm(pvals, family=family)
    if threshold is not None:
        # A pair opened from a page that tested many: the page's Holm threshold for this row,
        # so the verdict is the same one the page showed (family size alone loses the rank).
        verdicts = {a: (threshold, p <= threshold) for a, p in pvals.items()}
    size = max(len(pvals), family or 0)
    for row in rows:
        thr, ok = verdicts.get(row["arm"], (None, False))
        _set_verdict(row, thr, ok, higher_is_better, neutral)
        units, sizes = row.pop("_units")
        if held_ci:
            row["ci_held"] = cluster_ci(units, sizes, ALPHA / size) if size else None
    items = sorted(set().union(*(set(s) for s in arms.values()))) if arms else []
    return {"items": items, "rows": rows, "family_size": size}


def _set_verdict(row: dict, thr, ok: bool, higher_is_better: bool, neutral: bool) -> None:
    row["threshold"] = thr
    if row["p"] is None:
        row["verdict"] = "untestable" if row.get("clusters", row["n"]) < 2 else "identical"
    elif ok and neutral:  # a measurement with no better direction (length, counts)
        row["verdict"] = "significant: higher" if row["delta"] > 0 else "significant: lower"
    elif ok:
        better = (row["delta"] > 0) == higher_is_better
        row["verdict"] = "significant: better" if better else "significant: worse"
    else:
        row["verdict"] = "not significant"


def compare_by(
    arms: dict,
    baseline: str,
    groups: dict,
    higher_is_better: bool = True,
    neutral: bool = False,
    family: int | None = None,
    clusters: dict | None = None,
) -> dict:
    """`compare` within each group of items, with ONE Holm correction over every (group, arm)
    test. Breaking a comparison into k groups makes k times the chances of a false
    "significant", so the correction counts all of them, ranked together, not each group alone.

    groups: {group name: set of item ids}. Returns {"groups": [{"group", "items", "rows"}],
    "family_size"}; each row is `compare`'s, its threshold and verdict from the joint Holm.
    """
    out, pvals = [], {}
    for g, members in groups.items():
        sub = {a: {i: v for i, v in s.items() if i in members} for a, s in arms.items()}
        res = compare(sub, baseline, higher_is_better, neutral, clusters=clusters)
        for row in res["rows"]:
            if row["p"] is not None:
                pvals[(g, row["arm"])] = row["p"]
        out.append({"group": g, "items": len(set(sub.get(baseline) or {})), "rows": res["rows"]})
    verdicts = holm(pvals, family=family)
    for grp in out:
        for row in grp["rows"]:
            thr, ok = verdicts.get((grp["group"], row["arm"]), (None, False))
            _set_verdict(row, thr, ok, higher_is_better, neutral)
    return {"groups": out, "family_size": max(len(pvals), family or 0)}


if __name__ == "__main__" and sys.argv[1:] == ["--family-worker"]:
    sys.exit(_family_worker())
if __name__ == "__main__" and sys.argv[1:] == ["--bootstrap-worker"]:
    sys.exit(_bootstrap_worker())
