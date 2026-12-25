"""The looks a test set allows (RFC-029): counted from the decisions written on it, each at a stricter level.

A test set is a dataset a goal declares with `role: test`, or the sealed side of a split. A look is a decision written
on it: a `dataset-unseal`, a `study-confirm`, or a promotion whose evidence was computed on it. Each carries a `look`
record: {key, number, level, set, harness}. One question is one look, whatever records it: its key is the set's items
digest, the two systems, the measure and the rule, and a decision whose key is already recorded reuses it.

Look k is tested one-sided at α·6/(π²k²) (α = 2.5%; 1.52%, 0.38%, 0.17%, ...; the sum over every look is α). Past the
protective limit (10, or a goal's `test_looks`), a look needs the person running the command to consent; an agent
cannot.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any

from evaluation_harness import _common, _store
from evaluation_harness.model.datasets import record_file

ALPHA = 0.025
LIMIT = 10


def level(k: int) -> float:
    """Look k's one-sided level: α·6/(π²k²)."""
    return ALPHA * 6 / (math.pi**2 * k * k)


def _record(dataset_id: str, data: Path | None = None) -> dict[str, Any]:
    p = record_file(dataset_id, data)
    if not _store.is_file(p):
        return {}
    try:
        doc = json.loads(_store.read_text(p, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def test_role_goals(dataset_id: str, data: Path | None = None) -> list[dict[str, Any]]:
    """The goals that declare this dataset with `role: test`, in the project's or in `data`'s."""
    from evaluation_harness.model import goals as model_goals  # noqa: PLC0415

    out = []
    for g in _common.load_goals(None if data is None else model_goals.GOAL.under(data).base()).values():
        for d in g.get("datasets") or []:
            if isinstance(d, dict) and d.get("dataset_id") == dataset_id and d.get("role") == "test":
                out.append(g)
    return out


def is_test_set(dataset_id: str | None, data: Path | None = None) -> bool:
    """Whether a dataset is a test set: a goal's `role: test`, or a sealed side of a split."""
    if not dataset_id:
        return False
    return bool(_record(dataset_id, data).get("sealed")) or bool(test_role_goals(dataset_id, data))


def digest(dataset_id: str, data: Path | None = None) -> str:
    """The set's items digest: what owns its looks (a run on part of it spends the same budget)."""
    from evaluation_harness import _seal  # noqa: PLC0415

    return _seal.items_digest(_record(dataset_id, data).get("items") or [])


def limit(dataset_id: str, data: Path | None = None) -> int:
    """The protective limit: the smallest `test_looks` of the goals that test on the set, else 10."""
    ks = [
        int(g["test_looks"])
        for g in test_role_goals(dataset_id, data)
        if isinstance(g.get("test_looks"), int)
    ]
    return min(ks) if ks else LIMIT


def key(dataset_id: str, a: str, b: str, measure: str | None, rule: str, data: Path | None = None) -> str:
    """One question on a set: its digest, the two systems, the measure, the rule."""
    body = json.dumps([digest(dataset_id, data), a, b, measure or "", rule], sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def question(dataset_id: str, a: str, b: str, measure: str | None, rule: str, margin: float | None) -> str:
    """The key a confirmation takes: `key`, unless a confirmation of that question was already made with another margin.
    "No worse by 0.02" and "no worse by 0.10" are two questions: asked under one key, the second read the same items
    again at the first one's level, with a bar moved after its answer was seen."""
    from evaluation_harness.model import studies as model_studies  # noqa: PLC0415

    k = key(dataset_id, a, b, measure, rule)
    if margin is None or rule != "noninferiority":
        return k
    was = [
        float(c["margin"])
        for c in model_studies.confirms(check_format=False)
        if (c.get("look") or {}).get("key") == k and c.get("margin") is not None
    ]
    if not was or float(margin) in was:
        return k
    return key(dataset_id, a, b, measure, f"{rule} by {float(margin):g}")


def recorded(dataset_id: str, data: Path | None = None) -> list[dict[str, Any]]:
    """Every look recorded on the set, oldest first: from its unseals, the baselines' evidence and studies' confirms."""
    d = digest(dataset_id, data)
    found: list[dict[str, Any]] = []
    for u in _record(dataset_id, data).get("unsealed") or []:
        if isinstance(u.get("look"), dict):
            found.append(
                {
                    **u["look"],
                    "what": f"dataset-unseal {u.get('system_id')}",
                    "actor": u.get("actor"),
                    "at": u.get("at"),
                }
            )
    from evaluation_harness import _baselines  # noqa: PLC0415
    from evaluation_harness.model import studies as model_studies  # noqa: PLC0415

    for v in _baselines.all_versions(data):
        look = ((v.get("evidence") or {}).get("look")) if isinstance(v.get("evidence"), dict) else None
        if isinstance(look, dict) and look.get("set") == d:
            found.append(
                {
                    **look,
                    "what": f"run-promote {v.get('promoted_from')}",
                    "actor": v.get("actor"),
                    "at": v.get("promoted_at"),
                }
            )
    for c in model_studies.confirms(data, check_format=False):
        look = c.get("look")
        if isinstance(look, dict) and look.get("set") == d:
            found.append(
                {
                    **look,
                    "what": f"study-confirm {c.get('study')}",
                    "actor": c.get("actor"),
                    "at": c.get("at"),
                }
            )
    found.sort(key=lambda x: (int(x.get("number") or 0), str(x.get("at") or "")))
    return found


def next_number(dataset_id: str, k: str | None = None, data: Path | None = None) -> tuple[int, bool]:
    """(the number a look with key `k` takes, whether it reuses a recorded one)."""
    seen: dict[str, int] = {}
    for x in recorded(dataset_id, data):
        seen.setdefault(str(x.get("key")), int(x.get("number") or 0))
    if k is not None and k in seen:
        return seen[k], True
    return len(seen) + 1, False


@contextlib.contextmanager
def taking(dataset_id: str, k: str, consent: bool = False):
    """A look on the set, under its lock (`dataset:<id>`, RFC-026) while the caller writes the record that carries
    it, so two commands on one clone never take one number. Yields the `look` record to store. Refused past the
    limit without the person's consent; an agent's consent is refused."""
    from evaluation_harness import _actor, _jobs  # noqa: PLC0415

    lock = f"dataset:{dataset_id}"
    held = lock in (os.environ.get("EVH_LOCKS") or "").split(",")
    ctx = (
        contextlib.nullcontext()
        if held
        else _jobs.holding([(lock, True)], f"pid {os.getpid()}", _jobs.say_waiting)
    )
    with ctx:
        number, reused = next_number(dataset_id, k)
        lim = limit(dataset_id)
        if not reused and number > lim:
            if not consent:
                _common.die(
                    f"{dataset_id} has had {number - 1} look(s), its limit is {lim}: look {number} would be tested at "
                    f"{level(number):.4%}. Fresh items are the way out; to look again anyway, the person running the "
                    "command passes --confirm-extra-look",
                    "not-allowed",
                )
            if _actor.actor().get("type") == "agent":
                _common.die(
                    "--confirm-extra-look is the person's own consent: an agent cannot give it (RFC-029)",
                    "not-allowed",
                )
        from evaluation_harness._version import __version__  # noqa: PLC0415

        yield {
            "key": k,
            "number": number,
            "level": level(number),
            "set": digest(dataset_id),
            "dataset_id": dataset_id,
            "harness": __version__,
            "reused": reused,
            "beyond_limit": number > lim,
        }


def summary(dataset_id: str, data: Path | None = None) -> dict[str, Any]:
    """A set's looks: each recorded, the next number and level, the limit."""
    looks = recorded(dataset_id, data)
    n, _ = next_number(dataset_id, data=data)
    return {
        "dataset_id": dataset_id,
        "test_set": is_test_set(dataset_id, data),
        "looks": looks,
        "next": n,
        "next_level": level(n),
        "limit": limit(dataset_id, data),
    }


def double_spent(dataset_id: str, data: Path | None = None) -> list[tuple[int, list[str]]]:
    """Numbers two different keys took (two clones deciding at once): what validate V25 reports."""
    by: dict[int, set[str]] = {}
    for x in recorded(dataset_id, data):
        by.setdefault(int(x.get("number") or 0), set()).add(str(x.get("key")))
    return [(n, sorted(ks)) for n, ks in sorted(by.items()) if len(ks) > 1]


def said(dataset_id: str, data: Path | None = None) -> str | None:
    """A test set's looks in one line, for its goals' pages and `evh goal list`; None for any other dataset."""
    if not is_test_set(dataset_id, data):
        return None
    s = summary(dataset_id, data)
    taken = len({x.get("key") for x in s["looks"]})
    return (
        f"test set: {taken} look(s) of {s['limit']}; a decision here is look {s['next']}, one-sided at "
        f"{s['next_level']:.4%}"
        " (evh heldout looks)"
    )
