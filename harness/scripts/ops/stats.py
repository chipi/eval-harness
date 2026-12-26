"""The statistics reads as operations (RFC-032 step 9): `evh dataset leaderboard`, `pair-test`, `family-test` and `rank-stability`,
each over the runs of one dataset. Their answer is what `--json` always gave, the printed lines and tables in order and
the command's named results (`result.values`: the ranking and ordering test per reference, the test's p and verdict);
the command line prints them as it always printed them, a table fitted to the terminal."""

from __future__ import annotations

from typing import Any

from evaluation_harness.ops import said, shapes
from evaluation_harness.ops.refusing import refusing
from evaluation_harness.ops.registry import Op

_S = "evaluation_harness.ops.stats"
_STR = {"type": "string"}
_ASC = {"type": "boolean", "description": "lower is better (default: inferred from the metric and the runs)"}
_DESC = {"type": "boolean", "description": "higher is better, whatever the runs declare"}
_LABEL = {
    "type": "string",
    "description": 'the arm label the runs are read under (default: "", the plain runs; `evh run list` shows the labels present, e.g. "repeats" or a re-score\'s)',
}
_ROUND = {"type": "string", "description": "a round of a goal (rN; ADR-0004)"}
_GOAL = {"type": "string", "description": "the goal the round belongs to, when several goals have one"}
_EXCLUDE = {"type": "string", "description": "drop items this dataset also contains"}
_ITEMS = {
    "type": "string",
    "description": "file of item_ids (one per line); restrict the test to exactly these",
}
_CLUSTER = {
    "type": "string",
    "description": "an item field whose items are not independent (one thread's comments): flip one sign per value of it, so related items count once (with round: default the goal's `cluster:`)",
}
_REDUCE = {
    "type": "string",
    "description": "how an arm's repeats make one score per item: mean (the default), majority or at_least_K, for 0/1 scores (with round: default the goal's primary.reduce)",
}
_SEED = {"type": "integer", "description": "the permutations' seed (default 20260926)"}
_RATE = {"type": ["number", "null"]}
_NAMES = {"type": "array", "items": _STR}
_NONINFERIOR = {
    "type": ["object", "null"],
    "description": "with a margin: whether a is no worse than b by more than it",
    "required": ["n", "delta", "margin", "verdict", "method", "p", "level", "units"],
    "properties": {
        "n": {"type": "integer"},
        "delta": {"type": ["number", "null"]},
        "margin": {"type": "number"},
        "verdict": {"type": "string", "description": "non-inferior, not shown, too few or untestable"},
        "method": {"type": ["string", "null"]},
        "p": {"type": ["number", "null"]},
        "level": {"type": "number"},
        "units": {"type": "integer"},
        "effective": {"type": "number", "description": "the units a bootstrap counts"},
        "floor": {"type": "integer", "description": "the fewest it needs"},
    },
}
_ORDERING = {
    "type": ["object", "null"],
    "description": "Friedman, Nemenyi and the rank probabilities; only the counts without enough paired data",
    "required": ["enough_data", "metric", "arms", "items"],
    "properties": {
        "enough_data": {"type": "boolean"},
        "metric": _STR,
        "arms": {"type": "integer"},
        "items": {"type": "integer"},
        "global_p": {"type": "number"},
        "arm_effect": {"type": "boolean"},
        "nemenyi_cd": {"type": ["number", "null"], "description": "the critical difference in ranks"},
        "rank_span": {"type": "number"},
        "pairs_total": {"type": "integer"},
        "pairwise_valid": {"type": "boolean"},
        "pairs_distinguishable": {"type": ["integer", "null"]},
        "distinguishable_pairs": {
            "type": "array",
            "items": _NAMES,
            "description": "[better, worse] pairs",
        },
        "top_n": {"type": "integer"},
        "avg_rank": shapes.keyed("per system, its average rank", {"type": "number"}),
        "rank_probabilities": shapes.keyed(
            "per system, how often it lands first, in the top and in the bottom top_n",
            {
                "type": "object",
                "required": ["first", "top", "bottom"],
                "properties": {k: {"type": "number"} for k in ("first", "top", "bottom")},
            },
        ),
        "resamples": {"type": "integer"},
    },
}
#: stats-rank-stability's answer: a row per half size (rank_stability.measure).
#: One pre-registered pair's test: the arms, the items, the delta and its p, and the verdict at the threshold.
_PAIR_TEST = {
    "type": "object",
    "required": ["a", "b", "metric", "dataset_id", "n", "delta", "p", "method", "verdict"],
    "properties": {
        "a": {"type": "string", "description": "the arm under test"},
        "b": {"type": "string", "description": "the arm it is compared against"},
        "metric": {"type": "string"},
        "dataset_id": {"type": "string"},
        "n": {
            "type": "integer",
            "description": "the items compared (each counted once, its repeats reduced)",
        },
        "items_sha256": {
            "type": "string",
            "description": "the items compared, hashed: what a promotion freezes",
        },
        "delta": {"type": "number", "description": "mean (A - B) over the items"},
        "wins": {"type": "integer"},
        "ties": {"type": "integer"},
        "p": {"type": "number", "description": "the sign-flip permutation p"},
        "min_p": {"type": "number", "description": "the smallest p these items can give"},
        "method": {"type": "string", "description": "exact or sampled"},
        "threshold": {"type": "number", "description": "the level after the family's correction"},
        "verdict": {"type": "string"},
        "run_ids_a": {"type": "array", "items": {"type": "string"}},
        "run_ids_b": {"type": "array", "items": {"type": "string"}},
        "noninferior": _NONINFERIOR,
        "look": {
            "type": ["object", "null"],
            "description": "the held-out look this test spent, when it read one",
            "required": ["level", "p_one_sided", "attainable_p", "verdict", "can_reach"],
            "properties": {
                "level": {"type": "number"},
                "p_one_sided": {"type": "number"},
                "attainable_p": {"type": ["number", "null"]},
                "verdict": {"type": "string"},
                "can_reach": {"type": "boolean", "description": "whether these items can reach the level"},
                "noninferior": _NONINFERIOR,
            },
        },
        "hypothesis": {
            "type": ["object", "null"],
            "description": "the pair's hypothesis and whether it was named in advance",
            "required": [
                "against",
                "measure",
                "direction",
                "statement",
                "named_in_advance",
                "commit",
                "why",
                "agrees",
            ],
            "properties": {
                "against": {"type": "string"},
                "measure": {"type": "string"},
                "direction": {"type": "string"},
                "statement": {"type": "string"},
                "named_in_advance": {"type": "string"},
                "commit": {"type": ["string", "null"]},
                "why": {"type": ["string", "null"]},
                "agrees": True,
            },
        },
        "with_exposed": {
            "type": ["object", "null"],
            "description": "--include-exposed: the delta with the read items kept",
            "required": ["n", "delta"],
            "properties": {"n": {"type": "integer"}, "delta": {"type": "number"}},
        },
        "direction": {
            "type": "string",
            "description": "which way is better on the metric, as the test read it",
        },
        "selection_only": {"type": "boolean", "description": "a dataset for choosing: never evidence"},
        "reduce": {"type": "string", "description": "how an arm's repeats make one score per item"},
        "repeats": shapes.keyed(
            "per arm (a's and b's system id) with repeats: how they agree, per item",
            {
                "type": "object",
                "required": ["runs", "items", "same", "item_runs"],
                "properties": {k: {"type": "integer"} for k in ("runs", "items", "same", "item_runs")},
            },
            null=True,
        ),
        "cluster": {"type": ["string", "null"], "description": "the field whose items count as one unit"},
        "clusters": {"type": ["integer", "null"], "description": "the units, with a cluster"},
        "permutations": {"type": ["integer", "null"], "description": "the sign flips drawn, when sampled"},
        "seed": {"type": "integer"},
        "correction": {"type": "string", "enum": ["none", "bonferroni"]},
        "family": {"type": "integer", "description": "the pairs tested together (Bonferroni)"},
        "alpha": {"type": "number"},
        "selection": {"type": "string", "enum": ["leader", "named"], "description": "how a was chosen"},
        "b_from_parent": {"type": "boolean", "description": "b was a's parent (b not given)"},
        "candidates": {
            "type": ["integer", "null"],
            "description": "with round: how many arms the leader was chosen among",
        },
        "cross_version": {"type": "boolean", "description": "a against b on two datasets' shared items"},
        "b_dataset_id": {"type": "string"},
        "items_shared": {"type": "integer"},
        "items_in_a_dataset": {"type": "integer"},
        "items_in_b_dataset": {"type": "integer"},
        "reference_checked": {"type": "boolean"},
        "runs_a": {"type": "integer"},
        "runs_b": {"type": "integer"},
        "averaged": {"type": "string"},
        "establishes": {"type": "string"},
        "does_not_establish": {"type": "string"},
    },
}

#: Every arm that ran on a dataset ranked, one group per reference scored against: each arm's metrics and flags, the
#: ordering test (Friedman, then Nemenyi), the frontier on quality, cost and speed, and the decision a goal reads.
_LEADERBOARD = {
    "type": "object",
    "required": ["dataset_id", "goal", "groups"],
    "properties": {
        "dataset_id": {"type": "string"},
        "goal": {
            "type": ["string", "null"],
            "description": "the goal whose view this is, when one reads the dataset",
        },
        "note": {"type": ["string", "null"]},
        "selection_only": {
            "type": "boolean",
            "description": "the dataset is a selection set: never evidence",
        },
        "groups": {
            "type": "array",
            "description": "one per reference the arms were scored against: its arms ranked, `ordering` the test (its "
            "rank_probabilities per arm), `frontier`, `decision`",
            "items": {
                "type": "object",
                "required": ["reference", "sort_by", "direction", "metrics", "arms", "ordering"],
                "properties": {
                    "reference": {"type": ["string", "null"]},
                    "heading": {"type": "string"},
                    "judged": {
                        "type": "array",
                        "items": _STR,
                        "description": "the judges whose scores it holds",
                    },
                    "kinds": {
                        "type": "object",
                        "additionalProperties": {"type": ["string", "null"]},
                        "description": "per metric name, its kind: quality, cost, speed or descriptive",
                    },
                    "mixed_versions": {
                        "type": "object",
                        "additionalProperties": {"type": "array", "items": _STR},
                        "description": "per system name with more than one version in the table, its versions",
                    },
                    "partial_reference": {
                        "type": "object",
                        "additionalProperties": {
                            "type": "object",
                            "properties": {
                                "with_reference": {"type": "integer"},
                                "items": {"type": "integer"},
                            },
                        },
                        "description": "per arm with a reference for only some items, how many of how many",
                    },
                    "ranked_on_descriptive": {
                        "type": "boolean",
                        "description": "sorted by a metric that says what the output was, not how good",
                    },
                    "silver": {
                        "type": "boolean",
                        "description": "some arm is scored against silver references",
                    },
                    "sort_by": {"type": "string"},
                    "direction": {"type": "string"},
                    "metrics": {"type": "array", "items": {"type": "string"}},
                    "arms": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["rank", "system_id", "arm", "n_runs", "metrics"],
                            "properties": {
                                "rank": {"type": "integer"},
                                "system_id": {"type": "string"},
                                "arm": {"type": "string"},
                                "n_runs": {"type": "integer"},
                                "metrics": shapes.keyed(
                                    "per metric name, the arm's value", {"type": ["number", "null"]}
                                ),
                                "tier": {"type": "string", "description": "its references' tiers, joined"},
                                "flags": {"type": "array", "items": _STR},
                                "wrote_reference": {
                                    "type": ["string", "null"],
                                    "description": "the reference it wrote and is graded against",
                                },
                                "spread": {
                                    "type": "object",
                                    "additionalProperties": {"type": ["number", "null"]},
                                    "description": "per metric name, its spread over the arm's runs",
                                },
                            },
                        },
                    },
                    "ordering": _ORDERING,
                    "frontier": {
                        "type": ["object", "null"],
                        "description": "the arms no other beats on quality, cost and speed at once",
                        "required": [
                            "quality",
                            "cost",
                            "speed",
                            "arms",
                            "frontier",
                            "dominated",
                            "dominated_by",
                        ],
                        "properties": {
                            "quality": {"type": "string"},
                            "cost": {"type": "string"},
                            "speed": {"type": "string"},
                            "arms": {"type": "integer"},
                            "frontier": _NAMES,
                            "dominated": _NAMES,
                            "dominated_by": shapes.keyed(
                                "per dominated system, one that beats it", {"type": "string"}
                            ),
                        },
                    },
                    "decision": {
                        "type": ["object", "null"],
                        "description": "what the goal decides of these arms",
                        "required": ["goal", "leader", "contenders", "recommended", "shown_only"],
                        "properties": {
                            "goal": {"type": "string"},
                            "leader": {"type": ["string", "null"]},
                            "contenders": {"type": ["array", "null"], "items": {"type": "string"}},
                            "recommended": {"type": ["string", "null"]},
                            "shown_only": {"type": "boolean"},
                        },
                    },
                },
            },
        },
    },
}

#: One arm against a declared family of opponents, Holm-corrected: each opponent's test and how many it separates from.
_FAMILY_TEST = {
    "type": "object",
    "required": ["a", "against", "dataset_id", "metric", "family_size", "significant", "ahead", "opponents"],
    "properties": {
        "a": {"type": "string"},
        "against": {"type": "string"},
        "dataset_id": {"type": "string"},
        "metric": {"type": "string"},
        "direction": {"type": "string"},
        "n": {
            "type": ["integer", "null"],
            "description": "the items, when every opponent shares the same number",
        },
        "family_size": {"type": "integer", "description": "the opponents tested"},
        "corrected_for": {
            "type": "integer",
            "description": "the tests Holm counts: the opponents, or every pair of the arms when A was chosen "
            "from them (chosen, or a round's leader)",
        },
        "alpha": {"type": "number"},
        "method": {"type": "string"},
        "significant": {"type": "integer", "description": "opponents A differs from, after Holm"},
        "ahead": {"type": "integer", "description": "opponents A is ahead of on the point estimate"},
        "opponents": {
            "type": "array",
            "description": "each opponent's test, Holm-adjusted",
            "items": {
                "type": "object",
                "required": ["opponent", "n", "delta", "p", "p_holm", "threshold", "significant"],
                "properties": {
                    "opponent": {"type": "string"},
                    "n": {"type": "integer"},
                    "delta": {"type": "number"},
                    "wins": {"type": "integer"},
                    "losses": {"type": "integer"},
                    "ties": {"type": "integer"},
                    "p": {"type": "number"},
                    "p_exact": {"type": "boolean"},
                    "p_holm": {"type": "number"},
                    "threshold": {"type": "number"},
                    "significant": {"type": "boolean"},
                    "p_method": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
        "selection_only": {"type": "boolean", "description": "a dataset for choosing: never evidence"},
        "n_range": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "the fewest and most items an opponent shares",
        },
        "cluster": {"type": ["string", "null"]},
        "correction": {"type": "string", "const": "holm"},
        "permutations": {
            "type": ["integer", "null"],
            "description": "the sign flips per opponent, when sampled",
        },
        "seed": {"type": "integer"},
    },
}

_RANK_STABILITY = {
    "type": "object",
    "required": [
        "dataset",
        "metric",
        "arms",
        "items",
        "draws",
        "seed",
        "leader",
        "rows",
        "worst_ties",
        "saturated",
    ],
    "properties": {
        "dataset": _STR,
        "metric": _STR,
        "arms": {"type": "integer"},
        "items": {"type": "integer", "description": "the items every arm has"},
        "draws": {"type": "integer"},
        "seed": {"type": "integer"},
        "leader": {"type": "string", "description": "the full set's best arm"},
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n_per_half": {"type": "integer"},
                    "rho_mean": {**_RATE, "description": "null: every draw tied every arm"},
                    "rho_5th_pct": _RATE,
                    "p_same_winner": {**_RATE, "description": "of the decided draws; null: none decided"},
                    "median_rank_move": {"type": "number"},
                    "arms_tied_first": {"type": "number"},
                    "ties_decide": {
                        "type": "boolean",
                        "description": "two or more arms tie first on average",
                    },
                    "undecided_draws": {"type": "integer"},
                },
            },
        },
        "worst_ties": {
            "type": "number",
            "description": "the most arms tied first, from the sizes where ties mean something",
        },
        "saturated": {
            "type": "boolean",
            "description": "worst_ties is 2 or more: read the tie column before rho",
        },
    },
}

OPS = (
    Op("dataset-leaderboard", "read", "rank every arm that ran on one dataset, quality, cost and speed together, with Friedman/Nemenyi before any order",
       "GET", "/datasets/{dataset}/leaderboard", f"{_S}:leaderboard", f"{_S}:say_leaderboard", output=_LEADERBOARD,
       printer=f"{_S}:print_leaderboard", inputs={
           "sort": {"type": "string", "description": "metric to rank by (default: the first quality metric)"},
           "asc": _ASC,
           "desc": _DESC,
           "match": {"type": "string", "description": "only arms whose system_id contains this substring"},
           "label": {"type": "string", "description": 'only the arms read under this label: "" the runs\' own scores; "silver", "repeats", "linux", "judged/<scorer>", "rescored <scorer>" ... (evh run list names those present); default: every arm'},
           "round": {"type": "string", "description": "only the arms this round of a goal compared, under their labels (rN; ADR-0004)"},
           "goal": {"type": "string", "description": "the goal that reads the dataset (default: the one that names it; with round, the round's goal)"},
           "wide": {"type": "boolean", "description": "print every metric column, however wide (default: as many as fit the terminal, the ranking metric first)"},
       }),
    Op("stats-pair", "read", "one pre-registered pair, tested on its own: sign-flip permutation on paired deltas",
       "GET", "/datasets/{dataset}/pair-test", f"{_S}:pair_test", f"{_S}:say_pair", output=_PAIR_TEST,
       printer=f"{_S}:print_pair_test", inputs={
           "a": {"type": "string", "description": "system_id of the arm under test (with round: default its leader)"},
           "b": {"type": "string", "description": "system_id it is compared against (with round: default the baseline it started from)"},
           "b_dataset": {"type": "string", "description": "a second version of the dataset: B's runs are read on it, A's on the first, paired by item id. Refused unless the items, the reference they are scored against and the metric agree"},
           "round": {"type": "string", "description": "test within this round of a goal (rN): arms must be in play in it"},
           "goal": _GOAL,
           "metric": {"type": "string", "description": "default: the round's goal measure with round, else the metric that decides on the dataset: its goal's measure, else the runs' primary metric"},
           "label": _LABEL,
           "reference": {"type": "string", "description": "read both arms through their scores against this reference (\"\" for none), under whatever label holds them (a score imported --onto, a re-score); without it, arms read against different references are refused"},
           "exclude_dataset": _EXCLUDE,
           "include_exposed": {"type": "boolean", "description": "on a held-out side, also show the mean difference with its read (exposed) items kept, marked: the number without them is the one that counts (RFC-031)"},
           "items": _ITEMS,
           "cluster": _CLUSTER,
           "reduce": _REDUCE,
           "margin": {"type": "number", "description": "also test whether A is no worse than B by more than this, in the metric's units: the contender test goals use (one-sided non-inferiority; ADR-0026), for this one pair, uncorrected"},
           "look_level": {"type": "number", "description": "decide one-sided at this level, as a look at a test set does (RFC-029): A better than B; with margin, non-inferiority at the level too. Reports the smallest p these items can reach"},
           "permutations": {"type": "integer", "minimum": 1, "description": "how many sign flips (default 20000)"},
           "family": {"type": "integer", "minimum": 1, "description": "how many pairs were tested together (Bonferroni: alpha/family); default 1, or with round when A was chosen as the round's leader, the arms in play minus 1"},
           "seed": _SEED,
           "asc": _ASC,
           "desc": _DESC,
       }, tool_hidden=("items",), public_hidden=("permutations",)),
    Op("stats-family", "read", "one arm against a declared family of opponents, Holm step-down over the whole family",
       "GET", "/datasets/{dataset}/family-test", f"{_S}:family_test", f"{_S}:say_family", output=_FAMILY_TEST,
       printer="evaluation_harness.family_test:text", inputs={
           "a": {"type": "string", "description": "system_id of the arm under test (with round: default its leader)"},
           "against": {"type": "string", "description": "the opponent family, declared in advance: a substring of their system ids, or a comma-separated list of system ids (with round: default every other arm in play in it)"},
           "metric": {"type": "string", "description": "default: the metric that decides on the dataset: its goal's measure, else the runs' primary metric"},
           "label": _LABEL,
           "reference": {"type": "string", "description": "read every arm through its scores against this reference (\"\" for none), under whatever label holds them; without it, a family read against different references is refused"},
           "exclude_dataset": _EXCLUDE,
           "items": _ITEMS,
           "reduce": _REDUCE,
           "cluster": _CLUSTER,
           "permutations": {"type": "integer", "minimum": 1, "description": "how many sign flips per opponent (default 20000)"},
           "alpha": {"type": "number", "description": "the family-wise level (default 0.05)"},
           "chosen": {"type": "boolean", "description": "a was picked as the best of these arms from the scores tested here, not named in advance: correct for every pair of them (ADR-0036; a round's own leader always is)"},
           "asc": _ASC,
           "desc": _DESC,
           "seed": _SEED,
           "round": {"type": "string", "description": "only opponents in play in this round of a goal (rN; ADR-0004)"},
           "goal": _GOAL,
       }, tool_hidden=("items",), public_hidden=("permutations",)),
    Op("stats-rank-stability", "read", "how many items a ranking needs: how many items before a leaderboard stops moving, measured, not assumed",
       "GET", "/datasets/{dataset}/rank-stability", f"{_S}:rank_stability", f"{_S}:say_rank_stability",
       output=_RANK_STABILITY, inputs={
           "metric": {"type": "string", "description": "default: the metric that decides on the dataset: its goal's measure, else the runs' primary metric"},
           "match": {"type": "string", "description": "only arms whose system_id contains this substring"},
           "draws": {"type": "integer", "minimum": 1, "description": "random halves drawn per size (default 400)"},
           "seed": _SEED,
           "asc": {"type": "boolean", "description": "lower is better (default: inferred)"},
           "desc": _DESC,
       }, public_hidden=("draws",)),
)  # fmt: skip

leaderboard, print_leaderboard = said.of("evaluation_harness.leaderboard")
pair_test, print_pair_test = said.of("evaluation_harness.pair_test")
_family_run, _ = said.of("evaluation_harness.family_test")


def family_test(dataset: str, **given: Any) -> dict[str, Any]:
    """The family test's answer, replayed from the project's cache when the exact same test has run (it is ~18 s of seeded
    permutations for a family of 29, and an agent asks the same question again)."""
    from evaluation_harness import family_test as module  # noqa: PLC0415

    return module.replayed(dataset, given, lambda: _family_run(dataset=dataset, **given))


def rank_stability(dataset: str, **given: Any) -> dict[str, Any]:
    """stats-rank-stability's answer."""
    from evaluation_harness import rank_stability as rs  # noqa: PLC0415

    with refusing():
        return rs.stability(dataset, **given)


def say_rank_stability(r: dict[str, Any]) -> str:
    """stats-rank-stability's answer as text."""
    from evaluation_harness import rank_stability as rs  # noqa: PLC0415

    return rs.say(r)


def say_leaderboard(r: dict[str, Any]) -> str:
    """dataset-leaderboard's answer in lines (the command prints the tables as it ranks, `print_leaderboard`)."""
    out = []
    for g in r["groups"]:
        arms = ", ".join(a["system_id"] for a in g.get("arms") or [])
        out.append(f"{g.get('heading') or r['dataset_id']}: {arms} (by {g.get('sort_by')})")
    return "\n".join(out)


def say_family(r: dict[str, Any]) -> str:
    """stats-family's answer in a line (the command prints the family's table, family_test.text)."""
    return (
        f"{r['a']} against {r['family_size']} opponent(s) on {r['metric']}: significantly different from "
        f"{r['significant']}, ahead of {r['ahead']} (Holm at {r.get('alpha')})"
    )


def say_pair(r: dict[str, Any]) -> str:
    """stats-pair's answer in a line (the command prints the test as it runs, `print_pair_test`)."""
    return (
        f"{r['a']} vs {r['b']} on {r['metric']}, N={r['n']}: delta {r['delta']:+.4f}, p {r['p']:.4g} "
        f"({r['method']}), {r['verdict']}"
    )
