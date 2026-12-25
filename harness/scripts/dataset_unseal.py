"""Open a sealed side of a split to one candidate, named in advance (the fleet's feedback 29).

    evh heldout unseal triage_v1_test --system candidate_test_v1 --reason "the tuned filter, frozen on validation"

The system must carry a hypothesis (ADR-0025) committed before now: the candidate and what it is compared with are
named before anything is read from the held-out side. The unseal opens the dataset to that system and to the system
its hypothesis is against, and records the look: when, why, the hypothesis and the commit that named it. Every other
system is still refused. Each unseal is one look at the held-out side.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from evaluation_harness import _hypothesis, _seal, _store
from evaluation_harness._common import DATASETS, dataset_id_ok, die, load_dataset, now, write_json


def _head(config_path: Path) -> dict:
    """The commit the working tree is at, as a run's build names it (the hypothesis must be in its history)."""
    from evaluation_harness._fingerprint import _git  # noqa: PLC0415

    ref = _git(Path(config_path).resolve().parent, "rev-parse", "HEAD")
    return {"source": "git", "ref": ref} if ref else {}


def body(
    *,
    dataset_id: str,
    system: str,
    reason: str,
    confirm_extra_look: bool,
) -> dict[str, Any]:
    """Open a sealed dataset to a candidate system; the look is recorded with it."""
    ds_id = dataset_id_ok(dataset_id)
    from evaluation_harness._actor import require_named  # noqa: PLC0415

    who = require_named("evh heldout unseal")
    doc = load_dataset(ds_id)
    if not doc.get("sealed"):
        die(f"{ds_id} is not sealed (dataset-split --seal seals a test side)", "not-allowed")
    if len(reason.split()) < 3:
        die("--reason is a sentence: why this candidate, and why now?", "bad-argument")
    ids = _hypothesis.system_ids()
    path = ids.get(system)
    if path is None:
        die(f"--system {system}: no system with that id (evh system list)", "not-found")
    cfg = yaml.safe_load(_store.read_text(path, encoding="utf-8")) or {}
    hyp = _hypothesis.of(cfg)
    if not hyp:
        die(
            f"{system} names no hypothesis: write one in it (against, measure, direction, statement; "
            "ADR-0025) and commit it, so the comparison is named before the held-out side is read",
            "not-allowed",
        )
    bad = _hypothesis.problems(cfg, path, ids)
    if bad:
        die(f"{system}: " + "; ".join(bad), "invalid-file")
    # The project's database keeps its systems out of git (RFC-025): no commit can speak for one, so the unseal
    # itself, timestamped before any run it allows, is the naming in advance, and the look says so.
    if _store.sqlite() and _store.rel(path) is not None:
        named = {
            "named": None,
            "commit": None,
            "why": "the system is in the project's database, not in git",
        }
    else:
        named = _hypothesis.named_before(path, hyp, _head(path), now())
        if named.get("named") is not True:
            die(
                f"{system}'s hypothesis is not committed: {named.get('why')}. Commit the system first.",
                "not-allowed",
            )
    opened = sorted({system, str(hyp["against"])} - _seal.opened_for(doc))
    # Each unseal is a look at the set (RFC-029): numbered under the set's lock while it is written, its level
    # the look's; the question is the candidate against its hypothesis's arm, on its measure, in its direction.
    from evaluation_harness import _looks  # noqa: PLC0415

    rule = "noninferiority" if hyp.get("direction") == "no-worse" else "superiority"
    k = _looks.key(ds_id, system, str(hyp["against"]), hyp.get("measure"), rule)
    with _looks.taking(ds_id, k, consent=confirm_extra_look) as taken:
        doc = load_dataset(ds_id)
        entry = {
            "system_id": system,
            "at": now(),
            "reason": reason,
            "hypothesis": hyp,
            "commit": named.get("commit") or "not determinable",
            "actor": who,
            "look": {x: v for x, v in taken.items() if x != "reused"},
        }
        doc["unsealed"] = [*(doc.get("unsealed") or []), entry]
        write_json(DATASETS / f"{ds_id}.json", doc)
    return {
        "dataset_id": ds_id,
        "system": system,
        "against": str(hyp["against"]),
        "look_number": taken["number"],
        "level": taken["level"],
        "commit": named.get("commit"),
        "why": named.get("why"),
        "newly_opened": opened,
        "opened": sorted(_seal.opened_for(doc) | set(opened)),
    }


def say_unseal(result: dict[str, Any]) -> str:
    """The look's level, the systems the side is now open to, and what named the comparison in advance."""
    n = result["look_number"]
    out = [f"  look {n}: decisions on it are tested one-sided at {result['level']:.4%} (evh heldout looks)"]
    out.append(
        f"data/datasets/{result['dataset_id']}.json  unsealed for {result['system']} against {result['against']} "
        + (
            f"(look {n} at this held-out side; hypothesis committed {str(result['commit'])[:8]})"
            if result["commit"]
            else f"(look {n} at this held-out side; {result['why']}: this unseal names it in advance)"
        )
    )
    if result["newly_opened"]:
        out.append(f"  now open to: {', '.join(result['opened'])}")
    return "\n".join(out)
