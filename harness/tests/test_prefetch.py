#!/usr/bin/env python3
"""Bootstrap-t's drawn at once in child processes, the same p's (PLAN_0.8.0 S2: cheaper resampling below 10,000).

    python tests/test_prefetch.py

S2's re-measure left a 50-arm catalog at 1,000 items at 146 s, its 47 bootstrap-t's drawn one after another.
`stats.prefetch(calls)` runs the calls once to learn which they draw, draws those in child processes and keeps them.
Checked: the p's equal the ones drawn here one by one, bit for bit, items and clusters; the children ran at the same
time (each child's input is written before any output is read); a test already kept is not drawn again; nothing runs
in parallel below PARALLEL_FROM, inside another prefetch, or with one test; a child that cannot start or fails leaves
the tests to be drawn here as before; sign-flips from a fresh generator are drawn the same way; an error in
the look ahead stays in it. A goal's decision with and without it: the S2 bench (PLAN_0.8.0). A family's sign-flips
(family_test's one stream) summed in children from the states each opponent starts at: the same p's as in order.
"""

import math
import os
import random
import shutil
import statistics
import sys
import tempfile
import threading
from itertools import chain, compress
from pathlib import Path
from typing import IO, Any, cast

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
os.environ["EVH_P_CACHE"] = ""
os.environ["EVH_WORKERS"] = "4"  # children whatever the machine; the cap itself is checked at the end
from evaluation_harness import stats  # noqa: E402
from evaluation_harness._check import check, summary  # noqa: E402

DRAWS = 1500
rng = random.Random(11)
cases = [([rng.gauss(0.01 * j, 0.3) for _ in range(600)], [1] * 600, 0.02) for j in range(4)]
ks = [rng.randint(1, 6) for _ in range(150)]
cases.append(([sum(rng.gauss(0, 1) for _ in range(k)) for k in ks], ks, 0.1))


def draw_all() -> list:
    return [stats.bootstrap_t_p(t, s, m, draws=DRAWS) for t, s, m in cases]


def fresh() -> None:
    stats._KEPT.clear()


fresh()
here = draw_all()

# What the children did is read from the calls, not from a clock: a stopwatch on this phase against one on the
# one-by-one phase failed when the machine's load came between the two (3.6 s against 2.4 s, 2026-11-22). They ran at
# the same time if every child had its input before any output was read from any (else each would have run alone).
events: list[tuple[str, int]] = []
_Popen = stats.subprocess.Popen


class _Spy:
    def __init__(self, f, pid: int) -> None:
        self._f, self._pid = f, pid

    def close(self):
        events.append(("closed", self._pid))
        return self._f.close()

    def read(self, *a):
        events.append(("read", self._pid))
        return self._f.read(*a)

    def __getattr__(self, name):
        return getattr(self._f, name)


class _SpyPopen(_Popen):
    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        # The spies pass every call through to the pipe they wrap; mypy sees only that they are not an IO.
        self.stdin, self.stdout = (
            cast(IO[Any], _Spy(self.stdin, self.pid)),
            cast(IO[Any], _Spy(self.stdout, self.pid)),
        )


fresh()
stats.PARALLEL_FROM = 0
stats.subprocess.Popen = _SpyPopen  # type: ignore[misc]
try:
    n = stats.prefetch(draw_all)
finally:
    stats.subprocess.Popen = _Popen  # type: ignore[misc]
check(f"all {len(cases)} drawn in child processes", n == len(cases), n)
check("then read back: the same p's bit for bit, items and clusters", draw_all() == here, (draw_all(), here))
kinds_seen = [k for k, _ in events]
check(
    f"the children ran at the same time ({kinds_seen.count('closed')} processes, every input closed before any output was read)",
    kinds_seen.count("closed") == 4 and "read" in kinds_seen and kinds_seen.index("read") == 4,
    events,
)
check("kept tests are not drawn again", stats.prefetch(draw_all) == 0)

flips = [[rng.gauss(0.01 * j, 0.3) for _ in range(800)] for j in range(4)]


def flip_all() -> list:
    return [stats.sign_flip_p(d, permutations=3000) for d in flips]


stats._P.clear()
flipped = flip_all()
stats._P.clear()
n = stats.prefetch(flip_all)
check("sign-flips from a fresh generator: drawn in child processes too", n == len(flips), n)
check("... and read back the same, bit for bit", flip_all() == flipped, (flip_all(), flipped))

# A worker given several sign-flips of one length sums them together (_count_hits_together): every p is the one drawn
# alone. Rows that stress the whole-number sums: floats of very different size, 0/1 differences (ties with the bound),
# all zero, one value throughout, a row whose every value is negative; beside them other lengths, a clustered
# bootstrap-t and a length that is exact, in one batch.
mixed: list[list] = [
    [rng.gauss(0.02, 0.3) for _ in range(90)],
    [rng.gauss(0, 1) * 10.0 ** rng.randint(-12, 9) for _ in range(90)],
    [float(rng.choice((-1, 0, 0, 1))) for _ in range(90)],
    [rng.choice((-1, 0, 1)) for _ in range(90)],
    [0.0] * 90,
    [0.1] * 90,
    [-abs(rng.gauss(0.1, 0.1)) for _ in range(90)],
    [rng.gauss(0.05, 0.3) for _ in range(41)],
    [rng.gauss(0.05, 0.3) for _ in range(41)],
    [rng.gauss(0.05, 0.3) for _ in range(12)],
]
jobs: list[dict] = [{"kind": "sf", "d": [float(x).hex() for x in d], "n": 2500, "s": 5} for d in mixed]
t, s, m = cases[-1]
jobs.insert(3, {"kind": "bt", "t": [float(x).hex() for x in t], "k": s, "m": float(m).hex(), "d": 300})
batch = [p.hex() for p in stats._drawn_batch(jobs)]
stats._P.clear()
alone = [stats._drawn(j).hex() for j in jobs]
check(
    "a batch summed together gives each test the p it has alone, bit for bit", batch == alone, (batch, alone)
)
odd = [{**jobs[0], "d": [math.nan.hex(), *jobs[0]["d"][1:]]}, jobs[1], jobs[2]]
stats._P.clear()
check(
    "a batch with a value that is not finite is drawn one by one",
    [p.hex() for p in stats._drawn_batch(odd)] == [stats._drawn(j).hex() for j in odd],
)

fresh()
check(
    "an error in the look ahead (a stand-in p met code it breaks) does not reach the caller; what it saw is drawn",
    stats.prefetch(lambda: (draw_all(), 1 / 0)) == len(cases) and draw_all() == here,
)

fresh()
stats.PARALLEL_FROM = 10**12
check("below PARALLEL_FROM nothing runs in parallel", stats.prefetch(draw_all) == 0 and not stats._KEPT)
stats.PARALLEL_FROM = 0
fresh()
one = cases[0]
check(
    "one test is drawn here",
    stats.prefetch(lambda: stats.bootstrap_t_p(one[0], one[1], one[2], draws=DRAWS)) == 0 and not stats._KEPT,
)
inner: list = []
check(
    "a prefetch inside a prefetch draws nothing itself",
    stats.prefetch(lambda: inner.append(stats.prefetch(draw_all))) == len(cases) and inner == [0],
    inner,
)

fresh()
real = sys.executable
sys.executable = "/nonexistent/python"
try:
    check(
        "a child that cannot start: nothing drawn in parallel",
        stats.prefetch(draw_all) == 0 and not stats._KEPT,
    )
finally:
    sys.executable = real
check("... and the tests are drawn here, the same p's", draw_all() == here)

tmp = Path(tempfile.mkdtemp(prefix="evh-prefetch-"))
for name, body in (
    ("exits non-zero", "cat >/dev/null; exit 3"),
    ("prints no answer", "cat >/dev/null; echo '[1'"),
):
    fake = tmp / "python"
    fake.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    fake.chmod(0o755)
    fresh()
    sys.executable = str(fake)
    try:
        check(f"a child that {name}: nothing kept from it", stats.prefetch(draw_all) == 0 and not stats._KEPT)
    finally:
        sys.executable = real
    check("... and the tests are drawn here, the same p's", draw_all() == here)
shutil.rmtree(tmp)

# How many workers: a container's CPU quota counts, not the host's cores (the deployment runs at cpus 0.5).
del os.environ["EVH_WORKERS"]
cores = stats.cpus()
real_read = stats._read
files: dict = {}
stats._read = lambda path: files.get(path, "")
try:
    for name, given, want in (
        ("no quota (cgroup v2 says max)", {"/sys/fs/cgroup/cpu.max": "max 100000\n"}, cores),
        ("a quota of 0.5 CPU: nothing in parallel", {"/sys/fs/cgroup/cpu.max": "50000 100000\n"}, 1),
        ("a quota of 2 CPUs", {"/sys/fs/cgroup/cpu.max": "200000 100000\n"}, min(2, cores)),
        (
            "cgroup v1, no quota (-1)",
            {
                "/sys/fs/cgroup/cpu/cpu.cfs_quota_us": "-1\n",
                "/sys/fs/cgroup/cpu/cpu.cfs_period_us": "100000\n",
            },
            cores,
        ),
        (
            "cgroup v1, a quota of 0.5 CPU",
            {
                "/sys/fs/cgroup/cpu/cpu.cfs_quota_us": "50000\n",
                "/sys/fs/cgroup/cpu/cpu.cfs_period_us": "100000\n",
            },
            1,
        ),
    ):
        files.clear()
        files.update(given)
        check(f"workers: {name}: {want}", stats.workers_allowed() == want, stats.workers_allowed())
    files.clear()
    files["/sys/fs/cgroup/cpu.max"] = "50000 100000\n"
    fresh()
    check(
        "under 0.5 CPU the tests are drawn here, not in children",
        stats.prefetch(draw_all) == 0 and not stats._KEPT,
    )
finally:
    stats._read = real_read


# ── a sign-flip's hits on exact integers: the count the fsum formula gives, pattern for pattern ──────────────────────
def fsum_hits(deltas, a, signs):
    """The formula sign_flip_p used before (2026-11-11): the kept deltas and the flipped ones negated, fsum, / n."""
    neg = [-d for d in deltas]
    flip = bytes.maketrans(b"\x00\x01", b"\x01\x00")
    return sum(
        1
        for k in signs
        if abs(math.fsum(chain(compress(deltas, k), compress(neg, k.translate(flip)))) / len(deltas)) >= a
    )


hr = random.Random(5)
kinds = {
    "gaussian": [hr.gauss(0, 1) for _ in range(301)],
    "0/1 steps (ties at the threshold)": [float(hr.choice((-1, 0, 1))) for _ in range(64)],
    "tenths": [round(hr.uniform(-1, 1), 1) for _ in range(97)],
    "1e-12 to 1e6": [hr.gauss(0, 1) * 10 ** hr.randint(-12, 6) for _ in range(80)],
    "halves, all the same size": [hr.choice((0.5, -0.5)) for _ in range(40)],
    "ints": [hr.randint(-3, 3) for _ in range(120)],
}
bad_counts = {}
for name, d in kinds.items():
    sr = random.Random(9)
    signs = [stats._draw(sr, len(d)) for _ in range(4000)]
    a = abs(statistics.fmean(d))
    if stats._count_hits(d, a, iter(signs)) != fsum_hits(d, a, signs):
        bad_counts[name] = (stats._count_hits(d, a, iter(signs)), fsum_hits(d, a, signs))
check(
    "a sign-flip's hits on exact integers: the fsum formula's count, for every kind of data",
    not bad_counts,
    bad_counts,
)

# ── whole-number scores (an adapter's 1-5 rating, a 0/1 as int): the floats' answers, and drawn in children ──────────
ir = random.Random(3)
ref_i = {i: ir.randint(1, 5) for i in range(150)}
arm_i = {i: max(1, min(5, ref_i[i] + ir.choice((-1, 0, 0, 1)))) for i in range(150)}
as_float = {k: float(v) for k, v in arm_i.items()}, {k: float(v) for k, v in ref_i.items()}
try:
    v_int = stats.noninferior(arm_i, ref_i, 0.2, True, None)
except AttributeError as exc:  # the contender test raised on ints before 2026-11-11
    v_int = {"verdict": f"raised {exc}"}
v_float = stats.noninferior(*as_float, 0.2, True, None)
check(
    "the contender test on whole-number scores: the floats' verdict and p (it raised AttributeError on ints)",
    (v_int.get("verdict"), v_int.get("p")) == (v_float["verdict"], v_float["p"]),
    (v_int, v_float),
)
int_deltas = [[ir.choice((-1, 0, 0, 1)) for _ in range(400)] for _ in range(4)]
fresh()
n_children = stats.prefetch(lambda: [stats.sign_flip_p(d, permutations=3000) for d in int_deltas])
check(
    "whole-number deltas are drawn in children like floats (the look-ahead dropped them, drawing them one by one)",
    n_children == len(int_deltas)
    and [stats.sign_flip_p(d, permutations=3000) for d in int_deltas]
    == [stats.sign_flip_p([float(x) for x in d], permutations=3000) for d in int_deltas],
    n_children,
)

# ── a family's sign-flips (family_test.py): one stream, its sampled opponents summed in children ─────────────────────
fam_rng = random.Random(23)
family: list[list] = [
    [fam_rng.gauss(0.05, 1) for _ in range(20)],  # exact: draws nothing
    [fam_rng.gauss(0.1, 1) for _ in range(400)],  # sampled
    [float(fam_rng.choice((-1, 0, 0, 1))) for _ in range(300)],  # sampled, 0/1 differences
    [fam_rng.gauss(0, 1) for _ in range(stats.LARGE_SAMPLE)],  # the normal limit; the stream moves past it
    [round(fam_rng.uniform(-1, 1), 1) for _ in range(250)],  # sampled, after the large one
    [fam_rng.randint(-3, 3) for _ in range(200)],  # sampled, ints
]
PERMS = 3000


def serial() -> list:
    """The loop family_test.py ran before: one generator, each opponent in order."""
    r = random.Random(stats.SEED)
    out = []
    for j, u in enumerate(family):
        later = any(stats.p_method(len(x)) == "sampled" for x in family[j + 1 :])
        out.append(stats.sign_flip_p(u, permutations=PERMS, rng=r, advance=later))
    return out


fam_want = serial()
os.environ["EVH_WORKERS"] = "4"
real_from, real_popen, real_floor = stats._sampled_from_state, stats.subprocess.Popen, stats.PARALLEL_FROM
here_drawn: list = []


def counted(*a):
    here_drawn.append(1)
    return real_from(*a)


stats._sampled_from_state = counted
stats.PARALLEL_FROM = 1
try:
    fam_got = stats.sign_flip_family(family, PERMS, stats.SEED)
    check(
        "a family in children: every p the one-stream loop gives, bit for bit (exact, sampled, 0/1, ints, a normal "
        "limit between), and the children summed every sampled one",
        [x.hex() for x in fam_got] == [x.hex() for x in fam_want] and not here_drawn,
        (fam_got, fam_want, len(here_drawn)),
    )

    def no_child(*_a, **_k):
        raise OSError("no fork")

    stats.subprocess.Popen = no_child  # type: ignore[misc,assignment]
    here_drawn.clear()
    fam_got = stats.sign_flip_family(family, PERMS, stats.SEED)
    check(
        "no child can start: the family is drawn here, in order, the same p's (no pool left)",
        [x.hex() for x in fam_got] == [x.hex() for x in fam_want],
        fam_got,
    )
    stats.subprocess.Popen = real_popen  # type: ignore[misc]
    stats.PARALLEL_FROM = 10**12  # this file runs at 0 above
    fam_got = stats.sign_flip_family(family, PERMS, stats.SEED)
    check(
        "below PARALLEL_FROM: drawn here, the same p's",
        [x.hex() for x in fam_got] == [x.hex() for x in fam_want],
        fam_got,
    )
finally:
    stats._sampled_from_state = real_from
    stats.subprocess.Popen = real_popen  # type: ignore[misc]
    stats.PARALLEL_FROM = real_floor
    del os.environ["EVH_WORKERS"]

for value, want in (("1", 1), ("3", 3), ("x", 0)):  # 0: not a number, ignored
    os.environ["EVH_WORKERS"] = value
    got = stats.workers_allowed()
    check(f"EVH_WORKERS={value}: {want or 'ignored'}", got == want if want else got >= 1, got)
os.environ["EVH_WORKERS"] = "1"
fresh()
check("EVH_WORKERS=1 turns it off", stats.prefetch(draw_all) == 0)
del os.environ["EVH_WORKERS"]


# ── one operation's batches share one set of workers (a `children()` scope, opened by Op.call and Op.run_job) ─────────
from evaluation_harness.model.entity import Problem  # noqa: E402
from evaluation_harness.ops.registry import Op  # noqa: E402

os.environ["EVH_WORKERS"] = "4"
stats.PARALLEL_FROM = 0
spawned: list = []


class _Counted(_Popen):
    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        spawned.append(self)


def gone() -> bool:
    """Every child started is reaped and its pipes are closed."""
    return all(p.returncode is not None and p.stdin.closed and p.stdout.closed for p in spawned)


def batches() -> list:
    """Three batches, both job kinds, one after another in the same workers: what each kept, and the p's."""
    out: list = []
    for draw, cache in ((draw_all, stats._KEPT), (flip_all, stats._P), (draw_all, stats._KEPT)):
        cache.clear()
        out.append((stats.prefetch(draw), draw()))
    return out


shared_want = [(len(cases), here), (len(flips), flipped), (len(cases), here)]
stats.subprocess.Popen = _Counted  # type: ignore[misc]
try:
    with stats.children():
        with stats.children():  # an operation inside an operation: the outer one's workers
            got_batches = batches()
        alive = [p.poll() for p in spawned]
    check("in one scope: every batch drawn in children, the same p's bit for bit", got_batches == shared_want)
    check(
        "... by one set of 4 workers for the three batches, still there when an inner scope closes",
        len(spawned) == 4 and alive == [None] * 4,
        (len(spawned), alive),
    )
    check("... and none is left after the scope", gone(), [p.returncode for p in spawned])

    def core(end: str = "") -> dict:
        batches()
        if end == "refuse":
            raise Problem("no", "not-enough")
        if end == "raise":
            raise RuntimeError("boom")
        return {}

    scoped = Op("x-scoped", "read", "", "GET", "/x", "__main__:core", "", inputs={"end": {"type": "string"}})
    for way, run in (
        ("call", lambda end: scoped.call(end=end)),
        ("run_job", lambda end: scoped.run_job({"end": end})),
    ):
        for end in ("", "refuse", "raise"):
            spawned.clear()
            try:
                run(end)
                raised = ""
            except (Problem, RuntimeError) as exc:
                raised = type(exc).__name__
            check(
                f"Op.{way} ending {end or 'well'}: 4 workers for three batches, all gone",
                len(spawned) == 4
                and gone()
                and raised == {"": "", "refuse": "Problem", "raise": "RuntimeError"}[end],
                (len(spawned), [p.returncode for p in spawned], raised),
            )

    spawned.clear()
    with stats.children():
        fresh()
        stats.prefetch(draw_all)
        spawned[0].kill()
        spawned[0].wait()
        fresh()
        n = stats.prefetch(draw_all)
    check(
        "a worker that died between batches is replaced",
        n == len(cases) and draw_all() == here and len(spawned) == 5 and gone(),
        (n, len(spawned)),
    )

    spawned.clear()
    tmp = Path(tempfile.mkdtemp(prefix="evh-prefetch-"))
    (tmp / "python").write_text("#!/bin/sh\nread -r line\nexit 3\n", encoding="utf-8")
    (tmp / "python").chmod(0o755)
    with stats.children():
        fresh()
        sys.executable = str(tmp / "python")
        try:
            n = stats.prefetch(draw_all)
        finally:
            sys.executable = real
        check("a worker that dies mid-job: nothing kept, no hang", n == 0 and not stats._KEPT, n)
        check("... the tests are drawn here, the same p's", draw_all() == here)
        fresh()
        check("... and the next batch gets working ones", stats.prefetch(draw_all) == len(cases))
    check("... all of them gone", gone(), [p.returncode for p in spawned])
    shutil.rmtree(tmp)

    spawned.clear()
    both = threading.Barrier(2)

    def operation() -> None:
        with stats.children():
            stats.prefetch(draw_all)
            both.wait(60)

    fresh()
    pair = [threading.Thread(target=operation) for _ in range(2)]
    for th in pair:
        th.start()
    for th in pair:
        th.join(120)
    check(
        "two operations at once on two threads: workers of their own",
        len(spawned) == 8 and gone(),
        len(spawned),
    )
finally:
    stats.subprocess.Popen = _Popen  # type: ignore[misc]
    stats.PARALLEL_FROM = real_floor
    del os.environ["EVH_WORKERS"]

sys.exit(summary())
