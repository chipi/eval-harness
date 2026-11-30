#!/usr/bin/env python3
"""A refresh that lands while an answer is computed from the old data leaves no old answer behind.

    python tests/test_cache_clear_race.py

`answer` computes outside the cache's lock and keeps the result after; `refresh` clears the caches. Each case holds a
compute on an event, refreshes the data meanwhile, lets the compute finish, and asks again: the second answer is of the
new data. The caches `cache_clear` empties share the shape, so each is held the same way: the kept answers, the
arms' scores and the known arms (both per-process `lru_cache`s of the comparison).
"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation_harness import catalog_serve as cs
from evaluation_harness._check import check, summary
from evaluation_harness.model import compare as comp


class Adapter:
    """The data is `value`; a read of it stops at `gate` once `armed`, having read the value first (the old data)."""

    def __init__(self) -> None:
        self.value = "old"
        self.armed = False
        self.reading = threading.Event()
        self.gate = threading.Event()

    def refresh(self) -> None:
        pass

    def _read(self) -> str:
        got = self.value
        if self.armed:
            self.armed = False
            self.reading.set()
            assert self.gate.wait(30), "the held read was never released"
        return got

    def scores(self, arm: str, rescore: bool = False) -> dict:
        return {"v": self._read()}

    def arms(self) -> list:
        return [self._read()]

    def arms_of(self, path: str) -> list:
        return [path]

    def references(self) -> list:
        return []


def raced(adapter: Adapter, ask) -> tuple:
    """(what the held call answered, what the next call answers) when the data changed and the caches were cleared
    while the first was reading."""
    adapter.armed = True
    adapter.reading.clear()
    adapter.gate.clear()
    out: list = []
    t = threading.Thread(target=lambda: out.append(ask()))
    t.start()
    assert adapter.reading.wait(30), "the call never reached its read"
    adapter.value = "new"
    cs.refresh()
    adapter.gate.set()
    t.join(30)
    return out[0], ask()


a = Adapter()
cs.set_adapter(a)  # type: ignore[arg-type]  # a stand-in with the reads the caches make
cs.refresh()

# the answers: compare is replaced by a read of the adapter, as the real one is a read of the data
cs.compare = lambda params: {"data": a._read()}
held, after = raced(a, lambda: cs.answer("/api/compare", "x=1"))
check("an answer computed across a refresh is the one asked for", b"old" in held[1], held)
check("the next answer is of the new data, not the old one kept after the clear", b"new" in after[1], after)

# the scores
a.value = "old"
cs.refresh()
held, after = raced(a, lambda: comp._scores("arm", False))
check("scores read across a refresh are returned to their caller", held == {"v": "old"}, held)
check("the next read of the scores is of the new data", after == {"v": "new"}, after)

# the known arms
a.value = "old"
cs.refresh()
held, after = raced(a, lambda: comp._known()[0])
check("arms read across a refresh are returned to their caller", "old" in held, held)
check("the next read of the arms is of the new data", "new" in after and "old" not in after, after)

# no refresh: what was kept is still kept (the cache still caches)
a.value = "kept"
cs.refresh()
first = cs.answer("/api/compare", "y=1")
a.value = "changed"
check("an answer with no refresh meanwhile is kept", cs.answer("/api/compare", "y=1") == first, first)
n = comp._scores_at.cache_info().currsize
comp._scores("again", False)
comp._scores("again", False)
check(
    "the scores are kept by their arm",
    comp._scores_at.cache_info().currsize == n + 1,
    comp._scores_at.cache_info(),
)

sys.exit(summary())
