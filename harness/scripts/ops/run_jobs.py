"""The commands that run systems and measure, as operations that run as jobs (RFC-032 step 9 P3, step 6): a run and a
sweep of runs (which spend, and a run's id comes from its job, so a stopped one is resumed as a new job), the judge's pass
and the re-score, a smoke, a model's onboarding, a replay's faithfulness and the naming of its exceptions, the preview
of a scorer, and the statistics that read stored runs. Each is a POST on its resource and answers 202 with the job; an
operation that spends takes `max_cost_usd`."""

from __future__ import annotations

from evaluation_harness.ops import notes, shapes
from evaluation_harness.ops.registry import Op
from evaluation_harness.ops.stats import _ORDERING

_CALIBRATE = {
    "type": "object",
    "required": [
        "dataset_id",
        "measure",
        "reference",
        "arms",
        "ceiling",
        "ceiling_arms",
        "group_by",
        "rows",
        "sample_note",
    ],
    "properties": {
        "dataset_id": {"type": "string"},
        "measure": {"type": "string"},
        "reference": {
            "type": "string",
            "description": "the trusted reference the silver is calibrated against",
        },
        "arms": {"type": "integer"},
        "ceiling": {
            "type": ["number", "null"],
            "description": "how far two sets of runs agree against the trusted reference: no proxy beats it; null when "
            "the two sides are the same runs",
        },
        "ceiling_arms": {"type": "integer"},
        "group_by": {"type": "string", "description": "the setting an author's siblings share"},
        "rows": {
            "type": "array",
            "description": "one silver author a row, the best agreement first",
            "items": {
                "type": "object",
                "required": ["author", "rho", "lift", "siblings", "arms"],
                "properties": {
                    "author": {"type": "string"},
                    "rho": {"type": "number", "description": "rank agreement with the trusted order"},
                    "lift": {
                        "type": ["number", "null"],
                        "description": "rank positions it moves its siblings up",
                    },
                    "siblings": {"type": "integer"},
                    "arms": {"type": "integer"},
                },
            },
        },
        "sample_note": {"type": ["string", "null"]},
    },
}
#: A run written: its id, system and dataset, its folder, how many items it scored and what it cost.
_SMOKE_CALL = shapes.record(
    "one model call: an adapter's own, or the built-in provider's",
    {
        "s": True,
        "tokens_out": True,
        "reasoning_tokens": True,
        "finish_reason": True,
        "answered": True,
        "upstream": True,
    },
)
_RUN_WRITTEN = {
    "type": "object",
    "required": ["run_id", "system_id", "dataset_id", "dir", "n_items"],
    "properties": {
        "run_id": {"type": "string"},
        "system_id": {"type": "string"},
        "dataset_id": {"type": "string"},
        "dir": {"type": "string", "description": "its folder"},
        "n_items": {"type": "integer"},
        "total_cost_usd": {"type": ["number", "null"]},
        "capped_at": {
            "type": ["string", "null"],
            "description": "the item the cost cap stopped it before, if it did",
        },
        "call_once": {"type": "boolean", "description": "its adapter calls each item once (CALL_ONCE)"},
        "failed_items": {
            "type": "array",
            "items": shapes.record(
                "a failed item", {"item_id": {"type": "string"}, "error": {"type": "string"}}
            ),
            "description": "each item that failed, and why",
        },
    },
    "additionalProperties": False,
}


#: A run (or a dry run's projection): the runs written, with how each scored, and the exit the command ends on.
_RUN_CREATE = {
    "type": "object",
    "required": ["exit", "runs", "dry_run"],
    "properties": {
        "exit": {
            "type": "integer",
            "description": "0; 7 when a run scored no item; 4 when the cost cap stopped it (its partial results kept)",
        },
        "runs": {
            "type": "array",
            "description": "the runs written: each one's id, folder, items and cost",
            "items": _RUN_WRITTEN,
        },
        "dry_run": shapes.record(
            "with --dry-run: the projection (calls, tokens, estimate, the cap), nothing called", null=True
        ),
    },
}
#: A sweep: its arms in order, those that did not finish, what it spent, whether it ranked them, and its exit.
_RUN_SWEEP = {
    "type": "object",
    "required": ["exit", "arms", "not_finished", "spent_usd", "ranked"],
    "properties": {
        "exit": {"type": "integer", "description": "0, or 5 when an arm did not finish (the rest still ran)"},
        "arms": {"type": "array", "items": {"type": "string"}, "description": "the systems swept, in order"},
        "not_finished": {
            "type": "array",
            "items": {"type": "string"},
            "description": "the arms that failed, stopped at the cap, or were not run (the cap spent)",
        },
        "spent_usd": {"type": "number", "description": "what the sweep's arms spent"},
        "ranked": {
            "type": "boolean",
            "description": "the leaderboard was said (not for a dry run, nor a scratch sweep)",
        },
    },
}
#: A replay measured (or its dry run's plan): the faithfulness record written, with its number, and the exit.
_FAITHFULNESS_MEASURE = {
    "type": "object",
    "required": ["exit", "plan", "faithfulness"],
    "properties": {
        "exit": {
            "type": "integer",
            "description": "0 whatever it found; 4 when the cost cap stopped the replay",
        },
        "plan": shapes.record(
            "with --dry-run: the model, the dataset, its items and the item count per commit", null=True
        ),
        "faithfulness": shapes.record(
            "the record written (counts, disagreements, coverage, hashes) with its number n",
            {"n": {"type": "integer"}, "model_id": {"type": "string"}, "system_id": {"type": "string"}},
            null=True,
        ),
    },
}
#: A judging pass (or its dry run's estimate): the judging set, what it scored and spent, and the exit it ends on.
_SCORER_JUDGE = {
    "type": "object",
    "required": ["exit", "judging_set", "dry_run", "scored", "summary", "calls", "spent_usd"],
    "properties": {
        "exit": {
            "type": "integer",
            "description": "0; 3 for a judge not validated (refused); 7 when no item has every verdict; 4 when the cap stopped it",
        },
        "judging_set": {
            "type": ["string", "null"],
            "description": "the frozen judging set's id (none when refused first)",
        },
        "dry_run": shapes.record(
            "with --dry-run: each judge's calls, tokens and estimate, the total and the cap, and why the real run "
            "will refuse (will_refuse: stored verdicts of another judge definition), else null",
            null=True,
        ),
        "scored": {"type": "integer", "description": "the scores written under their runs (judged/<scorer>)"},
        "summary": {"type": ["string", "null"], "description": "the pass's summary, under data/"},
        "calls": {"type": "integer", "description": "the judge calls this pass made"},
        "spent_usd": {"type": "number", "description": "what this pass spent"},
    },
}
#: The leaderboard's ordering test on the items a previous dataset did not contain.
_STATS_HOLDOUT = {
    "type": "object",
    "required": ["dataset_id", "metric", "held_out", "runs", "arms", "significance"],
    "properties": {
        "dataset_id": {"type": "string"},
        "metric": {"type": "string"},
        "held_out": {"type": ["integer", "null"], "description": "the items kept (none excluded: null)"},
        "runs": {"type": "integer"},
        "arms": {"type": "integer"},
        "significance": {
            **_ORDERING,
            "type": "object",
            "description": "Friedman, Nemenyi and the rank intervals, as the leaderboard's",
        },
    },
}
#: A deployment onboarded: what the probe (or an arm's smoke) found, the flags it raised and the ones accepted.
_ONBOARD = {
    "type": "object",
    "required": ["model_id", "kind", "deployment", "where", "status", "flags", "accepted", "report", "file"],
    "properties": {
        "model_id": {"type": "string"},
        "kind": {
            "type": ["string", "null"],
            "description": "the model record's kind: llm, ml, baseline or code",
        },
        "deployment": {"type": "string"},
        "where": {"type": "string", "description": "where it was probed: a machine or a host, or via an arm"},
        "status": {
            "enum": ["pass", "check"],
            "description": "pass: no flag left; check: the command exits 6",
        },
        "flags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "what the probe found to look at",
        },
        "accepted": {
            "type": "array",
            "description": "flags the record accepts, each with why",
            "items": {
                "type": "object",
                "properties": {"flag": {"type": "string"}, "why": {"type": "string"}},
            },
        },
        "report": shapes.record("the probe's report, as written into the deployment's checks"),
        "file": {"type": "string", "description": "the deployment's file the check is written into"},
        "endpoint": {"type": "string", "description": "an llm: the endpoint probed"},
        "record_digest": {
            "type": ["string", "null"],
            "description": "an llm: the record's digest before the probe",
        },
        "smoke_text": {"type": "string", "description": "a model run through an arm: the smoke's text"},
    },
}
#: What the scorer in this tree would move: per dataset each arm's mean now and after, and the decision now and after.
_SCORE_PREVIEW = {
    "type": "object",
    "required": ["goal", "scorer", "rescored", "written", "datasets"],
    "properties": {
        "goal": {"type": "string"},
        "scorer": {"type": "string", "description": "the scorer in this tree"},
        "rescored": {"type": "integer", "description": "the runs re-scored in a temporary directory"},
        "written": {"type": "boolean", "description": "always false: a preview writes nothing"},
        "datasets": {
            "type": "object",
            "description": "per dataset: its measure, how many runs were re-scored, each arm now and after (its mean, "
            "how far it moved, whether it is within the goal's limits), the leader, the recommendation and the "
            "contenders now and after; derived, when nothing was re-scored, counts the re-scores the goal reads",
            "additionalProperties": {
                "type": "object",
                "required": ["measure", "rescored", "arms", "leader", "recommended", "contenders"],
                "properties": {
                    "measure": {"type": "string"},
                    "rescored": {"type": "integer"},
                    "arms": {"type": "array"},
                    "derived": True,
                    "leader": shapes.keyed("now and after", True),
                    "recommended": shapes.keyed("now and after", True),
                    "contenders": shapes.keyed("how many, now and after", {"type": "integer"}),
                },
            },
        },
    },
}
#: A paired bootstrap of one arm against a family: a row per opponent, with its interval, p and Holm verdict.
_BOOTSTRAP = {
    "type": "object",
    "required": ["a", "against", "metric", "draws", "seed", "cluster", "alpha", "reference", "tier", "rows"],
    "properties": {
        "a": {"type": "string", "description": "the arm tested"},
        "against": {"type": "string", "description": "the family it is tested against"},
        "metric": {"type": "string"},
        "draws": {"type": "integer"},
        "seed": {"type": "integer"},
        "cluster": {"type": ["string", "null"], "description": "the field items are resampled together by"},
        "alpha": {"type": "number"},
        "reference": {
            "type": "string",
            "description": "what the interval is against, <tier>/<name>: gold/<dataset> unless --reference named another",
        },
        "tier": {
            "enum": ["gold", "silver"],
            "description": "its tier; against silver the interval ranks arms against each other, not correctness",
        },
        "rows": {
            "type": "array",
            "description": "one per opponent, lowest p first",
            "items": {
                "type": "object",
                "required": ["opp", "n", "units", "delta", "lo", "hi", "p", "thresh", "sep"],
                "properties": {
                    "opp": {"type": "string"},
                    "n": {"type": "integer", "description": "the items both arms have"},
                    "units": {"type": "integer", "description": "what is resampled: items, or clusters"},
                    "delta": {"type": "number"},
                    "lo": {"type": "number", "description": "the 95% interval's low end"},
                    "hi": {"type": "number"},
                    "p": {"type": "number"},
                    "thresh": {"type": "number", "description": "Holm's threshold for it"},
                    "sep": {"type": "boolean", "description": "significantly different"},
                },
            },
        },
    },
}
#: A named exception: who named which disagreement, with what cause, and how many of the record's are left unnamed.
_FAITH_NAME = {
    "type": "object",
    "required": ["item_id", "cause", "actor", "at", "record", "unnamed_left"],
    "properties": {
        "item_id": {"type": "string", "description": "the item whose disagreement is named"},
        "cause": {"type": "string"},
        "actor": shapes.actor("the person who named it"),
        "at": {"type": "string"},
        "record": {"type": "string", "description": "<model>/<n>: the faithfulness record it is named in"},
        "unnamed_left": {"type": "integer", "description": "the record's disagreements still unnamed"},
    },
}

#: arm-smoke's answer: what it checked, what it flags, and what it cost.
_SMOKE = {
    "type": "object",
    "required": [
        "status",
        "flags",
        "spent_usd",
        "cost_basis",
        "calls",
        "calls_unpriced",
        "projection",
        "items",
        "accepted",
        "report",
    ],
    "properties": {
        "status": {"type": "string", "enum": ["pass", "check"], "description": "the smoke's verdict"},
        "flags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "what to revisit before the full run: one line per thing",
        },
        "spent_usd": {"type": "number", "description": "what the smoke spent"},
        "cost_basis": {
            "type": "string",
            "enum": ["none", "bill", "price", "mixed"],
            "description": "where spent_usd came from: the provider's bill, the system's price, both, neither",
        },
        "calls": {"type": "integer", "description": "the model calls the smoke made"},
        "calls_unpriced": {"type": "integer", "description": "calls that reported no cost"},
        "projection": {
            "type": "object",
            "description": "the full run from the smoke ({} when nothing ran)",
            "properties": {
                "items": {"type": "integer"},
                "minutes": {"type": "number"},
                "worst_minutes": {"type": "number"},
                "usd": {"type": ["number", "null"], "description": "null unless every item recorded a cost"},
            },
        },
        "items": {
            "type": "array",
            "description": "one row per item smoked",
            "items": {
                "type": "object",
                "required": ["item", "s", "notice"],
                "properties": {
                    "item": {"type": "string", "description": "the item's id"},
                    "s": {"type": "number", "description": "the call's seconds"},
                    "error": {"type": "string", "description": "why it failed, when it did"},
                    "output_chars": {"type": "integer"},
                    "cost_usd": {"type": ["number", "null"]},
                    "scored": {"type": "boolean", "description": "the scorer could read the output"},
                    "score_error": {"type": "string", "description": "why it could not"},
                    "deterministic": {
                        "type": ["boolean", "null"],
                        "description": "item 1 twice: the same output; null when not checked",
                    },
                    "artifact": shapes.record("the artifact the call named (RFC-038)"),
                    "reply": {"type": "string", "description": "the output whole"},
                    "facts": shapes.keyed("the ML facts the call reported", True),
                    "calls": {
                        "type": "array",
                        "items": _SMOKE_CALL,
                        "description": "the model calls this item made",
                    },
                    "notice": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "what was said before this row",
                    },
                },
            },
        },
        "accepted": {
            "type": "array",
            "description": "the flags the model record accepts",
            "items": {
                "type": "object",
                "required": ["flag", "why"],
                "properties": {
                    "flag": {"type": "string"},
                    "why": {"type": "string", "description": "the record's word for accepting it"},
                },
            },
        },
        "report": {
            "type": "object",
            "description": "what the run saw and said",
            "required": [
                "replies",
                "lines",
                "system",
                "dataset",
                "items_requested",
                "once",
                "settings",
                "model_record",
                "calls",
                "capped",
            ],
            "properties": {
                "replies": {"type": "boolean", "description": "each reply was asked for whole"},
                "lines": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "what the smoke says past the rows: spend, verdict, recording",
                },
                "system": {"type": "string"},
                "dataset": {"type": "string"},
                "items_requested": {"type": "integer"},
                "once": {"type": "boolean", "description": "the adapter declares CALL_ONCE"},
                "settings": shapes.keyed("the params shown, as given", True),
                "model_record": {
                    "type": "string",
                    "description": "the record it checked against ('' for none)",
                },
                "calls": {
                    "type": "array",
                    "items": _SMOKE_CALL,
                    "description": "every model call the smoke made",
                },
                "capped": {
                    "type": ["string", "null"],
                    "description": "the item the cost cap stopped before, if it did",
                },
            },
        },
        "notes": notes.SCHEMA,
    },
}

#: run-rescore's answer: what it wrote, what the goals read of it, and what it says beside.
_RESCORE = {
    "type": "object",
    "required": ["rescored", "skipped", "labels", "recorded", "cut_off", "closing"],
    "properties": {
        "rescored": {
            "type": "array",
            "items": {"type": "string"},
            "description": "the score directories written, or the ones already held and not written again",
        },
        "skipped": {
            "type": "array",
            "description": "with --skip-refused: the runs left out because they already hold a score under the same key with other rows (would-overwrite); empty otherwise. The command then exits 5",
            "items": {
                "type": "object",
                "required": ["run_id", "key", "cause"],
                "properties": {
                    "run_id": {"type": "string"},
                    "key": {"type": "string", "description": "the score's key, <scorer>@<reference>"},
                    "cause": {
                        "type": "string",
                        "description": "why the held score's rows differ from this re-score's",
                    },
                },
            },
        },
        "labels": {
            "type": "array",
            "items": {"type": "string"},
            "description": "what the scores are read as",
        },
        "recorded": {
            "type": ["object", "null"],
            "description": "the round's scoring record, when --round wrote one",
            "required": ["round", "goal", "why"],
            "properties": {
                "round": {"type": "string"},
                "goal": {"type": "string"},
                "why": {"type": "string", "description": "the reason given"},
            },
        },
        "cut_off": {
            "type": "array",
            "items": {"type": "string"},
            "description": "runs whose outputs stopped at max_tokens: their scores are of truncated replies",
        },
        "closing": {
            "type": "string",
            "description": "what the goals read of these scores, and how to see it",
        },
        "notes": notes.SCHEMA,
    },
}

OPS = (
    Op("run-create", "work", "run one arm over a dataset (--dry-run to cost it)",
       "POST", "/systems/{system}/runs", "evaluation_harness.run:body",
       "evaluation_harness.run:say_run", output=_RUN_CREATE, status="evaluation_harness.run:run_status",
       locks=(("system:{system}", True), ("dataset:{dataset}", False)), spends=True, resume=("resume", "run_id",), required=("system", "dataset",), inputs={
           "system": {"type": "string", "description": "the system to run: its id (evh system list)", "x-ref": "system"},
           "dataset": {"type": "string", "description": "the dataset it runs on: its id (evh dataset list)"},
           "goal": {"type": "string", "description": "the goal this run is measured for (ADR-0002); required from the date data/goals/policy.yaml gives (one line there: required_from: YYYY-MM-DD; the file is yours to create; --scratch excepted)"},
           "round": {"type": "string", "description": "the round of its goal the run belongs to (ADR-0004): needs --goal, on the round's dataset"},
           "labels": {"type": "string", "x-metavar": "SET", "description": "score against this label set of the dataset (SET or DATASET/SET) instead of its gold or silver (RFC-023)"},
           "repeat": {"type": "integer", "default": 1, "description": "run N times to measure the arm's spread"},
           "purpose": {"type": "string", "enum": ["run", "repeat", "pair", "retime"], "default": "run", "description": "what the run is for (RFC-032): run (default), repeat (another measurement of a system's run: needs --of, and is read in that run's arm when it is the same measurement, else under `repeats`), retime (the same on another machine), pair (a run for a paired test); a retime and a pair are read under labels of their own"},
           "of": {"type": "string", "x-metavar": "RUN_ID", "description": "the run a re-run (--purpose repeat, retime, pair) re-does: a run of the same system and dataset; required by --purpose repeat"},
           "as_new_arm": {"type": "boolean", "description": "with --purpose repeat: run it though it is not the same measurement as the run in --of (a changed setting, adapter, data or deployment), as an arm of its own under `repeats`, and say so on the run, so `evh check` (V8) counts it as a deliberate second arm. Without it such a repeat is refused (mismatch) before any call, with what differs"},
           "scratch": {"type": "boolean", "description": "a throwaway pass: written under .build/scratch/runs, where nothing that reads runs looks"},
           "run_id": {"type": "string", "description": "the id the run is written under (default: the job's, <system>_<job id>; on the command line <system>_<timestamp>)"},
           "items": {"type": "string", "format": "path", "x-metavar": "FILE", "description": "run only these item ids (one per line) of the dataset: a study's confirmation leaves out the items its study saw (RFC-029). The fingerprint's items are then these; a test set's looks are still the whole set's. A subset is other data than the whole dataset: a --purpose repeat of a run joins that run's arm only if the run ran exactly these items, else it is read under `repeats` (its line says so, and --dry-run too)", "x-file": "upload"},
           "dry_run": {"type": "boolean", "description": "cost and shape the sweep WITHOUT calling anything"},
           "resume": {"type": "string", "x-metavar": "RUN_ID", "description": "the run to continue: the outputs it already produced are reused, only what is missing is paid for"},
           "recall_failed": {"type": "boolean", "description": "with --resume, on a call-once arm (its adapter declares CALL_ONCE, RFC-038): call again the items the run called once and did not finish (a failed item, or one the process died in), once each; their side effects happen again, and the run records which items it recalled"},
           "unfaithful": {"type": "boolean", "description": "a replay (RFC-030) whose faithfulness record does not agree with production is scored anyway, by a person (an agent is refused); the run and every page showing it say so"},
           "allow_unpriced": {"type": "boolean", "description": "run an arm of a round with a budget although its system declares no price (usd_per_mtok_in / usd_per_mtok_out; 0 is a price): the budget leaves it out and the round records that. Without it the run is refused"},
       }),
    Op("run-sweep", "work", "run several arms, then the leaderboard",
       "POST", "/datasets/{dataset}/sweeps", "evaluation_harness.sweep:body",
       "evaluation_harness.sweep:say_sweep", output=_RUN_SWEEP, status="evaluation_harness.sweep:sweep_status",
       locks=(), locks_fn="evaluation_harness.ops.locks:sweep_locks", spends=True, required=("systems", "dataset",), inputs={
           "systems": {"type": "array", "items": {"type": "string"}, "x-nargs": "+", "description": "the systems to run: their ids (evh system list)", "x-ref": "system"},
           "dataset": {"type": "string", "description": "the one dataset they all run on"},
           "goal": {"type": "string", "description": "the goal the runs are measured for"},
           "round": {"type": "string", "description": "the round of its goal the runs belong to (needs --goal)"},
           "repeat": {"type": "integer", "default": 1, "description": "run each arm N times"},
           "dry_run": {"type": "boolean", "description": "cost it without calling anything"},
           "scratch": {"type": "boolean", "description": "a throwaway sweep: each arm written under .build/scratch/runs (evh run create --scratch), no leaderboard"},
           "sort": {"type": "string", "description": "leaderboard metric"},
           "allow_unpriced": {"type": "boolean", "description": "run an arm of a round with a budget although its system declares no price: the budget leaves it out and the round records that (each arm's run is refused without it)"},
       }),
    Op("scorer-judge", "work", "re-measure frozen outputs with a validated LLM judge (--dry-run first)",
       "POST", "/scorers/{scorer}/judge", "evaluation_harness.judge_score:body",
       "evaluation_harness.judge_score:say_judge", output=_SCORER_JUDGE,
       status="evaluation_harness.judge_score:judge_status",
       locks=(("dataset:{dataset_id}", True),), spends=True, required=("dataset_id", "scorer",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset whose arms' frozen outputs are judged"},
           "scorer": {"type": "string", "description": "scorer id (data/scorers/<id>.yaml)"},
           "dry_run": {"type": "boolean", "description": "build the judging set; print calls, tokens and estimated cost; call nothing"},
           "unvalidated": {"type": "boolean", "description": "run a scorer the gate refuses; every number is labelled 'unvalidated judge'"},
           "no_calls": {"type": "boolean", "description": "project from stored verdicts only; never call a judge ($0)"},
           "retry_unparsed": {"type": "boolean", "description": "call again for stored verdicts whose reply did not parse"},
           "match": {"type": "string", "description": "arm set: system_id substring (default: the scorer's arms_match, else every arm on the dataset)"},
           "arms": {"type": "string", "description": "comma-separated system_ids or substrings: judge only these arms (a subset is its own judging set id)"},
       }),
    Op("run-rescore", "work", "re-score stored outputs, a round's or a dataset's, for $0",
       "POST", "/runs/rescore", "evaluation_harness.rescore:body", "evaluation_harness.rescore:say_rescore",
       status="evaluation_harness.rescore:rescore_status",
       locks=(), locks_fn="evaluation_harness.ops.locks:rescore_locks", required=(), output=_RESCORE, inputs={
           "dataset_id": {"type": "string", "description": "the dataset whose runs to re-score (or --goal and --round)"},
           "match": {"type": "string", "description": "only runs whose system_id contains this substring"},
           "label": {"type": "string", "description": "the label the scores are read under (default: 'rescored <8 characters of the scorer>'; 'silver' with --reference silver/...; 'labels-<dataset>-<set>' with --labels)"},
           "reference_id": {"type": "string", "description": "score against THIS reference set (e.g. gold/my_v1) instead of the one each run recorded -- for when gold arrives after the runs"},
           "labels": {"type": "string", "x-metavar": "SET", "description": "score against a label set of the dataset (SET or DATASET/SET), without promoting it; read under its own label (labels-<dataset>-<set>), never where a goal reads a re-score (RFC-023)"},
           "goal": {"type": "string", "description": "with --round: re-score that round's arms"},
           "round": {"type": "string", "description": "the round whose arms (its own and those it carried) to re-score"},
           "why": {"type": "string", "default": "", "description": "with --round: why the scoring changed, recorded on the round"},
           "unfaithful": {"type": "boolean", "description": "re-score a replay (RFC-030) whose faithfulness record does not agree with production, as a person (an agent is refused); the record says so"},
           "skip_refused": {"type": "boolean", "description": "when some runs already hold a score under the same key with other rows (would-overwrite), write the others and list these as skipped, exit 5 (without it nothing is written for any run, and every refused run is named, RFC-044 J)"},
       }),
    Op("arm-smoke", "work", "smoke an arm on a few items before its full run: checks, projection, flags",
       "POST", "/systems/{system}/smoke", "evaluation_harness.arm_smoke:smoke",
       "evaluation_harness.arm_smoke:say_smoke", status="evaluation_harness.arm_smoke:smoke_status",
       locks=(), locks_fn="evaluation_harness.ops.locks:model_locks", spends=True, required=("system", "dataset",), output=_SMOKE, inputs={
           "system": {"type": "string", "description": "the system to smoke: its id (evh system list)", "x-ref": "system"},
           "dataset": {"type": "string", "description": "the dataset whose first items it runs"},
           "goal": {"type": "string", "description": "the goal its full run is for"},
           "round": {"type": "string", "description": "the round its full run is in: the smoke spends on the round (needs --goal)"},
           "items": {"type": "integer", "default": 3, "description": "how many of the dataset's first items (default 3)"},
           "no_record": {"type": "boolean", "description": "do not write the report into the model record"},
           "replies": {"type": "boolean", "description": "print each reply whole (default: its first 300 characters)"},
           "allow_unpriced": {"type": "boolean", "description": "smoke an arm of a round with a budget although its system declares no price: the budget leaves it out and the round records that. Without it the smoke is refused"},
       }),
    Op("model-onboard", "work", "onboard a model once: probe a deployment, write what was found into its record",
       "POST", "/models/{model}/onboard", "evaluation_harness.model_onboard:body",
       "evaluation_harness.model_onboard:say_onboard", output=_ONBOARD,
       status="evaluation_harness.model_onboard:onboard_status",
       locks=(("model:{model_id}", True),), locks_fn="evaluation_harness.ops.locks:model_locks", spends=True, parts={"model": "model_id"}, required=("model_id",), inputs={
           "model_id": {"type": "string", "description": "the model's id (data/models/<id>.yaml)"},
           "deployment": {"type": "string", "description": "the deployment to probe and write: an `id` in the record's deployments"},
           "system": {"type": "string", "description": "a system that runs the model (an ML model or a baseline): its id", "x-ref": "system"},
           "dataset": {"type": "string", "description": "the dataset whose first items the system runs (with --system)"},
       }),
    Op("faithfulness-measure", "work", "replay a system at the commits production ran and compare it with production's arm, item by item",
       "POST", "/systems/{system}/faithfulness", "evaluation_harness.faithfulness:body",
       "evaluation_harness.faithfulness:say_measure", output=_FAITHFULNESS_MEASURE,
       status="evaluation_harness.faithfulness:measure_status",
       locks=(), locks_fn="evaluation_harness.ops.locks:model_locks", spends=True, required=("system", "dataset", "production",), inputs={
           "system": {"type": "string", "description": "the replay system (replay:, model_record: a code record): its id", "x-ref": "system"},
           "dataset": {"type": "string", "description": "the dataset it replays, production's arm's"},
           "production": {"type": "string", "x-metavar": "RUN_ID", "description": "production's arm: a run on the same dataset holding what production did (a recorded arm)"},
           "dry_run": {"type": "boolean", "description": "the plan (items, commits) without calling anything"},
       }),
    Op("faithfulness-name", "decision", "name a replay's disagreement whose cause is outside the system (a person's decision)",
       "POST", "/models/{model}/faithfulness/name", "evaluation_harness.faithfulness_name:body",
       "evaluation_harness.faithfulness_name:say_name", output=_FAITH_NAME,
       locks=(("model:{model}", True),), why="cause", required=("model", "item", "cause",), inputs={
           "model": {"type": "string", "description": "the code record (data/models/<id>.yaml, kind: code)"},
           "n": {"type": "integer", "description": "the faithfulness record's number (default: the newest)"},
           "item": {"type": "string", "description": "the item whose disagreement is named"},
           "cause": {"type": "string", "description": "what outside the system caused it, in words"},
       }),
    Op("goal-score-preview", "work", "what the scorer in this tree would move in a goal's decision; writes nothing",
       "POST", "/goals/{goal}/score-preview", "evaluation_harness.score_preview:body",
       "evaluation_harness.score_preview:say_preview", output=_SCORE_PREVIEW,
       locks=(), required=("goal",), inputs={
           "goal": {"type": "string", "description": "the goal whose decision is previewed"},
           "round": {"type": "string", "description": "only this round's arms (its own and those it carried)"},
       }),
    Op("reference-calibrate", "work", "how far silver reference sets drift from gold",
       "POST", "/datasets/{dataset}/silver-calibration", "evaluation_harness.silver_calibrate:body",
       "evaluation_harness.silver_calibrate:say_calibrate", output=_CALIBRATE,
       locks=(), parts={"dataset": "dataset_id"}, required=("dataset_id",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset"},
           "ref_match": {"type": "string", "description": "substring of the system id: the runs whose outputs are used AS the silver references, e.g. _v1 (with --arm-match, two sets of runs that share none: two versions, or repeats)"},
           "arm_match": {"type": "string", "description": "substring of the system id: the runs scored against those references, e.g. _v2"},
           "reference_id": {"type": "string", "description": "trusted reference dir under data/references (default: the one the runs recorded)"},
           "metric": {"type": "string", "description": "default: the adapter's PRIMARY_METRIC"},
           "group_by": {"type": "string", "default": "family", "description": "params key for the sibling-bias report; '' to skip"},
       }),
    Op("stats-bootstrap", "work", "bootstrap intervals for corpus-level metrics",
       "POST", "/datasets/{dataset}/bootstrap-tests", "evaluation_harness.bootstrap_test:body",
       "evaluation_harness.bootstrap_test:say_bootstrap", output=_BOOTSTRAP,
       locks=(), parts={"dataset": "dataset_id"}, tool_hidden=("items",), required=("dataset_id", "a", "against",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset"},
           "a": {"type": "string", "description": "system_id of the arm under test"},
           "against": {"type": "string", "description": "substring selecting the opponent family, declared in advance"},
           "metric": {"type": "string", "enum": ["accuracy", "macro_f1"], "default": "macro_f1", "description": ""},
           "draws": {"type": "integer", "default": 5000, "description": ""},
           "alpha": {"type": "number", "default": 0.05, "description": ""},
           "seed": {"type": "integer", "default": 20260927, "description": ""},
           "exclude_dataset": {"type": "string", "description": "drop items this dataset also contains"},
           "items": {"type": "string", "format": "path", "description": "file of item_ids; restrict to exactly these"},
           "cluster": {"type": "string", "x-metavar": "FIELD", "description": "an item field whose items are not independent: resample whole clusters (values of it), not items"},
           "reference": {"type": "string", "x-metavar": "TIER/NAME", "description": "the reference the interval is against, e.g. silver/my_rule (default: gold/<dataset>). Against silver it ranks arms against each other, not correctness: the interval describes, it never decides (ADR-0037)"},
       }),
    Op("stats-holdout", "work", "tune on a pilot slice, confirm on the rest",
       "POST", "/datasets/{dataset}/holdout", "evaluation_harness.holdout_significance:body",
       "evaluation_harness.holdout_significance:say_holdout", output=_STATS_HOLDOUT,
       locks=(), parts={"dataset": "dataset_id"}, required=("dataset_id",), inputs={
           "dataset_id": {"type": "string", "description": "the dataset"},
           "exclude_dataset": {"type": "string", "description": "drop every item this dataset also contains"},
           "metric": {"type": "string", "description": "default: the metric that decides on the dataset: its goal's measure, else the runs' primary metric"},
           "match": {"type": "string", "description": "only system_ids containing this substring"},
           "asc": {"type": "boolean", "description": "lower is better (default: inferred)"},
           "desc": {"type": "boolean", "description": "higher is better, whatever the runs declare"},
       }),
)  # fmt: skip
