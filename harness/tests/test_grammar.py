#!/usr/bin/env python3
"""The command line's grammar as data (RFC-043 step 1): contexts, domains, standard verbs, root verbs, and the map from
each command to its command lines.

    python tests/test_grammar.py

Every command is in the map once and becomes a root verb or `<domain> <verb>`, the domain in one context; no two
commands become one line; every domain and root verb is used; a standard verb's operations are of its kinds; each
setting's history is its domain's `history`. Each rule is shown to fail on a map planted with exactly that defect.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluation_harness._check import check, summary
from evaluation_harness.cli import COMMANDS
from evaluation_harness.ops import OPS, grammar
from evaluation_harness.ops.records import _HISTORY

KINDS = {name: (OPS[name].kind if name in OPS else None) for name in COMMANDS}

found = grammar.problems(KINDS, grammar.COMMAND_LINES)
check("the commands have no problem with the grammar", not found, found)
check(
    "every command's id is its line (step 3): `<domain>-<verb>`, a root verb, `check-env`, the shared `history`",
    set(COMMANDS) == set(grammar.COMMAND_LINES)
    and {"run-create", "dataset-leaderboard", "check", "history", "stats-pair", "view-chart"} <= set(OPS)
    and "check-env" in COMMANDS
    and "job-start" in COMMANDS,
    sorted(set(COMMANDS) ^ set(grammar.COMMAND_LINES))[:12],
)
check(
    "each name of 0.9.0 has its new id",
    grammar.RENAMED["leaderboard"] == "dataset-leaderboard"
    and grammar.RENAMED["setting-history"] == "history"
    and grammar.RENAMED["env-check"] == "check-env"
    and grammar.RENAMED["dataset-create"] == "dataset-create"
    and set(grammar.RENAMED.values()) == set(COMMANDS),
    [grammar.RENAMED.get(c) for c in ("leaderboard", "history", "check-env")],
)
check(
    "the six contexts of RFC-043, 30 domains, each in one context",
    len(grammar.CONTEXTS) == 6
    and len(grammar.domains()) == 30
    and sum(len(ds) for _, _, ds in grammar.CONTEXTS) == 30,
    (len(grammar.CONTEXTS), len(grammar.domains())),
)
check(
    "162 commands become 167 lines: history in seven domains, validate and env-check one check",
    len(grammar.MAP) == 162
    and len({line.split(" --")[0] for lines in grammar.MAP.values() for line in lines}) == 167,
    len(grammar.MAP),
)
check(
    "each setting's history is its domain's history",
    grammar.MAP["setting-history"] == tuple(f"{kind} history" for kind in _HISTORY),
    grammar.MAP["setting-history"],
)
check(
    "the decisions the owner made: run create, the project's verbs at the root, one view domain",
    grammar.MAP["run"] == ("run create",)
    and grammar.MAP["validate"] == ("check",)
    and grammar.MAP["env-check"] == ("check --env",)
    and grammar.MAP["chart"] == ("view chart",),
    [grammar.MAP[c] for c in ("run", "validate", "env-check", "chart")],
)


# ── each rule fails on the defect it guards ────────────────────────────────────────────────────────────────────────
def planted(**changes):
    mapping = dict(grammar.COMMAND_LINES)
    for old, new in changes.items():
        if new is None:
            mapping.pop(old.replace("_", "-"))
        else:
            mapping[old.replace("_", "-")] = new
    return grammar.problems(KINDS, mapping)


def says(found, *words):
    return any(all(w in p for w in words) for p in found)


check(
    "a command left out of the map is named",
    says(planted(dataset_create=None), "dataset-create", "not in the map"),
)
check(
    "a command the map has but evh lacks is named",
    says(planted(nosuch=("dataset nosuch",)), "nosuch", "no such command"),
)
check("an unknown domain is named", says(planted(dataset_create=("datasets create",)), "datasets", "domain"))
check(
    "a line of three words is named",
    says(planted(dataset_create=("dataset make new",)), "dataset make new", "shape"),
)
check("an unknown root verb is named", says(planted(check=("verify",)), "verify", "root verb"))
check(
    "two commands on one line are named",
    says(planted(dataset_list=("dataset show",)), "dataset show", "twice"),
)
check(
    "a domain with no command is named",
    says(
        planted(tag_list=("dataset tags",), tag_show=("dataset tag",)),
        "tag",
        "no command",
    ),
)
check(
    "a root verb with no command is named",
    says(planted(search=("dataset find",)), "search", "root verb", "no command"),
)
check(
    "a standard verb on an operation of another kind is named",
    says(
        planted(dataset_materialize=("dataset show",), dataset_show=("dataset view",)), "dataset show", "work"
    ),
)
check("a verb not in kebab case is named", says(planted(dataset_card=("dataset Card",)), "Card"))
check(
    "an id that is not its line is named",
    says(
        grammar.problems(
            {**{c: k for c, k in KINDS.items() if c != "dataset-card"}, "dataset-cards": "read"},
            {
                **{c: ls for c, ls in grammar.COMMAND_LINES.items() if c != "dataset-card"},
                "dataset-cards": ("dataset card",),
            },
        ),
        "dataset-cards",
        "its line",
    ),
)

sys.exit(summary())
