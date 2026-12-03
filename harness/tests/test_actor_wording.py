"""Who acted, in words, wherever a record's actor is shown (RFC-027; the fleet's G6, 2026-11-18).

Each text a command prints and each catalog page that shows an actor goes through `_actor.said`, so an agent is named
with the person it acted for, everywhere alike.

    python tests/test_actor_wording.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation_harness._actor import said
from evaluation_harness._check import check, summary

ANA = {"type": "person", "name": "ana", "from": "flag"}
BOT = {"type": "agent", "name": "triage-bot", "for": "ana", "from": "environment"}
FOR_ANA = "triage-bot for ana"

check(
    "said: a person by name; an agent with whom it acted for; none or nameless '?'",
    said(ANA) == "ana" and said(BOT) == FOR_ANA and said(None) == "?" and said({"type": "person"}) == "?",
    [said(ANA), said(BOT), said(None), said({"type": "person"})],
)


def shown(name: str, text: str) -> None:
    check(
        f"{name}: an agent's record names the agent and whom it acted for",
        FOR_ANA in text and "'name': 'triage-bot'" not in text,
        text[-500:],
    )


from evaluation_harness.ops.datasets import say_label_set  # noqa: E402

shown(
    "label-show",
    say_label_set(
        {"set": "g", "items": 3, "folder": "data/labels/d/g", "references": [], "record": {"actor": BOT}}
    ),
)

from evaluation_harness.ops.records import say_baselines, say_looks  # noqa: E402

shown(
    "baselines",
    say_baselines(
        {
            "baselines": [
                {
                    "goal": "g",
                    "dataset": "d",
                    "current": 1,
                    "promoted_from": "r1",
                    "promoted_at": "2026-10-31T13:19:25Z",
                    "actor": BOT,
                    "reason": "",
                    "history": [],
                }
            ]
        }
    ),
)
shown(
    "looks",
    say_looks(
        {
            "sets": [
                {
                    "dataset_id": "d",
                    "limit": 3,
                    "next": 2,
                    "next_level": 0.025,
                    "looks": [{"key": "k", "number": 1, "level": 0.05, "what": "unseal", "actor": BOT}],
                }
            ]
        }
    ),
)

from evaluation_harness.ops.prompts import say_prompt  # noqa: E402

shown(
    "prompt-show",
    say_prompt({"versions": [{"n": 1, "id": "p@abc", "created_at": "2026-10-01", "actor": BOT, "runs": []}]}),
)

from evaluation_harness import catalog_build  # noqa: E402

shown(
    "the catalog's baseline facts",
    catalog_build._baseline_facts(None, {"version": 1, "actor": BOT, "evidence": {"compared_to": None}}),  # type: ignore[arg-type]
)
check(
    "the catalog's baseline facts: a named actor is shown by name",
    "promoted by ana" in catalog_build._baseline_facts(None, {"version": 2, "actor": ANA}),  # type: ignore[arg-type]
)

sys.exit(summary())
